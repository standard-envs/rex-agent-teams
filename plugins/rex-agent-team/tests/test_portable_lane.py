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


def fake(tmp: Path, **commands: str) -> dict[str, str]:
    (tmp / "bin").mkdir(exist_ok=True)
    for name, body in ({"security": ""} | commands).items():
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
        tee $HOME/overlay-stdin | tar -xf - -C $HOME/overlay-ctx
        touch $HOME/has-overlay ;;
    "load"*) cat >/dev/null; touch $HOME/loaded ;;
    "save "*) echo "saved-image" ;;
    "start "*) touch $HOME/container-started ;;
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


def test_build_portable_push_builds_multi_arch_and_refuses_local_overlay(tmp_path):
    here = tmp_path / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    (here / "local/bin").mkdir(parents=True)
    (here / "local/bin/private-tool").write_text("#!/bin/bash\n")

    env = fake(
        tmp_path,
        docker=f'echo "$*" >> {tmp_path}/docker',
        git='[[ $* != *"rev-parse HEAD" ]] || { echo deadbeef1234; exit; }; [[ $* != *"remote get-url"* ]] || { echo https://github.com/standard-envs/rex-agent-teams.git; exit; }; [[ $* != *"--show-prefix"* ]] || { echo plugins/rex-agent-team/; exit; }; exec tar -cf - -T /dev/null',
    ) | {"TMPDIR": str(tmp_path)}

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
    assert "-t ghcr.io/standard-envs/rex-agent-teams:sha-deadbeef1234" in cmd
    assert "org.opencontainers.image.source=https://github.com/standard-envs/rex-agent-teams" in cmd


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

    # Hostile hostnames (e.g. from .gitmodules) are rejected before invoking ssh or docker.
    for hostile in ("a.-Fevil.lane-docker", "x;id.box.lane-docker", "x*.box.lane-docker"):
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
    (root / "sys/fs/cgroup/cpu.max").write_text("800000 100000\n")

    env = fake(tmp_path, sleep='kill "$PPID"') | {"LANE_ROOT": str(root)}
    run = subprocess.run([HERE / "bin/lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    assert run.returncode in (0, -15), run.stderr
    lines = (tmp_path / ".local/state/rex-agent-team/usage.tsv").read_text().splitlines()
    assert len(lines) == 2
    cols = lines[1].split("\t")
    # time, load1, cpus, mem_available_mib, mem_total_mib, swap_used_mib, oom_kills, mem_wait_avg10
    assert cols[2] == "8"
    assert cols[3] == "11384"  # 16384 - 6000 + 1000
    assert cols[4] == "16384"
    assert cols[5] == "128"
    assert cols[6] == "0"  # delta since start (2 - 2)
    assert cols[7] == "0.50"


# --- 6. bin/lane-start MCP relay & GH_TOKEN wiring ---


def test_lane_start_wires_gh_setup_git_and_mcp_relay_without_leaking_mcp_key_to_lane_env(tmp_path):
    """Run lane-start's GitHub auth & MCP relay sections and verify secret hygiene."""
    script = (HERE / "bin/lane-start").read_text()
    assert "gh auth login" in script and "gh auth setup-git" in script
    assert script.index("gh auth login") < script.index("gh auth setup-git") < script.index('$(lane-repo "$dir")')
    # Execute the startup preamble before lane-repo: clears stale image-layer dirs (overlayfs EXDEV)
    # and runs gh auth login with token on stdin (env token cleared) so lane-ready's uv/git fetches authenticate.
    (tmp_path / ".codex/tmp/arg0-linux").mkdir(parents=True)
    (tmp_path / ".codex/tmp/arg0-linux/stale").write_text("x")
    (tmp_path / ".grok/runtime/stale-hash").mkdir(parents=True)
    (tmp_path / ".grok/runtime/stale-hash/server.node").write_text("x")
    preamble_start = script.index("dir=${2:-$PWD}") + len("dir=${2:-$PWD}")
    gh_block = "set -euo pipefail\n" + script[preamble_start:script.index('[[ -d $dir ]] || dir=$(lane-repo "$dir")')]
    gh_env = fake(
        tmp_path,
        gh=f'printf "%s|env=%s%s\\n" "$*" "${{GH_TOKEN-}}" "${{GITHUB_TOKEN-}}" >> {tmp_path}/gh-calls; [[ $* != *"--with-token"* ]] || cat > {tmp_path}/gh-stdin',
    ) | {"GH_TOKEN": "ghp_secret_stdin_only"}
    gh_run = subprocess.run(["bash", "-c", gh_block], env=gh_env, capture_output=True, text=True, timeout=10)
    assert gh_run.returncode == 0, gh_run.stderr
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
    finally:
        subprocess.run(["pkill", "-f", f"lane-mcp-relay https://mcp.example.test/api/mcp {port}"], capture_output=True)
