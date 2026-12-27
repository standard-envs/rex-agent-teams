"""Portable multi-arch lane builds (`./build-portable`), regular Docker container lanes (`LANE_RUNTIME=docker`),
the local Bearer MCP relay (`bin/lane-mcp-relay`), and cgroup v2 resource reporting (`bin/lane-usage`)."""

from __future__ import annotations

import hashlib
import http.client
import http.server
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "docker-sandbox-environments"
LOG = ".claude/projects/p/a.jsonl"
GOOD = {LOG: b"log", "lane-saved/counts": b"events|5\n"}
STAMP = "2026-01-05-090653"
DATE = f'[[ $1 != "+%F-%H%M%S %FT%T%z" ]] || {{ echo "{STAMP} 2026-01-05T09:06:53+0000"; exit; }}; exec /bin/date "$@"'
CID = "a1b2c3d4e5f6"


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
    for f in ("with-python",):
        if not (scripts / f).exists():
            shutil.copy(HERE.parent / "scripts" / f, scripts)
    for f in ("lane", "watch", "settings", "secrets", "secrets-workflow"):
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
"""


def fake_docker(status: str = "running", has_overlay: bool = False) -> str:
    """Stand-in for docker on a host: logs calls, serves ps/inspect/run/exec/rm/pull/tag/build."""
    return f"""printf '> %s\\n' "$*" >> $HOME/docker-log
case "$*" in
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
    "rm --force "*) touch $HOME/container-gone ;;
    "exec -i -u root"*) cat >> $HOME/root-stdin ;;
    "exec -i "*) cat >> $HOME/exec-stdin; echo "" >> $HOME/exec-stdin ;;
    "exec "*cpu.max* | "exec "*nproc*) printf '8\\n16384\\n' ;;
esac"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
        "LANE_MCP_URL=https://mcp.example.test/api/mcp\nLANE_MCP_KEY=mcp-secret-token\n"
    )
    env = fake(
        tmp_path,
        docker=fake_docker(has_overlay=True),
        ssh=TO_BOX,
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
    assert "> run -d --name rex-lane-x --hostname x --label rex.lane=true --label rex.lane.name=x --cpus 8 --memory 16384m --shm-size=1g lane-docker:latest sleep infinity\n" in dlog
    # No secrets ever appear on docker command lines (which docker inspect exposes).
    for secret in ("sk-ant-secret", "sk-openai-secret", "ghp_testtoken", "mcp-secret-token"):
        assert secret not in dlog
        assert secret not in run.stdout and secret not in run.stderr
    # Secrets arrive on stdin to lane-start.
    piped = (tmp_path / "exec-stdin").read_text()
    assert "export GH_TOKEN=ghp_testtoken" in piped
    assert "export ANTHROPIC_API_KEY=sk-ant-secret" in piped
    assert "export OPENAI_API_KEY=sk-openai-secret" in piped
    assert "export LANE_MCP_URL=https://mcp.example.test/api/mcp" in piped
    assert "export LANE_MCP_KEY=mcp-secret-token" in piped
    # SSH public key bootstrapped into container as root.
    pub = (tmp_path / ".ssh/rex-lane-docker.pub").read_text().strip()
    assert pub in (tmp_path / "root-stdin").read_text()
    # lanes.csv records *.lane-docker address.
    assert f"x,ssh://x.{machine}.lane-docker,ssh x.{machine}.lane-docker," in (tmp_path / "lanes.csv").read_text()
    # No sbx hold process started.
    bg = (tmp_path / "bg").read_text() if (tmp_path / "bg").exists() else ""
    assert "sbx exec" not in bg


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
    assert "> rm --force rex-lane-x\n" in dlog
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


# --- 4. bin/lane-mcp-relay (Bearer auth + SSE streaming) ---


def test_lane_mcp_relay_injects_bearer_from_stdin_and_streams_json_and_sse():
    seen: list[dict[str, object]] = []

    class Upstream(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            seen.append({
                "path": self.path,
                "auth": self.headers.get("Authorization"),
                "session": self.headers.get("Mcp-Session-Id"),
                "body": body.decode(),
            })
            if self.headers.get("Accept") == "text/event-stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Mcp-Session-Id", "sess-2")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for chunk in (b"event: message\ndata: {\"id\":1}\n\n", b"event: message\ndata: {\"id\":2}\n\n"):
                    self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                return
            payload = b'{"jsonrpc":"2.0","id":1,"result":{"ok":true}}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Mcp-Session-Id", "sess-1")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    up_port = upstream.server_address[1]
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    relay_port = free_port()
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "bin/lane-mcp-relay"), f"http://127.0.0.1:{up_port}/api/mcp", str(relay_port)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write(b"super-secret-api-key\n")
        proc.stdin.close()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", relay_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            pytest.fail(f"relay did not listen: {proc.stderr.read().decode() if proc.stderr else ''}")

        # 1. JSON RPC call
        conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
        conn.request("POST", "/mcp", body=b'{"method":"tools/list"}', headers={
            "Content-Type": "application/json",
            "Mcp-Session-Id": "client-sess",
        })
        resp = conn.getresponse()
        assert resp.status == 200
        assert resp.getheader("Mcp-Session-Id") == "sess-1"
        assert json.loads(resp.read()) == {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
        conn.close()

        # 2. Streaming SSE call
        conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
        conn.request("POST", "/mcp", body=b'{"method":"tools/call"}', headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        })
        resp = conn.getresponse()
        assert resp.status == 200
        assert resp.getheader("Content-Type") == "text/event-stream"
        assert resp.getheader("Mcp-Session-Id") == "sess-2"
        sse = resp.read().decode()
        assert 'data: {"id":1}' in sse and 'data: {"id":2}' in sse
        conn.close()

        assert seen[0] == {
            "path": "/api/mcp",
            "auth": "Bearer super-secret-api-key",
            "session": "client-sess",
            "body": '{"method":"tools/list"}',
        }
        assert seen[1]["auth"] == "Bearer super-secret-api-key"
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_refuses_non_localhost_plain_http_with_key():
    run = subprocess.run(
        [sys.executable, str(HERE / "bin/lane-mcp-relay"), "http://mcp.example.test/api/mcp", str(free_port())],
        input="secret-key\n",
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert run.returncode == 2
    assert "https://" in run.stderr


@pytest.mark.parametrize(
    ("url", "port_arg"),
    [
        ("http://127.0.0.1:0/api/mcp", None),
        ("https://mcp.example.test:0/api/mcp", None),
        ("https://mcp.example.test:70000/api/mcp", None),
        ("https://mcp.example.test:notaport/api/mcp", None),
        ("https://mcp.example.test/api/mcp", "70000"),
        ("https://mcp.example.test/api/mcp", "-1"),
        ("https://mcp.example.test/api/mcp", "notaport"),
    ],
)
def test_lane_mcp_relay_rejects_invalid_upstream_and_listen_ports(url, port_arg):
    args = [sys.executable, str(HERE / "bin/lane-mcp-relay"), url, port_arg or str(free_port())]
    run = subprocess.run(args, input="secret-key\n", capture_output=True, text=True, timeout=5)
    assert run.returncode == 2, f"expected exit 2 for {url} / {port_arg}, got {run.returncode}: {run.stderr}"
    assert "Traceback" not in run.stderr
    assert "port" in run.stderr.lower()


def test_lane_mcp_relay_handles_204_keepalive_chunked_post_and_header_splitting():
    """Bodyless 204 responses omit chunked framing on keep-alive connections, chunked POST bodies decode cleanly, and CR/LF headers cannot split responses."""
    seen: list[dict[str, object]] = []

    class Upstream(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_DELETE(self) -> None:
            seen.append({"method": "DELETE", "path": self.path, "auth": self.headers.get("Authorization")})
            self.send_response(204)
            self.send_header("X-Session", "closed")
            self.end_headers()

        def do_POST(self) -> None:
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                chunks: list[bytes] = []
                while True:
                    size = int(self.rfile.readline().split(b";", 1)[0].strip(), 16)
                    if size == 0:
                        self.rfile.readline()
                        break
                    chunks.append(self.rfile.read(size))
                    self.rfile.readline()
                body = b"".join(chunks)
            else:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
            seen.append({"method": "POST", "path": self.path, "body": body.decode()})
            payload = b'{"ok":true}'
            # Write raw response with a malicious CR/LF injected inside a header value to test response-splitting defense.
            raw = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                b"X-Relay-Check: good\r\n"
                b"Content-Length: " + str(len(payload)).encode() + b"\r\n\r\n"
                + payload
            )
            self.wfile.write(raw)
            self.wfile.flush()

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    relay_port = free_port()
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "bin/lane-mcp-relay"), f"http://127.0.0.1:{up_port}/api/mcp", str(relay_port)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write(b"tok\n")
        proc.stdin.close()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", relay_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)

        # 1. DELETE -> 204 No Content followed by POST on the SAME keep-alive connection.
        conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
        conn.request("DELETE", "/mcp")
        r1 = conn.getresponse()
        assert r1.status == 204
        assert r1.getheader("Transfer-Encoding") is None, "204 No Content must not emit Transfer-Encoding: chunked"
        assert r1.read() == b""

        # Second request on the SAME keep-alive connection would fail with BadStatusLine/HPE_INVALID_CONSTANT if 0\r\n\r\n leaked.
        conn.request("POST", "/mcp", body=b'{"after":204}', headers={"Content-Type": "application/json"})
        r2 = conn.getresponse()
        assert r2.status == 200
        assert json.loads(r2.read()) == {"ok": True}
        conn.close()

        # 2. Chunked HTTP/1.1 POST request body (no Content-Length) must be decoded and forwarded intact.
        with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
            part1 = b'{"chunk":'
            part2 = b'"hello"}'
            req = (
                b"POST /mcp HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n"
                b"Connection: close\r\n\r\n"
                + f"{len(part1):x}\r\n".encode() + part1 + b"\r\n"
                + f"{len(part2):x}\r\n".encode() + part2 + b"\r\n"
                + b"0\r\n\r\n"
            )
            sock.sendall(req)
            resp_raw = b""
            while chunk := sock.recv(4096):
                resp_raw += chunk
            assert b"HTTP/1.1 200 " in resp_raw
        assert seen[-1]["body"] == '{"chunk":"hello"}'
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_sse_survives_idle_past_connect_timeout_and_never_sends_late_502():
    """Long-lived SSE streams do not hit the connect timeout while idle, and mid-stream drops never append a second 502 status line."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_mod", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    assert mod._clean_header_value("ok\r\nInjected: bad") == "okInjected: bad"
    assert mod._is_valid_header_name("Mcp-Session-Id")
    assert not mod._is_valid_header_name("Bad\r\nName")

    # Upstream base query parameters must be preserved alongside per-request query parameters.
    import urllib.parse
    base_with_q = urllib.parse.urlsplit("https://mcp.example.test/api/mcp?env=prod")
    assert mod._target_path(base_with_q, "/mcp?session=42") == "/api/mcp?env=prod&session=42"
    assert mod._target_path(base_with_q, "/mcp") == "/api/mcp?env=prod"

    stalled_release = threading.Event()
    stalled_upstream_closed = threading.Event()

    class SSEUpstream(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            if self.path.endswith("/stall-headers"):
                # Never sends response headers; wait until the relay closes this upstream socket on client cancel.
                self.connection.settimeout(0.05)
                try:
                    deadline = time.monotonic() + 3.0
                    while not stalled_release.is_set() and time.monotonic() < deadline:
                        try:
                            if self.connection.recv(1) == b"":
                                stalled_upstream_closed.set()
                                return
                        except TimeoutError:
                            continue
                        except OSError:
                            stalled_upstream_closed.set()
                            return
                finally:
                    self.close_connection = True
                return
            if self.path.endswith("/delayed-json"):
                # Pause longer than connect_timeout (0.3s) BEFORE sending response headers,
                # and pause again mid-body on a fixed Content-Length JSON response.
                time.sleep(0.55)
                part1 = b'{"slow":'
                part2 = b'true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(part1) + len(part2)))
                self.end_headers()
                self.wfile.write(part1)
                self.wfile.flush()
                time.sleep(0.55)
                self.wfile.write(part2)
                self.wfile.flush()
                return
            if self.path.endswith("/truncated-sse"):
                # Fixed-length SSE response that abruptly truncates before Content-Length bytes.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", "200")
                self.end_headers()
                self.wfile.write(b"data: partial\n\n")
                self.wfile.flush()
                self.close_connection = True
                return
            if self.path.endswith("/close"):
                # Close-delimited SSE (Connection: close, no Content-Length/Transfer-Encoding):
                # HTTPConnection.getresponse() detaches conn.sock (sets it to None) so the response owns the socket.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(b"data: close-one\n\n")
                self.wfile.flush()
                time.sleep(0.55)
                self.wfile.write(b"data: close-two\n\n")
                self.wfile.flush()
                self.close_connection = True
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            first = b"data: one\n\n"
            self.wfile.write(f"{len(first):x}\r\n".encode() + first + b"\r\n")
            self.wfile.flush()
            if self.path.endswith("/drop"):
                # Abruptly drop socket mid-stream without final chunk.
                self.close_connection = True
                return
            # Idle longer than connect_timeout (0.3s) before sending second event.
            time.sleep(0.55)
            second = b"data: two\n\n"
            self.wfile.write(f"{len(second):x}\r\n".encode() + second + b"\r\n0\r\n\r\n")
            self.wfile.flush()

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SSEUpstream)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    server = mod.make_server(f"http://127.0.0.1:{up_port}/api/mcp", 0, "tok", connect_timeout=0.3)
    relay_port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for sse_path, expected in (
            ("/mcp", ("data: one", "data: two")),
            ("/mcp/close", ("data: close-one", "data: close-two")),
        ):
            conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
            conn.request("GET", sse_path)
            resp = conn.getresponse()
            body = resp.read().decode()
            assert resp.status == 200
            for marker in expected:
                assert marker in body, f"missing {marker!r} from {sse_path}: {body!r}"
            assert "502 Bad Gateway" not in body
            conn.close()

        # Delayed JSON MCP tool call (headers delayed > connect_timeout + mid-body pause > connect_timeout)
        # must succeed without hitting a 502 or truncating the body.
        conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
        conn.request("GET", "/mcp/delayed-json")
        resp = conn.getresponse()
        raw_json = resp.read().decode()
        assert resp.status == 200, f"delayed JSON call failed with {resp.status}: {raw_json!r}"
        assert json.loads(raw_json) == {"slow": True}
        conn.close()

        # Abrupt upstream disconnect mid-stream must never write a late HTTP/1.1 502 into the stream.
        with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
            sock.sendall(b"GET /mcp/drop HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            raw = b""
            while chunk := sock.recv(4096):
                raw += chunk
        assert b"HTTP/1.1 200 " in raw
        assert b"data: one" in raw
        assert b"502 Bad Gateway" not in raw

        # Fixed-length SSE response truncated by upstream before Content-Length bytes must NOT emit
        # a terminal 0\r\n\r\n chunk (downstream must observe an incomplete stream, not clean EOF).
        with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
            sock.sendall(b"GET /mcp/truncated-sse HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            raw_trunc = b""
            while chunk := sock.recv(4096):
                raw_trunc += chunk
        assert b"HTTP/1.1 200 " in raw_trunc
        assert b"data: partial" in raw_trunc
        assert not raw_trunc.endswith(b"0\r\n\r\n"), f"truncated fixed-length SSE emitted final chunk: {raw_trunc!r}"
        conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
        conn.request("GET", "/mcp/truncated-sse")
        resp = conn.getresponse()
        with pytest.raises(http.client.IncompleteRead):
            resp.read()
        conn.close()

        # Stalled upstream gateway must be cancelled (upstream socket closed & handler thread freed)
        # promptly when the seat client disconnects instead of leaking a thread indefinitely.
        with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
            sock.sendall(b"GET /mcp/stall-headers HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            time.sleep(0.15)
        assert stalled_upstream_closed.wait(timeout=1.5), "relay kept stalled upstream open after client disconnected"
    finally:
        stalled_release.set()
        server.shutdown()
        server.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_blocks_path_traversal_and_closes_on_truncated_content_length():
    """Path traversal attempts (raw or encoded dot segments) get 400 without contacting upstream, and truncated Content-Length closes the client socket."""
    upstream_hits: list[str] = []

    class Upstream(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            upstream_hits.append(self.path)
            if self.path.endswith("/truncated"):
                # Declare 100 bytes but send only 5 and close the socket.
                self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 100\r\nConnection: close\r\n\r\nhello")
                self.wfile.flush()
                self.close_connection = True
                return
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    relay_port = free_port()
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "bin/lane-mcp-relay"), f"http://127.0.0.1:{up_port}/api/mcp", str(relay_port)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write(b"secret-tok\n")
        proc.stdin.close()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", relay_port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)

        for bad_path in (
            "/mcp/../../admin",
            "/mcp/%2e%2e/%2e%2e/admin",
            "/mcp/%252e%252e/admin",
            "/mcp/%252525252e%252525252e/admin",
            "/mcp/%252525252525252e%252525252525252e%252525252525252fadmin",
            "/mcp/%25%32%65%25%32%65/admin",
            "/../admin",
            "/mcp/..%5cadmin",
            "/mcp/%2fadmin",
            "//evil.test/admin",
            "http://evil.test/admin",
        ):
            # Send raw HTTP/1.1 request lines so Python's http.client never normalizes // or absolute URIs away.
            with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
                sock.sendall(f"GET {bad_path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n".encode("ascii"))
                raw = b""
                while chunk := sock.recv(4096):
                    raw += chunk
            status_line = raw.split(b"\r\n", 1)[0].decode("ascii", "replace")
            assert status_line.startswith("HTTP/1.1 400 "), f"expected 400 for {bad_path}, got {status_line!r}"
        assert upstream_hits == [], f"traversal paths must never reach upstream: {upstream_hits}"

        # Legitimate single-encoded or nested MCP paths still forward under /api/mcp.
        for ok_path, expected_upstream in (
            ("/mcp", "/api/mcp"),
            ("/", "/api/mcp"),
            ("/mcp/sse", "/api/mcp/sse"),
            ("/mcp/hello%20world", "/api/mcp/hello%20world"),
        ):
            conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
            conn.request("GET", ok_path)
            resp = conn.getresponse()
            assert resp.status == 200, f"expected 200 for {ok_path}, got {resp.status}"
            assert resp.read() == b"ok"
            conn.close()
            assert upstream_hits[-1] == expected_upstream

        # Truncated fixed-Content-Length upstream response must close the downstream socket immediately (not hang keep-alive).
        with socket.create_connection(("127.0.0.1", relay_port), timeout=2) as sock:
            sock.settimeout(2.0)
            sock.sendall(b"GET /mcp/truncated HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n")
            raw = b""
            while chunk := sock.recv(4096):
                raw += chunk
        assert b"Content-Length: 100" in raw
        assert raw.endswith(b"hello")
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_streams_request_bodies_and_times_out_stalled_clients():
    """Request bodies stream incrementally to upstream without full-body buffering, and stalled client reads hit a deadline."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_stream_mod", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    first_part_received = threading.Event()
    received_bodies: list[bytes] = []

    class StreamUpstream(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                parts: list[bytes] = []
                while True:
                    size = int(self.rfile.readline().split(b";", 1)[0].strip(), 16)
                    if size == 0:
                        self.rfile.readline()
                        break
                    data = self.rfile.read(size)
                    self.rfile.readline()
                    parts.append(data)
                    first_part_received.set()
                body = b"".join(parts)
            else:
                total = int(self.headers["Content-Length"])
                part1 = self.rfile.read(10)
                first_part_received.set()
                part2 = self.rfile.read(total - len(part1))
                body = part1 + part2
            received_bodies.append(body)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StreamUpstream)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    server = mod.make_server(
        f"http://127.0.0.1:{up_port}/api/mcp",
        0,
        "tok",
        connect_timeout=5.0,
        request_timeout=0.35,
    )
    relay_port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # 1. Fixed Content-Length POST streams first 10 bytes to upstream BEFORE client sends the final 10 bytes.
        first_part_received.clear()
        with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
            sock.sendall(
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 20\r\nConnection: close\r\n\r\n0123456789"
            )
            assert first_part_received.wait(timeout=1.5), "relay buffered Content-Length POST instead of streaming incrementally"
            sock.sendall(b"abcdefghij")
            raw = b""
            while chunk := sock.recv(4096):
                raw += chunk
        assert b"HTTP/1.1 200 " in raw and raw.endswith(b"0123456789abcdefghij")
        assert received_bodies[-1] == b"0123456789abcdefghij"

        # 2. Chunked POST streams chunk 1 to upstream BEFORE client sends chunk 2.
        first_part_received.clear()
        with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as sock:
            sock.sendall(
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                b"a\r\nchunk-one!\r\n"
            )
            assert first_part_received.wait(timeout=1.5), "relay buffered chunked POST instead of streaming incrementally"
            sock.sendall(b"a\r\nchunk-two!\r\n0\r\n\r\n")
            raw = b""
            while chunk := sock.recv(4096):
                raw += chunk
        assert b"HTTP/1.1 200 " in raw and raw.endswith(b"chunk-one!chunk-two!")
        assert received_bodies[-1] == b"chunk-one!chunk-two!"

        # 3. Stalled client request body hits request_timeout and returns 408 instead of hanging the thread forever.
        with socket.create_connection(("127.0.0.1", relay_port), timeout=2) as sock:
            sock.settimeout(2.0)
            sock.sendall(
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100\r\nConnection: close\r\n\r\npartial"
            )
            raw = b""
            while chunk := sock.recv(4096):
                raw += chunk
        assert raw.startswith(b"HTTP/1.1 408 "), f"expected 408 Request Timeout for stalled client, got {raw!r}"
    finally:
        server.shutdown()
        server.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_cancels_stalled_tls13_upstream_after_session_ticket(tmp_path, monkeypatch):
    """Over TLS 1.3 (where NewSessionTicket makes select() readable with 0 HTTP bytes), client disconnect still aborts a stalled upstream."""
    import importlib.machinery
    import importlib.util
    import ssl

    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
        ],
        check=True,
        capture_output=True,
    )

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_tls13", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    upstream_received = threading.Event()
    upstream_closed = threading.Event()
    release = threading.Event()

    class StallingTLSHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            upstream_received.set()
            self.connection.settimeout(0.05)
            try:
                deadline = time.monotonic() + 3.0
                while not release.is_set() and time.monotonic() < deadline:
                    try:
                        if self.connection.recv(1) == b"":
                            upstream_closed.set()
                            return
                    except TimeoutError:
                        continue
                    except OSError:
                        upstream_closed.set()
                        return
            finally:
                self.close_connection = True

    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    server_ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StallingTLSHandler)
    upstream.socket = server_ctx.wrap_socket(upstream.socket, server_side=True)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()

    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    relay = mod.make_server(f"https://127.0.0.1:{up_port}/api/mcp", 0, "tok", connect_timeout=1.0)
    relay_port = relay.server_address[1]
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    try:
        sock = socket.create_connection(("127.0.0.1", relay_port), timeout=5)
        sock.sendall(b"GET /mcp/stall HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        assert upstream_received.wait(timeout=2.0), "TLS 1.3 upstream did not receive request"
        # Give TLS 1.3 NewSessionTicket record time to reach the relay socket before client disconnects.
        time.sleep(0.2)
        sock.close()
        assert upstream_closed.wait(timeout=1.5), (
            "stalled TLS 1.3 upstream was not cancelled promptly after client disconnect (blocked inside SSL_read after NewSessionTicket)"
        )
    finally:
        release.set()
        relay.shutdown()
        relay.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_bounds_and_cancels_stalled_upstream_request_writes():
    """If an upstream stops reading a large POST body, writes abort on request_timeout or client disconnect instead of hanging."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_write_stall", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    # Raw TCP upstream that accepts connections with a tiny receive buffer and never reads a byte.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    up_port = listener.getsockname()[1]

    accepted: list[socket.socket] = []
    stop_accept = threading.Event()

    def accept_loop() -> None:
        listener.settimeout(0.1)
        while not stop_accept.is_set():
            try:
                conn, _ = listener.accept()
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                accepted.append(conn)
            except TimeoutError:
                continue
            except OSError:
                break

    threading.Thread(target=accept_loop, daemon=True).start()

    # 1. Stalled upstream write exceeds request_timeout -> relay aborts and returns 502 promptly.
    payload_size = 8 * 1024 * 1024
    relay = mod.make_server(f"http://127.0.0.1:{up_port}/api/mcp", 0, "tok", connect_timeout=1.0, request_timeout=0.4)
    relay_port = relay.server_address[1]
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    try:
        sock = socket.create_connection(("127.0.0.1", relay_port), timeout=5)
        sock.settimeout(2.5)
        sock.sendall(
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {payload_size}\r\nConnection: close\r\n\r\n".encode()
        )
        stop_send = threading.Event()

        def feed_body() -> None:
            chunk = b"x" * 65536
            rem = payload_size
            while rem > 0 and not stop_send.is_set():
                try:
                    n = sock.send(chunk[: min(len(chunk), rem)])
                    if n <= 0:
                        break
                    rem -= n
                except OSError:
                    break

        feeder = threading.Thread(target=feed_body, daemon=True)
        feeder.start()
        t0 = time.monotonic()
        try:
            resp = sock.recv(4096)
        except OSError:
            resp = b""
        elapsed = time.monotonic() - t0
        stop_send.set()
        sock.close()
        assert elapsed < 2.0, f"stalled upstream write did not abort within request_timeout: {elapsed:.2f}s"
        assert resp.startswith(b"HTTP/1.1 502 "), f"expected 502 Bad Gateway on stalled upstream write, got {resp!r}"
    finally:
        relay.shutdown()
        relay.server_close()

    # 2. Client disconnects while upstream write is stalled (with longer request_timeout=3.0) ->
    #    relay cancels the upstream write promptly instead of waiting out request_timeout.
    relay2 = mod.make_server(f"http://127.0.0.1:{up_port}/api/mcp", 0, "tok", connect_timeout=1.0, request_timeout=3.0)
    relay2_port = relay2.server_address[1]
    threading.Thread(target=relay2.serve_forever, daemon=True).start()
    try:
        before_threads = threading.active_count()
        before_accepted = len(accepted)
        sock2 = socket.create_connection(("127.0.0.1", relay2_port), timeout=5)
        sock2.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
        sock2.settimeout(0.2)
        sock2.sendall(
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {payload_size}\r\nConnection: close\r\n\r\n".encode()
        )
        # Pump bytes until upstream send buffer fills and backpressures our client write.
        chunk = b"y" * 16384
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            try:
                sock2.sendall(chunk)
            except TimeoutError:
                break
        assert len(accepted) > before_accepted, "relay never connected to upstream"
        # Abort client connection cleanly (RST via SO_LINGER simulates a killed/cancelled seat process).
        import struct
        sock2.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        sock2.close()
        # Wait for the relay handler thread to exit promptly (well under request_timeout=3.0s).
        t0 = time.monotonic()
        while time.monotonic() - t0 < 1.5 and threading.active_count() > before_threads:
            time.sleep(0.05)
        assert threading.active_count() <= before_threads, (
            f"relay handler thread remained blocked on stalled upstream write after client disconnect ({time.monotonic() - t0:.2f}s)"
        )
    finally:
        relay2.shutdown()
        relay2.server_close()
        stop_accept.set()
        for c in accepted:
            try:
                c.close()
            except OSError:
                pass
        listener.close()


def test_lane_mcp_relay_cancels_stalled_upstream_connect_and_tls_handshake():
    """Client disconnect aborts stalled TCP connect (EINPROGRESS) and stalled TLS handshake promptly instead of blocking for connect_timeout."""
    import errno
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_connect_cancel", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    # 1. End-to-end stalled TLS handshake: raw TCP listener accepts the connection and sends zero bytes.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    up_port = listener.getsockname()[1]

    accepted_ev = threading.Event()
    upstream_closed_ev = threading.Event()
    stop_accept = threading.Event()
    accepted_conns: list[socket.socket] = []

    def accept_stall() -> None:
        listener.settimeout(0.1)
        while not stop_accept.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            accepted_conns.append(conn)
            accepted_ev.set()
            conn.settimeout(0.05)

            def watch_close(c: socket.socket) -> None:
                deadline = time.monotonic() + 3.0
                while not stop_accept.is_set() and time.monotonic() < deadline:
                    try:
                        # Drain ClientHello bytes; EOF means the relay aborted and closed the TLS socket.
                        data = c.recv(4096)
                        if data == b"":
                            upstream_closed_ev.set()
                            return
                    except TimeoutError:
                        continue
                    except OSError:
                        upstream_closed_ev.set()
                        return

            threading.Thread(target=watch_close, args=(conn,), daemon=True).start()

    threading.Thread(target=accept_stall, daemon=True).start()
    try:
        relay = mod.make_server(f"https://127.0.0.1:{up_port}/api/mcp", 0, "tok", connect_timeout=10.0)
        relay_port = relay.server_address[1]
        threading.Thread(target=relay.serve_forever, daemon=True).start()
        try:
            before_threads = threading.active_count()
            client = socket.create_connection(("127.0.0.1", relay_port), timeout=5)
            client.sendall(b"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            assert accepted_ev.wait(timeout=2.0), "relay never opened TCP connection to stalling TLS upstream"
            # Client disconnects mid-handshake -> relay must abort far sooner than connect_timeout (10s).
            client.close()
            assert upstream_closed_ev.wait(timeout=1.5), (
                "stalled TLS handshake was not cancelled promptly when client disconnected"
            )
            t0 = time.monotonic()
            while time.monotonic() - t0 < 1.5 and threading.active_count() > before_threads:
                time.sleep(0.05)
            assert threading.active_count() <= before_threads, "relay handler thread stayed blocked after client disconnect"
        finally:
            relay.shutdown()
            relay.server_close()

        # 2. Stalled TLS handshake exceeding connect_timeout returns 502 Bad Gateway promptly.
        relay_short = mod.make_server(f"https://127.0.0.1:{up_port}/api/mcp", 0, "tok", connect_timeout=0.3)
        relay_short_port = relay_short.server_address[1]
        threading.Thread(target=relay_short.serve_forever, daemon=True).start()
        try:
            with socket.create_connection(("127.0.0.1", relay_short_port), timeout=5) as c2:
                c2.settimeout(2.5)
                c2.sendall(b"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
                t0 = time.monotonic()
                resp = c2.recv(4096)
                elapsed = time.monotonic() - t0
            assert elapsed < 1.5, f"stalled TLS handshake did not respect connect_timeout: {elapsed:.2f}s"
            assert resp.startswith(b"HTTP/1.1 502 "), f"expected 502 Bad Gateway on connect timeout, got {resp!r}"
        finally:
            relay_short.shutdown()
            relay_short.server_close()
    finally:
        stop_accept.set()
        for c in accepted_conns:
            try:
                c.close()
            except OSError:
                pass
        listener.close()

    # 3. Stalled TCP connect (EINPROGRESS) in _connect_cancelable aborts promptly on client disconnect
    #    and closes the pending upstream socket.
    assert hasattr(mod, "_connect_cancelable"), "lane-mcp-relay must provide _connect_cancelable for nonblocking TCP+TLS connect"
    client_end, relay_client_end = socket.socketpair()
    unwritable_r, unwritable_w = socket.socketpair()
    created_closed = threading.Event()
    try:
        # Fill unwritable_w's send buffer so selectors.EVENT_WRITE never becomes ready (simulates hung TCP SYN).
        unwritable_w.setblocking(False)
        while True:
            try:
                unwritable_w.send(b"z" * 65536)
            except BlockingIOError:
                break

        class HangingConnectSocket:
            def fileno(self) -> int:
                return unwritable_w.fileno()

            def setblocking(self, flag: bool) -> None:
                pass

            def connect_ex(self, addr: object) -> int:
                return errno.EINPROGRESS

            def close(self) -> None:
                created_closed.set()

        orig_socket = mod.socket.socket
        orig_getaddrinfo = mod.socket.getaddrinfo
        mod.socket.getaddrinfo = lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 1))]  # type: ignore[assignment]
        mod.socket.socket = lambda *a, **kw: HangingConnectSocket()  # type: ignore[assignment]
        try:
            def close_client() -> None:
                time.sleep(0.15)
                client_end.close()

            threading.Thread(target=close_client, daemon=True).start()
            t0 = time.monotonic()
            with pytest.raises(mod._ClientDisconnected):
                mod._connect_cancelable("127.0.0.1", 1, relay_client_end, time.monotonic() + 10.0)
            elapsed = time.monotonic() - t0
            assert elapsed < 1.5, f"EINPROGRESS connect was not cancelled on client disconnect: {elapsed:.2f}s"
            assert created_closed.is_set(), "pending upstream socket was not closed on client disconnect"
        finally:
            mod.socket.socket = orig_socket  # type: ignore[assignment]
            mod.socket.getaddrinfo = orig_getaddrinfo  # type: ignore[assignment]
    finally:
        client_end.close()
        relay_client_end.close()
        unwritable_r.close()
        unwritable_w.close()


def test_lane_mcp_relay_cancels_and_deduplicates_stalled_dns_resolution():
    """Stalled DNS resolution honors connect_timeout and client disconnect, and concurrent retries share one in-flight lookup."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_dns_cancel", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    dns_started = threading.Event()
    dns_release = threading.Event()
    dns_calls = 0
    dns_lock = threading.Lock()
    orig_getaddrinfo = mod.socket.getaddrinfo

    def stalled_getaddrinfo(host: object, port: object, family: int = 0, type: int = 0, proto: int = 0, flags: int = 0):
        nonlocal dns_calls
        if host == "stalled-dns.example.test":
            if flags & socket.AI_NUMERICHOST:
                raise socket.gaierror(socket.EAI_NONAME, "not numeric")
            with dns_lock:
                dns_calls += 1
            dns_started.set()
            dns_release.wait(timeout=10.0)
            raise socket.gaierror(socket.EAI_AGAIN, "temporary failure")
        return orig_getaddrinfo(host, port, family, type, proto, flags)

    mod.socket.getaddrinfo = stalled_getaddrinfo  # type: ignore[assignment]
    try:
        # 1. Client disconnects during stalled DNS -> relay handler aborts far below connect_timeout (10s).
        relay = mod.make_server("https://stalled-dns.example.test/api/mcp", 0, "tok", connect_timeout=10.0)
        relay_port = relay.server_address[1]
        threading.Thread(target=relay.serve_forever, daemon=True).start()
        try:
            before_threads = threading.active_count()
            c1 = socket.create_connection(("127.0.0.1", relay_port), timeout=5)
            c1.sendall(f"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nConnection: close\r\n\r\n".encode())
            assert dns_started.wait(timeout=2.0), "DNS lookup never started"
            # Two more concurrent retries while DNS is still stalled must share the single in-flight lookup.
            c2 = socket.create_connection(("127.0.0.1", relay_port), timeout=5)
            c2.sendall(f"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nConnection: close\r\n\r\n".encode())
            c3 = socket.create_connection(("127.0.0.1", relay_port), timeout=5)
            c3.sendall(f"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nConnection: close\r\n\r\n".encode())
            time.sleep(0.15)
            c1.close()
            c2.close()
            c3.close()
            # All 3 request handler threads must exit promptly; only the 1 shared daemon DNS worker may remain.
            t0 = time.monotonic()
            while time.monotonic() - t0 < 1.5 and threading.active_count() > before_threads + 1:
                time.sleep(0.05)
            assert threading.active_count() <= before_threads + 1, (
                f"handler threads stayed blocked on stalled DNS after client disconnect ({threading.active_count()} > {before_threads + 1})"
            )
            assert dns_calls == 1, f"expected single-flight DNS deduplication (1 lookup), got {dns_calls}"
        finally:
            relay.shutdown()
            relay.server_close()

        # 2. Stalled DNS exceeding connect_timeout returns 502 Bad Gateway promptly.
        relay_short = mod.make_server("https://stalled-dns.example.test/api/mcp", 0, "tok", connect_timeout=0.3)
        relay_short_port = relay_short.server_address[1]
        threading.Thread(target=relay_short.serve_forever, daemon=True).start()
        try:
            with socket.create_connection(("127.0.0.1", relay_short_port), timeout=5) as c4:
                c4.settimeout(2.5)
                c4.sendall(f"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_short_port}\r\nConnection: close\r\n\r\n".encode())
                t0 = time.monotonic()
                resp = c4.recv(4096)
                elapsed = time.monotonic() - t0
            assert elapsed < 1.5, f"stalled DNS did not honor connect_timeout: {elapsed:.2f}s"
            assert resp.startswith(b"HTTP/1.1 502 "), f"expected 502 Bad Gateway on DNS timeout, got {resp!r}"
        finally:
            relay_short.shutdown()
            relay_short.server_close()
    finally:
        dns_release.set()
        mod.socket.getaddrinfo = orig_getaddrinfo  # type: ignore[assignment]


def test_lane_mcp_relay_rejects_dns_rebinding_host_and_untrusted_origin():
    """Reject non-loopback Host, mismatched ports, untrusted browser Origin, and cross-site Sec-Fetch-Site before forwarding."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_host_origin", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    forwarded: list[str] = []

    class RecordingUpstream(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            forwarded.append(self.path)
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST

    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RecordingUpstream)
    up_port = upstream.server_address[1]
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    relay = mod.make_server(f"http://127.0.0.1:{up_port}/api/mcp", 0, "super-secret-mcp-token")
    relay_port = relay.server_address[1]
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    try:
        def send_raw(req: bytes) -> bytes:
            with socket.create_connection(("127.0.0.1", relay_port), timeout=5) as s:
                s.settimeout(5)
                s.sendall(req)
                out = b""
                while chunk := s.recv(4096):
                    out += chunk
                return out

        hostile_requests = [
            f"POST /mcp HTTP/1.1\r\nHost: evil.example:{relay_port}\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
            f"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1.evil.example:{relay_port}\r\nConnection: close\r\n\r\n".encode(),
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port + 1}\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nOrigin: https://evil.example\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nOrigin: http://127.0.0.1:{relay_port + 1}\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nOrigin: null\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
            f"GET /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nSec-Fetch-Site: cross-site\r\nConnection: close\r\n\r\n".encode(),
        ]
        for raw_req in hostile_requests:
            raw_resp = send_raw(raw_req)
            assert raw_resp.startswith(b"HTTP/1.1 403 "), f"expected 403 Forbidden for {raw_req!r}, got {raw_resp!r}"
        assert forwarded == [], f"hostile requests must never be forwarded upstream: {forwarded}"

        # Legitimate loopback Host (with or without matching Origin) still forwards normally.
        for ok_req in (
            f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{relay_port}\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
            f"POST /mcp HTTP/1.1\r\nHost: localhost:{relay_port}\r\nOrigin: http://localhost:{relay_port}\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{{}}".encode(),
        ):
            ok_resp = send_raw(ok_req)
            assert ok_resp.startswith(b"HTTP/1.1 200 "), f"expected 200 OK for {ok_req!r}, got {ok_resp!r}"
        assert len(forwarded) == 2
    finally:
        relay.shutdown()
        relay.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_lane_mcp_relay_ignores_conflicting_content_length_on_chunked_response():
    """Per RFC 9112 §6.3, when upstream sends both Transfer-Encoding: chunked and Content-Length, chunked wins without truncation."""
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("lane_mcp_relay_chunked_cl", str(HERE / "bin/lane-mcp-relay"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    payload = b'{"jsonrpc":"2.0","id":1,"result":{"tools":["linear"]}}'
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    up_port = listener.getsockname()[1]

    def serve_once() -> None:
        conn, _ = listener.accept()
        with conn:
            conn.recv(4096)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n"
                b"Content-Length: 0\r\n"
                b"Connection: close\r\n\r\n"
                + f"{len(payload):x}\r\n".encode("ascii")
                + payload
                + b"\r\n0\r\n\r\n"
            )

    t = threading.Thread(target=serve_once, daemon=True)
    t.start()
    relay = mod.make_server(f"http://127.0.0.1:{up_port}/api/mcp", 0, "tok")
    relay_port = relay.server_address[1]
    threading.Thread(target=relay.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
        conn.request("GET", "/mcp")
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        assert resp.status == 200
        assert body == payload, f"chunked response truncated by conflicting Content-Length: {body!r}"
    finally:
        relay.shutdown()
        relay.server_close()
        listener.close()
        t.join(timeout=2)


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
        f'else\n'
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


def test_lane_start_wires_gh_setup_git_and_mcp_relay_without_leaking_mcp_key_to_lane_env(tmp_path):
    """Run lane-start's GitHub auth & MCP relay sections and verify secret hygiene."""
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
        + '\nlane-repo o/r\nprintf "shell_mcp=%s shell_wf=%s\\n" "${LANE_MCP_KEY-}" "${LANE_WORKFLOW_KEY-}"\n'
    )
    gh_env = fake(
        tmp_path,
        gh=f'printf "%s|env=%s%s\\n" "$*" "${{GH_TOKEN-}}" "${{GITHUB_TOKEN-}}" >> {tmp_path}/gh-calls; [[ $* != *"--with-token"* ]] || cat > {tmp_path}/gh-stdin',
        **{
            "lane-repo": f'printf "repo_mcp=%s repo_wf=%s\\n" "${{LANE_MCP_KEY-}}" "${{LANE_WORKFLOW_KEY-}}" > {tmp_path}/repo-env',
        },
    ) | {
        "GH_TOKEN": "ghp_secret_stdin_only",
        "LANE_MCP_KEY": "secret-mcp-key",
        "LANE_WORKFLOW_KEY": "secret-wf-key",
    }
    gh_run = subprocess.run(["bash", "-c", gh_block], env=gh_env, capture_output=True, text=True, timeout=10)
    assert gh_run.returncode == 0, gh_run.stderr
    assert (tmp_path / "repo-env").read_text().strip() == "repo_mcp= repo_wf=", (
        f"lane-repo / LANE_SETUP inherited bearer credentials: {(tmp_path / 'repo-env').read_text()!r}"
    )
    assert gh_run.stdout.strip() == "shell_mcp=secret-mcp-key shell_wf=secret-wf-key"
    assert not (tmp_path / ".codex/tmp").exists(), "lane-start must clear image-layer ~/.codex/tmp before seats launch"
    assert not (tmp_path / ".grok/runtime").exists(), "lane-start must clear image-layer ~/.grok/runtime before seats launch"
    gh_calls = (tmp_path / "gh-calls").read_text().splitlines()
    assert any("auth login" in c and "--with-token" in c and c.endswith("|env=") for c in gh_calls), gh_calls
    assert any("auth setup-git" in c for c in gh_calls), gh_calls
    assert (tmp_path / "gh-stdin").read_text().strip() == "ghp_secret_stdin_only"
    assert all("ghp_secret_stdin_only" not in c.split("|env=")[0] for c in gh_calls)
    # LANE_MCP_KEY must never be written into ~/.lane-env.
    exported = script.split("for v in", 1)[1].split("; do", 1)[0]
    assert "LANE_MCP_KEY" not in exported

    # Execute the MCP relay block from lane-start with a real loopback relay on an ephemeral port.
    block = "set -euo pipefail\n" + script[
        script.index("# Plain Docker lanes (no sbx --static-mcp):"):script.index("# The team's record is Postgres")
    ]
    port = free_port()
    env = fake(
        tmp_path,
        **{"lane-mcp": f'echo "$*" > {tmp_path}/mcp-arg'},
    ) | {
        "PATH": f"{tmp_path}/bin:{HERE}/bin:{os.environ['PATH']}",
        "LANE_MCP_URL": "https://mcp.example.test/api/mcp",
        "LANE_MCP_KEY": "secret-mcp-key",
        "MCP_RELAY_PORT": str(port),
    }
    try:
        run = subprocess.run(
            ["bash", "-c", block + '\nprintf "key=%s\\n" "${LANE_MCP_KEY-}"'],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert run.returncode == 0, run.stderr
        assert (tmp_path / "mcp-arg").read_text().strip() == f"http://127.0.0.1:{port}/mcp"
        assert run.stdout.strip() == "key="  # LANE_MCP_KEY unset after piping to relay

        # Rerunning lane-start on a live lane must replace the previous lane-mcp-relay on the same port
        # rather than failing to bind and leaving seats pinned to the old upstream/key.
        seen_auth: list[str | None] = []

        class UpB(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                seen_auth.append(self.headers.get("Authorization"))
                body = b"from-up-b"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        up_b = http.server.ThreadingHTTPServer(("127.0.0.1", 0), UpB)
        up_b_port = up_b.server_address[1]
        threading.Thread(target=up_b.serve_forever, daemon=True).start()
        try:
            (tmp_path / "mcp-arg").unlink()
            env_rerun = env | {
                "LANE_MCP_URL": f"http://127.0.0.1:{up_b_port}/api/mcp",
                "LANE_MCP_KEY": "rotated-mcp-key",
            }
            rerun = subprocess.run(["bash", "-c", block], env=env_rerun, capture_output=True, text=True, timeout=10)
            assert rerun.returncode == 0, rerun.stderr
            assert "did not start" not in rerun.stderr, rerun.stderr
            assert (tmp_path / "mcp-arg").read_text().strip() == f"http://127.0.0.1:{port}/mcp"
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("GET", "/mcp")
            resp = conn.getresponse()
            assert resp.status == 200 and resp.read() == b"from-up-b"
            assert seen_auth == ["Bearer rotated-mcp-key"]
            conn.close()
        finally:
            up_b.shutdown()
            up_b.server_close()
            subprocess.run(["pkill", "-f", f"lane-mcp-relay http://127.0.0.1:{up_b_port}/api/mcp {port}"], capture_output=True)
    finally:
        subprocess.run(["pkill", "-f", f"lane-mcp-relay https://mcp.example.test/api/mcp {port}"], capture_output=True)

    # Ephemeral port (MCP_RELAY_PORT=0): lane-start must read the actual bound port from LANE_MCP_RELAY_READY,
    # never configuring seats with port 0.
    (tmp_path / "mcp-arg-ephemeral").unlink(missing_ok=True)
    ephemeral_env = fake(
        tmp_path,
        **{"lane-mcp": f'echo "$*" > {tmp_path}/mcp-arg-ephemeral'},
    ) | {
        "PATH": f"{tmp_path}/bin:{HERE}/bin:{os.environ['PATH']}",
        "LANE_MCP_URL": "https://mcp.example.test/api/mcp",
        "LANE_MCP_KEY": "secret-mcp-key",
        "MCP_RELAY_PORT": "0",
    }
    try:
        eph_run = subprocess.run(["bash", "-c", block], env=ephemeral_env, capture_output=True, text=True, timeout=10)
        assert eph_run.returncode == 0, eph_run.stderr
        eph_url = (tmp_path / "mcp-arg-ephemeral").read_text().strip()
        m = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/mcp", eph_url)
        assert m is not None, f"unexpected ephemeral relay URL: {eph_url!r}"
        bound = int(m.group(1))
        assert 1 <= bound <= 65535, f"lane-start must publish the OS-assigned port, not 0: {eph_url!r}"
        with socket.create_connection(("127.0.0.1", bound), timeout=2):
            pass
    finally:
        subprocess.run(["pkill", "-f", "lane-mcp-relay https://mcp.example.test/api/mcp 0"], capture_output=True)

    # Background lane-mcp-relay must NOT inherit LANE_MCP_KEY (or LANE_WORKFLOW_KEY) in its environment
    # (otherwise any same-UID seat could read /proc/<pid>/environ), while still receiving LANE_MCP_KEY on stdin.
    relay_stub_dir = tmp_path / "relay-stub"
    relay_stub_dir.mkdir()
    relay_stub = relay_stub_dir / "lane-mcp-relay"
    relay_stub.write_text(
        f"""#!/bin/bash
printf 'env_mcp=%s\\nenv_wf=%s\\n' "${{LANE_MCP_KEY-}}" "${{LANE_WORKFLOW_KEY-}}" > {tmp_path}/relay-env
cat > {tmp_path}/relay-stdin
printf '%s %s\\n' "$$" "$2" > "$LANE_MCP_RELAY_READY"
sleep 10
"""
    )
    relay_stub.chmod(0o755)
    tracing_and_relay = "set -euo pipefail\n" + script[
        script.index("# Live tracing:"):script.index("# The browser trusts")
    ] + "\n" + script[
        script.index("# Plain Docker lanes (no sbx --static-mcp):"):script.index("# The team's record is Postgres")
    ]
    env_hygiene = fake(
        tmp_path,
        **{"lane-mcp": f'echo "$*" > {tmp_path}/mcp-arg-stub'},
    ) | {
        "PATH": f"{relay_stub_dir}:{tmp_path}/bin:{os.environ['PATH']}",
        "LANE_MCP_URL": "https://mcp.example.test/api/mcp",
        "LANE_MCP_KEY": "secret-mcp-key",
        "LANE_WORKFLOW_KEY": "secret-wf-key",
        "MCP_RELAY_PORT": str(port),
    }
    try:
        hyg = subprocess.run(
            ["bash", "-c", tracing_and_relay + '\nprintf "parent_mcp=%s parent_wf=%s\\n" "${LANE_MCP_KEY-}" "${LANE_WORKFLOW_KEY-}"'],
            env=env_hygiene,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert hyg.returncode == 0, hyg.stderr
        assert (tmp_path / "relay-stdin").read_text().strip() == "secret-mcp-key"
        assert (tmp_path / "relay-env").read_text() == "env_mcp=\nenv_wf=\n", (
            f"background lane-mcp-relay inherited secret env vars: {(tmp_path / 'relay-env').read_text()!r}"
        )
        assert hyg.stdout.strip() == "parent_mcp= parent_wf="
    finally:
        subprocess.run(["pkill", "-f", f"{relay_stub} https://mcp.example.test/api/mcp {port}"], capture_output=True)

    # Port collision: when another process already holds MCP_RELAY_PORT, lane-start must NOT configure MCP_GATEWAY_URL,
    # AND setup_check must STILL include `lane-mcp --check` so MCP verification is not silently skipped.
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(5)
    occupied_port = blocker.getsockname()[1]
    try:
        (tmp_path / "mcp-arg").unlink(missing_ok=True)
        team_toml = tmp_path / "team.toml"
        team_toml.write_text('setup_check = "lane-ready --check"\n')
        setup_check_lines = script[
            script.index('check="lane-ready --check"'):script.index("# LANE_RTK:")
        ]
        collision_script = block + f'\nrun={team_toml}\n' + setup_check_lines
        env2 = env | {"MCP_RELAY_PORT": str(occupied_port)}
        collision = subprocess.run(["bash", "-c", collision_script], env=env2, capture_output=True, text=True, timeout=10)
        assert collision.returncode == 0, collision.stderr
        assert "lane-mcp-relay did not start" in collision.stderr
        assert not (tmp_path / "mcp-arg").exists(), "lane-mcp must not be pointed at an unrelated listener on a colliding port"
        assert "lane-mcp --check" in team_toml.read_text(), f"setup_check must still verify MCP when relay fails: {team_toml.read_text()!r}"
    finally:
        blocker.close()
