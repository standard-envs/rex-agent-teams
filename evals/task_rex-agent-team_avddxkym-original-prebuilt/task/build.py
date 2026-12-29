"""Build the native Rex lane and the shared application services from this task.

In `--prebuilt` mode, builds produce two immutable, plugin-free and state-free runtime images:

1. `runtime` (`rex-prebuilt-runtime:<key>`, or `--base-image <ref>` e.g. a published GHCR lane image):
   OS + agent CLIs + runtimes (0 plugin prompts, 0 repo state).
2. `deps` (`rex-prebuilt-deps:<key>`, tagged as `<prefix>:lane`):
   Project lockfile caches (`/opt/prep/*`), keyed only by runtime + lockfiles (0 plugin prompts).
   Plugin and sandbox files (`original` frozen copy or `current` override/image) are injected at
   container boot (~1s, offline) with zero Docker rebuilds.
3. `services` (`rex-prebuilt-services:<key>`, tagged as `<prefix>:services`):
   State-free service twins (excludes runtime-injected `release.json` and `initial_state/`).
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import runpy
import shutil
import subprocess
import tarfile
import tempfile

TASK = Path(__file__).resolve().parent
ENV = TASK / "environment"

BASE_IMAGE_NAME = "docker.io/sbx/shell-image:latest"
BASE_IMAGE_PIN = (
    "docker.io/sbx/shell-image@sha256:5fa1ca4b5bfef64cb4abe0b3629a79003da4e69d66f2f585c55483cb6de37ada"
)
# Ubuntu tar fails with ENOSYS under amd64 emulation during CLI extraction.
TAR_LINE = (
    "COPY --from=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"
    " /bin/tar /usr/local/bin/tar"
)
# Files that packages.dockerfile and lane-ready inspect to install project runtimes and dependencies.
LOCKFILE_NAMES = frozenset(
    {
        "uv.lock",
        "pyproject.toml",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "package.json",
        "package-lock.json",
        "bun.lock",
        "mise.toml",
        ".nvmrc",
        ".node-version",
        ".python-version",
        ".bun-version",
        ".npmrc",
    }
)
PREBUILT_SERVICES_REPO = "rex-prebuilt-services"
PREBUILT_RUNTIME_REPO = "rex-prebuilt-runtime"
PREBUILT_DEPS_REPO = "rex-prebuilt-deps"

_BASE_STAGE_RE = re.compile(
    r"(?m)^(?:ARG\s+BASE_IMAGE=[^\n]+\n)?FROM\s+(?:docker\.io/sbx/shell-image:latest|\$\{BASE_IMAGE\})\s+AS\s+lane$"
)
_OVERLAY_MARKER = "COPY --chown=agent:agent home/ /home/agent/"
_CODEX_INSTALL_MARKER = "RUN curl -fsSL https://chatgpt.com/codex/install.sh"
_LEGACY_PREP_BLOCK_RE = re.compile(
    r"(?ms)^(?:#[^\n]*\n)*RUN\s+sudo\s+install\s+-d\s+-o\s+agent\s+-g\s+agent\s+/opt/prep\b"
    r".*?--mount=type=bind,source=opening,target=/opening.*?"
    r"^RUN\s+env\s*\|\s*grep\s+-E\s+[^\n]*sandbox-persistent\.sh[^\n]*\n"
)
_IMAGE_REF_RE = re.compile(
    r"^(?:[A-Za-z0-9][A-Za-z0-9._-]*(?::[0-9]{1,5})?/)?"
    r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*"
    r"(?::[A-Za-z0-9_][A-Za-z0-9._-]{0,127})?"
    r"(?:@sha256:[a-f0-9]{64})?$"
)
_REGISTRY_PREFIX_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*(?::[0-9]{1,5})?(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*$"
)
_HISTORY_REPO_RE = re.compile(r"^https://[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+$")
_HISTORY_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")


def _validate_history_repository(repo):
    cleaned = (repo or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "@" in cleaned
        or any(ch.isspace() for ch in cleaned)
        or not _HISTORY_REPO_RE.fullmatch(cleaned)
    ):
        raise ValueError(f"Invalid HISTORY_REPOSITORY: {repo!r}")
    return cleaned


def _validate_history_commit(commit):
    cleaned = (commit or "").strip()
    if not _HISTORY_COMMIT_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid HISTORY_COMMIT: {commit!r}")
    return cleaned


def _dockerfile_needs_history(services):
    dockerfile = Path(services) / "Dockerfile"
    if not dockerfile.is_file() or dockerfile.is_symlink():
        return False
    text = dockerfile.read_text(encoding="utf-8", errors="ignore")
    return "HISTORY_REPOSITORY" in text or "HISTORY_COMMIT" in text


def _history_inputs(env, *, required=False):
    """Read and validate full-history build args from `sources.json` and `initial-state.json`."""
    env = Path(env)
    sources_path = env / "sources.json"
    opening_path = env / "initial_state" / "initial-state.json"
    repo = None
    if sources_path.is_file() and not sources_path.is_symlink():
        repo = json.loads(sources_path.read_text(encoding="utf-8")).get("repository")
    commit = None
    if opening_path.is_file() and not opening_path.is_symlink():
        commit = json.loads(opening_path.read_text(encoding="utf-8")).get("base_sha")
    if not repo:
        if required:
            raise ValueError(
                "Missing 'repository' in environment/sources.json required to fetch full Git history."
            )
        return {}
    if not commit:
        if required:
            raise ValueError(
                "Missing 'base_sha' in environment/initial_state/initial-state.json required to fetch full Git history."
            )
        return {}
    return {
        "HISTORY_REPOSITORY": _validate_history_repository(repo),
        "HISTORY_COMMIT": _validate_history_commit(commit),
    }


def _validate_image_ref(ref):
    cleaned = (ref or "").strip()
    if (
        not cleaned
        or cleaned.startswith("-")
        or "://" in cleaned
        or ".." in cleaned
        or any(ch.isspace() for ch in cleaned)
        or not _IMAGE_REF_RE.fullmatch(cleaned)
    ):
        raise ValueError(f"Invalid base image reference: {ref!r}")
    return cleaned


def _validate_registry(prefix):
    cleaned = (prefix or "").strip().rstrip("/")
    if (
        not cleaned
        or cleaned.startswith("-")
        or "://" in cleaned
        or ".." in cleaned
        or any(ch.isspace() for ch in cleaned)
        or not _REGISTRY_PREFIX_RE.fullmatch(cleaned)
    ):
        raise ValueError(f"Invalid registry prefix: {prefix!r}")
    return cleaned


def _hash_entry(digest, label, path):
    digest.update(label.encode("utf-8"))
    digest.update(b"\0")
    if path.is_symlink():
        digest.update(b"L\0")
        digest.update(os.readlink(path).encode("utf-8"))
        digest.update(b"\0")
        return
    digest.update(b"F\0")
    digest.update((path.stat().st_mode & 0o7777).to_bytes(2, "big"))
    digest.update(b"\0")
    with path.open("rb") as stream:
        digest.update(hashlib.file_digest(stream, "sha256").hexdigest().encode("ascii"))
    digest.update(b"\0")


def _hash_tree(digest, root, prefix="", *, exclude_top=(), exclude_rel=()):
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        rel = path.relative_to(root)
        if "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue
        if rel.parts and rel.parts[0] in exclude_top:
            continue
        rel_posix = rel.as_posix()
        if rel_posix in exclude_rel:
            continue
        if path.is_dir() and not path.is_symlink():
            continue
        label = f"{prefix}/{rel_posix}" if prefix else rel_posix
        _hash_entry(digest, label, path)


def _split_lane_recipe(raw_recipe):
    """Split a frozen Rex `lane.dockerfile` into `(runtime_head, overlay_body, check_tail)`.

    Supports all three `lane.dockerfile` generations:
    - Legacy `FROM docker.io/sbx/shell-image:latest AS lane` (with or without inline `/opt/prep` block)
    - Modern PR #188 `ARG BASE_IMAGE=...` / `FROM ${BASE_IMAGE} AS lane` + `FROM lane AS sandbox`
    - Minimal test stubs without a `COPY --chown=agent:agent home/ /home/agent/` boundary.
    """
    matches = list(_BASE_STAGE_RE.finditer(raw_recipe))
    if len(matches) != 1 or raw_recipe.count(_CODEX_INSTALL_MARKER) != 1:
        raise ValueError("Unexpected frozen lane recipe")

    target = "FROM lane AS check"
    before_check, sep, check_body = raw_recipe.partition(target)
    if not sep or target in check_body:
        raise ValueError("Cannot locate the end of the native lane build")
    check_tail = target + check_body

    # Strip any legacy inline opening/prep block so `packages.dockerfile` owns `/opt/prep`.
    cleaned_before = _LEGACY_PREP_BLOCK_RE.sub("", before_check)
    # Guard Rosetta tar cleanup when layered on a natively built base image without /usr/local/bin/tar.
    cleaned_before = cleaned_before.replace(
        "sudo rm /usr/local/bin/tar", "sudo rm -f /usr/local/bin/tar"
    )

    pinned_before = _BASE_STAGE_RE.sub(
        f"FROM {BASE_IMAGE_PIN} AS lane-runtime", cleaned_before, count=1
    )

    if _OVERLAY_MARKER in pinned_before:
        runtime_part, marker, overlay_part = pinned_before.partition(_OVERLAY_MARKER)
        runtime_head = runtime_part.replace(
            _CODEX_INSTALL_MARKER, TAR_LINE + "\n" + _CODEX_INSTALL_MARKER, 1
        )
        overlay_body = marker + overlay_part
    else:
        runtime_head = pinned_before.replace(
            _CODEX_INSTALL_MARKER, TAR_LINE + "\n" + _CODEX_INSTALL_MARKER, 1
        )
        overlay_body = ""
    return runtime_head, overlay_body, check_tail


def services_key(services, platform, *, history_repository=None, history_commit=None):
    """Content key for the state-free services image (excludes runtime-injected release.json)."""
    services = Path(services)
    digest = hashlib.sha256()
    digest.update(b"services-v1\0")
    digest.update(platform.encode("utf-8"))
    digest.update(b"\0")
    _hash_tree(digest, services, exclude_rel=("release.json",))
    if history_repository or history_commit:
        digest.update(b"history-v1\0")
        digest.update(
            (_validate_history_repository(history_repository) if history_repository else "").encode("utf-8")
        )
        digest.update(b"\0")
        digest.update(
            (_validate_history_commit(history_commit) if history_commit else "").encode("ascii")
        )
        digest.update(b"\0")
    return digest.hexdigest()[:16]


def runtime_key(plugin, platform):
    """Content key for the heavy, plugin-independent runtime image (OS + CLIs + toolchains only)."""
    plugin = Path(plugin)
    sandbox = plugin / "docker-sandbox-environments"
    runtime_head, _, _ = _split_lane_recipe((sandbox / "lane.dockerfile").read_text())
    digest = hashlib.sha256()
    digest.update(b"lane-runtime-v1\0")
    digest.update(platform.encode("utf-8"))
    digest.update(b"\0")
    digest.update(BASE_IMAGE_PIN.encode("utf-8"))
    digest.update(b"\0")
    digest.update(TAR_LINE.encode("utf-8"))
    digest.update(b"\0")
    digest.update(runtime_head.encode("utf-8"))
    return digest.hexdigest()[:16]


def _parse_tree(entries):
    """Parse `git ls-tree` records into path -> (mode, object_type, oid)."""
    by_path = {}
    for line in entries:
        meta, sep, path = line.partition("\t")
        if not sep:
            continue
        parts = meta.split()
        if len(parts) < 3:
            continue
        by_path[path] = (parts[0], parts[1], parts[2])
    return by_path


def _resolve_tree_target(by_path, path, read_blob, *, max_hops=16):
    """Resolve a tracked Git symlink (mode 120000) within the same commit tree."""
    seen = set()
    current = path
    for _ in range(max_hops):
        entry = by_path.get(current)
        if entry is None:
            return None
        mode, obj_type, oid = entry
        if mode != "120000" or read_blob is None:
            return (current, mode, obj_type, oid)
        if current in seen or obj_type != "blob":
            return None
        seen.add(current)
        raw = read_blob(oid)
        if raw is None:
            return None
        link = raw.decode("utf-8", errors="surrogateescape")
        if not link or link.startswith("/"):
            return None
        joined = posixpath.normpath(posixpath.join(posixpath.dirname(current), link))
        if joined in (".", "..") or joined.startswith("../"):
            return None
        current = joined
    return None


def lockfile_fingerprint(tree_entries_by_commit, opening_nvmrc=None, *, read_blob=None):
    """Order- and PR-count-independent digest of dependency lockfiles across opening commits."""
    commit_digests = set()
    for entries in tree_entries_by_commit:
        by_path = _parse_tree(entries)
        matched = []
        for path, (mode, _obj_type, oid) in by_path.items():
            if Path(path).name not in LOCKFILE_NAMES:
                continue
            target = _resolve_tree_target(by_path, path, read_blob) if mode == "120000" else None
            matched.append((path, mode, oid, target))
        commit_hash = hashlib.sha256()
        for path, mode, oid, target in sorted(matched):
            commit_hash.update(path.encode("utf-8", errors="surrogateescape"))
            commit_hash.update(b"\0")
            commit_hash.update(mode.encode("ascii"))
            commit_hash.update(b"\0")
            commit_hash.update(oid.encode("ascii"))
            commit_hash.update(b"\0")
            if mode == "120000":
                if target is None:
                    commit_hash.update(b"target:unresolved\0")
                else:
                    t_path, t_mode, _t_type, t_oid = target
                    commit_hash.update(b"target:")
                    commit_hash.update(t_path.encode("utf-8", errors="surrogateescape"))
                    commit_hash.update(b"\0")
                    commit_hash.update(t_mode.encode("ascii"))
                    commit_hash.update(b"\0")
                    commit_hash.update(t_oid.encode("ascii"))
                    commit_hash.update(b"\0")
        commit_digests.add(commit_hash.hexdigest())
    digest = hashlib.sha256()
    digest.update(b"lockfiles-v2\0")
    for item in sorted(commit_digests):
        digest.update(item.encode("ascii"))
        digest.update(b"\0")
    if opening_nvmrc is None:
        digest.update(b"nvmrc:none\0")
    else:
        digest.update(b"nvmrc:some\0")
        digest.update(opening_nvmrc)
    return digest.hexdigest()


def read_lockfile_fingerprint(env):
    """Inspect opening commits from the task's Git pack without checking out any worktree."""
    state = Path(env) / "initial_state"
    opening = json.loads((state / "initial-state.json").read_text())
    commits = [*(pull["sha"] for pull in opening["open_pulls"]), opening["base_sha"]]
    history = sorted(state.glob("history.pack.[0-9][0-9][0-9]")) or [state / "history.pack"]
    git_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    with tempfile.TemporaryDirectory() as repo:
        subprocess.run(
            ["git", "-C", repo, "init", "--bare", "-q"],
            check=True,
            env=git_env,
        )
        index = subprocess.Popen(
            ["git", "-C", repo, "index-pack", "--stdin"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            env=git_env,
        )
        assert index.stdin is not None
        try:
            for part in history:
                with part.open("rb") as stream:
                    shutil.copyfileobj(stream, index.stdin)
        finally:
            index.stdin.close()
        if index.wait():
            raise RuntimeError("Failed to index opening history pack")
        shallow = state / "shallow"
        if shallow.is_file():
            shutil.copyfile(shallow, Path(repo) / "shallow")
        blob_cache = {}

        def read_blob(oid):
            if oid not in blob_cache:
                done = subprocess.run(
                    ["git", "-C", repo, "cat-file", "blob", oid],
                    capture_output=True,
                    env=git_env,
                )
                blob_cache[oid] = done.stdout if done.returncode == 0 else None
            return blob_cache[oid]

        trees = []
        for sha in commits:
            out = subprocess.check_output(
                ["git", "-C", repo, "ls-tree", "-rz", sha],
                encoding="utf-8",
                errors="surrogateescape",
                env=git_env,
            )
            trees.append([entry for entry in out.split("\0") if entry])
        base_tree = _parse_tree(trees[-1])
        resolved_nvmrc = _resolve_tree_target(base_tree, ".nvmrc", read_blob)
        if resolved_nvmrc is not None and resolved_nvmrc[1] != "120000" and resolved_nvmrc[2] == "blob":
            opening_nvmrc = read_blob(resolved_nvmrc[3])
        else:
            opening_nvmrc = None
        return lockfile_fingerprint(trees, opening_nvmrc, read_blob=read_blob)


def _hash_tar_contents(digest, path):
    """Hash tar member paths, modes and contents, ignoring tar/gzip timestamps and owners."""
    try:
        with tarfile.open(path, "r:*") as archive:
            for info in sorted(archive.getmembers(), key=lambda item: item.name):
                digest.update(info.name.encode("utf-8", errors="surrogateescape"))
                digest.update(b"\0")
                digest.update(info.type)
                digest.update(b"\0")
                digest.update((info.mode & 0o7777).to_bytes(2, "big"))
                digest.update(b"\0")
                if info.issym() or info.islnk():
                    digest.update(info.linkname.encode("utf-8", errors="surrogateescape"))
                    digest.update(b"\0")
                elif info.isfile():
                    extracted = archive.extractfile(info)
                    assert extracted is not None
                    with extracted:
                        digest.update(
                            hashlib.file_digest(extracted, "sha256").hexdigest().encode("ascii")
                        )
                    digest.update(b"\0")
    except (tarfile.TarError, OSError):
        _hash_entry(digest, "packages/uv-cache.tgz", path)


def _prep_helper_paths(plugin):
    """Files from `sandbox/bin` needed by `packages.dockerfile` to run `lane-ready`."""
    bindir = Path(plugin) / "docker-sandbox-environments" / "bin"
    helpers = []
    for name in ("lane-ready", "lane-bun-receipt.py"):
        candidate = bindir / name
        if candidate.is_file() and not candidate.is_symlink():
            helpers.append(candidate)
    return helpers


def deps_key(runtime_identity, packages_recipe, lock_digest, packages_dir, platform, *, helper_paths=()):
    """Content key for the plugin-independent lockfile-warmed `deps` image layered over `runtime`."""
    digest = hashlib.sha256()
    digest.update(b"lane-deps-v1\0")
    digest.update(platform.encode("utf-8"))
    digest.update(b"\0")
    digest.update(runtime_identity.encode("utf-8"))
    digest.update(b"\0")
    digest.update(lock_digest.encode("ascii"))
    digest.update(b"\0")
    digest.update(hashlib.sha256(packages_recipe).hexdigest().encode("ascii"))
    digest.update(b"\0")
    for helper in sorted(helper_paths, key=lambda p: p.name):
        _hash_entry(digest, f"prep-bin/{helper.name}", helper)
    if packages_dir is not None:
        packages_path = Path(packages_dir)
        if packages_path.is_dir():
            has_manifest = (packages_path / "uv-packages").is_file()
            for path in sorted(packages_path.glob("uv-*")):
                if not path.is_file():
                    continue
                if path.name == "uv-cache.tgz":
                    digest.update(b"packages/uv-cache.tgz:present\0")
                    if not has_manifest:
                        _hash_tar_contents(digest, path)
                    continue
                _hash_entry(digest, f"packages/{path.name}", path)
    return digest.hexdigest()[:16]


def _inspect_image_id(ref):
    done = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", ref],
        capture_output=True,
        text=True,
    )
    if done.returncode == 0:
        return done.stdout.strip() or None
    return None


def _has_image(tag):
    """Whether Docker already holds this image tag locally."""
    return _inspect_image_id(tag) is not None


def _pinned_digest(ref):
    """Return the immutable `sha256:...` digest from a digest-pinned ref, or None."""
    _, sep, digest = ref.partition("@")
    return digest if sep and digest.startswith("sha256:") else None


def _resolve_base_runtime(base_image, platform, *, cold=False):
    """Ensure `--base-image` is available locally (re-pulling when `cold`) and return `(ref, identity)`."""
    ref = _validate_image_ref(base_image)
    pinned = _pinned_digest(ref)
    img_id = None if cold else _inspect_image_id(ref)
    if not img_id:
        print(f"Pulling prebuilt base image {ref} ({platform})...", flush=True)
        subprocess.run(["docker", "pull", "--platform", platform, ref], check=True)
        img_id = _inspect_image_id(ref)
        if not img_id:
            raise RuntimeError(f"Base image {ref} could not be inspected after pull")
    return ref, f"base:{pinned or img_id}"


def prebuilt_tags(platform, *, base_image=None, runtime_identity=None, cold=False):
    """Content-addressed local Docker tags for services, runtime, and deps (final prebuilt lane)."""
    history = _history_inputs(ENV, required=_dockerfile_needs_history(ENV / "services"))
    svc_key = services_key(
        ENV / "services",
        platform,
        history_repository=history.get("HISTORY_REPOSITORY"),
        history_commit=history.get("HISTORY_COMMIT"),
    )
    if base_image:
        clean_base = _validate_image_ref(base_image)
        if runtime_identity is None:
            pinned = _pinned_digest(clean_base)
            if pinned:
                runtime_identity = f"base:{pinned}"
            else:
                _, runtime_identity = _resolve_base_runtime(clean_base, platform, cold=cold)
        runtime_tag = clean_base
    else:
        rt_key = runtime_key(ENV / "plugin", platform)
        runtime_identity = f"runtime:{rt_key}"
        runtime_tag = f"{PREBUILT_RUNTIME_REPO}:{rt_key}"

    lock_digest = read_lockfile_fingerprint(ENV)
    d_key = deps_key(
        runtime_identity,
        (TASK / "packages.dockerfile").read_bytes(),
        lock_digest,
        ENV / "packages",
        platform,
        helper_paths=_prep_helper_paths(ENV / "plugin"),
    )
    deps_tag = f"{PREBUILT_DEPS_REPO}:{d_key}"
    return {
        "platform": platform,
        "services": f"{PREBUILT_SERVICES_REPO}:{svc_key}",
        "runtime": runtime_tag,
        "lane_base": runtime_tag,
        "deps": deps_tag,
        "lane": deps_tag,
        "base_image": _validate_image_ref(base_image) if base_image else None,
    }


def stage_plugin(task):
    """Publish the frozen plugin copy before building."""
    runpy.run_path(str(task / "stage_plugin.py"))["stage"](task)


def opening_commits(dest, *, include_prep_helpers=True):
    """What the deps layer installs packages from: history, lockfile commits, and `lane-ready`."""
    dest.mkdir(parents=True, exist_ok=True)
    state = ENV / "initial_state"
    history = sorted(state.glob("history.pack.[0-9][0-9][0-9]")) or [state / "history.pack"]
    for path in [*history, state / "shallow", *(ENV / "packages").glob("uv-*")]:
        shutil.copyfile(path, dest / path.name)
    opening = json.loads((state / "initial-state.json").read_text())
    commits = [*(pull["sha"] for pull in opening["open_pulls"]), opening["base_sha"]]
    (dest / "commits").write_text("\n".join(commits) + "\n")
    if include_prep_helpers:
        helpers = _prep_helper_paths(ENV / "plugin")
        if helpers:
            bindir = dest / "bin"
            bindir.mkdir(exist_ok=True)
            for helper in helpers:
                target = bindir / helper.name
                shutil.copy2(helper, target)


def _stage_overlay_files(dest):
    """Copy sandbox config and frozen plugin files into a Docker build context."""
    plugin = ENV / "plugin"
    sandbox = plugin / "docker-sandbox-environments"
    for name in ("home", "bin", "etc"):
        shutil.copytree(sandbox / name, dest / name)
    # A private archive can be extracted with umask 077. Docker installs these
    # public settings as root, while every Codex process runs as the lane user.
    codex = dest / "etc/codex"
    codex.chmod(0o755)
    (codex / "config.toml").chmod(0o644)
    for name in ("lane.json", "sandbox.md", "check", "sync/carry-in.sql"):
        shutil.copy2(sandbox / name, dest)
    shutil.copytree(
        plugin,
        dest / "plugin",
        ignore=shutil.ignore_patterns("docker-sandbox-environments"),
    )
    (dest / "plugins").mkdir()


def _render_overlay_steps(overlay_body, *, clean_existing=True):
    """Render thin plugin/sandbox overlay Dockerfile instructions."""
    settings = "home/.pi/agent/settings.json"
    pi_copy = f"COPY --chown=agent:agent {settings} /home/agent/.local/{settings}\n"
    if not overlay_body.strip():
        return pi_copy
    prefix = ""
    if clean_existing:
        prefix = (
            "USER agent\n"
            "RUN sudo install -d -o agent -g agent /opt/lane \\\n"
            ' && rm -rf /opt/lane/plugin /opt/lane/plugins "$HOME/.agents/skills" \\\n'
            '    "$HOME/.gemini/config/plugins/rex-agent-team" "$HOME/.gemini/config/import_manifest.json" \\\n'
            '    "$HOME/.grok/installed-plugins" "$HOME/.grok/runtime" "$HOME/.codex/tmp"\n'
        )
    cleanup = 'RUN rm -rf "$HOME/.codex/tmp" "$HOME/.grok/runtime"\n'
    return prefix + overlay_body.rstrip("\n") + "\n" + pi_copy + cleanup


def runtime_context(dest):
    """Context for building only the heavy, plugin-independent `lane-runtime` stage."""
    sandbox = ENV / "plugin" / "docker-sandbox-environments"
    runtime_head, _, _ = _split_lane_recipe((sandbox / "lane.dockerfile").read_text())
    (dest / "lane.dockerfile").write_text(runtime_head.rstrip("\n") + "\n")


def packages_context(dest, runtime_image):
    """Context for layering project lockfile caches (`deps`) onto a runtime/base image."""
    opening_commits(dest / "opening", include_prep_helpers=True)
    packages = (TASK / "packages.dockerfile").read_text().rstrip("\n") + "\n"
    (dest / "packages.dockerfile").write_text(f"FROM {runtime_image} AS deps\n" + packages)


def overlay_context(dest, deps_image):
    """Thin (~3s) context applying sandbox config + frozen plugin on top of a cached `deps` image."""
    _stage_overlay_files(dest)
    sandbox = ENV / "plugin" / "docker-sandbox-environments"
    _, overlay_body, _ = _split_lane_recipe((sandbox / "lane.dockerfile").read_text())
    body = _render_overlay_steps(overlay_body, clean_existing=True)
    (dest / "overlay.dockerfile").write_text(f"FROM {deps_image} AS lane\n" + body)


def lane_context(dest, *, include_opening=True):
    """Combined lane build context (used for non-prebuilt builds and inspection)."""
    if not include_opening:
        runtime_context(dest)
        return
    _stage_overlay_files(dest)
    sandbox = ENV / "plugin" / "docker-sandbox-environments"
    runtime_head, overlay_body, check_tail = _split_lane_recipe(
        (sandbox / "lane.dockerfile").read_text()
    )
    opening_commits(dest / "opening", include_prep_helpers=True)
    packages = (TASK / "packages.dockerfile").read_text().rstrip("\n") + "\n"
    overlay = _render_overlay_steps(overlay_body, clean_existing=False)
    recipe = (
        runtime_head.rstrip("\n")
        + "\nFROM lane-runtime AS deps\n"
        + packages
        + "FROM deps AS lane\n"
        + overlay
        + check_tail
    )
    (dest / "lane.dockerfile").write_text(recipe)


def verify_dependencies(services):
    """Refuse incomplete application packs before Docker builds either image."""
    lockfile = services / "api-lock.json"
    if services.parent.is_symlink() or services.is_symlink() or lockfile.is_symlink():
        raise ValueError("Refusing linked service inputs")
    lock = json.loads(lockfile.read_text())
    for key, name in [
        ("harbor", "harbor.tar.gz"),
        ("requirements", "api.txt"),
        ("ocr", "ocr.tar.gz"),
    ]:
        file = services / name
        if (
            file.is_symlink()
            or not file.is_file()
            or hashlib.sha256(file.read_bytes()).hexdigest() != lock[key]
        ):
            raise ValueError(
                f"Missing or changed {name}. Use the populated rehearsal archive."
            )


def engine_platform():
    """The chip Docker runs on. Building for another one emulates it, and some system calls then fail."""
    version = ["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}"]
    return subprocess.check_output(version, text=True).strip()


def _try_pull_cached(local_tag, registry, platform):
    """Attempt to pull `<registry>/<local_tag>` and tag it locally. Returns True on hit."""
    if not registry:
        return False
    remote = f"{registry}/{local_tag}"
    done = subprocess.run(
        ["docker", "pull", "--platform", platform, remote],
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        reason = (done.stderr or done.stdout or f"exit {done.returncode}").strip().splitlines()[-1]
        print(f"Prebuilt pull miss for {remote}: {reason}", flush=True)
        return False
    subprocess.run(["docker", "tag", remote, local_tag], check=True)
    print(f"Pulled prebuilt image {remote} -> {local_tag}", flush=True)
    return True


def _push_cached(local_tag, registry):
    """Push a newly built content-addressed layer to `<registry>/<local_tag>`."""
    if not registry:
        raise ValueError("--push-prebuilt requires --registry.")
    remote = f"{registry}/{local_tag}"
    subprocess.run(["docker", "tag", local_tag, remote], check=True)
    subprocess.run(["docker", "push", remote], check=True)
    print(f"Pushed prebuilt image {remote}", flush=True)


def build(
    platform,
    prefix,
    cold,
    *,
    prebuilt=False,
    base_image=None,
    registry=None,
    push_prebuilt=False,
):
    """Only send build inputs to Docker. Never include trial data or grading files."""
    clean_registry = _validate_registry(registry) if registry else None
    if push_prebuilt and not clean_registry:
        raise ValueError(
            "--push-prebuilt requires --registry (or REX_PREBUILT_REGISTRY / GYM_PREBUILT_REGISTRY)."
        )
    stage_plugin(TASK)
    verify_dependencies(ENV / "services")
    history = _history_inputs(ENV, required=_dockerfile_needs_history(ENV / "services"))
    history_args = [f"--build-arg={name}={value}" for name, value in history.items()]
    cmd = ["docker", "build", "--platform", platform]
    if cold:
        cmd.extend(["--no-cache", "--pull"])
    if not prebuilt:
        subprocess.run(
            [*cmd, *history_args, "-t", prefix + ":services", str(ENV / "services")], check=True
        )
        with tempfile.TemporaryDirectory() as tmp:
            lane_context(Path(tmp), include_opening=True)
            subprocess.run(
                [
                    *cmd,
                    "-t",
                    prefix + ":lane",
                    "--target",
                    "lane",
                    "-f",
                    str(Path(tmp) / "lane.dockerfile"),
                    tmp,
                ],
                check=True,
            )
        return

    resolved_base_ref = None
    resolved_runtime_id = None
    base_resolved = False
    if base_image:
        clean_base = _validate_image_ref(base_image)
        pinned = _pinned_digest(clean_base)
        if pinned and not cold:
            resolved_base_ref = clean_base
            resolved_runtime_id = f"base:{pinned}"
        else:
            resolved_base_ref, resolved_runtime_id = _resolve_base_runtime(
                clean_base, platform, cold=cold
            )
            base_resolved = True
        print(f"Using prebuilt base runtime {resolved_base_ref} ({resolved_runtime_id})", flush=True)

    tags = prebuilt_tags(
        platform,
        base_image=resolved_base_ref,
        runtime_identity=resolved_runtime_id,
    )
    svc_tag = tags["services"]
    rt_tag = tags["runtime"]
    deps_tag = tags["deps"]

    # 1. Services layer (state-free, excludes release.json).
    svc_pulled = False
    if not cold and _has_image(svc_tag):
        print(f"Reusing prebuilt services image {svc_tag}", flush=True)
        subprocess.run(["docker", "tag", svc_tag, prefix + ":services"], check=True)
    elif not cold and _try_pull_cached(svc_tag, clean_registry, platform):
        svc_pulled = True
        subprocess.run(["docker", "tag", svc_tag, prefix + ":services"], check=True)
    else:
        subprocess.run(
            [*cmd, *history_args, "-t", svc_tag, "-t", prefix + ":services", str(ENV / "services")],
            check=True,
        )
    if push_prebuilt and not svc_pulled:
        _push_cached(svc_tag, clean_registry)

    # 2. Deps layer (lockfile-keyed, plugin-free; serves directly as `<prefix>:lane`).
    #    Plugin and sandbox files are injected at container boot (`original` or `current`).
    deps_pulled = False
    if not cold and _has_image(deps_tag):
        print(f"Reusing prebuilt lane/deps image {deps_tag}", flush=True)
        subprocess.run(["docker", "tag", deps_tag, prefix + ":lane"], check=True)
    elif not cold and _try_pull_cached(deps_tag, clean_registry, platform):
        deps_pulled = True
        subprocess.run(["docker", "tag", deps_tag, prefix + ":lane"], check=True)
    else:
        # 2a. Runtime layer (only built when no --base-image was supplied).
        if not resolved_base_ref:
            rt_pulled = False
            if not cold and _has_image(rt_tag):
                print(f"Reusing prebuilt runtime image {rt_tag}", flush=True)
            elif not cold and _try_pull_cached(rt_tag, clean_registry, platform):
                rt_pulled = True
            else:
                with tempfile.TemporaryDirectory() as tmp:
                    runtime_context(Path(tmp))
                    subprocess.run(
                        [
                            *cmd,
                            "-t",
                            rt_tag,
                            "--target",
                            "lane-runtime",
                            "-f",
                            str(Path(tmp) / "lane.dockerfile"),
                            tmp,
                        ],
                        check=True,
                    )
            if push_prebuilt and not rt_pulled:
                _push_cached(rt_tag, clean_registry)
        elif not base_resolved:
            _resolve_base_runtime(resolved_base_ref, platform, cold=cold)

        # 2b. Layer packages.dockerfile onto runtime/base image (never pass --pull for local tags).
        deps_cmd = ["docker", "build", "--platform", platform]
        if cold:
            deps_cmd.append("--no-cache")
        with tempfile.TemporaryDirectory() as tmp:
            packages_context(Path(tmp), rt_tag)
            subprocess.run(
                [
                    *deps_cmd,
                    "-t",
                    deps_tag,
                    "-t",
                    prefix + ":lane",
                    "--target",
                    "deps",
                    "-f",
                    str(Path(tmp) / "packages.dockerfile"),
                    tmp,
                ],
                check=True,
            )
    if push_prebuilt and not deps_pulled:
        _push_cached(deps_tag, clean_registry)


def _env_prebuilt():
    return os.environ.get("REX_PREBUILT") == "1" or os.environ.get("GYM_PREBUILT") == "1"


def _env_base_image():
    return (
        os.environ.get("REX_BASE_IMAGE")
        or os.environ.get("GYM_PREBUILT_BASE_IMAGE")
        or ""
    ).strip() or None


def _env_registry():
    return (
        os.environ.get("REX_PREBUILT_REGISTRY")
        or os.environ.get("GYM_PREBUILT_REGISTRY")
        or ""
    ).strip() or None


def _env_push():
    return os.environ.get("REX_PREBUILT_PUSH") == "1" or os.environ.get("GYM_PREBUILT_PUSH") == "1"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--platform",
        choices=["linux/amd64", "linux/arm64"],
        help="Defaults to the chip Docker runs on.",
    )
    parser.add_argument("--prefix", default="rex-rehearsal")
    parser.add_argument(
        "--cold",
        action="store_true",
        help="Rebuild every step and check base images against the registry.",
    )
    parser.add_argument(
        "--prebuilt",
        action="store_true",
        default=_env_prebuilt(),
        help="Reuse and populate content-addressed prebuilt layers (or set REX_PREBUILT=1 / GYM_PREBUILT=1).",
    )
    parser.add_argument(
        "--base-image",
        default=_env_base_image(),
        help="Prebuilt runtime base image (e.g. ghcr.io/standard-envs/rex-agent-teams:latest) to skip CLI installs.",
    )
    parser.add_argument(
        "--registry",
        default=_env_registry(),
        help="Optional OCI registry prefix to pull/push content-addressed prebuilt layers.",
    )
    parser.add_argument(
        "--push-prebuilt",
        action="store_true",
        default=_env_push(),
        help="Push newly built prebuilt layers to --registry (requires --prebuilt and --registry).",
    )
    parser.add_argument(
        "--print-keys",
        action="store_true",
        help="Print the content-addressed prebuilt image tags as JSON and exit.",
    )
    args = parser.parse_args()
    platform = args.platform or engine_platform()
    if args.print_keys:
        print(
            json.dumps(
                prebuilt_tags(platform, base_image=args.base_image, cold=args.cold),
                indent=2,
                sort_keys=True,
            )
        )
    else:
        build(
            platform,
            args.prefix,
            args.cold,
            prebuilt=bool(args.prebuilt or args.base_image or args.registry or args.push_prebuilt),
            base_image=args.base_image,
            registry=args.registry,
            push_prebuilt=args.push_prebuilt,
        )
