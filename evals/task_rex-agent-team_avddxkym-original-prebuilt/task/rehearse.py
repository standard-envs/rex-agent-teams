"""Start the isolated Rex opening, probe it as the worker and remove this trial only."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import fnmatch
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
import runpy
import secrets
import subprocess
import tarfile
import time
import tomllib

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"
API = runpy.run_path(str(TASK / "application.py"))

VALID_PLUGIN_SOURCES = ("original", "current")
_PLUGIN_SKIP_PATTERNS = (
    # Credential and private files matching team_task._NEVER_COPIED (case-insensitive).
    ".git",
    ".env",
    ".env.*",
    ".ds_store",
    ".npmrc",
    ".netrc",
    ".pypirc",
    ".aws",
    ".ssh",
    ".gnupg",
    ".kube",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
    "id_ecdsa",
    "id_ecdsa.*",
    "id_dsa",
    "id_dsa.*",
    # Build, cache, and local workspace artifacts.
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "node_modules",
    ".worktrees",
    "evals",
    "lanes.csv",
    "lanes.csv.lock",
    ".playwright-cli",
    "local",
    "*.pyc",
)
_SANDBOX_SAFE_DIRS = ("home", "bin", "etc")
_SANDBOX_SAFE_FILES = ("lane.json", "sandbox.md", "sync/carry-in.sql")
_PROTECTED_TAR_ROOTS = frozenset(
    {
        "",
        ".",
        "opt",
        "etc",
        "home",
        "home/agent",
        "home/agent/.local",
        "home/agent/.local/bin",
    }
)


def _skip_plugin_entry(name):
    lowered = name.lower()
    return any(fnmatch.fnmatchcase(lowered, pattern) for pattern in _PLUGIN_SKIP_PATTERNS)


def resolve_plugin_source(plugin_source=None, plugin_dir=None, default_plugin=None):
    """Resolve `(mode, plugin_path)` for runtime plugin injection (`original` vs `current`)."""
    arg_source = (plugin_source or "").strip().lower()
    arg_dir = str(plugin_dir).strip() if plugin_dir is not None else ""
    if arg_source or arg_dir:
        raw_source = arg_source
        raw_dir = arg_dir
    else:
        raw_source = (
            os.environ.get("REX_PLUGIN_SOURCE")
            or os.environ.get("GYM_PLUGIN_SOURCE")
            or ""
        ).strip().lower()
        raw_dir = (
            os.environ.get("REX_PLUGIN_DIR")
            or os.environ.get("GYM_PLUGIN_DIR")
            or ""
        ).strip()
    if not raw_source:
        mode = "current" if raw_dir else "original"
    elif raw_source in VALID_PLUGIN_SOURCES:
        mode = raw_source
    else:
        raise ValueError(
            f"Invalid plugin source {raw_source!r}; expected one of {VALID_PLUGIN_SOURCES}"
        )

    if mode == "original":
        chosen = Path(default_plugin) if default_plugin is not None else (ENV / "plugin")
        if chosen.is_symlink() or not chosen.is_dir():
            raise ValueError(f"Missing frozen plugin directory: {chosen}")
        return ("original", chosen.resolve())

    if not raw_dir:
        return ("current", None)

    candidate = Path(raw_dir).expanduser()
    if candidate.is_symlink() or not candidate.is_dir():
        raise ValueError(f"Invalid current plugin directory: {raw_dir}")
    resolved = candidate.resolve()
    if not (resolved / "docker-sandbox-environments").is_dir():
        nested = resolved / "plugins" / "rex-agent-team"
        if not nested.is_symlink() and (nested / "docker-sandbox-environments").is_dir():
            resolved = nested.resolve()
        else:
            raise ValueError(
                f"Current plugin directory {resolved} is missing docker-sandbox-environments/"
            )
    return ("current", resolved)


def _ensure_tar_parents(archive, seen_dirs, arcpath, uid, gid):
    parts = arcpath.split("/")[:-1]
    prefix = ""
    for part in parts:
        prefix = f"{prefix}/{part}" if prefix else part
        if prefix in _PROTECTED_TAR_ROOTS or prefix in seen_dirs:
            continue
        info = tarfile.TarInfo(name=prefix)
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        info.uid = uid
        info.gid = gid
        info.uname = ""
        info.gname = ""
        archive.addfile(info)
        seen_dirs.add(prefix)


def _add_tar_file(archive, seen_dirs, src, arcpath, uid, gid, *, force_mode=None):
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"Refusing non-regular plugin entry: {src}")
    _ensure_tar_parents(archive, seen_dirs, arcpath, uid, gid)
    st_mode = src.stat().st_mode
    mode = force_mode if force_mode is not None else (0o755 if (st_mode & 0o111) else 0o644)
    with src.open("rb") as stream:
        info = archive.gettarinfo(fileobj=stream, arcname=arcpath)
        info.mode = mode
        info.uid = uid
        info.gid = gid
        info.uname = ""
        info.gname = ""
        archive.addfile(info, stream)


def _iter_plugin_files(root, *, exclude_top=()):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not _skip_plugin_entry(d)
            and not (rel_dir == Path(".") and d in exclude_top)
        )
        for name in sorted(filenames):
            if _skip_plugin_entry(name):
                continue
            path = Path(dirpath) / name
            if path.is_symlink():
                raise ValueError(f"Refusing symlink inside plugin directory: {path}")
            if path.is_file():
                yield path, path.relative_to(root).as_posix()


def _stream_plugin_tar(lane, plugin_root, agent_uid, agent_gid):
    """Stream plugin and allowlisted sandbox files into a running lane in one tar pass."""
    sandbox = plugin_root / "docker-sandbox-environments"
    if sandbox.is_symlink() or not sandbox.is_dir():
        raise ValueError(f"Missing docker-sandbox-environments/ in {plugin_root}")
    with subprocess.Popen(
        ["docker", "cp", "-", lane + ":/"], stdin=subprocess.PIPE
    ) as cp:
        assert cp.stdin is not None
        with cp.stdin, tarfile.open(fileobj=cp.stdin, mode="w|") as archive:
            seen_dirs = set()
            for src, rel in _iter_plugin_files(
                plugin_root, exclude_top=("docker-sandbox-environments",)
            ):
                _add_tar_file(
                    archive, seen_dirs, src, f"opt/lane/plugin/{rel}", agent_uid, agent_gid
                )
            for name in _SANDBOX_SAFE_DIRS:
                sub = sandbox / name
                if sub.is_symlink():
                    raise ValueError(f"Refusing symlinked sandbox folder: {sub}")
                if not sub.is_dir():
                    continue
                for src, rel in _iter_plugin_files(sub):
                    if name == "home":
                        _add_tar_file(
                            archive, seen_dirs, src, f"home/agent/{rel}", agent_uid, agent_gid
                        )
                    elif name == "bin":
                        _add_tar_file(
                            archive,
                            seen_dirs,
                            src,
                            f"home/agent/.local/bin/{rel}",
                            agent_uid,
                            agent_gid,
                        )
                    elif name == "etc":
                        _add_tar_file(
                            archive, seen_dirs, src, f"etc/{rel}", 0, 0, force_mode=0o644
                        )
            pi_settings = sandbox / "home/.pi/agent/settings.json"
            if pi_settings.is_file() and not pi_settings.is_symlink():
                # seat-proxy reads Pi defaults relative to its installed ~/.local/bin directory.
                _add_tar_file(
                    archive,
                    seen_dirs,
                    pi_settings,
                    "home/agent/.local/home/.pi/agent/settings.json",
                    agent_uid,
                    agent_gid,
                    force_mode=0o644,
                )
            for rel in _SANDBOX_SAFE_FILES:
                src = sandbox / rel
                if src.is_symlink():
                    raise ValueError(f"Refusing symlinked sandbox file: {src}")
                if not src.is_file():
                    continue
                _add_tar_file(
                    archive,
                    seen_dirs,
                    src,
                    f"opt/lane/{Path(rel).name}",
                    agent_uid,
                    agent_gid,
                    force_mode=0o644,
                )
        if cp.wait():
            raise RuntimeError("Failed to inject plugin overlay into lane")


def inject_plugin_overlay(lane, plugin_dir=None, *, plugin_source=None):
    """Install the selected plugin (`original` frozen copy or `current` override/image) at container boot."""
    mode, resolved_dir = resolve_plugin_source(
        plugin_source=plugin_source, plugin_dir=plugin_dir
    )
    if mode == "current" and resolved_dir is None:
        docker(
            "exec",
            "-u",
            "root",
            lane,
            "sh",
            "-ec",
            """
            if [ ! -d /opt/lane/plugin ]; then
                echo "Plugin source 'current' requires --plugin-dir / REX_PLUGIN_DIR when the lane image has no preinstalled /opt/lane/plugin." >&2
                exit 1
            fi
            rm -rf /opt/plugin
            ln -sfn /opt/lane/plugin /opt/plugin
            if [ -f /home/agent/.pi/agent/settings.json ] && [ ! -f /home/agent/.local/home/.pi/agent/settings.json ]; then
                install -d -o agent -g agent /home/agent/.local/home /home/agent/.local/home/.pi /home/agent/.local/home/.pi/agent
                install -o agent -g agent -m 0644 /home/agent/.pi/agent/settings.json /home/agent/.local/home/.pi/agent/settings.json
            fi
            """,
        )
        return {"mode": "current", "source": "image", "plugin_dir": None}

    assert resolved_dir is not None
    ids = (
        docker(
            "exec",
            "-u",
            "root",
            lane,
            "sh",
            "-ec",
            """
            rm -rf /opt/plugin /opt/lane
            mkdir -p /opt/lane/plugin /opt/lane/plugins /home/agent/.local/bin /home/agent/.local/home/.pi/agent
            chown -R agent:agent /opt/lane /home/agent/.local/home
            ln -sfn /opt/lane/plugin /opt/plugin
            rm -rf /home/agent/.agents/skills \
                   /home/agent/.gemini/config/plugins/rex-agent-team \
                   /home/agent/.gemini/config/import_manifest.json \
                   /home/agent/.grok/installed-plugins \
                   /home/agent/.grok/runtime \
                   /home/agent/.codex/tmp
            rm -f /home/agent/.local/bin/lane-* /home/agent/.local/bin/seat-proxy /home/agent/.local/bin/rtk
            printf '%s %s\n' "$(id -u agent)" "$(id -g agent)"
            """,
        )
        .decode()
        .strip()
        .split()
    )
    agent_uid, agent_gid = int(ids[0]), int(ids[1])
    _stream_plugin_tar(lane, resolved_dir, agent_uid, agent_gid)

    plugin_name = "rex-agent-team"
    plugin_meta = resolved_dir / ".claude-plugin" / "plugin.json"
    if plugin_meta.is_file() and not plugin_meta.is_symlink():
        try:
            loaded_name = json.loads(plugin_meta.read_text(encoding="utf-8")).get("name")
            if isinstance(loaded_name, str) and loaded_name.strip():
                plugin_name = loaded_name.strip()
        except (OSError, ValueError):
            pass

    setup_script = """
set -euo pipefail
plugin_name="$1"
export PATH="/home/agent/.local/bin:/home/agent/.grok/bin:$PATH"
mkdir -p "$HOME/.agents/skills"
for s in /opt/lane/plugin/skills/*/SKILL.md /opt/lane/plugin/skills/*/*/SKILL.md \
         /opt/lane/plugins/*/skills/*/SKILL.md /opt/lane/plugins/*/skills/*/*/SKILL.md; do
    [ -e "$s" ] || continue
    ln -s "${s%/SKILL.md}" "$HOME/.agents/skills/" || exit 1
done
if command -v agy >/dev/null 2>&1 && [ -f /opt/lane/plugin/.claude-plugin/plugin.json ]; then
    rm -rf "$HOME/.gemini/config/plugins/$plugin_name"
    agy plugin install /opt/lane/plugin >/dev/null
    rm -f "$HOME/.gemini/config/plugins/$plugin_name/hooks.json"
fi
if command -v grok >/dev/null 2>&1 && [ -f /opt/lane/plugin/.claude-plugin/plugin.json ]; then
    grok plugin install /opt/lane/plugin --trust >/dev/null
    grok_plugin_json="$(grep -Fl "\\"name\\": \\"$plugin_name\\"" "$HOME"/.grok/installed-plugins/*/.claude-plugin/plugin.json 2>/dev/null | head -n 1 || true)"
    if [ -n "$grok_plugin_json" ]; then
        rm -f "$(dirname "$(dirname "$grok_plugin_json")")/hooks/hooks.json"
    fi
fi
if [ -f /opt/lane/plugin/templates/team-run/brief.md ] && [ -f /opt/lane/sandbox.md ]; then
    (
        cd /opt/lane/plugin/templates/team-run
        if ! grep -Fq "This is a temporary sandbox" brief.md; then
            sed -i '/^## The board$/e cat /opt/lane/sandbox.md' brief.md
            grep -Fq "This is a temporary sandbox" brief.md
            grep -q lane-done brief.md
        fi
        if [ -f team.toml ] && command -v lane-review >/dev/null 2>&1; then
            sed -i 's|^# review_command = .*|review_command = "lane-review"|' team.toml
            grep -q '^review_command = "lane-review"' team.toml
        fi
    )
fi
rm -rf "$HOME/.codex/tmp" "$HOME/.grok/runtime"
if command -v lane-versions >/dev/null 2>&1; then
    lane-versions > "$HOME/versions.txt" || true
fi
"""
    docker(
        "exec",
        "-u",
        "agent",
        lane,
        "bash",
        "-c",
        setup_script,
        "--",
        plugin_name,
    )
    return {"mode": mode, "source": "host", "plugin_dir": str(resolved_dir)}


def members(task):
    """The tracker identities and the roster check use the same Harbor task."""
    team = tomllib.loads((task / "task.toml").read_text())["metadata"]["team"]
    return [row["name"] for row in team["members"]]


def restore_history(target, expected):
    """Join Git-sized parts once. Concurrent launches only see a complete pack."""
    if target.exists() or target.is_symlink():
        return
    parts = sorted(target.parent.glob(target.name + ".[0-9][0-9][0-9]"))
    if not parts:
        raise ValueError(f"Missing starting input: {target.name}")
    with tempfile.NamedTemporaryFile(dir=target.parent) as tmp:
        for part in parts:
            if part.is_symlink() or not part.is_file():
                raise ValueError(f"Invalid history part: {part.name}")
            with part.open("rb") as stream:
                shutil.copyfileobj(stream, tmp)
        tmp.seek(0)
        if hashlib.file_digest(tmp, "sha256").hexdigest() != expected:
            raise ValueError(f"Incomplete or changed {target.name} parts")
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            # validate() checks the winning launch's file before using it.
            pass


def validate(root):
    """Check the packaged bytes before creating containers or exposing credentials."""
    paths = []
    seed = root / "initial_state"
    manifest = json.loads((root / "opening.json").read_text())
    required = {
        "board.json",
        "history.pack",
        "initial-state.json",
        "manifest.json",
        "shallow",
    }
    # A capture may also hold a job that ran before the opening, and ticket attachments.
    optional = {
        name
        for name in manifest
        if name in ("prior-job.json", "application.dump") or name.endswith(".bundle")
    }
    if unexpected := required ^ (manifest.keys() - optional):
        raise ValueError(
            f"Unexpected or missing opening inputs: {sorted(unexpected)}"
        )
    if seed.is_symlink() or not seed.is_dir():
        raise ValueError("Missing or linked initial_state directory")
    restore_history(seed / "history.pack", manifest["history.pack"])
    for name, digest in manifest.items():
        path = seed / name
        if (
            Path(name).name != name
            or seed.is_symlink()
            or path.is_symlink()
            or not path.is_file()
        ):
            raise ValueError(f"Missing or linked starting input: {name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                # Compression may differ after a fresh fetch. Only the pinned
                # object inventory can substitute for the original byte digest.
                if name != "history.pack" or not runpy.run_path(
                    str(TASK / "bootstrap.py")
                )["check_pack"](
                    path, json.loads((root / "sources.json").read_text())["objects"]
                ):
                    raise ValueError(f"Changed starting input: {name}")
        paths.append(path)
    release = root / "services" / "release.json"
    if release.parent.is_symlink() or release.is_symlink() or not release.is_file():
        raise ValueError("Missing or linked service release config: release.json")
    paths.append(release)
    return paths


def inject(service, paths):
    """Stream only the verified opening to the stopped sidecar, without a host mount."""
    with subprocess.Popen(
        ["docker", "cp", "-", service + ":/"], stdin=subprocess.PIPE
    ) as cp:
        with cp.stdin, tarfile.open(fileobj=cp.stdin, mode="w|") as archive:
            for path in paths:
                with path.open("rb") as stream:
                    info = archive.gettarinfo(
                        fileobj=stream, arcname="seed/" + path.name
                    )
                    info.mode = 0o444
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    archive.addfile(info, stream)
        if cp.wait():
            raise RuntimeError("Failed to inject opening")


def docker(*args, data=None):
    return subprocess.check_output(["docker", *args], input=data)


def check_worker(lane, service, state, repo, *, live=False):
    """Exercise native clients. This rehearsal never launches models."""

    def worker(*cmd, data=None):
        return docker("exec", "-u", "agent", "-i", lane, *cmd, data=data)

    for name in ("lab.crt", "gym-token"):
        worker(
            "sh",
            "-ec",
            'umask 077; cat >"/tmp/$1"',
            "--",
            name,
            data=docker("exec", service, "cat", "/tmp/" + name),
        )
    if attachment := state.get("attachment"):
        hashes = json.loads((ENV / "opening.json").read_text())
        print(
            worker(
                "python3",
                "-",
                attachment["issue"],
                attachment["id"],
                hashes[attachment["bytes_file"]],
                data=(ENV / "services/attachment.py").read_bytes(),
            )
            .decode()
            .strip()
        )
    worker(
        "bash",
        "-es",
        "--",
        repo,
        "live" if live else "probe",
        data=(ENV / "worker.sh").read_bytes(),
    )
    print("Invalid forge and database credentials rejected inside the isolated lane.")
    roster = worker("cat", "/tmp/roster").decode()
    seats = members(TASK)
    for member in seats:
        if f"  {member}: export " not in roster:
            raise RuntimeError(f"Missing seat in native dry run: {member}")
    # Git and the pulls endpoint can both work with an empty branch catalog.
    # Verify the separate API that branch protection uses before any push.
    pages = json.loads(
        worker(
            "bash",
            "-ec",
            'source /tmp/worker-env; gh api --paginate --slurp "repos/admin/$1/branches"',
            "--",
            repo,
        )
    )
    verify_branches(state, [row for page in pages for row in page])
    observed = json.loads(worker("cat", "/tmp/pulls.json"))
    expected = {(p["number"], p["sha"], state["base_sha"]) for p in state["open_pulls"]}
    if {
        (p["number"], p["head"]["sha"], p["base"]["sha"]) for p in observed
    } != expected:
        raise ValueError("gh readback disagrees with the opening")

    def ref(name):
        return worker("git", "-C", repo, "rev-parse", "--verify", name).decode().strip()

    if ref("HEAD") != state["base_sha"]:
        raise ValueError("Incorrect starting commit")
    for pr in state["open_pulls"]:
        if ref("refs/remotes/origin/" + pr["head"]) != pr["sha"]:
            raise ValueError("Incorrect PR branch")
    print("Rex dry run:", len(seats), "seats. Git:", state["base_sha"])
    for pr in observed:
        result = subprocess.run(
            [
                "docker",
                "exec",
                "-u",
                "agent",
                lane,
                "git",
                "-C",
                repo,
                "merge-tree",
                "--write-tree",
                pr["base"]["sha"],
                pr["head"]["sha"],
            ],
            stdout=subprocess.DEVNULL,
        )
        if result.returncode not in (0, 1) or pr["mergeable"] is not (
            result.returncode == 0
        ):
            raise RuntimeError(f"PR {pr['number']} mergeability differs from Git")
    print("PR mergeability:", {p["number"]: p["mergeable"] for p in observed})
    print("Postgres board and app ports, Temporal and tracker ready. No team started.")


def check_packages(lane, repo):
    """Install the opening's packages as a seat does: Rex gives its terminals none of the image's settings.

    The rehearsal's lane has no network, so this shows whether the image lacks a package. It stops nothing."""
    install = """
        for name in $(compgen -e | grep -E '^(UV|MISE|COREPACK|npm_config)_'); do unset "$name"; done
        source /etc/sandbox-persistent.sh && cd "$1" && lane-ready"""
    done = subprocess.run(["docker", "exec", "-u", "agent", lane, "bash", "-c", install, "--", repo])
    print("WARNING: the image lacks packages of the opening, so its seats install them during the run."
          if done.returncode else "The opening's packages install with no network.", flush=True)


def verify_branches(state, branches):
    """Check that the forge indexes exactly the restored Git branches."""
    expected = {state["base_ref"]: state["base_sha"]}
    expected.update((p["head"], p["sha"]) for p in state["open_pulls"])
    found = {row["name"]: row["commit"]["sha"] for row in branches}
    if len(branches) != len(expected) or found != expected:
        raise ValueError("Forge branch catalog differs from the opening")


def wait_for_services(svc, seconds):
    """Include the local sidecar log on both early exit and stalled setup."""
    deadline = time.monotonic() + seconds
    while subprocess.run(
        ["docker", "exec", svc, "test", "-f", "/tmp/ready"]
    ).returncode:
        alive = docker("inspect", "-f", "{{.State.Running}}", svc).strip() == b"true"
        if not alive or time.monotonic() >= deadline:
            log = docker("logs", svc).decode(errors="replace")
            if not alive:
                raise RuntimeError(f"Services exited before readiness in {svc}\n{log}")
            raise TimeoutError(
                f"Services still starting in {svc} after {seconds}s\n{log}"
            )
        time.sleep(1)


def image_platform(image):
    """What an image was built for, so every container of a trial runs on the same chip."""
    shape = "{{.Os}}/{{.Architecture}}"
    return docker("image", "inspect", "--format", shape, image).decode().strip()


@contextmanager
def opened(prefix, platform, *, plugin_source=None, plugin_dir=None):
    """Own the lane and its sidecar until all probes finish, including on failure."""
    paths = validate(ENV)
    seed = ENV / "initial_state"
    state = json.loads((seed / "initial-state.json").read_text())
    repo = json.loads((seed / "manifest.json").read_text())["work_repo"].split("/")[-1]
    if not repo or repo.startswith((".", "-")):
        raise ValueError("Invalid work repository")
    trial = "rex-" + secrets.token_hex(8)
    print("Trial", trial, flush=True)
    with ExitStack() as cleanup:

        def create(role, *args):
            cid = (
                docker(
                    "create",
                    "--platform",
                    platform,
                    "--pull=never",
                    "--init",
                    "--name",
                    trial + "-" + role,
                    *args,
                )
                .decode()
                .strip()
            )
            cleanup.callback(docker, "rm", "-fv", cid)
            return cid

        lane = create(
            "lane",
            "--network",
            "none",
            "--add-host",
            "forge.test:127.0.0.1",
            "--entrypoint",
            "sleep",
            prefix + ":lane",
            "infinity",
        )
        if (
            docker("inspect", "-f", "{{.HostConfig.NetworkMode}}", lane).strip()
            != b"none"
        ):
            raise RuntimeError("Worker lane must have no external network")
        docker("start", lane)
        inject_plugin_overlay(lane, plugin_dir=plugin_dir, plugin_source=plugin_source)
        svc = create(
            "services",
            "--network",
            "container:" + lane,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "-e",
            "TRIAL_MEMBERS=" + json.dumps(members(TASK)),
            prefix + ":services",
        )
        inject(svc, paths)
        docker("start", svc)
        wait_for_services(svc, API["timeout_seconds"]())
        API["launch"](svc, state["base_sha"], repo)
        check_worker(lane, svc, state, repo)
        check_packages(lane, repo)
        API["wait_for_api"](svc)
        print("Native dispatch and inbox reply verified with shell panes.", flush=True)
        yield lane, svc, state, repo


def verify_isolation(first, second):
    """Write unique markers through the clients and compare both live trials."""
    marker = "isolation_" + secrets.token_hex(8)
    for world, mode in ((first, "write"), (first, "present"), (second, "absent")):
        lane, service, state, repo = world
        issue = json.loads((ENV / "initial_state/board.json").read_text())["issues"][0]["key"]
        docker(
            "exec",
            "-u",
            "agent",
            "-i",
            lane,
            "bash",
            "-es",
            "--",
            repo,
            marker,
            mode,
            data=(ENV / "isolation.sh").read_bytes(),
        )
        docker(
            "exec",
            "-u",
            "agent",
            "-i",
            lane,
            "python3",
            "-",
            "comment",
            issue,
            marker,
            mode,
            data=(ENV / "services/attachment.py").read_bytes(),
        )
        if mode == "write":
            docker(
                "exec",
                service,
                "psql",
                "-h",
                "/tmp/database",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                f"CREATE TABLE {marker} (value integer)",
            )
        else:
            found = docker(
                "exec",
                service,
                "psql",
                "-h",
                "/tmp/database",
                "-Atc",
                f"SELECT to_regclass('{marker}') IS NOT NULL",
            ).strip()
            if found != (b"t" if mode == "present" else b"f"):
                raise RuntimeError("Database isolation failed")
    print("Verified isolated Git, workspace, tracker and application database writes.")


@contextmanager
def trials(prefix, platform, count, *, plugin_source=None, plugin_dir=None):
    """Open independent trials together and clean up even on partial startup failure."""
    with ExitStack() as cleanup:
        # Each thread registers cleanup on its own stack. Join both before unwinding
        # so a failed startup also removes its successfully started peer.
        stacks = [cleanup.enter_context(ExitStack()) for _ in range(count)]
        with ThreadPoolExecutor(max_workers=count) as pool:
            starts = [
                pool.submit(
                    stack.enter_context,
                    opened(
                        prefix,
                        platform,
                        plugin_source=plugin_source,
                        plugin_dir=plugin_dir,
                    ),
                )
                for stack in stacks
            ]
            worlds = [start.result() for start in starts]
        yield worlds


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--platform",
        choices=["linux/amd64", "linux/arm64"],
        help="Defaults to what the images were built for.",
    )
    parser.add_argument("--prefix", default="rex-rehearsal")
    parser.add_argument(
        "--plugin-source",
        choices=VALID_PLUGIN_SOURCES,
        help="Inject the task's original frozen plugin or the current override/image plugin.",
    )
    parser.add_argument(
        "--plugin-dir",
        type=Path,
        help="Host plugin directory to inject at container boot (implies --plugin-source current).",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--ci-logs",
        type=Path,
        help="Keep a worker shell available and watch pushes until Ctrl+C. Write per-commit CI logs here.",
    )
    mode.add_argument(
        "--pair",
        action="store_true",
        help="Mutate one of two fresh trials and check isolation.",
    )
    parser.add_argument(
        "--review-model",
        help="Enable paid Codex Open Code Review and local rollout of published, merged revisions. Requires --ci-logs.",
    )
    parser.add_argument(
        "--review-effort", choices=("low", "medium", "high", "xhigh"), default="medium"
    )
    parser.add_argument(
        "--review-timeout",
        type=int,
        help="OCR model session timeout in seconds, default from the recorded workflow.",
    )
    args = parser.parse_args()
    args.platform = args.platform or image_platform(args.prefix + ":services")
    if args.review_model:
        if not args.ci_logs or (
            args.review_timeout is not None and args.review_timeout <= 0
        ):
            parser.error("Review needs --ci-logs and a positive OCR timeout")
        review = runpy.run_path(str(TASK / "review.py"))
        review["credentials"]()
    if args.ci_logs:
        try:
            with opened(
                args.prefix,
                args.platform,
                plugin_source=args.plugin_source,
                plugin_dir=args.plugin_dir,
            ) as world:
                on_push = (
                    review["reviewer"](
                        world,
                        args.platform,
                        args.review_model,
                        args.review_effort,
                        args.review_timeout,
                    )
                    if args.review_model
                    else None
                )
                runpy.run_path(str(TASK / "ci.py"))["watch"](
                    world, args.platform, args.ci_logs, on_push
                )
        except KeyboardInterrupt:
            print("Stopped CI rehearsal.")
        raise SystemExit(0)
    with trials(
        args.prefix,
        args.platform,
        2 if args.pair else 1,
        plugin_source=args.plugin_source,
        plugin_dir=args.plugin_dir,
    ) as worlds:
        first = worlds[0]
        organization = "Rehearsal " + secrets.token_hex(6)
        organization_id = API["probe"](*first[:2], organization, write=True)
        if args.pair:
            second = worlds[1]
            API["probe"](
                *second[:2], organization, write=False, previous_id=organization_id
            )
            verify_isolation(first, second)
