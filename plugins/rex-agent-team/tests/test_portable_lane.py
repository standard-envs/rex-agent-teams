"""Portable multi-arch lane builds (`./build-portable`), regular Docker container lanes (`LANE_RUNTIME=docker`),
the keys held beside one (`lane-keys.py`), and cgroup v2 resource reporting (`bin/lane-usage`)."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "docker-sandbox-environments"
LOG = ".claude/projects/p/a.jsonl"
GOOD = {LOG: b"log", "lane-saved/counts": b"events|5\n"}
STAMP = "2026-01-05-090653"
DATE = f'[[ $1 != "+%F-%H%M%S %FT%T%z" ]] || {{ echo "{STAMP} 2026-01-05T09:06:53+0000"; exit; }}; exec /bin/date "$@"'
CID = "a1b2c3d4e5f6"
WORKFLOW = "11111111-2222-4333-8444-555555555555"


def copy_of(files: dict[str, bytes]) -> bytes:
    sums = {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}
    files = files | {"lane-saved/files.sha256": "".join(f"{s}  {p}\n" for p, s in sums.items()).encode()}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path, body in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


def lane_in(tmp: Path) -> None:
    scripts = tmp.parent / "scripts"
    scripts.mkdir(exist_ok=True)
    for f in ("with-python", "pg.py"):
        if not (scripts / f).exists():
            shutil.copy(HERE.parent / "scripts" / f, scripts)
    for f in ("lane", "lane-keys.py", "watch", "settings", "secrets", "secrets-workflow"):
        shutil.copy(HERE / f, tmp)
    shutil.copytree(HERE / "sync", tmp / "sync", ignore=shutil.ignore_patterns("*.log"))


DEFAULT_COLUMN = (
    'for a in "$@"; do :; done\n'
    'if [[ -f ${a-} ]]; then tr "," "\\t" < "$a"; else tr "," "\\t"; fi'
)


def fake(tmp: Path, **commands: str) -> dict[str, str]:
    (tmp / "bin").mkdir(exist_ok=True)
    for name, body in ({"security": "", "column": DEFAULT_COLUMN} | commands).items():
        if not body:
            target = tmp / "bin" / name
            if target.exists() or target.is_symlink():
                target.unlink()
            target.symlink_to(shutil.which("true"))
            continue
        cmd = tmp / "bin" / name
        cmd.write_text(f"#!/bin/bash\n{body}\n")
        cmd.chmod(0o755)
    return {"PATH": f"{tmp}/bin:{os.environ['PATH']}", "HOME": str(tmp), "LANE_SAVED": str(tmp / "saved")}


TO_BOX = """if [[ " $* " == *" box "* ]]; then
    [[ " $* " != *" -n "* ]] || exec </dev/null
    while [[ $1 != box ]]; do shift; done
    exec bash -c "${*:2}"
fi
cat >/dev/null  # an ssh that ends with its input unread breaks the pipe it is in, now and then
"""


def fake_docker(status: str = "running", has_overlay: bool = False) -> str:
    """Stand-in for docker on a host: logs calls, serves ps/inspect/run/exec/rm/pull/tag/build."""
    return f"""printf '> %s\\n' "$*" >> $HOME/docker-log
case "$*" in
    "ps -a --filter label=rex.lane=true --format "*"{{{{json .}}}}"* | "ps -a --filter label=rex.lane=true --format "*Size*) exit 1 ;;  # a busy disk: the sizes never come
    "ps -a --filter label=rex.lane=true --format "*)
        if [[ -e $HOME/container-gone ]]; then exit 0; fi
        st="{status}"
        [[ ! -e $HOME/container-started ]] || st="running"
        printf '{{"ID":"{CID}","Names":"rex-lane-x","State":"%s","Labels":"rex.lane=true,rex.lane.name=x"}}\\n' "$st" ;;
    "image inspect "*)
        ref="${{@: -1}}"
        if [[ $ref == *-docker:latest && "{int(has_overlay)}" == "0" && ! -e $HOME/has-overlay ]]; then exit 1; fi
        if [[ $* == *plugin_commit* ]]; then echo "${{FAKE_COMMIT-}}"; fi
        exit 0 ;;
    "pull "*) touch $HOME/pulled ;;
    "tag "*) touch $HOME/has-overlay ;;
    "build "*)
        mkdir -p $HOME/overlay-ctx
        tee $HOME/overlay-stdin | tar -xzf - -C $HOME/overlay-ctx
        touch $HOME/has-overlay ;;
    "load"*) cat >/dev/null; touch $HOME/loaded ;;
    "save "*) echo "saved-image" ;;
    "start "*) touch $HOME/container-started ;;
    "unpause "*) touch $HOME/container-started ;;
    "run "*) touch $HOME/container-started; echo "{CID}000000000000" ;;
    "rm --force rex-keys-"*) ;;
    "rm --force "*) touch $HOME/container-gone ;;
    "inspect rex-lane-x") [[ -e $HOME/container-started ]] ;;
    "exec -i rex-keys-x "*keys.json*) cat > $HOME/keys-stdin ;;
    "exec -i rex-keys-x "*lane-keys.py*) cat > $HOME/keys-script ;;
    "exec rex-keys-x "*ca-cert*) echo THE-CERTIFICATE ;;
    "run -d --name rex-keys-"*) echo "{CID}111111111111" ;;
    "exec -i -u root"*) cat >> $HOME/root-stdin ;;
    "exec -i "*) cat >> $HOME/exec-stdin; echo "" >> $HOME/exec-stdin ;;
    "exec "*cpu.max* | "exec "*nproc*) printf '8\\n16384\\n' ;;
esac"""


# --- 1. Multi-arch portable base & ./build-portable ---


def test_portable_base_dockerfile_is_multi_arch_and_matches_lane_contract():
    base = (HERE / "portable-base.dockerfile").read_text()
    assert "--platform=linux/amd64" not in base
    assert "FROM ubuntu:26.04 AS portable-base" in base
    assert "ARG TARGETARCH" in base
    assert "openssh-server" in base
    assert "usermod -p '*' agent" in base
    assert "/home/agent/.local \\" in base
    assert "/etc/sandbox-persistent.sh" in base
    assert "/etc/ssh/sshd_config.lane" in base
    assert "ENTRYPOINT [\"tini\", \"--\"]" in base
    # Both amd64 and arm64 checksums are pinned for Node and gh.
    assert "amd64)" in base and "arm64)" in base

    lane_df = (HERE / "lane.dockerfile").read_text()
    assert "ARG BASE_IMAGE=docker.io/sbx/shell-image:latest\n" in lane_df
    assert "FROM ${BASE_IMAGE} AS lane\n" in lane_df

    workflow = (HERE.parents[2] / ".github/workflows/build-lane-image.yml").read_text()
    jobs_block = workflow.split("\njobs:\n", 1)[1]
    build_job, publish_job = jobs_block.split("\n  publish:\n", 1)
    assert "timeout-minutes:" in build_job, "build job must set timeout-minutes"
    assert "timeout-minutes:" in publish_job, "publish job must set timeout-minutes"
    assert "--cache-ref" in build_job, "build job must configure a persistent BuildKit cache"
    assert "github.event.repository.private" in build_job, "build job must only pass --source on confirmed public repos"
    assert "--source" in build_job, "build job must pass --source explicitly when public"
    assert "heads/main" in publish_job, "publish job must verify GITHUB_SHA is still heads/main before moving :latest"
    assert "packages: write" in publish_job


@pytest.mark.parametrize("repo_private", ["false", "true"], ids=["public-repo", "private-repo"])
def test_build_lane_image_workflow_passes_source_only_for_public_repos(tmp_path, repo_private):
    """Workflow passes --source to build-portable --push only when GitHub reports the repo is public."""
    workflow = (HERE.parents[2] / ".github/workflows/build-lane-image.yml").read_text()
    build_job = workflow.split("\n  build:\n", 1)[1].split("\n  publish:\n", 1)[0]
    run_block = build_job.split("run: |\n", 1)[1]
    script = "\n".join(line[10:] if line.startswith("          ") else line for line in run_block.splitlines())

    fake_bp = tmp_path / "plugins/rex-agent-team/docker-sandbox-environments/build-portable"
    fake_bp.parent.mkdir(parents=True)
    fake_bp.write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" > {tmp_path}/bp-args\n')
    fake_bp.chmod(0o755)
    runner_tmp = tmp_path / "runner-tmp"
    runner_tmp.mkdir()
    env = fake(tmp_path, docker='[[ $1 != login ]] || cat >/dev/null') | {
        "GITHUB_REPOSITORY": "standard-envs/rex-agent-teams",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_SHA": "deadbeef1234567890abcdef1234567890abcdef",
        "GITHUB_ACTOR": "tester",
        "GHCR_TOKEN": "tok",
        "ARCH": "amd64",
        "REPO_PRIVATE": repo_private,
        "RUNNER_TEMP": str(runner_tmp),
    }
    res = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10)
    assert res.returncode == 0, res.stderr
    bp_args = (tmp_path / "bp-args").read_text().strip()
    if repo_private == "false":
        assert "--source https://github.com/standard-envs/rex-agent-teams" in bp_args
    else:
        assert "--source" not in bp_args, f"private repo must not pass --source: {bp_args}"


@pytest.mark.parametrize("main_matches", [True, False], ids=["main-head", "stale-rerun"])
def test_build_lane_image_workflow_skips_latest_on_stale_main_rerun(tmp_path, main_matches):
    """Rerunning a completed build-lane-image dispatch after main advances must not move :latest backwards."""
    workflow = (HERE.parents[2] / ".github/workflows/build-lane-image.yml").read_text()
    publish_job = workflow.split("\n  publish:\n", 1)[1]
    run_block = publish_job.split("run: |\n", 1)[1]
    script = "\n".join(line[10:] if line.startswith("          ") else line for line in run_block.splitlines())

    built_sha = "deadbeef1234567890abcdef1234567890abcdef"
    head_sha = built_sha if main_matches else "1111111111111111111111111111111111111111"
    summary = tmp_path / "summary.md"
    summary.write_text("")
    runner_tmp = tmp_path / "runner-tmp"
    runner_tmp.mkdir()
    env = fake(
        tmp_path,
        curl=f'echo "curl $*" >> {tmp_path}/events; printf \'{{"object":{{"sha":"{head_sha}"}}}}\'',
        docker=f'echo "docker $*" >> {tmp_path}/events; [[ $1 != login ]] || cat >/dev/null',
    ) | {
        "GITHUB_REPOSITORY": "standard-envs/rex-agent-teams",
        "GITHUB_SHA": built_sha,
        "GITHUB_ACTOR": "tester",
        "GITHUB_API_URL": "https://api.github.com",
        "GHCR_TOKEN": "tok",
        "RUNNER_TEMP": str(runner_tmp),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    res = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=10)
    assert res.returncode == 0, res.stderr
    events = (tmp_path / "events").read_text().splitlines()
    login_idx = next(i for i, e in enumerate(events) if e.startswith("docker login "))
    sha_idx = next(
        i for i, e in enumerate(events)
        if e.startswith("docker buildx imagetools create ") and "-t ghcr.io/standard-envs/rex-agent-teams:sha-deadbeef1234" in e
    )
    curl_idx = next(i for i, e in enumerate(events) if e.startswith("curl ") and "git/ref/heads/main" in e)
    assert login_idx < sha_idx < curl_idx, f"must check heads/main immediately before :latest promotion, not before login/sha push: {events}"
    latest_creates = [
        (i, e) for i, e in enumerate(events)
        if e.startswith("docker buildx imagetools create ") and ":latest" in e
    ]
    if main_matches:
        assert len(latest_creates) == 1 and latest_creates[0][0] > curl_idx, events
        assert "ghcr.io/standard-envs/rex-agent-teams:sha-deadbeef1234" in latest_creates[0][1]
    else:
        assert latest_creates == [], f"stale rerun moved :latest backwards: {events}"
        assert "Skipping :latest" in res.stdout or "Skipped updating `:latest`" in summary.read_text()


def test_build_portable_local_build_uses_buildx_and_excludes_local_by_default(tmp_path):
    here = tmp_path / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    (here / "local/bin").mkdir(parents=True)
    (here / "local/bin/private-tool").write_text("#!/bin/bash\n")
    (here / "local/plugins/priv/skills/s").mkdir(parents=True)
    (here / "local/plugins/priv/skills/s/SKILL.md").write_text("secret")

    docker = f"""echo "$*" >> {tmp_path}/docker
stage="${{@: -1}}"
if [[ -d $stage && ! -e {tmp_path}/stage-files ]]; then
    (cd "$stage" && find . -type f | sort) > {tmp_path}/stage-files
    cp "$stage/portable.dockerfile" {tmp_path}/portable.dockerfile
fi"""
    env = fake(
        tmp_path,
        docker=docker,
        git='[[ $* != *"rev-parse HEAD" ]] || { echo abc123; exit; }; [[ $* != *"remote get-url"* ]] || { echo https://github.com/standard-envs/rex-agent-teams.git; exit; }; [[ $* != *"--show-prefix"* ]] || { echo plugins/rex-agent-team/; exit; }; exec tar -cf - -T /dev/null',
    ) | {"TMPDIR": str(tmp_path)}
    run = subprocess.run([here / "build-portable"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    cmd = re.sub(r"\S*lane-portable\.\w+", "STAGE", (tmp_path / "docker").read_text().strip())
    assert cmd.startswith("buildx build ")
    assert "--load" in cmd and "--push" not in cmd
    assert "-f STAGE/portable.dockerfile" in cmd
    assert "--target lane" in cmd
    assert "--label plugin_commit=abc123" in cmd
    assert "-t lane:portable" in cmd
    files = (tmp_path / "stage-files").read_text()
    assert "private-tool" not in files and "SKILL.md" not in files
    combined = (tmp_path / "portable.dockerfile").read_text()
    assert "FROM ubuntu:26.04 AS portable-base" in combined
    assert "FROM portable-base AS lane" in combined
    assert "FROM ${BASE_IMAGE}" not in combined


def init_portable_repo(tmp_path: Path) -> tuple[Path, str]:
    """Copy docker-sandbox-environments into a real throwaway git repo so build-portable --push exercises real git."""
    repo = tmp_path / "repo"
    plugin = repo / "plugins/rex-agent-team"
    here = plugin / "docker-sandbox-environments"
    plugin.mkdir(parents=True)
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    (repo / ".gitignore").write_text(".env\n*auth*.json\n.DS_Store\n")
    (plugin / "README.md").write_text("# plugin\n")
    git_env = os.environ | {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.test",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.test",
    }
    for cmd in (
        ["git", "-C", str(repo), "init", "-q"],
        ["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/standard-envs/rex-agent-teams.git"],
        ["git", "-C", str(repo), "add", "."],
        ["git", "-C", str(repo), "commit", "-q", "-m", "init"],
    ):
        subprocess.run(cmd, env=git_env, check=True, capture_output=True)
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    return here, commit


def test_build_portable_push_builds_multi_arch_and_refuses_local_overlay(tmp_path):
    here, commit = init_portable_repo(tmp_path)
    (here / "local/bin").mkdir(parents=True)
    (here / "local/bin/private-tool").write_text("#!/bin/bash\n")

    env = fake(tmp_path, docker=f'echo "$*" >> {tmp_path}/docker') | {"TMPDIR": str(tmp_path)}

    refused = subprocess.run([here / "build-portable", "--push", "--with-local"], env=env, capture_output=True, text=True)
    assert refused.returncode == 2
    assert "local/" in refused.stderr
    assert not (tmp_path / "docker").exists()

    run = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    cmd = re.sub(r"\S*lane-portable\.\w+", "STAGE", (tmp_path / "docker").read_text().strip())
    assert "--platform linux/amd64,linux/arm64" in cmd
    assert "--push" in cmd and "--load" not in cmd
    assert "-t ghcr.io/standard-envs/rex-agent-teams:latest" in cmd
    assert f"-t ghcr.io/standard-envs/rex-agent-teams:sha-{commit[:12]}" in cmd
    # Without explicit --source, --push must not infer public visibility from git remote origin.
    assert "org.opencontainers.image.source" not in cmd

    (tmp_path / "docker").unlink()
    sourced = subprocess.run(
        [
            here / "build-portable",
            "--push",
            "--source",
            "https://github.com/standard-envs/rex-agent-teams",
            "--cache-ref",
            "ghcr.io/standard-envs/rex-agent-teams:buildcache-amd64",
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert sourced.returncode == 0, sourced.stderr
    cached_cmd = (tmp_path / "docker").read_text().strip()
    assert "org.opencontainers.image.source=https://github.com/standard-envs/rex-agent-teams" in cached_cmd
    assert "--cache-from type=registry,ref=ghcr.io/standard-envs/rex-agent-teams:buildcache-amd64" in cached_cmd
    assert "--cache-to type=registry,ref=ghcr.io/standard-envs/rex-agent-teams:buildcache-amd64,mode=max" in cached_cmd

    for invalid_source in (
        "ssh://git@github.com/standard-envs/rex-agent-teams.git",
        "https://github.com/standard-envs/rex-agent-teams?token=secret",
        "https://github.com/standard-envs/rex-agent-teams#frag",
        "https://user:supersecret@github.com/standard-envs/rex-agent-teams",
    ):
        bad_source = subprocess.run(
            [here / "build-portable", "--push", "--source", invalid_source],
            env=env,
            capture_output=True,
            text=True,
        )
        assert bad_source.returncode == 2, f"expected exit 2 for --source {invalid_source!r}: {bad_source.stderr}"
        assert "https://" in bad_source.stderr
        assert "supersecret" not in bad_source.stderr and "token=secret" not in bad_source.stderr


def test_build_portable_push_ensures_docker_container_builder_when_default_driver_is_docker(tmp_path):
    """Standalone ./build-portable --push selects/creates a docker-container builder when active driver is docker."""
    here, _ = init_portable_repo(tmp_path)
    docker = f"""echo "$*" >> {tmp_path}/docker
if [[ $1 == buildx && $2 == inspect ]]; then
    if [[ -z ${{3-}} ]]; then
        printf 'Name:          default\\nDriver:        docker\\n'
        exit 0
    fi
    [[ -f {tmp_path}/has-builder ]] && printf 'Name:          %s\\nDriver:        docker-container\\n' "$3" && exit 0
    exit 1
fi
if [[ $1 == buildx && $2 == create ]]; then
    touch {tmp_path}/has-builder
    exit 0
fi"""
    env = fake(tmp_path, docker=docker) | {"TMPDIR": str(tmp_path)}

    # First run: active driver is `docker` and `lane-portable` does not exist yet -> create it and build with --builder.
    run1 = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert run1.returncode == 0, run1.stderr
    calls1 = (tmp_path / "docker").read_text().splitlines()
    assert any(c.startswith("buildx create ") and "--driver docker-container" in c and "--use" not in c for c in calls1), calls1
    build1 = [c for c in calls1 if c.startswith("buildx build ")]
    assert len(build1) == 1 and "--builder lane-portable" in build1[0], build1

    # Second run: `lane-portable` already exists -> reuse it without recreating.
    (tmp_path / "docker").unlink()
    run2 = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert run2.returncode == 0, run2.stderr
    calls2 = (tmp_path / "docker").read_text().splitlines()
    assert not any(c.startswith("buildx create ") for c in calls2), calls2
    build2 = [c for c in calls2 if c.startswith("buildx build ")]
    assert len(build2) == 1 and "--builder lane-portable" in build2[0], build2

    # When the active builder already uses docker-container (e.g. CI workflow), do not create or override --builder.
    docker_already_container = f"""echo "$*" >> {tmp_path}/docker-ci
if [[ $1 == buildx && $2 == inspect ]]; then
    printf 'Name:          lane-amd64\\nDriver:        docker-container\\n'
    exit 0
fi"""
    env_ci = fake(tmp_path, docker=docker_already_container) | {"TMPDIR": str(tmp_path)}
    run3 = subprocess.run([here / "build-portable", "--push"], env=env_ci, capture_output=True, text=True)
    assert run3.returncode == 0, run3.stderr
    calls3 = (tmp_path / "docker-ci").read_text().splitlines()
    assert not any(c.startswith("buildx create ") for c in calls3), calls3
    build3 = [c for c in calls3 if c.startswith("buildx build ")]
    assert len(build3) == 1 and "--builder" not in build3[0], build3

    # Collision: if `lane-portable` already exists with the `docker` driver, do NOT reuse it — create/use a
    # docker-container builder (`lane-portable-container`) instead without touching the user's `lane-portable`.
    docker_collision = f"""echo "$*" >> {tmp_path}/docker-collision
if [[ $1 == buildx && $2 == inspect ]]; then
    if [[ -z ${{3-}} || $3 == lane-portable ]]; then
        printf 'Name:          %s\\nDriver:        docker\\n' "${{3:-default}}"
        exit 0
    fi
    [[ -f {tmp_path}/has-fallback ]] && printf 'Name:          %s\\nDriver:        docker-container\\n' "$3" && exit 0
    exit 1
fi
if [[ $1 == buildx && $2 == create ]]; then
    touch {tmp_path}/has-fallback
    exit 0
fi"""
    env_col = fake(tmp_path, docker=docker_collision) | {"TMPDIR": str(tmp_path)}
    run4 = subprocess.run([here / "build-portable", "--push"], env=env_col, capture_output=True, text=True)
    assert run4.returncode == 0, run4.stderr
    calls4 = (tmp_path / "docker-collision").read_text().splitlines()
    assert any(
        c.startswith("buildx create ") and "--name lane-portable-container" in c and "--driver docker-container" in c
        for c in calls4
    ), calls4
    build4 = [c for c in calls4 if c.startswith("buildx build ")]
    assert len(build4) == 1 and "--builder lane-portable-container" in build4[0], build4


def test_build_portable_push_rejects_dirty_or_untracked_inputs_and_stages_from_head(tmp_path):
    """--push refuses uncommitted or untracked image inputs and stages strictly from HEAD (excluding gitignored stray files)."""
    here, _ = init_portable_repo(tmp_path)
    docker = f"""echo "$*" >> {tmp_path}/docker
stage="${{@: -1}}"
if [[ -d $stage ]]; then
    (cd "$stage" && find . -type f | sort) > {tmp_path}/stage-files
fi"""
    env = fake(tmp_path, docker=docker) | {"TMPDIR": str(tmp_path)}

    # 1. A gitignored secret accidentally placed under home/ must never enter the pushed build stage.
    (here / "home/leak-auth.json").write_text('{"token":"nope"}\n')
    clean = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert clean.returncode == 0, clean.stderr
    assert "leak-auth.json" not in (tmp_path / "stage-files").read_text()

    # 2. An untracked file under bin/ fails --push before docker runs.
    (tmp_path / "docker").unlink()
    (here / "bin/untracked-debug").write_text("#!/bin/bash\n")
    untracked = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert untracked.returncode == 2
    assert "untracked-debug" in untracked.stderr
    assert not (tmp_path / "docker").exists()
    (here / "bin/untracked-debug").unlink()

    # 3. A modified tracked input file fails --push before docker runs.
    (here / "sandbox.md").write_text("dirty edit\n")
    dirty = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert dirty.returncode == 2
    assert "sandbox.md" in dirty.stderr
    assert not (tmp_path / "docker").exists()
    subprocess.run(["git", "-C", str(here), "checkout", "--", "sandbox.md"], check=True)

    # 4. A modified or untracked file in the archived plugin tree (outside docker-sandbox-environments/) also fails --push.
    plugin_readme = here.parent / "README.md"
    plugin_readme.write_text("# dirty plugin edit\n")
    dirty_plugin = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert dirty_plugin.returncode == 2
    assert "README.md" in dirty_plugin.stderr
    assert not (tmp_path / "docker").exists()
    subprocess.run(["git", "-C", str(here.parent), "checkout", "--", "README.md"], check=True)

    stray_skill = here.parent / "untracked-skill.md"
    stray_skill.write_text("draft\n")
    untracked_plugin = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
    assert untracked_plugin.returncode == 2
    assert "untracked-skill.md" in untracked_plugin.stderr
    assert not (tmp_path / "docker").exists()
    stray_skill.unlink()

    # 4b. A dirty build-portable (or settings) script must also fail --push so uncommited build logic
    # never publishes an image labeled with HEAD's plugin_commit (and neither script is copied into $stage).
    for builder_file in ("build-portable", "settings"):
        orig = (here / builder_file).read_text()
        (here / builder_file).write_text(orig + "\n# dirty builder edit\n")
        dirty_builder = subprocess.run([here / "build-portable", "--push"], env=env, capture_output=True, text=True)
        assert dirty_builder.returncode == 2, f"dirty {builder_file} must fail --push: {dirty_builder.stderr}"
        assert builder_file in dirty_builder.stderr
        assert not (tmp_path / "docker").exists()
        subprocess.run(["git", "-C", str(here), "checkout", "--", builder_file], check=True)
    stage_lines = (tmp_path / "stage-files").read_text().splitlines()
    assert "./build-portable" not in stage_lines
    assert "./settings" not in stage_lines

    # 5. Pushing without --source must not leak any remote URL (including private GitHub repos,
    # non-GitHub forges, or SSH userinfo) into lane.json or OCI image labels.
    for private_remote in (
        "https://github.com/acme-private/secret-project.git",
        "ssh://alice@git.corp.internal:2222/team/repo.git",
        "corp@internal.example:team/repo.git",
    ):
        (tmp_path / "docker").unlink(missing_ok=True)
        subprocess.run(["git", "-C", str(here.parent), "remote", "set-url", "origin", private_remote], check=True)
        priv_docker = f"""echo "$*" >> {tmp_path}/docker
stage="${{@: -1}}"
cp "$stage/lane.json" {tmp_path}/staged-lane.json"""
        priv_env = fake(tmp_path, docker=priv_docker) | {"TMPDIR": str(tmp_path)}
        priv_run = subprocess.run([here / "build-portable", "--push"], env=priv_env, capture_output=True, text=True)
        assert priv_run.returncode == 0, priv_run.stderr
        cmd_text = (tmp_path / "docker").read_text()
        staged_json = json.loads((tmp_path / "staged-lane.json").read_text())
        assert "org.opencontainers.image.source" not in cmd_text, f"private remote leaked into OCI label: {cmd_text}"
        assert "plugin_repo" not in staged_json, f"private remote leaked into lane.json: {staged_json}"
        for leak in ("acme-private", "secret-project", "git.corp.internal", "internal.example", "alice"):
            assert leak not in cmd_text and leak not in json.dumps(staged_json)


def test_build_portable_with_local_includes_local_only_on_local_load(tmp_path):
    here = tmp_path / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    (here / "local/bin").mkdir(parents=True)
    (here / "local/bin/lane-review").write_text("#!/bin/bash\n")

    docker = f"""stage="${{@: -1}}"
(cd "$stage" && find bin -type f | sort) > {tmp_path}/bins"""
    env = fake(
        tmp_path,
        docker=docker,
        git='[[ $* != *"rev-parse HEAD" ]] || { echo abc123; exit; }; exec tar -cf - -T /dev/null',
    ) | {"TMPDIR": str(tmp_path)}
    run = subprocess.run([here / "build-portable", "--with-local"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "bin/lane-review" in (tmp_path / "bins").read_text().splitlines()


def test_build_portable_with_local_ensures_etc_is_world_readable(tmp_path):
    here = tmp_path / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    extra_dir = here / "local/etc/custom"
    extra_dir.mkdir(parents=True)
    cfg = extra_dir / "config.toml"
    cfg.write_text('model_provider = "lane"\n')
    cfg.chmod(0o600)
    extra_dir.chmod(0o700)

    docker = f"""stage="${{@: -1}}"
python3 -c 'import os, stat, sys
d, f = sys.argv[1], sys.argv[2]
print(oct(stat.S_IMODE(os.stat(d).st_mode)), oct(stat.S_IMODE(os.stat(f).st_mode)))' \\
  "$stage/etc/custom" "$stage/etc/custom/config.toml" > {tmp_path}/modes"""
    env = fake(
        tmp_path,
        docker=docker,
        git='[[ $* != *"rev-parse HEAD" ]] || { echo abc123; exit; }; exec tar -cf - -T /dev/null',
    ) | {"TMPDIR": str(tmp_path)}
    run = subprocess.run([here / "build-portable", "--with-local"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    dmode, fmode = (int(x, 8) for x in (tmp_path / "modes").read_text().split())
    assert dmode & 0o005 == 0o005, f"staged etc/custom must be world-traversable, got {oct(dmode)}"
    assert fmode & 0o004 == 0o004, f"staged etc/custom/config.toml must be world-readable, got {oct(fmode)}"


def test_lane_dockerfile_clears_cli_overlayfs_lowerdir_dirs(tmp_path):
    """Build-time ~/.grok/runtime and ~/.codex/tmp must not stay in image lowerdirs where overlayfs rename() returns EXDEV."""
    lines = (HERE / "lane.dockerfile").read_text().replace("\\\n", "").splitlines()
    [grok_line] = [line.removeprefix("RUN ") for line in lines if line.startswith("RUN grok plugin install ")]
    [ver_line] = [line.removeprefix("RUN ") for line in lines if line.startswith("RUN lane-versions")]

    home = tmp_path / "home"
    home.mkdir()
    plugin = tmp_path / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin/plugin.json").write_text('{"name": "rex-agent-team"}\n')
    grok_fake = (
        f'p="$HOME/.grok/installed-plugins/p1"; mkdir -p "$p/hooks" "$HOME/.grok/runtime/stale-hash"; '
        f'cp -R {plugin}/.claude-plugin "$p/"; touch "$p/hooks/hooks.json" "$HOME/.grok/runtime/stale-hash/server.node"'
    )
    ver_fake = (
        'mkdir -p "$HOME/.codex/tmp/arg0-linux" "$HOME/.grok/runtime/v1"; '
        'touch "$HOME/.codex/tmp/arg0-linux/stale" "$HOME/.grok/runtime/v1/server.node"; '
        'echo "codex 0.179.0"'
    )
    env = fake(tmp_path, grok=grok_fake, **{"lane-versions": ver_fake}) | {"HOME": str(home)}

    r1 = subprocess.run(["sh", "-c", grok_line.replace("/opt/lane/plugin", str(plugin))], env=env, capture_output=True, text=True)
    assert r1.returncode == 0, r1.stderr
    assert not (home / ".grok/runtime").exists(), "grok plugin install layer must not bake ~/.grok/runtime into lowerdir"

    r2 = subprocess.run(["sh", "-c", ver_line.replace("/home/agent/versions.txt", str(home / "versions.txt"))], env=env, capture_output=True, text=True)
    assert r2.returncode == 0, r2.stderr
    assert not (home / ".codex/tmp").exists(), "lane-versions layer must not bake ~/.codex/tmp into lowerdir"
    assert not (home / ".grok/runtime").exists(), "lane-versions layer must not bake ~/.grok/runtime into lowerdir"


# --- 2. LANE_RUNTIME validation & SSH ProxyCommand hardening ---


def test_settings_rejects_unknown_lane_runtime(tmp_path):
    lane_in(tmp_path)
    run = subprocess.run(
        [tmp_path / "lane", "ls"],
        env=fake(tmp_path) | {"LANE_RUNTIME": "podman"},
        capture_output=True,
        text=True,
    )
    assert run.returncode == 2
    assert "LANE_RUNTIME" in run.stderr


@pytest.mark.parametrize("machine", ["box", "mac"])
def test_docker_upload_pulls_public_image_layers_local_and_teaches_safe_ssh(tmp_path, machine):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh/config").write_text("Host box\n  HostName box.example.com\n")
    (tmp_path / "local/bin").mkdir(parents=True)
    (tmp_path / "local/bin/lane-review").write_text("#!/bin/bash\necho ok\n")
    (tmp_path / "local/bin/lane-review").chmod(0o755)
    (tmp_path / "local/etc/codex").mkdir(parents=True)
    (tmp_path / "local/etc/codex/config.toml").write_text('model_provider = "lane"\n')
    (tmp_path / "local/plugins/extra/skills/s").mkdir(parents=True)
    (tmp_path / "local/plugins/extra/skills/s/SKILL.md").write_text("extra")

    env = fake(tmp_path, docker=fake_docker(), ssh=TO_BOX, sbx="echo SBX_CALLED >> $HOME/sbx-bad; exit 1") | {
        "LANE_RUNTIME": "docker",
        "LANE_HOST": machine,
    }
    run = subprocess.run([tmp_path / "lane", "upload"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "sbx-bad").exists()
    assert (tmp_path / "pulled").exists()
    assert (tmp_path / "has-overlay").exists()
    raw_ctx = (tmp_path / "overlay-stdin").read_bytes()
    assert raw_ctx[:2] == b"\x1f\x8b", "docker build - context must be gzipped so BuildKit never mis-sniffs macOS PAX headers as a Dockerfile"
    with tarfile.open(fileobj=io.BytesIO(raw_ctx), mode="r:gz") as tf:
        members = {m.name.lstrip("./"): m for m in tf.getmembers()}
        assert all("PaxHeader" not in name for name in members)
        assert members["etc/codex"].mode & 0o005 == 0o005, f"etc/codex must stay traversable by agent, got {oct(members['etc/codex'].mode)}"
        assert members["etc/codex/config.toml"].mode & 0o004 == 0o004, f"etc/codex/config.toml must stay readable by agent, got {oct(members['etc/codex/config.toml'].mode)}"
    assert "COPY --chown=root:root etc/ /etc/" in (tmp_path / "overlay-ctx/Dockerfile").read_text()
    assert (tmp_path / "overlay-ctx/bin/lane-review").is_file()
    assert (tmp_path / "overlay-ctx/plugins/extra/skills/s/SKILL.md").is_file()
    assert (tmp_path / ".ssh/rex-lane-docker").is_file()
    assert (tmp_path / ".ssh/rex-lane-docker.pub").is_file()
    assert (tmp_path / ".ssh/config").read_text().startswith("Include rex-lane-hosts\n")

    # Verify the generated *.lane-docker ssh rule with real /usr/bin/ssh.
    (tmp_path / "bin/ssh").write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" > {tmp_path}/went\n')
    (tmp_path / "bin/docker").write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" > {tmp_path}/local-docker\n')
    subprocess.run(
        ["/usr/bin/ssh", "-F", tmp_path / ".ssh/rex-lane-hosts", "billing.box.lane-docker", "true"],
        env=env | {"SHELL": "/bin/bash"},
        capture_output=True,
        timeout=5,
    )
    went = (tmp_path / "went").read_text().splitlines()
    assert went[-9:] == [
        "--", "box", "PATH=$PATH:/opt/homebrew/bin:/usr/local/bin;",
        "docker", "exec", "-i", "-u", "root", "--",
    ] or (
        "box" in went and "rex-lane-billing" in went and "/usr/sbin/sshd" in went
    ), went
    assert "rex-lane-billing" in went and "/etc/ssh/sshd_config.lane" in went

    # Local mac lane runs docker directly without ssh.
    (tmp_path / "went").unlink()
    subprocess.run(
        ["/usr/bin/ssh", "-F", tmp_path / ".ssh/rex-lane-hosts", "billing.mac.lane-docker", "true"],
        env=env | {"SHELL": "/bin/bash"},
        capture_output=True,
        timeout=5,
    )
    assert not (tmp_path / "went").exists()
    assert (tmp_path / "local-docker").read_text().splitlines() == [
        "exec", "-i", "-u", "root", "--", "rex-lane-billing",
        "/usr/sbin/sshd", "-i", "-f", "/etc/ssh/sshd_config.lane",
    ]

    # Hostile hostnames (e.g. from .gitmodules) and multi-dot lane names are rejected before invoking ssh or docker.
    for hostile in (
        "a.-Fevil.lane-docker",
        "x;id.box.lane-docker",
        "x*.box.lane-docker",
        "a'b.box.lane-docker",
        "a';id;'.box.lane-docker",
        "a.b.box.lane-docker",
    ):
        (tmp_path / "went").unlink(missing_ok=True)
        (tmp_path / "local-docker").unlink(missing_ok=True)
        bad = subprocess.run(
            ["/usr/bin/ssh", "-F", tmp_path / ".ssh/rex-lane-hosts", hostile, "true"],
            env=env | {"SHELL": "/bin/bash"},
            cwd=tmp_path,
            capture_output=True,
            timeout=5,
        )
        assert bad.returncode != 0
        assert not (tmp_path / "went").exists() and not (tmp_path / "local-docker").exists()


# --- 3. ./lane up, rm, ls, follow with LANE_RUNTIME=docker ---


@pytest.mark.parametrize("machine", ["box", "mac"])
def test_docker_up_starts_container_bootstraps_ssh_and_pipes_secrets_without_sbx(tmp_path, machine):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text(
        f"LANE_RUNTIME=docker\nLANE_HOST={machine}\nLANE_REPO=o/r\n"
        "ANTHROPIC_API_KEY=sk-ant-secret\nOPENAI_API_KEY=sk-openai-secret\n"
        "LANE_MCP_URL=https://mcp.example.test/api/mcp?tenant=team\nLANE_MCP_KEY=mcp-secret-token\n"
        f"LANE_WORKFLOW={WORKFLOW}\nLANE_WORKFLOW_URL=https://app.example.test/api/ge\nLANE_WORKFLOW_KEY=ge-sk-workflowsecret\n"
    )
    env = fake(
        tmp_path,
        docker=fake_docker(has_overlay=True),
        ssh=TO_BOX,
        curl="",
        sbx="echo SBX_CALLED >> $HOME/sbx-bad; exit 1",
        gh="echo ghp_testtoken",
        psql="cat >/dev/null",
        createdb="",
        rex="",
        pgrep="exit 1",
        nohup='echo "$*" >> $HOME/bg',
    )
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "sbx-bad").exists()

    dlog = (tmp_path / "docker-log").read_text()
    lane_run = next(line for line in dlog.splitlines() if line.startswith("> run -d --network rex-lane-x "))
    assert lane_run.endswith(" --name rex-lane-x --hostname x --label rex.lane=true --label rex.lane.name=x --cpus 8 --memory 16384m --shm-size=1g lane-docker:latest sleep infinity")
    assert "-e HTTPS_PROXY=http://lane-keys:3128" in lane_run and "-e NO_PROXY=localhost,127.0.0.1,::1,lane-keys" in lane_run
    keys_run = next(line for line in dlog.splitlines() if line.startswith("> run -d --name rex-keys-x "))
    assert "rex.lane=true" not in keys_run  # it is no lane, and ./lane ls lists none
    assert dlog.index(keys_run) < dlog.index(lane_run)
    # No secrets ever appear on docker command lines (which docker inspect exposes).
    for secret in ("sk-ant-secret", "sk-openai-secret", "ghp_testtoken", "mcp-secret-token", "ge-sk-workflowsecret"):
        assert secret not in dlog
        assert secret not in run.stdout and secret not in run.stderr
    # The container beside the lane gets the real keys and where each is for; the lane gets made-up ones.
    held = {key["real"]: key for key in json.loads((tmp_path / "keys-stdin").read_text())}
    piped = (tmp_path / "exec-stdin").read_text()
    for secret in ("ghp_testtoken", "mcp-secret-token", "ge-sk-workflowsecret"):
        assert secret not in piped and secret not in (tmp_path / "root-stdin").read_text()
    assert held["ghp_testtoken"]["at"] == ["github.com", "api.github.com", "uploads.github.com"]
    assert f"export GH_TOKEN={held['ghp_testtoken']['standin']}\n" in piped
    assert held["ge-sk-workflowsecret"]["at"] == ["app.example.test/api/ge/identity/current", f"app.example.test/api/ge/workflows/{WORKFLOW}"]
    assert held["ge-sk-workflowsecret"]["methods"] == ["GET", "POST"]
    assert f"export LANE_WORKFLOW_KEY={held['ge-sk-workflowsecret']['standin']}\n" in piped
    assert held["mcp-secret-token"]["at"] == ["mcp.example.test/api/mcp"]
    assert "THE-CERTIFICATE" in (tmp_path / "root-stdin").read_text()  # the lane trusts it
    assert "class LaneKeys" in (tmp_path / "keys-script").read_text()
    assert "export ANTHROPIC_API_KEY=sk-ant-secret" in piped
    assert "export OPENAI_API_KEY=sk-openai-secret" in piped
    assert f"export LANE_MCP_URL=http://lane-keys:7070/{held['mcp-secret-token']['standin']}/api/mcp\\?tenant=team\n" in piped and "LANE_MCP_KEY" not in piped
    assert "--mode reverse:https://mcp.example.test@7070" in keys_run
    # SSH public key bootstrapped into container as root.
    pub = (tmp_path / ".ssh/rex-lane-docker.pub").read_text().strip()
    assert pub in (tmp_path / "root-stdin").read_text()
    # lanes.csv records *.lane-docker address.
    assert f"x,ssh://x.{machine}.lane-docker,ssh x.{machine}.lane-docker," in (tmp_path / "lanes.csv").read_text()
    # No sbx hold process started.
    bg = (tmp_path / "bg").read_text() if (tmp_path / "bg").exists() else ""
    assert "sbx exec" not in bg


def test_docker_up_holds_app_keys_beside_the_lane_at_their_addresses_only(tmp_path):
    """The lane gets a made-up value and the list of what it is for; one that is not set or not readable is left out, and said."""
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text(
        "LANE_RUNTIME=docker\nLANE_HOST=box\nLANE_REPO=o/r\nCLOUDFLARE_API_TOKEN=cf-secret\nSTRIPE_SECRET_KEY=stripe-secret\nGH_TOKEN=other-secret\n"
        'LANE_APP_KEYS="CLOUDFLARE_API_TOKEN=api.cloudflare.com/client/v4/graphql/,api.cloudflare.com/client/v4/zones/'
        ' STRIPE_SECRET_KEY=api.stripe.com UNSET_KEY=api.example.test bad=entry * STRIPE_SECRET_KEY=files.stripe.com GH_TOKEN=api.example.test"\n'
    )
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, curl="", gh="echo ghp_testtoken", psql="cat >/dev/null",
               createdb="", rex="", pgrep="exit 1", nohup="")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    keys = json.loads((tmp_path / "keys-stdin").read_text())
    held = {key["real"]: key for key in keys}
    assert [(key["real"], key["at"]) for key in keys] == [
        ("ghp_testtoken", ["github.com", "api.github.com", "uploads.github.com"]),
        ("cf-secret", ["api.cloudflare.com/client/v4/graphql", "api.cloudflare.com/client/v4/zones"]),
        ("stripe-secret", ["api.stripe.com"]),
        ("stripe-secret", ["files.stripe.com"]),
    ]
    piped = (tmp_path / "exec-stdin").read_text()
    assert f"export CLOUDFLARE_API_TOKEN={held['cf-secret']['standin']}\n" in piped
    assert {key["standin"] for key in keys if key["real"] == "stripe-secret"} == {held["stripe-secret"]["standin"]}  # named twice, one value
    assert piped.count("export STRIPE_SECRET_KEY=") == 1
    assert piped.count("export GH_TOKEN=") == 1 and f"export GH_TOKEN={held['ghp_testtoken']['standin']}\n" in piped
    assert "CLOUDFLARE_API_TOKEN api.cloudflare.com/client/v4/graphql api.cloudflare.com/client/v4/zones\nSTRIPE_SECRET_KEY api.stripe.com\n" in piped
    for text in (piped, run.stdout, run.stderr, (tmp_path / "docker-log").read_text()):
        assert "cf-secret" not in text and "stripe-secret" not in text
    assert "UNSET_KEY, but it is not set" in run.stderr and "not: bad=entry;" in run.stderr and "not: *;" in run.stderr and "names GH_TOKEN, which ./lane gives x itself" in run.stderr


def test_docker_up_gives_the_lane_a_made_up_slack_token_for_what_its_listener_calls(tmp_path):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=box\nLANE_REPO=o/r\nLANE_SLACK_TOKEN=xoxb-S3CRET\nLANE_SLACK_USER=U1\n")
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, curl="", gh="exit 1", psql="cat >/dev/null", createdb="", rex="",
               pgrep="exit 1", nohup="")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    (key,) = json.loads((tmp_path / "keys-stdin").read_text())
    called = re.findall(r'(?:ask|messages)\("([a-zA-Z.]+)"', (HERE.parent / "scripts/slack.py").read_text())
    assert (key["real"], key["methods"], sorted(key["at"])) == ("xoxb-S3CRET", ["POST"], sorted(f"slack.com/api/{m}" for m in set(called)))
    piped = (tmp_path / "exec-stdin").read_text()
    assert f"export TEAM_SLACK_TOKEN={key['standin']}\nexport TEAM_SLACK_USER=U1\n" in piped
    for text in (piped, run.stdout, run.stderr, (tmp_path / "docker-log").read_text()):
        assert "S3CRET" not in text


def test_docker_up_pipes_the_database_address_and_the_first_prompt(tmp_path):
    """A lane that works in this Mac's database gets no copy of the history, which is there already."""
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=box\nLANE_REPO=o/r\nLANES_DATABASE_URL=postgresql://w:s3cret@h/lanes\n")
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, curl="", gh="exit 1", createdb="", rex="", pgrep="exit 1", nohup="",
               psql='echo "$*" >> "$HOME/psql-log"; cat >/dev/null')
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env | {"LANE_PROMPT": "Take issue 12"}, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    piped = (tmp_path / "exec-stdin").read_text()
    assert "export LANES_DATABASE_URL=postgresql://w:s3cret@h/lanes LANE_VM=a1b2c3d4e5f6@docker.box\n" in piped
    assert "export SE_PROMPT=Take\\ issue\\ 12\n" in piped
    assert "carry-out.sql" not in (tmp_path / "psql-log").read_text()
    assert "s3cret" not in run.stdout + run.stderr + (tmp_path / "docker-log").read_text()


def test_docker_up_shares_the_folders_of_lane_mounts_with_the_lane_alone(tmp_path):
    """Each is at its own path in the lane, with Docker's options after a colon. The container with the keys gets none."""
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text('LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\nLANE_MOUNTS="/home/me /mnt/data:rslave /srv/*:ro"\n')
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, gh="echo ghp_testtoken", psql="cat >/dev/null", createdb="", rex="",
               pgrep="exit 1", nohup="")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    started = {name: next(c for c in (tmp_path / "docker-log").read_text().splitlines() if f"--name {name} " in c) for name in ("rex-lane-x", "rex-keys-x")}
    assert "-v /home/me:/home/me -v /mnt/data:/mnt/data:rslave -v /srv/*:/srv/*:ro " in started["rex-lane-x"]
    assert " -v " not in started["rex-keys-x"]


def test_docker_up_forwards_lane_mounts_env_to_lane_only_when_set(tmp_path):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    mounts = "/mnt/work /mnt/data:rslave /srv/*:ro"
    (tmp_path / ".env").write_text(f'LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\nLANE_MOUNTS="{mounts}"\n')
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, gh="echo ghp_testtoken", psql="cat >/dev/null", createdb="", rex="",
               pgrep="exit 1", nohup="")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    started = {name: next(c for c in (tmp_path / "docker-log").read_text().splitlines() if f"--name {name} " in c) for name in ("rex-lane-x", "rex-keys-x")}
    assert f"-e LANE_MOUNTS={mounts} " in started["rex-lane-x"]
    assert "LANE_MOUNTS" not in started["rex-keys-x"]


def test_docker_up_omits_lane_mounts_env_when_unset(tmp_path):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\n")
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, gh="echo ghp_testtoken", psql="cat >/dev/null", createdb="", rex="",
               pgrep="exit 1", nohup="")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    started = next(c for c in (tmp_path / "docker-log").read_text().splitlines() if "--name rex-lane-x " in c)
    assert "LANE_MOUNTS" not in started


def test_lane_start_persists_lane_mounts_in_lane_env(tmp_path):
    script = (HERE / "bin/lane-start").read_text()
    start = script.index('(umask 077; touch "$HOME/.lane-env")')
    end = script.index("# The app keys a plain Docker lane was given")
    block = "set -euo pipefail\n" + script[start:end]
    mounts = "/mnt/hosthome /mnt/data:ro"
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LANE_MOUNTS": mounts}
    res = subprocess.run(["bash", "-c", block], env=env, capture_output=True, text=True, timeout=10)
    assert res.returncode == 0, res.stderr
    got = subprocess.run(
        ["bash", "-c", '. "$HOME/.lane-env" && printf "%s" "$LANE_MOUNTS"'],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert got.returncode == 0 and got.stdout == mounts


def test_lane_start_persists_grok_prompt_suggestions_in_lane_env(tmp_path):
    script = (HERE / "bin/lane-start").read_text()
    start = script.index('(umask 077; touch "$HOME/.lane-env")')
    end = script.index("# The app keys a plain Docker lane was given")
    block = "set -euo pipefail\n" + script[start:end]
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GROK_PROMPT_SUGGESTIONS": "0"}
    res = subprocess.run(["bash", "-c", block], env=env, capture_output=True, text=True, timeout=10)
    assert res.returncode == 0, res.stderr
    got = subprocess.run(
        ["bash", "-c", '. "$HOME/.lane-env" && printf "%s" "${GROK_PROMPT_SUGGESTIONS-}"'],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert got.returncode == 0 and got.stdout == "0"


@pytest.mark.parametrize(("stage", "gone"), [("rex-keys-x", "rm --force rex-keys-x"), ("rex-lane-x", "rm --force rex-keys-x")])
def test_a_launch_that_fails_leaves_no_container_with_the_keys(tmp_path, stage, gone):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\n")
    docker = fake_docker(has_overlay=True).replace('    "run "*) touch', f'    "run "*"--name {stage} "*) exit 1 ;;\n    "run "*) touch')
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=fake(tmp_path, docker=docker, gh="echo ghp_testtoken", rex=""), capture_output=True, text=True)
    assert run.returncode != 0
    calls = (tmp_path / "docker-log").read_text().splitlines()
    assert calls.index(f"> {gone}", next(i for i, c in enumerate(calls) if f"--name {stage} " in c)) and calls[-1] == "> network rm rex-lane-x"


@pytest.mark.parametrize("own, seen", [(None, "2"), ("6", "6"), ("", "")])
def test_a_lanes_shells_run_vitest_with_two_workers_unless_told_otherwise(tmp_path, own, seen):
    script = (HERE / "bin/lane-start").read_text()
    start = script.index('(umask 077; touch "$HOME/.lane-env")')
    block = "set -euo pipefail\n" + script[start : script.index("# The app keys a plain Docker lane was given")]
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    subprocess.run(["bash", "-c", block], env=env, check=True, timeout=10)
    # as in a lane: a command's bash reads the file again, after the value in front of the command is set
    shell = env | {"BASH_ENV": str(tmp_path / ".lane-env")} | ({} if own is None else {"VITEST_MAX_WORKERS": own})
    got = subprocess.run(
        ["bash", "-c", 'bash -c \'printf "%s" "${VITEST_MAX_WORKERS-unset}"\''],
        env=shell, capture_output=True, text=True, timeout=10, check=True,
    )
    assert got.stdout == seen


@pytest.mark.parametrize("own, seen", [(None, "2"), ("6", "6"), ("", "")])
def test_a_lanes_shells_run_pytest_xdist_with_two_workers_unless_told_otherwise(tmp_path, own, seen):
    script = (HERE / "bin/lane-start").read_text()
    start = script.index('(umask 077; touch "$HOME/.lane-env")')
    block = "set -euo pipefail\n" + script[start : script.index("# The app keys a plain Docker lane was given")]
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    subprocess.run(["bash", "-c", block], env=env, check=True, timeout=10)
    # as in a lane: a command's bash reads the file again, after the value in front of the command is set
    shell = env | {"BASH_ENV": str(tmp_path / ".lane-env")} | ({} if own is None else {"PYTEST_XDIST_AUTO_NUM_WORKERS": own})
    got = subprocess.run(
        ["bash", "-c", 'bash -c \'printf "%s" "${PYTEST_XDIST_AUTO_NUM_WORKERS-unset}"\''],
        env=shell, capture_output=True, text=True, timeout=10, check=True,
    )
    assert got.stdout == seen


@pytest.mark.parametrize(("url", "place", "way_in", "upstream"), [
    ("https://mcp.example.test/api/mcp", "mcp.example.test/api/mcp", "/api/mcp", "https://mcp.example.test"),
    ("https://mcp.example.test/api/mcp/", "mcp.example.test/api/mcp", "/api/mcp/", "https://mcp.example.test"),
    ("https://mcp.example.test/api/mcp?tenant=a/b", "mcp.example.test/api/mcp", "/api/mcp?tenant=a/b", "https://mcp.example.test"),
    ("https://mcp.example.test", "mcp.example.test", "/", "https://mcp.example.test"),
    ("https://mcp.example.test/", "mcp.example.test", "/", "https://mcp.example.test"),
    ("https://mcp.example.test?tenant=a", "mcp.example.test", "/?tenant=a", "https://mcp.example.test"),
    ("https://mcp.example.test:8443/mcp", "mcp.example.test:8443/mcp", "/mcp", "https://mcp.example.test:8443"),
])
def test_the_mcp_key_reaches_an_address_of_any_shape(tmp_path, url, place, way_in, upstream):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text(f"LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\nLANE_MCP_URL='{url}'\nLANE_MCP_KEY=mcp-REAL\n")
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, gh="exit 1", psql="cat >/dev/null", createdb="", rex="", pgrep="exit 1", nohup="")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    held = json.loads((tmp_path / "keys-stdin").read_text())
    assert held[0]["at"] == [place]
    assert f"--mode reverse:{upstream}@7070" in (tmp_path / "docker-log").read_text()
    given = subprocess.run(["bash", "-c", (tmp_path / "exec-stdin").read_text().split("export LANE_MCP_URL=")[1].splitlines()[0].join(["printf %s ", ""])], capture_output=True, text=True).stdout
    assert given == f"http://lane-keys:7070/{held[0]['standin']}{way_in}"
    # and what a CLI sends there leaves with the key, for the address as it was set
    host, _, path = given.removeprefix("http://lane-keys:7070").partition("/")
    request = types.SimpleNamespace(scheme="https", host="mcp.example.test", port=int(place.partition("/")[0].partition(":")[2] or 443), host_header=upstream.removeprefix("https://"), path=f"/{path}", method="POST", headers={}, stream=False)
    lane_keys().LaneKeys(held).requestheaders(types.SimpleNamespace(request=request, client_conn=types.SimpleNamespace(sni=None)))
    assert (request.headers["authorization"], request.path) == ("Bearer mcp-REAL", way_in)


@pytest.mark.parametrize("gh", ["echo ghp_testtoken", "exit 1"], ids=["with-keys", "with-none"])
def test_a_second_up_leaves_the_running_lanes_keys_alone(tmp_path, gh):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\n")
    (tmp_path / "container-started").touch()
    docker = fake_docker(has_overlay=True).replace('    "run "*) touch', '    "run "*) exit 125 ;;\n    "run "*) touch')  # its name is taken
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=fake(tmp_path, docker=docker, gh=gh, rex=""), capture_output=True, text=True)
    assert run.returncode == 1 and "x is already on mac" in run.stderr
    assert "rex-keys-x" not in (tmp_path / "docker-log").read_text()


def test_docker_up_says_when_there_are_no_tracker_tools_and_when_the_image_is_old(tmp_path):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\nLANE_MCP=linear\n")
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), ssh=TO_BOX, gh="echo tok", psql="cat >/dev/null", createdb="", rex="", pgrep="exit 1", nohup="",
               git='[[ $* != *rev-list* ]] || { echo 3; exit; }; exec /usr/bin/git "$@"') | {"FAKE_COMMIT": "abc123"}
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "x's seats get no linear tools" in run.stderr
    assert "built without the plugin's 3 newest commits" in run.stderr


def test_docker_up_refuses_mcp_key_over_plain_non_localhost_http(tmp_path):
    lane_in(tmp_path)
    (tmp_path / ".env").write_text(
        "LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\n"
        "LANE_MCP_URL=http://mcp.example.test/api/mcp\nLANE_MCP_KEY=secret\n"
    )
    env = fake(tmp_path, docker=fake_docker(has_overlay=True), gh="echo tok")
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 2
    assert "LANE_MCP_URL" in run.stderr
    assert not (tmp_path / "container-started").exists()


def test_docker_up_failure_recovery_command_includes_runtime_and_host(tmp_path):
    """If setup fails after docker run and before lanes.csv is written, the recovery hint keeps LANE_RUNTIME and LANE_HOST."""
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".env").write_text("LANE_REPO=o/r\n")
    # Fail right after docker run (on rex server start, before show() records lanes.csv).
    docker = fake_docker(has_overlay=True).replace(
        '"exec "*cpu.max* | "exec "*nproc*) printf \'8\\n16384\\n\' ;;',
        '"exec "*cpu.max* | "exec "*nproc*) printf \'8\\n16384\\n\' ;;\n    "exec "*"rex server start"*) exit 1 ;;',
    )
    env = fake(tmp_path, docker=docker, ssh=TO_BOX, gh="echo tok") | {
        "LANE_RUNTIME": "docker",
        "LANE_HOST": "box",
    }
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode != 0
    assert (tmp_path / "container-started").exists()
    assert not (tmp_path / "lanes.csv").exists()
    assert "LANE_RUNTIME=docker LANE_HOST=box ./lane rm x" in run.stderr, run.stderr

    # Following the printed recovery command removes the unrecorded container on box.
    rm_env = fake(
        tmp_path,
        docker=docker,
        ssh=TO_BOX + "\nexit 1",
        rex="",
        pkill="",
        date=DATE,
    ) | {
        "LANE_RUNTIME": "docker",
        "LANE_HOST": "box",
    }
    rm_run = subprocess.run(
        [tmp_path / "lane", "rm", "x"],
        env=rm_env,
        input="now\ny\n",
        capture_output=True,
        text=True,
    )
    assert rm_run.returncode == 0, rm_run.stderr
    assert "> rm --force rex-lane-x\n" in (tmp_path / "docker-log").read_text()


@pytest.mark.parametrize(
    ("cpu_max", "expect_warn"),
    [
        ("150000 100000", None),
        ("100000 100000", "got 1 CPUs and 16384 MiB, not the 1.5/16384 asked for"),
        ("125000 100000", "got 1.25 CPUs and 16384 MiB, not the 1.5/16384 asked for"),
    ],
    ids=["exact-1.5", "under-1", "under-1.25"],
)
def test_docker_up_preserves_fractional_cpu_quota_without_false_undersize_warning(tmp_path, cpu_max, expect_warn):
    """Fractional LANE_CPUS (e.g. 1.5 -> cgroup 150000 100000) is compared accurately without truncating to 1 or breaking bash math."""
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    cg = tmp_path / "cgroup"
    cg.mkdir()
    (cg / "cpu.max").write_text(f"{cpu_max}\n")
    (cg / "memory.max").write_text(f"{16384 * 1024 * 1024}\n")
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       67108864 kB\n")
    (tmp_path / ".env").write_text("LANE_RUNTIME=docker\nLANE_HOST=mac\nLANE_REPO=o/r\nLANE_CPUS=1.5\n")
    # Execute lane's real cgroup sizing command against tmp_path/cgroup and fake /proc/meminfo so host RAM never leaks into the test.
    docker = fake_docker(has_overlay=True).replace(
        '"exec "*cpu.max* | "exec "*nproc*) printf \'8\\n16384\\n\' ;;',
        f'"exec "*cpu.max*) cmd="${{@: -1}}"; cmd="${{cmd//\\/sys\\/fs\\/cgroup/{cg}}}"; cmd="${{cmd//\\/proc\\/meminfo/{meminfo}}}"; bash -c "$cmd" ;;',
    )
    env = fake(
        tmp_path,
        docker=docker,
        ssh=TO_BOX,
        gh="echo ghp_testtoken",
        psql="cat >/dev/null",
        createdb="",
        rex="",
        pgrep="exit 1",
        nohup="",
    )
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "syntax error" not in run.stderr
    if expect_warn is None:
        assert "asked for" not in run.stderr, run.stderr
    else:
        assert expect_warn in run.stderr, run.stderr


def test_docker_lane_in_lanes_csv_is_woken_saved_and_deleted_without_setting_lane_runtime(tmp_path):
    lane_in(tmp_path)
    (tmp_path / "lanes.csv").write_text(
        "lane,rex,ssh,board,updated\n"
        "x,ssh://x.box.lane-docker,ssh x.box.lane-docker,http://127.0.0.1:20001/,t\n"
    )
    (tmp_path / "tgz").write_bytes(copy_of(GOOD))
    ssh = TO_BOX + f'echo "$*" >> {tmp_path}/reached; [[ $* != *"bash -s" ]] || cat {tmp_path}/tgz; cat >/dev/null'
    env = fake(
        tmp_path,
        docker=fake_docker(status="exited"),
        ssh=ssh,
        sbx="echo SBX_CALLED >> $HOME/sbx-bad; exit 1",
        psql='q=$(cat); [[ $q != *"count(*)"* ]] || echo 5',
        createdb="",
        rex="",
        pkill=f'echo "$*" >> {tmp_path}/closed',
        date=DATE,
    )
    run = subprocess.run([tmp_path / "lane", "rm", "x"], input="now\n", env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "sbx-bad").exists()
    dlog = (tmp_path / "docker-log").read_text()
    assert "> start rex-lane-x\n" in dlog
    assert "> rm --force rex-lane-x\n> rm --force rex-keys-x\n> network rm rex-lane-x\n" in dlog  # and what held its keys
    kept = tmp_path / "saved" / "x" / f"{STAMP}-{CID[-8:]}"
    assert (kept / LOG).read_bytes() == b"log"
    assert json.loads((kept / "run.json").read_text())["vm"] == f"{CID}@docker.box"
    assert all(" x.box.lane-docker " in line for line in (tmp_path / "reached").read_text().splitlines())
    assert (tmp_path / "closed").read_text().endswith(" x.box.lane-docker\n")
    assert (tmp_path / "lanes.csv").read_text().splitlines()[1:] == []


def test_docker_follow_pokes_via_docker_exec_and_never_sends_cloud_wrap_or_billing(tmp_path):
    lane_in(tmp_path)
    calls = tmp_path / "calls"
    docker = (
        f'if [[ $* == "ps -a "* ]]; then echo >> {calls}; '
        f'(( $(wc -l < {calls}) <= 2 )) || exit 0; fi\n' + fake_docker()
    )
    env = fake(
        tmp_path,
        docker=docker,
        ssh=TO_BOX + 'cat >/dev/null; printf "end\\t1\\t{}\\n"',
        sbx="echo SBX_CALLED >> $HOME/sbx-bad; exit 1",
        psql='q=$(cat); [[ $* != *"-F |"* ]] || echo "t|1|f|run"',
        osascript=f'echo "$2" >> {tmp_path}/told',
        pkill="",
        sleep="",
        createdb="",
    ) | {"LANE_IDLE": "-1"}
    run = subprocess.run(
        [tmp_path / "lane", "follow", "x", f"{CID}@docker.box"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "sbx-bad").exists()
    dlog = (tmp_path / "docker-log").read_text()
    assert "> exec rex-lane-x bash -lc " in dlog and "Nothing new has reached the board" in dlog
    told = (tmp_path / "told").read_text()
    assert "Wrap up now" not in told and "billing" not in told
    assert "is STILL RUNNING. Its orchestrator was poked" in told
    assert "x is deleted" in told


def test_docker_rm_with_yes_on_stopped_container_skips_wind_down_and_saves(tmp_path):
    """Answering y to ./lane rm on an exited Docker lane skips wind_down (docker exec fails on stopped containers) and saves cleanly."""
    lane_in(tmp_path)
    (tmp_path / "lanes.csv").write_text(
        "lane,rex,ssh,board,updated\n"
        "x,ssh://x.box.lane-docker,ssh x.box.lane-docker,http://127.0.0.1:20001/,t\n"
    )
    (tmp_path / "tgz").write_bytes(copy_of(GOOD))
    ssh = TO_BOX + f'echo "$*" >> {tmp_path}/reached; [[ $* != *"bash -s" ]] || cat {tmp_path}/tgz; cat >/dev/null'
    env = fake(
        tmp_path,
        docker=fake_docker(status="exited"),
        ssh=ssh,
        sbx="echo SBX_CALLED >> $HOME/sbx-bad; exit 1",
        psql='q=$(cat); [[ $q != *"count(*)"* ]] || echo 5',
        createdb="",
        rex="",
        pkill="",
        date=DATE,
    )
    run = subprocess.run([tmp_path / "lane", "rm", "x"], input="y\n", env=env, capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    assert not (tmp_path / "sbx-bad").exists()
    reached = (tmp_path / "reached").read_text().splitlines()
    assert not any("--cancel" in line or "bash -s -- " in line for line in reached), f"wind_down should not run on stopped container: {reached}"
    dlog = (tmp_path / "docker-log").read_text()
    assert "> start rex-lane-x\n" in dlog
    assert "> rm --force rex-lane-x\n" in dlog
    assert (tmp_path / "lanes.csv").read_text().splitlines()[1:] == []


@pytest.mark.parametrize("answer", ["y", "now"])
def test_docker_rm_unpauses_paused_container_before_saving(tmp_path, answer):
    """A paused Docker lane is unpaused before wind_down on `y` (and before packing on `now`), never `docker start`ed."""
    lane_in(tmp_path)
    (tmp_path / "lanes.csv").write_text(
        "lane,rex,ssh,board,updated\n"
        "x,ssh://x.box.lane-docker,ssh x.box.lane-docker,http://127.0.0.1:20001/,t\n"
    )
    (tmp_path / "tgz").write_bytes(copy_of(GOOD))
    events = tmp_path / "events"
    # Match real Docker: `docker start` fails on a paused container; `docker unpause` resumes it.
    docker = fake_docker(status="paused").replace(
        '"start "*) touch $HOME/container-started ;;',
        '"start "*) echo "Error: cannot start a paused container, try unpause instead" >&2; exit 1 ;;',
    ).replace(
        '"unpause "*) touch $HOME/container-started ;;',
        f'"unpause "*) echo "unpause" >> {events}; touch $HOME/container-started ;;',
    )
    ssh = TO_BOX + (
        f'if [[ $* == *"bash -s -- "* ]]; then echo "wind-down" >> {events}; '
        f'elif [[ $* == *"bash -s" ]]; then echo "pack" >> {events}; cat {tmp_path}/tgz; fi; cat >/dev/null'
    )
    env = fake(
        tmp_path,
        docker=docker,
        ssh=ssh,
        sbx="echo SBX_CALLED >> $HOME/sbx-bad; exit 1",
        psql='q=$(cat); [[ $q != *"count(*)"* ]] || echo 5',
        createdb="",
        rex="",
        pkill="",
        date=DATE,
    )
    run = subprocess.run([tmp_path / "lane", "rm", "x"], input=f"{answer}\n", env=env, capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    dlog = (tmp_path / "docker-log").read_text()
    assert "> unpause rex-lane-x\n" in dlog
    assert "> start rex-lane-x\n" not in dlog
    assert "> rm --force rex-lane-x\n" in dlog
    assert (tmp_path / "lanes.csv").read_text().splitlines()[1:] == []
    ev = events.read_text().splitlines()
    if answer == "y":
        assert ev == ["unpause", "wind-down", "pack"], f"paused lane with y must unpause before wind-down and pack: {ev}"
    else:
        assert ev == ["unpause", "pack"], f"paused lane with now must unpause before pack without wind-down: {ev}"


def test_lane_ls_lists_docker_hosts_alongside_sbx(tmp_path):
    lane_in(tmp_path)
    (tmp_path / "lanes.csv").write_text(
        "lane,rex,ssh,board,updated\n"
        "x,ssh://x.box.lane-docker,ssh x.box.lane-docker,http://127.0.0.1:20001/,t\n"
    )
    env = fake(
        tmp_path,
        docker=fake_docker(),
        ssh=TO_BOX,
        sbx='echo "cloud-sbx-ls"',
    )
    run = subprocess.run([tmp_path / "lane", "ls"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "cloud-sbx-ls" in run.stdout
    assert "Docker on box:" in run.stdout
    assert "rex-lane-x" in run.stdout


@pytest.mark.parametrize("sbx_mode", ["missing", "unauthenticated"])
def test_lane_ls_lists_recorded_docker_lanes_without_working_sbx(tmp_path, sbx_mode):
    """./lane ls without LANE_RUNTIME=docker still lists recorded Docker lanes when sbx is missing or unauthenticated."""
    lane_in(tmp_path)
    (tmp_path / "lanes.csv").write_text(
        "lane,rex,ssh,board,updated\n"
        "x,ssh://x.box.lane-docker,ssh x.box.lane-docker,http://127.0.0.1:20001/,t\n"
    )
    extra = {"sbx": "echo 'not logged in' >&2; exit 1"} if sbx_mode == "unauthenticated" else {}
    env = fake(tmp_path, docker=fake_docker(), ssh=TO_BOX, **extra)
    if sbx_mode == "missing":
        # Exclude any host sbx (and host column, absent on minimal Linux environments) from PATH
        # while keeping fake bin and standard POSIX utilities.
        (tmp_path / "no-sbx-bin").mkdir()
        for tool in ("awk", "bash", "date", "dirname", "grep", "jq", "mkdir", "mktemp", "mv", "printf", "rm", "sed", "sort", "tr", "wc"):
            found = shutil.which(tool)
            if found:
                (tmp_path / "no-sbx-bin" / tool).symlink_to(found)
        env["PATH"] = f"{tmp_path / 'bin'}:{tmp_path / 'no-sbx-bin'}"
    run = subprocess.run([tmp_path / "lane", "ls"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "Docker on box:" in run.stdout
    assert "rex-lane-x" in run.stdout


# --- The keys held beside a plain Docker lane (lane-keys.py) ---


def lane_keys():
    spec = importlib.util.spec_from_file_location("lane_keys", HERE / "lane-keys.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HELD = [
    {"standin": "gho_madeup", "real": "gho_REAL", "at": ["github.com", "api.github.com"]},
    {"standin": "ge-sk-madeup", "real": "ge-sk-REAL", "at": ["app.example/api/identity", "app.example/api/workflows/w1"], "methods": ["GET", "POST"]},
    {"standin": "madeup-mcp", "real": "mcp-REAL", "at": ["app.example/api/mcp"]},
    {"standin": "madeup-8443", "real": "other-REAL", "at": ["other.example:8443/mcp"]},
]


def sent(url: str, header: str | None, method: str = "GET", named: str | None = None, sni: str | None = None) -> str | None:
    """The Authorization header that leaves for `url`."""
    return left(url, header, method, named, sni).headers.get("authorization")


def left(url: str, header: str | None, method: str = "GET", named: str | None = None, sni: str | None = None):
    """The request as it leaves for `url`."""
    scheme, _, rest = url.partition("://")
    site, slash, path = rest.partition("/")
    host, _, port = site.partition(":")
    request = types.SimpleNamespace(scheme=scheme, host=host, port=int(port or 443), host_header=named or site, path=slash + path or "/", method=method,
                                    headers={} if header is None else {"authorization": header}, stream=False)
    lane_keys().LaneKeys(HELD).requestheaders(types.SimpleNamespace(request=request, client_conn=types.SimpleNamespace(sni=sni or host)))
    assert request.stream is True  # a push of any size goes on as it comes
    return request


def basic(login: str) -> str:
    return "Basic " + base64.b64encode(login.encode()).decode()


def test_a_made_up_key_becomes_the_real_one_where_it_belongs():
    assert sent("https://api.github.com/user", "token gho_madeup") == "token gho_REAL"
    assert sent("https://api.github.com/graphql", "Bearer gho_madeup", "POST") == "Bearer gho_REAL"
    assert sent("https://github.com/o/r.git/git-receive-pack", basic("x-access-token:gho_madeup"), "POST") == basic("x-access-token:gho_REAL")
    assert sent("https://app.example/api/workflows/w1/batches", "Bearer ge-sk-madeup", "POST") == "Bearer ge-sk-REAL"
    assert sent("https://app.example/api/identity?x=1", "Bearer ge-sk-madeup") == "Bearer ge-sk-REAL"
    assert sent("https://other.example:8443/mcp", "Bearer madeup-8443") == "Bearer other-REAL"


def test_an_address_that_starts_with_the_made_up_key_gets_the_real_one_and_loses_it():
    """The CLIs take an MCP server as an address alone, so its made-up key is in there."""
    request = left("https://app.example/madeup-mcp/api/mcp?x=1", None, "POST")
    assert (request.headers["authorization"], request.path) == ("Bearer mcp-REAL", "/api/mcp?x=1")
    for url in ("https://app.example/api/mcp", "https://app.example/guess/api/mcp", "https://app.example/madeup-mcp/api/settings"):  # a web page in the lane's browser
        request = left(url, None, "POST")
        assert "authorization" not in request.headers and url.endswith(request.path)


@pytest.mark.parametrize(("url", "header", "method", "named"), [
    ("https://evil.example/", "token gho_madeup", "GET", None),
    ("http://github.com/o/r", "token gho_madeup", "GET", None),  # in the clear
    ("https://api.github.com.evil.example/", "token gho_madeup", "GET", None),
    ("https://github.com:8443/o/r", "token gho_madeup", "GET", None),  # another service of the same host
    ("https://other.example/mcp", "Bearer madeup-8443", "GET", None),
    ("https://app.example/api/identity", "Bearer ge-sk-madeup", "GET", "evil.example"),  # another site behind the same front
    ("https://app.example/api/settings", "Bearer ge-sk-madeup", "GET", None),
    ("https://app.example/api/workflows/w10", "Bearer ge-sk-madeup", "GET", None),
    ("https://app.example/api/workflows/w1/../../settings", "Bearer ge-sk-madeup", "GET", None),
    ("https://app.example/api/workflows/w1/%2e%2e/%2e%2e/settings", "Bearer ge-sk-madeup", "GET", None),
    ("https://app.example/api/workflows/w1", "Bearer ge-sk-madeup", "DELETE", None),
    ("https://app.example/madeup-mcp/api/mcp/../settings", None, "GET", None),
    ("https://github.com/o/r", "Basic not-base64!", "GET", None),
    ("https://github.com/o/r", basic("someone:their-own"), "GET", None),
])
def test_anywhere_else_the_request_goes_on_as_it_is(url, header, method, named):
    assert sent(url, header, method, named) == header


def test_a_connection_that_names_another_site_in_its_tls_gets_no_key():
    assert sent("https://app.example/api/identity", "Bearer ge-sk-madeup", sni="evil.example") == "Bearer ge-sk-madeup"


# --- 5. bin/lane-usage cgroup v2 memory & OOM awareness ---


def test_lane_usage_prefers_cgroup_v2_limits_and_oom_kills_inside_container(tmp_path):
    root = tmp_path / "root"
    (root / "proc/pressure").mkdir(parents=True)
    (root / "dev/shm").mkdir(parents=True)
    (root / "sys/fs/cgroup").mkdir(parents=True)
    # Host has 64 GiB and 99 host-wide oom_kills, while container is capped at 16 GiB with 1 container oom_kill.
    (root / "proc/loadavg").write_text("1.25 0.90 0.80 1/100 10\n")
    (root / "proc/meminfo").write_text(
        "MemTotal:       67108864 kB\n"
        "MemAvailable:   60000000 kB\n"
        "SwapTotal:       4194304 kB\n"
        "SwapFree:        4194304 kB\n"
    )
    (root / "proc/vmstat").write_text("oom_kill 99\n")
    (root / "proc/pressure/memory").write_text("some avg10=0.50 avg60=0.00 avg300=0.00 total=0\n")
    (root / "sys/fs/cgroup/memory.max").write_text(str(16384 * 1024 * 1024) + "\n")
    (root / "sys/fs/cgroup/memory.current").write_text(str(6000 * 1024 * 1024) + "\n")
    (root / "sys/fs/cgroup/memory.stat").write_text(f"inactive_file {1000 * 1024 * 1024}\n")
    (root / "sys/fs/cgroup/memory.swap.current").write_text(str(128 * 1024 * 1024) + "\n")
    (root / "sys/fs/cgroup/memory.events").write_text("low 0\nhigh 0\nmax 0\noom 2\noom_kill 2\n")
    (root / "sys/fs/cgroup/cpu.max").write_text("50000 100000\n")

    env = fake(tmp_path, sleep='kill "$PPID"') | {"LANE_ROOT": str(root)}
    run = subprocess.run([HERE / "bin/lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    assert run.returncode in (0, -15), run.stderr
    lines = (tmp_path / ".local/state/rex-agent-team/usage.tsv").read_text().splitlines()
    assert len(lines) == 2
    cols = lines[1].split("\t")
    # time, load1, cpus, mem_available_mib, mem_total_mib, swap_used_mib, oom_kills, mem_wait_avg10
    assert cols[2] == "0.5"
    assert cols[3] == "11384"  # 16384 - 6000 + 1000
    assert cols[4] == "16384"
    assert cols[5] == "128"
    assert cols[6] == "0"  # delta since start (2 - 2)
    assert cols[7] == "0.50"


def test_lane_usage_supports_cgroup_v1_memory_cpu_and_oom_limits(tmp_path):
    """On Docker hosts still running cgroup v1, lane-usage reads memory/cpu/oom controllers instead of host /proc."""
    root = tmp_path / "root"
    (root / "proc/pressure").mkdir(parents=True)
    (root / "dev/shm").mkdir(parents=True)
    (root / "sys/fs/cgroup/memory").mkdir(parents=True)
    (root / "sys/fs/cgroup/cpu").mkdir(parents=True)
    (root / "proc/loadavg").write_text("0.75 0.60 0.50 1/100 10\n")
    (root / "proc/meminfo").write_text(
        "MemTotal:       67108864 kB\n"
        "MemAvailable:   60000000 kB\n"
        "SwapTotal:       4194304 kB\n"
        "SwapFree:        4194304 kB\n"
    )
    (root / "proc/vmstat").write_text("oom_kill 99\n")
    (root / "sys/fs/cgroup/memory/memory.limit_in_bytes").write_text(str(8192 * 1024 * 1024) + "\n")
    (root / "sys/fs/cgroup/memory/memory.usage_in_bytes").write_text(str(3000 * 1024 * 1024) + "\n")
    (root / "sys/fs/cgroup/memory/memory.stat").write_text(f"total_inactive_file {500 * 1024 * 1024}\n")
    (root / "sys/fs/cgroup/memory/memory.memsw.usage_in_bytes").write_text(str(3064 * 1024 * 1024) + "\n")
    (root / "sys/fs/cgroup/memory/memory.oom_control").write_text("oom_kill_disable 0\nunder_oom 0\noom_kill 3\n")
    (root / "sys/fs/cgroup/cpu/cpu.cfs_quota_us").write_text("150000\n")
    (root / "sys/fs/cgroup/cpu/cpu.cfs_period_us").write_text("100000\n")

    # Increment cgroup v1 oom_kill (and host vmstat by a larger number) on first sleep so we prove
    # the sampler reports the container's v1 oom_control delta (+1), not host /proc/vmstat (+50).
    sleep_script = (
        f'n=$(cat {tmp_path}/ticks 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > {tmp_path}/ticks\n'
        f'if ((n == 1)); then\n'
        f'  printf "oom_kill_disable 0\\nunder_oom 0\\noom_kill 4\\n" > {root}/sys/fs/cgroup/memory/memory.oom_control\n'
        f'  printf "oom_kill 149\\n" > {root}/proc/vmstat\n'
        f'elif ((n > 3)); then\n'  # it sleeps three times between two lines
        f'  kill "$PPID"\n'
        f'fi'
    )
    env = fake(tmp_path, sleep=sleep_script) | {"LANE_ROOT": str(root)}
    run = subprocess.run([HERE / "bin/lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    assert run.returncode in (0, -15), run.stderr
    lines = (tmp_path / ".local/state/rex-agent-team/usage.tsv").read_text().splitlines()
    assert len(lines) == 3, lines
    row1 = lines[1].split("\t")
    row2 = lines[2].split("\t")
    assert row1[2] == "1.5"
    assert row1[3] == "5692"  # 8192 - 3000 + 500
    assert row1[4] == "8192"
    assert row1[5] == "64"    # 3064 - 3000
    assert row1[6] == "0"
    assert row2[6] == "1", f"expected cgroup v1 oom_kill delta 1, got {row2[6]} (host vmstat leaked?)"

    # Unlimited cgroup v1 (PAGE_ALIGN(LONG_MAX) and quota -1) falls back cleanly to host /proc/meminfo without overflow.
    (root / "dev/shm/lane-usage.pid").unlink(missing_ok=True)
    (tmp_path / ".local/state/rex-agent-team/usage.tsv").unlink()
    (root / "sys/fs/cgroup/memory/memory.limit_in_bytes").write_text("9223372036854771712\n")
    (root / "sys/fs/cgroup/cpu/cpu.cfs_quota_us").write_text("-1\n")
    env2 = fake(tmp_path, sleep='kill "$PPID"') | {"LANE_ROOT": str(root)}
    run2 = subprocess.run([HERE / "bin/lane-usage"], env=env2, capture_output=True, text=True, timeout=5)
    assert run2.returncode in (0, -15), run2.stderr
    unlim_cols = (tmp_path / ".local/state/rex-agent-team/usage.tsv").read_text().splitlines()[1].split("\t")
    assert unlim_cols[4] == "65536"  # host MemTotal (67108864 kB / 1024)


@pytest.mark.parametrize(
    ("layout", "expected_cpus"),
    [
        ("v2-quota-above-cpuset", "4"),
        ("v2-unlimited-cpuset", "10"),
        ("v1-unlimited-cpuset", "4"),
    ],
)
def test_lane_usage_caps_cpus_by_effective_cpuset(tmp_path, layout, expected_cpus):
    """lane-usage bounds reported CPUs by the container's effective cpuset (v2 cpuset.cpus.effective / v1 cpuset.cpus), including multi-digit ranges."""
    root = tmp_path / "root"
    (root / "proc/pressure").mkdir(parents=True)
    (root / "dev/shm").mkdir(parents=True)
    (root / "proc/loadavg").write_text("0.50 0.40 0.30 1/50 10\n")
    (root / "proc/meminfo").write_text(
        "MemTotal:       16777216 kB\nMemAvailable:   12000000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n"
    )
    (root / "proc/vmstat").write_text("oom_kill 0\n")
    if layout == "v2-quota-above-cpuset":
        (root / "sys/fs/cgroup").mkdir(parents=True)
        (root / "sys/fs/cgroup/cpu.max").write_text("800000 100000\n")
        (root / "sys/fs/cgroup/cpuset.cpus.effective").write_text("0-1,4,7\n")
    elif layout == "v2-unlimited-cpuset":
        (root / "sys/fs/cgroup").mkdir(parents=True)
        (root / "sys/fs/cgroup/cpu.max").write_text("max 100000\n")
        (root / "sys/fs/cgroup/cpuset.cpus.effective").write_text("0-1,8-15\n")
    else:
        (root / "sys/fs/cgroup/cpu").mkdir(parents=True)
        (root / "sys/fs/cgroup/cpuset").mkdir(parents=True)
        (root / "sys/fs/cgroup/cpu/cpu.cfs_quota_us").write_text("-1\n")
        (root / "sys/fs/cgroup/cpu/cpu.cfs_period_us").write_text("100000\n")
        (root / "sys/fs/cgroup/cpuset/cpuset.cpus").write_text("8-11\n")

    env = fake(tmp_path, sleep='kill "$PPID"') | {"LANE_ROOT": str(root)}
    run = subprocess.run([HERE / "bin/lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    assert run.returncode in (0, -15), run.stderr
    cols = (tmp_path / ".local/state/rex-agent-team/usage.tsv").read_text().splitlines()[1].split("\t")
    assert cols[2] == expected_cpus, f"{layout}: expected cpus={expected_cpus}, got {cols[2]}"

    # Parity check: lane's Docker startup size probe must compute the same cpuset-bounded CPU count.
    lane_script = (HERE / "lane").read_text()
    probe = lane_script.split("if [[ $runtime == docker ]]; then\n", 1)[1].split("dock exec \"$2\" bash -lc '", 1)[1].split("') && read", 1)[0]
    rewritten = (
        probe.replace("/sys/fs/cgroup", f"{root}/sys/fs/cgroup").replace("/proc/meminfo", f"{root}/proc/meminfo")
    )
    probe_run = subprocess.run(["bash", "-lc", rewritten], capture_output=True, text=True, timeout=5)
    assert probe_run.returncode == 0, probe_run.stderr
    probe_cpus = probe_run.stdout.splitlines()[0]
    assert probe_cpus == expected_cpus, f"{layout}: lane probe expected cpus={expected_cpus}, got {probe_cpus}"


# --- 6. bin/lane-start MCP relay & GH_TOKEN wiring ---


def test_lane_start_signs_gh_in_before_the_clone_and_gives_seats_the_mcp_address(tmp_path):
    script = (HERE / "bin/lane-start").read_text()
    assert "gh auth login" in script and "gh auth setup-git" in script
    assert script.index("gh auth login") < script.index("gh auth setup-git") < script.index('$(lane-repo "$dir")')
    # Execute the startup preamble before lane-repo: clears stale image-layer dirs (overlayfs EXDEV)
    # and refreshes github.com auth via stdin even when ~/.config/gh/hosts.yml already exists with another/stale host.
    (tmp_path / ".codex/tmp/arg0-linux").mkdir(parents=True)
    (tmp_path / ".codex/tmp/arg0-linux/stale").write_text("x")
    (tmp_path / ".grok/runtime/stale-hash").mkdir(parents=True)
    (tmp_path / ".grok/runtime/stale-hash/server.node").write_text("x")
    (tmp_path / ".config/gh").mkdir(parents=True)
    (tmp_path / ".config/gh/hosts.yml").write_text("ghe.example.com:\n    user: stale\n")
    preamble_start = script.index("dir=${2:-$PWD}") + len("dir=${2:-$PWD}")
    gh_block = (
        "set -euo pipefail\n"
        + script[preamble_start:script.index('[[ -d $dir ]] || dir=$(lane-repo "$dir")')]
    )
    gh_env = fake(
        tmp_path,
        gh=f'printf "%s|env=%s%s\\n" "$*" "${{GH_TOKEN-}}" "${{GITHUB_TOKEN-}}" >> {tmp_path}/gh-calls; [[ $* != *"--with-token"* ]] || cat > {tmp_path}/gh-stdin',
    ) | {
        "GH_TOKEN": "ghp_secret_stdin_only",
    }
    gh_run = subprocess.run(["bash", "-c", gh_block], env=gh_env, capture_output=True, text=True, timeout=10)
    assert gh_run.returncode == 0, gh_run.stderr
    assert not (tmp_path / ".codex/tmp").exists(), "lane-start must clear image-layer ~/.codex/tmp before seats launch"
    assert not (tmp_path / ".grok/runtime").exists(), "lane-start must clear image-layer ~/.grok/runtime before seats launch"
    gh_calls = (tmp_path / "gh-calls").read_text().splitlines()
    assert any("auth login" in c and "--with-token" in c and c.endswith("|env=") for c in gh_calls), gh_calls
    assert any("auth setup-git" in c for c in gh_calls), gh_calls
    assert (tmp_path / "gh-stdin").read_text().strip() == "ghp_secret_stdin_only"
    assert all("ghp_secret_stdin_only" not in c.split("|env=")[0] for c in gh_calls)
    # Docker's own gateway first, else LANE_MCP_URL, for every seat's CLI.
    block = "set -euo pipefail\n" + script[script.index("# A plain Docker lane has no gateway"):script.index("# The team's record is Postgres")]
    for given, address in (({"LANE_MCP_URL": "http://lane-keys:7070/api/mcp"}, "http://lane-keys:7070/api/mcp"), ({"MCP_GATEWAY_URL": "http://gw/mcp", "LANE_MCP_URL": "http://b"}, "http://gw/mcp"), ({}, None)):
        (tmp_path / "mcp-arg").unlink(missing_ok=True)
        subprocess.run(["bash", "-c", block], env=fake(tmp_path, **{"lane-mcp": f'echo "$*" > {tmp_path}/mcp-arg'}) | given, check=True, timeout=10)
        assert ((tmp_path / "mcp-arg").read_text().strip() if address else (tmp_path / "mcp-arg").exists()) == (address or False)
