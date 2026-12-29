"""Run one team eval. Read only the declared settings and never execute an env file."""
try:
    import fcntl
except ImportError:
    fcntl = None
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

JUDGE_ROUTES = {
    "claude-code": {
        "ANTHROPIC_BASE_URL": "${TEAM_MODEL_UPSTREAM}",
        "ANTHROPIC_AUTH_TOKEN": "${TEAM_MODEL_UPSTREAM_KEY}",
        "ANTHROPIC_API_KEY": "",
        "CLAUDE_CODE_OAUTH_TOKEN": ""
    },
    "agy": {
        "GOOGLE_GEMINI_BASE_URL": "${TEAM_MODEL_UPSTREAM}",
        "GEMINI_API_KEY": "${TEAM_MODEL_UPSTREAM_KEY}",
        "AGY_AUTH_JSON": "",
        "AGY_AUTH_JSON_PATH": ""
    }
}
SNAPSHOT = None
HERE = Path(__file__).resolve().parent
# A team whose services come with its task runs through the task's own Harbor adapter, on this
# machine. Only the host sets this, when it installed those services: a file in the task proves
# nothing, since whoever wrote the task could have written it.
# It holds the gym's launch settings: the adapter, what builds its images, and their variables.
OWN_SERVICES = {'adapter': 'runner/tts_services.py', 'setup': 'bootstrap.py', 'build': 'build.py', 'images': {'services': 'REX_SERVICES_IMAGE', 'lane': 'REX_LANE_IMAGE'}, 'preflight': 'REX_PREFLIGHT', 'evidence': {'archive': 'tmp/rex_final.tar.gz', 'restore': 'tests/restore.py', 'holds': 'native/state'}, 'needs_proxy': "This team's code review"}
DOCKER_FIELDS = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")
FIELDS = {
    "TEAM_MODEL_OVERRIDE", "TEAM_MODEL_REPLACEMENTS",
    "TEAM_HARNESS_GIT_URL", "HARBOR_GIT_URL", "LANE_PROXY_ENV_FILE", "LANE_PROXY", "LANE_PROXY_KEY", "TEAM_MODEL_UPSTREAM",
    "TEAM_MODEL_UPSTREAM_KEY", "TEAM_MODEL_UPSTREAM_AUTH", "REWARDKIT_JUDGE",
    "REWARDKIT_MODEL", "CODEX_MODEL_EFFORT", "CLAUDE_CODE_MODEL_EFFORT", "AGY_MODEL_EFFORT",
    "REWARDKIT_JUDGE_EFFORT", "REWARDKIT_REASONING_EFFORT",
    "REX_PREBUILT", "REX_LANE_IMAGE", "REX_SERVICES_IMAGE",
    "REX_BASE_IMAGE", "REX_PREBUILT_REGISTRY", "REX_PREBUILT_PUSH",
    "REX_PLUGIN_SOURCE", "REX_PLUGIN_DIR",
    "GYM_PREBUILT", "GYM_PREBUILT_BASE_IMAGE", "GYM_PREBUILT_REGISTRY", "GYM_PREBUILT_PUSH",
    "GYM_PLUGIN_SOURCE", "GYM_PLUGIN_DIR",
}
_IMAGE_REF_RE = re.compile(
    r"^(?:[A-Za-z0-9][A-Za-z0-9._-]*(?::[0-9]{1,5})?/)?"
    r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*"
    r"(?::[A-Za-z0-9_][A-Za-z0-9._-]{0,127})?"
    r"(?:@sha256:[a-f0-9]{64})?$"
)
_REGISTRY_PREFIX_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*(?::[0-9]{1,5})?(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*$"
)


# Only opt in through the task file. An unrelated login in the parent shell
# must never silently change which account pays for an agent.
# Each tuple declares the URL setting, default root and supported login types.
PROVIDERS = {
    "claude": ("ANTHROPIC_BASE_URL", "https://api.anthropic.com",
               {"ANTHROPIC_API_KEY": "provider", "CLAUDE_CODE_OAUTH_TOKEN": "oauth",
                "ANTHROPIC_AUTH_TOKEN": "oauth"}),
    "codex": ("OPENAI_BASE_URL", "https://api.openai.com", {"OPENAI_API_KEY": "provider"}),
    "gemini": ("GOOGLE_GEMINI_BASE_URL", "https://generativelanguage.googleapis.com",
               {"GEMINI_API_KEY": "provider"}),
}
ALIASES = {"claude-code": "claude", "agy": "gemini"}
SE_ROOT = "https://gateway.standardenvs.com"
TEAM_FIELDS = {field for url, _, logins in PROVIDERS.values() for field in (url, *logins)}


def team_field(name):
    return name in TEAM_FIELDS or name == "SE_API_KEY" or name.startswith(("SE_SAVED_KEY_", "TEAM_SEAT_"))


def settings(path):
    values = {}
    own_images_vars = set(((OWN_SERVICES or {}).get("images") or {}).values())
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        name = name.strip()
        if sep and (name in FIELDS or name in own_images_vars or team_field(name)
                    or re.fullmatch(r"JUDGE_ENV_[A-Za-z_][A-Za-z0-9_]*", name)):
            value = value.strip()
            if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
                value = value[1:-1]
            if value:
                values[name] = value
    return values


def base_env():
    # Only pass settings needed for Git, network access and local tool discovery.
    names = {
        "HOME", "PATH", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL",
        "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "no_proxy",
    }
    return {k: os.environ[k] for k in names if k in os.environ}


def installer_env():
    names = {"SSH_AUTH_SOCK", "GIT_ASKPASS", "GIT_TERMINAL_PROMPT", "GH_CONFIG_DIR", "GH_TOKEN", "GITHUB_TOKEN"}
    return {**base_env(), **{k: v for k, v in os.environ.items()
                             if k in names or k.startswith("GIT_CONFIG_")}}


def harbor_env(judge):
    names = {
        "TEAM_MODEL_UPSTREAM", "TEAM_MODEL_UPSTREAM_KEY", "TEAM_MODEL_UPSTREAM_AUTH",
        "REWARDKIT_JUDGE", "REWARDKIT_MODEL", "REWARDKIT_JUDGE_EFFORT", "REWARDKIT_REASONING_EFFORT",
        "CLAUDE_CODE_MODEL_EFFORT", "AGY_MODEL_EFFORT", "CODEX_MODEL_EFFORT",
        "TEAM_MODEL_OVERRIDE", "TEAM_MODEL_REPLACEMENTS",
        "REX_PLUGIN_SOURCE", "REX_PLUGIN_DIR", "GYM_PLUGIN_SOURCE", "GYM_PLUGIN_DIR",
        *DOCKER_FIELDS,
    }
    # The normalized verifier expands each provider variable it can see.
    provider = judge.split("/", 1)[0]
    names.update({
        "codex": ("CODEX_AUTH_JSON", "CODEX_AUTH_JSON_B64", "OPENAI_API_KEY"),
        "openai": ("OPENAI_API_KEY",), "openrouter": ("OPENROUTER_API_KEY",),
        "anthropic": ("ANTHROPIC_API_KEY",), "gemini": ("GEMINI_API_KEY",),
    }.get(provider, ()))
    env = {**base_env(), **{k: os.environ[k] for k in names if k in os.environ}}
    # Harbor also tries .env.local in the caller's directory.
    env["PYTHON_DOTENV_DISABLED"] = "1"
    if SNAPSHOT:
        root, expected, task_digest = SNAPSHOT
        if Path(root).is_symlink() or not Path(root).is_dir() or task_digest(Path(root)) != expected:
            sys.exit("Team Harness snapshot changed. Restore it with Eval Setup before running.")
        env.update(PYTHONPATH=root, PYTHONDONTWRITEBYTECODE="1")
    return env


def workspace_sources(workspace):
    """Reuse private source URLs from the configured interpreter, never an ambient Harbor."""
    root = Path(workspace).expanduser().resolve()
    config = root / "config.json"
    saved = json.loads(config.read_text()) if config.is_file() else {}
    python = Path(saved.get("eval_harbor_python") or root / "eval-env/bin/python")
    if not python.is_file():
        return {}
    installed = subprocess.check_output(
        ["uv", "pip", "freeze", "--python", str(python), "--no-config"], text=True, env=installer_env(),
    )
    sources = {}
    for name, key in (("team-harness", "TEAM_HARNESS_GIT_URL"), ("harbor", "HARBOR_GIT_URL")):
        match = re.search(rf"^{name} @ git\+(https://[^@\s]+)@[a-f0-9]{{40}}$", installed, re.M)
        if match:
            sources[key] = match[1]
    return sources


def _verify_vendored_runtime(pin, lock, lines):
    """Verify `task/wheels.json` and local wheel digests for an offline/site vendored runtime."""
    wheels_path = HERE / "task" / "wheels.json"
    if wheels_path.is_symlink() or not wheels_path.is_file():
        sys.exit("Missing task/wheels.json for vendored runtime.")
    wheels_bytes = wheels_path.read_bytes()
    lock_bytes = lock.read_bytes()
    expected = "vendored:" + hashlib.sha256(wheels_bytes + lock_bytes).hexdigest()
    if pin != expected:
        sys.exit("The launcher, task/wheels.json, and requirements.lock do not match.")
    try:
        records = json.loads(wheels_bytes)
    except ValueError:
        sys.exit("Invalid task/wheels.json.")
    if not isinstance(records, dict) or not records:
        sys.exit("Invalid task/wheels.json.")
    task_root = (HERE / "task").resolve()
    for rel_name, record in records.items():
        if (
            not isinstance(rel_name, str)
            or not isinstance(record, dict)
            or not isinstance(record.get("sha256"), str)
        ):
            sys.exit(f"Invalid wheel entry in task/wheels.json: {rel_name}")
        rel = Path(rel_name)
        if rel.is_absolute() or ".." in rel.parts or not rel.parts:
            sys.exit(f"Invalid wheel path in task/wheels.json: {rel_name}")
        cur = HERE / "task"
        for part in rel.parts:
            cur = cur / part
            if cur.is_symlink():
                sys.exit(f"Refusing linked wheel: {rel_name}")
        if (
            not cur.is_file()
            or not cur.resolve().is_relative_to(task_root)
            or hashlib.sha256(cur.read_bytes()).hexdigest() != record["sha256"]
        ):
            sys.exit(f"Missing or changed wheel: {rel_name}")
    if any(
        line.strip().startswith(("harbor @ git+", "harbor-rewardkit @ git+", "team-harness @ git+"))
        for line in lines
    ):
        sys.exit("Vendored requirements.lock must not reference private git URLs.")


def runtime(pin, path):
    # Private launchers use the exact interpreter selected during generation.
    if pin == "local":
        return sys.executable, [sys.executable, "-sP", "-c", "from harbor.cli.main import app; app()"]
    if not shutil.which("uv"):
        sys.exit("Install uv, then run ./start.sh --setup again.")
    lock = HERE / "requirements.lock"
    # Pin only Harbor's virtual environment. Leave the caller's Python selection alone.
    lines = lock.read_text().splitlines()
    version = lines[0].removeprefix("# Python ")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit("Expected a Python release in the requirements.lock header.")
    vendored = pin.startswith("vendored:")
    if vendored:
        _verify_vendored_runtime(pin, lock, lines)
        env = base_env()
    else:
        if f"team-harness @ git+${{TEAM_HARNESS_GIT_URL}}@{pin}" not in lines:
            sys.exit("The launcher and requirements.lock specify different Team Harness versions.")
        values = settings(path) if path.is_file() else {}
        keys = ("TEAM_HARNESS_GIT_URL", "HARBOR_GIT_URL")
        sources = {k: os.environ.get(k) or values.get(k) for k in keys}
        workspace = os.environ.get("TRACE_TO_SKILL_WORKSPACE")
        if workspace and not all(sources.values()):
            saved = workspace_sources(workspace)
            sources = {k: v or saved.get(k) for k, v in sources.items()}
        for name, url in sources.items():
            if not url or not re.fullmatch(r"https://[\w.-]+/[\w./-]+", url):
                sys.exit(f"Set {name} to the credential-free HTTPS clone URL in .env. See README.md.")
        env = installer_env()
        env.update(sources)

    # uv syncs only the launcher's own environment. Model credentials stay out of setup.
    root = HERE / ".eval-venv"
    if root.is_symlink():
        sys.exit("Expected .eval-venv to be a local directory.")
    bindir = root / "bin"
    python = bindir / "python"
    os.environ.pop("PYTHONPATH", None)
    os.environ.pop("PYTHONHOME", None)

    def _sync():
        if not python.is_file():
            subprocess.run(["uv", "venv", "--python", version, str(root), "--no-config"],
                           check=True, env=env)
        elif subprocess.check_output([python, "-I", "-c", "import platform; print(platform.python_version())"],
                                     text=True, env=env).strip() != version:
            sys.exit(f"Recreate .eval-venv with Python {version}. See README.md.")
        subprocess.run(["uv", "pip", "sync", "--python", str(python), "--strict", "--no-config", str(lock)],
                       check=True, cwd=HERE, env=env)

    lock_file = HERE / ".eval-venv.lock"
    if fcntl is not None:
        if lock_file.is_symlink():
            sys.exit("Refusing linked .eval-venv.lock.")
        flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_file, flags, 0o600)
        with os.fdopen(fd, "a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            _sync()
    else:
        _sync()
    return str(python), [str(bindir / "harbor")]


def proxy_pair(values):
    # Never combine an inherited key with a different host from a file.
    for source in (os.environ, values):
        for prefix in ("TEAM_MODEL_UPSTREAM", "LANE_PROXY"):
            if source.get(prefix) and source.get(prefix + "_KEY"):
                return source[prefix].rstrip("/"), source[prefix + "_KEY"]
    path = os.environ.get("LANE_PROXY_ENV_FILE") or values.get("LANE_PROXY_ENV_FILE")
    if path:
        try:
            lane = settings(HERE / Path(path).expanduser())
        except (OSError, ValueError):
            sys.exit("Cannot read LANE_PROXY_ENV_FILE. Check its path and permissions.")
        return lane.get("LANE_PROXY", "").rstrip("/"), lane.get("LANE_PROXY_KEY", "")
    return "", ""


def check_endpoint(url):
    try:
        endpoint = urlsplit(url)
        _ = endpoint.port
    except ValueError:
        sys.exit("Invalid proxy URL or port.")
    if url and (endpoint.scheme not in ("http", "https") or not endpoint.hostname
                or endpoint.username is not None or endpoint.query or endpoint.fragment):
        sys.exit("Set the proxy root URL without credentials, query parameters or a fragment.")
    host = (endpoint.hostname or "").rstrip(".")
    try:
        address = ipaddress.ip_address(host)
        local = (getattr(address, "ipv4_mapped", None) or address).is_loopback
    except ValueError:
        local = host == "localhost" or host.endswith(".localhost")
    if local:
        sys.exit("Set an HTTPS proxy reachable from Docker. Loopback addresses point inside each container.")
    if endpoint.scheme == "http":
        sys.exit("Use HTTPS for remote CLI API proxies.")
    return endpoint


def checked_route(cli, base, key, auth):
    check_endpoint(base)
    if key.startswith("ge-sk-") or urlsplit(base).hostname.rstrip(".") == "gateway.standardenvs.com":
        if (cli in ("gemini", "script") or (cli == "claude" and auth != "oauth")
                or not re.fullmatch(re.escape(SE_ROOT) + "/k/[a-z0-9_]+", base)):
            sys.exit(f"Use the SE saved-key URL and matching login for {cli}.")
    return {"base": base, "key": key, "auth": auth}


def provider_route(cli, settings, matched, *, overridden):
    """Resolve one CLI's defaults. Only a saved name can select the shared SE key."""
    saved = "SE_SAVED_KEY_" + re.sub("[^A-Z0-9]", "_", cli.upper())
    url_field, default, logins = PROVIDERS.get(cli, ("", "", {}))
    choices = [field for field in (*logins, saved) if field in settings]
    # Recognize shadowed defaults but only validate them for seats that use them.
    matched.update(choices)
    matched.add(url_field)
    if saved in choices:
        matched.add("SE_API_KEY")
    if overridden:
        return None
    url = settings.get(url_field, "").rstrip("/")
    if not choices and url_field not in settings:
        return None
    if len(choices) != 1:
        sys.exit(f"Choose just one API key or CLI token for {cli}, paired with its endpoint.")
    field = choices[0]
    if field == saved:
        if cli in ("gemini", "script") or url_field in settings:
            sys.exit(f"Use a compatible native endpoint for {cli} instead of a saved SE route.")
        name = settings[field]
        if not re.fullmatch("[a-z0-9_]+", name) or "SE_API_KEY" not in settings:
            sys.exit(f"Set SE_API_KEY and a valid saved credential name for {cli}.")
        return {"base": f"{SE_ROOT}/k/{name}", "key": settings["SE_API_KEY"], "auth": "oauth"}
    if field == "ANTHROPIC_AUTH_TOKEN" and not url:
        sys.exit("Pair ANTHROPIC_AUTH_TOKEN with ANTHROPIC_BASE_URL.")
    if url_field in settings:
        if cli == "codex":
            url = url.removesuffix("/v1")
        if not url or field == "CLAUDE_CODE_OAUTH_TOKEN":
            sys.exit(f"Check {url_field}. Use a separate gateway token for custom endpoints.")
    return checked_route(cli, url or default, settings[field], logins[field])


TEAM_CLIS = {"claude", "codex", "agy", "cursor-agent", "pi"}
CLI_SELECTOR_ALIASES = {"claude-code": "claude"}


def _norm_team_cli(cli):
    raw = str(cli or "").strip()
    return CLI_SELECTOR_ALIASES.get(raw, raw)


def _effective_cli(member, *, override="", replacements=None):
    """Return the seat's effective runtime CLI after `<cli>:<model>` overrides."""
    reps = replacements or {}
    by_seat = {}
    by_cli = {}
    exact = {}
    wildcard = ""
    for key, val in reps.items():
        if key == "*":
            wildcard = val
        elif isinstance(key, str) and key.startswith("seat:") and len(key) > 5:
            by_seat[key[5:].strip()] = val
        elif isinstance(key, str) and key.startswith("cli:") and len(key) > 4:
            by_cli[_norm_team_cli(key[4:])] = val
        else:
            exact[key] = val
    name = str(member.get("name") or "").strip()
    cli = _norm_team_cli(member.get("cli"))
    model = str(member.get("model") or "").replace(
        "{reasoning}", str(member.get("reasoning") or "")
    )
    target = (
        (by_seat.get(name) if name else None)
        or (exact.get(model) if model else None)
        or (by_cli.get(cli) if cli else None)
        or override
        or wildcard
        or ""
    )
    head, sep, rest = str(target).partition(":")
    head = _norm_team_cli(head)
    if sep and head in TEAM_CLIS and rest:
        return head
    return cli


def seat_routes(values, shared, *, override="", replacements=None):
    """Resolve overrides from the live task roster, with no host key inheritance."""
    settings = {k: v for k, v in values.items() if team_field(k)}
    if not settings:
        return {}
    try:
        import tomllib
    except ImportError:
        sys.exit("Use Python 3.11+ to configure individual team logins.")
    with (HERE / "task/task.toml").open("rb") as handle:
        members = tomllib.load(handle)["metadata"]["team"]["members"]
    routes = {}
    matched = set()
    prefixes = set()
    for member in members:
        name = member["name"]
        orig_cli = ALIASES.get(member["cli"], member["cli"])
        cli = _effective_cli(member, override=override, replacements=replacements)
        cli = ALIASES.get(cli, cli)
        if cli != orig_cli:
            # Mark the original CLI's settings as shadowed so an existing .env keeps working
            # when TEAM_MODEL_OVERRIDE / TEAM_MODEL_REPLACEMENTS switches a seat's CLI.
            provider_route(orig_cli, settings, matched, overridden=True)
        prefix = "TEAM_SEAT_" + re.sub("[^A-Z0-9]", "_", name.upper()) + "_"
        keys = {prefix + suffix for suffix in ("URL", "KEY", "AUTH")}
        overridden = bool(keys.intersection(settings))
        default = provider_route(cli, settings, matched, overridden=overridden)
        if overridden:
            if prefix in prefixes:
                sys.exit(f"Ambiguous seat prefix {prefix} in the roster.")
            prefixes.add(prefix)
            base = settings.get(prefix + "URL", "").rstrip("/")
            key = settings.get(prefix + "KEY")
            auth = settings.get(prefix + "AUTH", "provider")
            if not base or not key or auth not in ("provider", "oauth", "bearer"):
                sys.exit(f"Set {prefix}URL, {prefix}KEY and a valid auth mode together.")
            matched.update(keys)
            routes[name] = checked_route(cli, base, key, auth)
        elif default:
            routes[name] = default
        elif not shared and cli != "script":
            sys.exit(f"No model login for {name}. Configure its seat or a shared proxy.")
    if set(settings) - matched:
        sys.exit("A team credential setting matches no seat. Check .env against task/task.toml.")
    return routes


def _valid_model_token(value):
    if (
        not isinstance(value, str)
        or not value
        or value.startswith("-")
        or any(ch.isspace() for ch in value)
    ):
        return False
    head, sep, rest = value.partition(":")
    head = _norm_team_cli(head)
    if sep and head in TEAM_CLIS:
        if not rest or rest.startswith("-"):
            return False
        if head == "pi":
            bare = rest.removeprefix("deepseek/")
            if not bare or bare.startswith("-") or "/" in bare:
                return False
    return True


def model_override(values):
    raw = (values.get("TEAM_MODEL_OVERRIDE") or "").strip()
    if not raw:
        return ""
    if not _valid_model_token(raw):
        sys.exit(f"Invalid TEAM_MODEL_OVERRIDE: {raw!r}. Use a single model ID with no spaces.")
    return raw


def model_replacements(values):
    raw = (values.get("TEAM_MODEL_REPLACEMENTS") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        sys.exit(f"Invalid TEAM_MODEL_REPLACEMENTS JSON: {exc}")
    if not isinstance(parsed, dict):
        sys.exit("TEAM_MODEL_REPLACEMENTS must be a JSON object mapping model names.")
    out = {}
    for old, new in parsed.items():
        if not isinstance(old, str) or not old or not _valid_model_token(new):
            sys.exit(f"Invalid TEAM_MODEL_REPLACEMENTS entry {old!r} -> {new!r}.")
        out[old] = new
    return out


def _native_lineup_rows(task_dir, members, *, env_values=None):
    """Return `(seat_name, cli, model)` rows from the active Rex plugin lineup after lineup.py overrides."""
    fallback = env_values or {}
    candidates = []
    env_source = (
        os.environ.get("REX_PLUGIN_SOURCE")
        or os.environ.get("GYM_PLUGIN_SOURCE")
        or ""
    ).strip().lower()
    env_dir = (
        os.environ.get("REX_PLUGIN_DIR")
        or os.environ.get("GYM_PLUGIN_DIR")
        or ""
    ).strip()
    if env_source or env_dir:
        active_source = env_source or "current"
        active_dir = "" if active_source == "original" else env_dir
    else:
        fb_source = (
            fallback.get("REX_PLUGIN_SOURCE")
            or fallback.get("GYM_PLUGIN_SOURCE")
            or ""
        ).strip().lower()
        fb_dir = (
            fallback.get("REX_PLUGIN_DIR")
            or fallback.get("GYM_PLUGIN_DIR")
            or ""
        ).strip()
        active_source = fb_source or ("current" if fb_dir else "")
        active_dir = "" if active_source == "original" else fb_dir
    if active_source == "current" and active_dir:
        cand = Path(active_dir).expanduser()
        if not cand.is_symlink() and cand.is_dir():
            nested = cand / "plugins" / "rex-agent-team"
            if (cand / "lineups" / "mac.json").is_file():
                candidates.append(cand)
            elif not nested.is_symlink() and (nested / "lineups" / "mac.json").is_file():
                candidates.append(nested)
    candidates.append(task_dir / "environment/plugin")
    plugins_dir = task_dir / "team/plugins"
    if plugins_dir.is_dir() and not plugins_dir.is_symlink():
        candidates.extend(sorted(p for p in plugins_dir.iterdir() if p.is_dir() and not p.is_symlink()))
    member_models = {
        str(m.get("name") or "").strip(): str(m.get("model") or "")
        for m in members
        if m.get("name")
    }
    rows = []
    for plugin_root in candidates:
        if plugin_root.is_symlink() or not plugin_root.is_dir():
            continue
        lineups_dir = plugin_root / "lineups"
        mac_json = lineups_dir / "mac.json"
        if lineups_dir.is_symlink() or mac_json.is_symlink() or not mac_json.is_file():
            continue
        try:
            group = json.loads(mac_json.read_text(encoding="utf-8"))
            roster_rel = group.get("roster")
            if not isinstance(roster_rel, str) or not roster_rel:
                continue
            raw_roster = lineups_dir / roster_rel
            if raw_roster.is_symlink():
                continue
            roster_path = raw_roster.resolve()
            if not roster_path.is_relative_to(plugin_root.resolve()) or not roster_path.is_file():
                continue
            base = json.loads(roster_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(base, dict) or not isinstance(base.get("orchestrator"), dict):
            continue
        seats = base.get("seats") if isinstance(base.get("seats"), list) else []
        native = [
            (str(base["orchestrator"].get("name") or "").strip() or "orchestrator", base["orchestrator"]),
            *[
                (str(s.get("name") or "").strip() or f"agent{i}", s)
                for i, s in enumerate(seats, 1)
                if isinstance(s, dict)
            ],
        ]
        for sname, seat in native:
            cli = _norm_team_cli(seat.get("cli") or seat.get("harness"))
            raw_model = str(seat.get("model") or "")
            raw_reasoning = str(seat.get("reasoning") or "")
            eff = raw_model.replace("{reasoning}", raw_reasoning)
            target = member_models.get(sname)
            if target and eff != target:
                if cli == "claude":
                    eff = target
                else:
                    eff = target.replace("{reasoning}", raw_reasoning)
            rows.append((sname, cli, eff))
        break
    return rows


def _validate_replacements_against_task(replacements, *, override="", env_values=None):
    """Verify runtime model overrides match task/task.toml, native lineup, and opening CLI rules before containers start."""
    if not replacements and not override:
        return
    task_dir = HERE / "task"
    task_toml = task_dir / "task.toml"
    if not task_toml.is_file():
        return
    try:
        import tomllib
    except ImportError:
        return
    with task_toml.open("rb") as handle:
        members = tomllib.load(handle).get("metadata", {}).get("team", {}).get("members") or []
    known_seats = {str(m.get("name") or "").strip() for m in members if m.get("name")}
    known_clis = {
        _norm_team_cli(m.get("cli")) for m in members if str(m.get("cli") or "").strip()
    }
    known_models = {
        str(m.get("model") or "").replace("{reasoning}", str(m.get("reasoning") or ""))
        for m in members
        if m.get("model")
    }
    for sname, cli, model in _native_lineup_rows(task_dir, members, env_values=env_values):
        if sname:
            known_seats.add(sname)
        if cli:
            known_clis.add(cli)
        if model:
            known_models.add(model)
    missing_seats = []
    missing_clis = []
    missing_models = []
    for key in replacements:
        if key == "*":
            continue
        if key.startswith("seat:") and len(key) > 5:
            seat = key[5:].strip()
            if seat not in known_seats:
                missing_seats.append(f"seat:{seat}")
        elif key.startswith("cli:") and len(key) > 4:
            raw_cli = key[4:].strip()
            if _norm_team_cli(raw_cli) not in known_clis:
                missing_clis.append(f"cli:{raw_cli}")
        elif key not in known_models:
            missing_models.append(key)
    if missing_seats:
        sys.exit("No matching team seat in task/task.toml for " + ", ".join(sorted(missing_seats)))
    if missing_clis:
        sys.exit("No matching team CLI in task/task.toml for " + ", ".join(sorted(missing_clis)))
    if missing_models:
        sys.exit("No matching team model in task/task.toml for " + ", ".join(sorted(missing_models)))

    runtime_map = HERE / "task/environment/operator_inputs/runtime-map.json"
    if runtime_map.is_file():
        try:
            opening_members = json.loads(runtime_map.read_text()).get("replay", {}).get("opening", {}).get("members") or []
        except (OSError, ValueError, AttributeError):
            opening_members = []
        by_name = {str(m.get("name") or "").strip(): m for m in members}
        for name in opening_members:
            member = by_name.get(name)
            if not member:
                continue
            eff_cli = _effective_cli(member, override=override, replacements=replacements)
            if eff_cli not in ("claude", "pi"):
                sys.exit(
                    f"Opening seat {name!r} resolves to CLI {eff_cli!r}, "
                    "but Rex opening delivery supports 'claude' or 'pi' only."
                )


def configure(path):
    values = settings(path) if path.is_file() else {}
    # Validate model overrides early so a typo stops before containers or billing start.
    override = model_override({**values, **{k: os.environ[k] for k in ("TEAM_MODEL_OVERRIDE",) if k in os.environ}})
    replacements = model_replacements({**values, **{k: os.environ[k] for k in ("TEAM_MODEL_REPLACEMENTS",) if k in os.environ}})
    _validate_replacements_against_task(replacements, override=override, env_values=values)
    url, key = proxy_pair(values)
    for name, value in values.items():
        if not team_field(name) and not name.startswith("LANE_PROXY"):
            os.environ.setdefault(name, value)
    if override:
        print(f"Model override: all team seats -> {override}", flush=True)
    if replacements:
        print(f"Model replacements: {json.dumps(replacements)}", flush=True)
    os.environ.update(TEAM_MODEL_UPSTREAM=url, TEAM_MODEL_UPSTREAM_KEY=key)
    return url, key, seat_routes(values, bool(url and key), override=override, replacements=replacements)


def check_proxy(endpoint, key):
    cls = http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
    try:
        conn = cls(endpoint.hostname, endpoint.port, timeout=10)
        conn.request("GET", endpoint.path + "/v1/models", headers={"Authorization": "Bearer " + key})
        response = conn.getresponse()
        if response.status != 200:
            sys.exit(f"CLI API proxy returned HTTP {response.status}. Check the URL and key.")
        models = json.load(response).get("data")
        if not isinstance(models, list) or not models:
            sys.exit("The CLI API proxy returned no models.")
        print(f"CLI API proxy accepted the key and listed {len(models)} models. No trial started.")
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        sys.exit("Could not read the CLI API model list. Check connectivity and the proxy URL.")


def _valid_image_ref(value):
    cleaned = (value or "").strip()
    if (
        not cleaned
        or cleaned.startswith("-")
        or "://" in cleaned
        or ".." in cleaned
        or any(ch.isspace() for ch in cleaned)
        or not _IMAGE_REF_RE.fullmatch(cleaned)
    ):
        sys.exit(f"Invalid --base-image reference: {value!r}")
    return cleaned


def _valid_registry(value):
    cleaned = (value or "").strip().rstrip("/")
    if (
        not cleaned
        or cleaned.startswith("-")
        or "://" in cleaned
        or ".." in cleaned
        or any(ch.isspace() for ch in cleaned)
        or not _REGISTRY_PREFIX_RE.fullmatch(cleaned)
    ):
        sys.exit(f"Invalid --registry prefix: {value!r}")
    return cleaned


def _valid_plugin_source(value):
    cleaned = (value or "").strip().lower()
    if cleaned not in ("original", "current"):
        sys.exit(f"Invalid --plugin-source value: {value!r}. Use 'original' or 'current'.")
    return cleaned


def _valid_plugin_dir(value):
    cleaned = (value or "").strip()
    if not cleaned or cleaned.startswith("-"):
        sys.exit(f"Invalid --plugin-dir path: {value!r}")
    path = Path(cleaned).expanduser()
    if path.is_symlink() or not path.is_dir():
        sys.exit(f"Plugin directory not found or symlinked: {value!r}")
    return str(path.resolve())


def _task_prebuilt_meta(task):
    """Read optional `[metadata.prebuilt]` defaults from task.toml."""
    task_toml = Path(task) / "task.toml"
    if not task_toml.is_file():
        return {}
    try:
        import tomllib
        with task_toml.open("rb") as handle:
            meta = tomllib.load(handle).get("metadata", {}).get("prebuilt")
        return meta if isinstance(meta, dict) else {}
    except ImportError:
        pass
    except (OSError, ValueError):
        return {}
    # Fallback for hosts whose outer system python3 predates 3.11 (before .eval-venv exists).
    try:
        lines = task_toml.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    in_section = False
    meta = {}
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            in_section = stripped == "[metadata.prebuilt]"
            continue
        if in_section and "=" in stripped:
            key, _, val = stripped.partition("=")
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                meta[key] = val[1:-1]
    return meta


def _build_supports_flag(script, flag):
    """Older published tasks may predate newer prebuilt build flags."""
    try:
        text = Path(script).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return bool(re.search(rf"""["']{re.escape(flag)}["']""", text))


def _build_supports_prebuilt(script):
    """Older published tasks predate --prebuilt and exit on an unknown build flag."""
    return _build_supports_flag(script, "--prebuilt")


def _resolve_own_image_plan(
    task,
    launch,
    *,
    prebuilt=False,
    base_image=None,
    registry=None,
    push_prebuilt=False,
    env=None,
):
    """Resolve prebuilt image policy and build flags from CLI args, environment, task metadata, and build.py."""
    source_env = os.environ if env is None else env
    build_script = task / launch["build"]
    meta = _task_prebuilt_meta(task)
    eff_base = (
        base_image
        or source_env.get("REX_BASE_IMAGE")
        or source_env.get("GYM_PREBUILT_BASE_IMAGE")
        or meta.get("base_image")
        or ""
    ).strip()
    eff_registry = (
        registry
        or source_env.get("REX_PREBUILT_REGISTRY")
        or source_env.get("GYM_PREBUILT_REGISTRY")
        or meta.get("registry")
        or ""
    ).strip()
    eff_push = (
        push_prebuilt
        or source_env.get("REX_PREBUILT_PUSH") == "1"
        or source_env.get("GYM_PREBUILT_PUSH") == "1"
    )
    want_prebuilt = (
        prebuilt
        or bool(eff_base)
        or bool(eff_registry)
        or eff_push
        or source_env.get("REX_PREBUILT") == "1"
        or source_env.get("GYM_PREBUILT") == "1"
    )
    use_prebuilt = want_prebuilt and _build_supports_prebuilt(build_script)
    notices = []
    if want_prebuilt and not use_prebuilt:
        notices.append(f"Task {launch['build']} does not support --prebuilt; rebuilding images fresh.")
    clean_base = _valid_image_ref(eff_base) if (use_prebuilt and eff_base) else ""
    clean_reg = _valid_registry(eff_registry) if (use_prebuilt and eff_registry) else ""
    if use_prebuilt and eff_push and not clean_reg:
        sys.exit("--push-prebuilt requires --registry (or REX_PREBUILT_REGISTRY / GYM_PREBUILT_REGISTRY).")
    kinds = launch.get("images", {})
    use_cached = bool(
        use_prebuilt
        and not eff_push
        and kinds
        and all(source_env.get(variable) for variable in kinds.values())
    )
    build_flags = []
    if use_prebuilt:
        build_flags.append("--prebuilt")
        if clean_base:
            if _build_supports_flag(build_script, "--base-image"):
                build_flags.extend(["--base-image", clean_base])
            else:
                notices.append(f"Task {launch['build']} does not support --base-image; ignoring {clean_base}.")
        if clean_reg:
            if _build_supports_flag(build_script, "--registry"):
                build_flags.extend(["--registry", clean_reg])
                if eff_push and _build_supports_flag(build_script, "--push-prebuilt"):
                    build_flags.append("--push-prebuilt")
            else:
                notices.append(f"Task {launch['build']} does not support --registry; ignoring {clean_reg}.")
    return {
        "want_prebuilt": want_prebuilt,
        "use_prebuilt": use_prebuilt,
        "use_cached": use_cached,
        "base_image": clean_base,
        "registry": clean_reg,
        "push_prebuilt": eff_push,
        "build_flags": build_flags,
        "notices": notices,
    }


def own_images(
    python,
    task,
    launch,
    *,
    prebuilt=False,
    base_image=None,
    registry=None,
    push_prebuilt=False,
):
    """Build a task's own images from its source, before Harbor starts its clock.

    A trial names them by ID, which no later build can move."""
    env = {**base_env(), **{k: os.environ[k] for k in DOCKER_FIELDS if k in os.environ},
           "PYTHONDONTWRITEBYTECODE": "1"}
    build_script = task / launch["build"]
    plan = _resolve_own_image_plan(
        task,
        launch,
        prebuilt=prebuilt,
        base_image=base_image,
        registry=registry,
        push_prebuilt=push_prebuilt,
        env=os.environ,
    )
    for notice in plan["notices"]:
        print(notice, flush=True)
    kinds = launch.get("images", {})
    if "setup" in launch:
        subprocess.run([python, "-I", str(task / launch["setup"])], check=True, env=env)
    if plan["use_cached"]:
        images = {variable: subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", os.environ[variable]], text=True, env=env).strip()
            for variable in kinds.values()}
        return {**images, "PYTHONDONTWRITEBYTECODE": "1"}
    prefix = "gym-" + secrets.token_hex(8)
    kept = "gym-" + hashlib.sha256(str(task).encode()).hexdigest()[:12]
    build_cmd = [python, "-I", str(build_script), "--prefix", prefix, *plan["build_flags"]]
    try:
        subprocess.run(build_cmd, check=True, env=env)
        images = {variable: subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", f"{prefix}:{kind}"], text=True, env=env).strip()
            for kind, variable in kinds.items()}
        # The adapter is imported from the task, whose digest must not change by being run.
        return {**images, "PYTHONDONTWRITEBYTECODE": "1"}
    finally:
        for kind in kinds:
            if not subprocess.run(["docker", "tag", f"{prefix}:{kind}", f"{kept}:{kind}"],
                                  env=env, capture_output=True).returncode:
                subprocess.run(["docker", "image", "rm", f"{prefix}:{kind}"], env=env, capture_output=True)


def own_harbor(python, task, launch):
    """Harbor, with the task's adapter importable."""
    return [python, "-sP", "-c",
            "import sys; sys.path.insert(0, sys.argv.pop(1)); from harbor.cli.main import app; app()",
            str((task / launch["adapter"]).parent)]


def check_preflight(job, evidence):
    """Harbor can exit well when its single trial failed in setup, so read what it left."""
    reports = list(job.glob("*/result.json"))
    if len(reports) == 1:
        result = json.loads(reports[0].read_text())
        metadata = (result.get("agent_result") or {}).get("metadata") or {}
        archive = reports[0].parent / "artifacts" / evidence["archive"]
        if result.get("exception_info") is None and metadata.get("preflight") is True and archive.is_file():
            sys.dont_write_bytecode = True
            restore = runpy.run_path(str(HERE / "task" / evidence["restore"]))["restore"]
            try:
                with tempfile.TemporaryDirectory(dir=job) as tmp:
                    restore(archive, Path(tmp) / "packets", Path(tmp) / "evidence")
                    if not (Path(tmp) / "evidence" / evidence["holds"]).is_dir():
                        raise ValueError("no state snapshots")
            except (OSError, EOFError, KeyError, ValueError, tarfile.TarError) as exc:
                sys.exit(f"Preflight ran, but its evidence cannot be read back: {exc}")
            print("Preflight passed: the team's world started, and its evidence reads back. No model or judge ran.")
            return
    sys.exit(f"Preflight failed. Read {job}/job.log and the trial's exception.")


def keep_traces(jobs, name):
    """Copy finished trials' trajectories and scores out of the checkout, whose jobs go with it.

    One folder per trial: <task>/<job>/<trial>/agent/<seat>/trajectory.json. A trial already
    kept is left as it is."""
    root = Path(os.environ.get("TRACE_TO_SKILL_TRACES") or Path.home() / ".local/share/harbor-evals-tts") / name
    kept = 0
    for result in sorted(jobs.glob("*/*/result.json")):
        trial = result.parent
        seats = list(trial.glob("agent/*/trajectory.json"))
        for source in [*seats, *trial.glob("verifier/reward*.json"), result] if seats else []:
            target = root / trial.parent.name / trial.name / source.relative_to(trial)
            # A sandbox wrote these: never follow a link out of the trial.
            if target.exists() or not source.is_file() or not source.resolve().is_relative_to(trial.resolve()):
                continue
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            part = target.with_name(f".{target.name}.{os.getpid()}")
            shutil.copyfile(source, part)
            part.chmod(0o600)
            part.replace(target)
            kept += source in seats
    if kept:
        print(f"Kept {kept} trajectories in {root}", flush=True)


def run(cmd, env, jobs):
    """Harbor's own exit code, once its finished trials are kept."""
    process = subprocess.Popen(cmd, env=env)
    signal.signal(signal.SIGTERM, lambda *_: process.send_signal(signal.SIGTERM))
    while True:
        try:
            code = process.wait()
            break
        except KeyboardInterrupt:
            continue  # Harbor got it too, and removes its containers first.
    try:
        keep_traces(jobs, HERE.name if not (HERE / "task").is_symlink() else (HERE / "task").resolve().name)
    except OSError as exc:
        print(f"Could not keep the trajectories: {exc}. They are still in {jobs}.", file=sys.stderr)
    return code if code >= 0 else 128 - code


def _pop_launcher_flags(args):
    """Extract launcher-owned prebuilt and plugin-toggle flags while keeping Harbor arguments intact."""
    prebuilt = False
    base_image = None
    registry = None
    push_prebuilt = False
    plugin_source = None
    plugin_dir = None
    rest = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--prebuilt":
            prebuilt = True
        elif arg == "--push-prebuilt":
            push_prebuilt = True
            prebuilt = True
        elif arg == "--base-image":
            if i + 1 >= len(args):
                sys.exit("--base-image requires an image reference.")
            base_image = _valid_image_ref(args[i + 1])
            prebuilt = True
            i += 1
        elif arg.startswith("--base-image="):
            base_image = _valid_image_ref(arg.split("=", 1)[1])
            prebuilt = True
        elif arg == "--registry":
            if i + 1 >= len(args):
                sys.exit("--registry requires a registry prefix.")
            registry = _valid_registry(args[i + 1])
            prebuilt = True
            i += 1
        elif arg.startswith("--registry="):
            registry = _valid_registry(arg.split("=", 1)[1])
            prebuilt = True
        elif arg == "--plugin-source":
            if i + 1 >= len(args):
                sys.exit("--plugin-source requires 'original' or 'current'.")
            plugin_source = _valid_plugin_source(args[i + 1])
            i += 1
        elif arg.startswith("--plugin-source="):
            plugin_source = _valid_plugin_source(arg.split("=", 1)[1])
        elif arg == "--plugin-dir":
            if i + 1 >= len(args):
                sys.exit("--plugin-dir requires a plugin directory path.")
            plugin_dir = _valid_plugin_dir(args[i + 1])
            if plugin_source is None:
                plugin_source = "current"
            i += 1
        elif arg.startswith("--plugin-dir="):
            plugin_dir = _valid_plugin_dir(arg.split("=", 1)[1])
            if plugin_source is None:
                plugin_source = "current"
        else:
            rest.append(arg)
        i += 1
    return rest, prebuilt, base_image, registry, push_prebuilt, plugin_source, plugin_dir


def main(pin, args):
    if "-h" in args or "--help" in args:
        print("""Usage: ./start.sh [--setup | --check | --dry-run | --prebuilt | --plugin-source original|current | Harbor run options]
  --setup                     Prepare the locked runtime and create .env if missing.
  --preflight                 Start the team's own lane, hub and services with no model or judge.
  --prebuilt                  Reuse content-addressed prebuilt layers (or set REX_PREBUILT=1 / GYM_PREBUILT=1).
  --base-image REF            Layer onto a prebuilt runtime base image (e.g. ghcr.io/standard-envs/rex-agent-teams:latest).
  --registry PREFIX           Pull/cache content-addressed layers from an OCI registry prefix.
  --push-prebuilt             Push prebuilt layers to --registry.
  --plugin-source MODE        Inject 'original' (task frozen, default) or 'current' (override/image) plugin at boot.
  --plugin-dir PATH           Host plugin directory to inject at boot (implies --plugin-source current; 0 Docker rebuild).
  --check                     Check CLI API access without starting a trial.
  --dry-run                   Validate the Harbor job without starting a trial.
With no arguments, run a live trial. See README.md for configuration.""")
        return
    path = HERE / ".env"
    own = OWN_SERVICES
    (
        args,
        prebuilt,
        base_image,
        registry,
        push_prebuilt,
        plugin_source,
        plugin_dir,
    ) = _pop_launcher_flags(args)
    preflight = args == ["--preflight"]
    if preflight and not own:
        sys.exit("Preflight is for a team that brings its own services. Use --dry-run.")
    if preflight:
        args = ["--disable-verification", "--yes"]
    if "--env-file" in args or any(a.startswith("--env-file=") for a in args):
        sys.exit("Use .env beside start.sh to configure both the hub and the judge.")
    if args == ["--setup"] and not path.exists():
        with path.open("xb") as out:
            out.write((HERE / ".env.example").read_bytes())
        print("Created .env. Fill in your own settings before a live trial.", flush=True)
    if args == ["--setup"]:
        python, _ = runtime(pin, path)
        cmd = [python, "-sP", "-c", "import team_harness.harbor, importlib.metadata as m; "
               "print('Team Harness is ready with Harbor', m.version('harbor'))"]
        os.execve(cmd[0], cmd, harbor_env(""))

    # Apply plugin-toggle settings before configure() so early lineup checks see the active plugin.
    # Precedence: CLI flags > exported environment > .env > [metadata.prebuilt] in task.toml.
    meta = _task_prebuilt_meta(HERE / "task")
    dotenv_values = settings(path) if path.is_file() else {}
    env_src = (
        os.environ.get("REX_PLUGIN_SOURCE")
        or os.environ.get("GYM_PLUGIN_SOURCE")
        or ""
    ).strip().lower() or None
    env_dir = (
        os.environ.get("REX_PLUGIN_DIR")
        or os.environ.get("GYM_PLUGIN_DIR")
        or ""
    ).strip() or None
    dotenv_src = (
        dotenv_values.get("REX_PLUGIN_SOURCE")
        or dotenv_values.get("GYM_PLUGIN_SOURCE")
        or ""
    ).strip().lower() or None
    dotenv_dir = (
        dotenv_values.get("REX_PLUGIN_DIR")
        or dotenv_values.get("GYM_PLUGIN_DIR")
        or ""
    ).strip() or None
    meta_src = str(meta.get("plugin_source") or "").strip().lower() or None
    meta_dir = str(meta.get("plugin_dir") or "").strip() or None

    eff_plugin_source = None
    eff_plugin_dir = None
    for tier_src, tier_dir in (
        (plugin_source, plugin_dir),
        (env_src, env_dir),
        (dotenv_src, dotenv_dir),
        (meta_src, meta_dir),
    ):
        if tier_src or tier_dir:
            eff_plugin_source = tier_src or "current"
            eff_plugin_dir = None if eff_plugin_source == "original" else tier_dir
            break

    if eff_plugin_dir:
        eff_plugin_dir = _valid_plugin_dir(eff_plugin_dir)
        if not eff_plugin_source:
            eff_plugin_source = "current"
    if eff_plugin_source:
        eff_plugin_source = _valid_plugin_source(eff_plugin_source)
        os.environ["REX_PLUGIN_SOURCE"] = eff_plugin_source
        os.environ["GYM_PLUGIN_SOURCE"] = eff_plugin_source
    if eff_plugin_dir:
        os.environ["REX_PLUGIN_DIR"] = eff_plugin_dir
        os.environ["GYM_PLUGIN_DIR"] = eff_plugin_dir
    elif eff_plugin_source:
        os.environ.pop("REX_PLUGIN_DIR", None)
        os.environ.pop("GYM_PLUGIN_DIR", None)

    url, key, routes = configure(path)
    if eff_plugin_source and not eff_plugin_dir:
        os.environ.pop("REX_PLUGIN_DIR", None)
        os.environ.pop("GYM_PLUGIN_DIR", None)
    final_src = (
        os.environ.get("REX_PLUGIN_SOURCE") or os.environ.get("GYM_PLUGIN_SOURCE") or "original"
    ).strip().lower()
    final_dir = (
        os.environ.get("REX_PLUGIN_DIR") or os.environ.get("GYM_PLUGIN_DIR") or ""
    ).strip()
    if final_src == "current":
        print(f"Plugin source: current ({final_dir or 'lane image'})", flush=True)
    endpoint = check_endpoint(url)
    judge = os.environ.get("REWARDKIT_JUDGE", "")
    for name, dest in routes.items():
        print(f"Seat {name} uses {dest['auth']} at {urlsplit(dest['base']).hostname}", flush=True)
    if args == ["--check"]:
        if routes:
            print("Seat settings parsed. Direct credentials and model access were not tested.")
            if not (url and key):
                return
        if not (url and key):
            sys.exit("Set LANE_PROXY and LANE_PROXY_KEY in .env before checking the proxy.")
        return check_proxy(endpoint, key)
    if not routes and not (url and key) and "--dry-run" not in args and not preflight:
        sys.exit("Missing proxy URL or key. Copy .env.example to .env and configure the team.")
    if own and own.get("needs_proxy") and not (url and key) and "--dry-run" not in args and not preflight:
        sys.exit(f"{own['needs_proxy']} needs LANE_PROXY and LANE_PROXY_KEY, even with a login per seat.")
    if not judge and not preflight and any((HERE / "task/tests").rglob("judge.toml")) and "--dry-run" not in args:
        sys.exit("Set REWARDKIT_JUDGE in .env for this task's judge.")
    print("Team proxy", "configured" if url and key else "missing",
          "| Judge", judge or "unset", "| Use --check to test the proxy key.", flush=True)
    # The private builder links jobs to the selected round. Give converters the real
    # root so a trusted parent link does not look like a linked session inside it.
    jobs = (HERE / "jobs").resolve()
    python, harbor = runtime(pin, path)
    module, images = "team_harness.harbor", {}
    if own:
        module, harbor = Path(own["adapter"]).stem, own_harbor(python, HERE / "task", own)
        images = {} if "--dry-run" in args else own_images(
            python,
            HERE / "task",
            own,
            prebuilt=prebuilt,
            base_image=base_image,
            registry=registry,
            push_prebuilt=push_prebuilt,
        )
        # With no arguments of its own, a launch accepts the settings its task declares.
        args = args or ["--yes"]
    cmd = [*harbor, "run", "-p", str(HERE / "task"), "-o", str(jobs),
           "-e", module + ":TeamEnvironment", "-a", module + ":TeamAgent"]
    if preflight:
        # Nothing that can bill reaches it.
        judge, routes, url, key = "", {}, "", ""
        images[own["preflight"]] = "1"
    env = {**harbor_env(judge), **images}
    if preflight:
        env = {k: v for k, v in env.items() if not k.startswith(("TEAM_MODEL_", "REWARDKIT_"))}
        args = ["--job-name", "preflight-" + secrets.token_hex(6), *args]
    if routes:
        # Older local snapshots ignore this variable and would bill the shared account.
        probe = [python, "-sP", "-c", "from team_harness.hub.upstream import Upstream; "
                 "assert hasattr(Upstream, 'for_agent')"]
        if subprocess.run(probe, env={**base_env(), **{k: env[k] for k in ("PYTHONPATH", "PYTHONDONTWRITEBYTECODE") if k in env}},
                          stderr=subprocess.DEVNULL).returncode:
            sys.exit("This Team Harness lacks seat routing. Update the harness before launching.")
        env["TEAM_MODEL_ROUTES"] = json.dumps(routes)
    route = {}
    # Explicit runner settings support custom judges without inheriting other logins.
    for name, value in os.environ.items():
        if not preflight and re.fullmatch(r"JUDGE_ENV_[A-Za-z_][A-Za-z0-9_]*", name):
            env[name] = value
            route[name.removeprefix("JUDGE_ENV_")] = "${" + name + "}"
    # Keep endpoint and credential together. Never pass a direct login to the team proxy.
    proxy = JUDGE_ROUTES.get(judge)
    if url and key and proxy and route.keys().isdisjoint(proxy):
        route.update(proxy)
        cmd.extend(["--allow-verifier-host", endpoint.hostname])
    for name, value in route.items():
        cmd.extend(["--ve", f"{name}={value}"])
    if "--dry-run" in args:
        return os.execve(cmd[0], [*cmd, *args], env)
    code = run([*cmd, *args], env, jobs)
    if preflight and not code:
        return check_preflight(jobs / args[1], own["evidence"])
    sys.exit(code)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
