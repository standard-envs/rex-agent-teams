"""Run one team eval. Read only the declared settings and never execute an env file."""
from datetime import datetime
import secrets
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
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
SERVICE_CONTRACT = '1e2f204c5a3fdd42a6bc2395a1d5341ac0b89c8fae9d8b683cc23e14006b73b6'
HERE = Path(__file__).resolve().parent
FIELDS = {
    "TEAM_MODEL_REPLACEMENTS", "TEAM_HARNESS_GIT_URL", "HARBOR_GIT_URL", "LANE_PROXY_ENV_FILE", "LANE_PROXY", "LANE_PROXY_KEY", "TEAM_MODEL_UPSTREAM",
    "TEAM_MODEL_UPSTREAM_KEY", "TEAM_MODEL_UPSTREAM_AUTH", "REWARDKIT_JUDGE",
    "REWARDKIT_MODEL", "CODEX_MODEL_EFFORT", "CLAUDE_CODE_MODEL_EFFORT", "AGY_MODEL_EFFORT",
    "REWARDKIT_JUDGE_EFFORT", "REWARDKIT_REASONING_EFFORT",
}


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
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        name = name.strip()
        if sep and (name in FIELDS or team_field(name)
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
        "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY",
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

    # uv syncs only the launcher's own environment. Model credentials stay out of setup.
    root = HERE / ".eval-venv"
    if root.is_symlink():
        sys.exit("Expected .eval-venv to be a local directory.")
    bindir = root / "bin"
    python = bindir / "python"
    os.environ.pop("PYTHONPATH", None)
    os.environ.pop("PYTHONHOME", None)
    env = installer_env()
    env.update(sources)
    if not python.is_file():
        subprocess.run(["uv", "venv", "--python", version, str(root), "--no-config"],
                       check=True, env=env)
    elif subprocess.check_output([python, "-I", "-c", "import platform; print(platform.python_version())"],
                                 text=True, env=env).strip() != version:
        sys.exit(f"Recreate .eval-venv with Python {version}. See README.md.")
    subprocess.run(["uv", "pip", "sync", "--python", str(python), "--strict", "--no-config", str(lock)],
                   check=True, env=env)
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


def seat_routes(values, shared):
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
        name, cli = member["name"], member["cli"]
        cli = ALIASES.get(cli, cli)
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


def model_replacements(values):
    """Parse exact model ID pairs from this task's .env only."""
    try:
        pairs = json.loads(values.get("TEAM_MODEL_REPLACEMENTS", "{}"))
    except ValueError:
        pairs = None
    if not isinstance(pairs, dict) or any(
        not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./:-]*", name)
        for pair in pairs.items() for name in pair
    ):
        sys.exit("TEAM_MODEL_REPLACEMENTS needs a JSON object mapping model IDs to model IDs.")
    return pairs


def configure(path):
    values = settings(path) if path.is_file() else {}
    url, key = proxy_pair(values)
    for name, value in values.items():
        if name != "TEAM_MODEL_REPLACEMENTS" and not team_field(name) and not name.startswith("LANE_PROXY"):
            os.environ.setdefault(name, value)
    os.environ.update(TEAM_MODEL_UPSTREAM=url, TEAM_MODEL_UPSTREAM_KEY=key)
    return url, key, seat_routes(values, bool(url and key)), model_replacements(values)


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


def service_directory():
    """Use only the cache derived from the manifest in this task."""
    restore = runpy.run_path(str(HERE / "runtime/restore.py"))
    return restore["destination"]() / "service"


def main(pin, args):
    if "-h" in args or "--help" in args:
        print("""Usage: ./start.sh [--setup | --check | --dry-run | Harbor run options]
  --setup    Prepare the locked runtime and create .env if missing.
  --check    Check CLI API access without starting a trial.
  --dry-run  Validate the Harbor job without starting a trial.
With no arguments, run a live trial. See README.md for configuration.""")
        return
    path = HERE / ".env"
    if args != ["--check"]:
        env = HERE / "task/environment"
        required = ["replay.json", "data/manifest.json", "setup/service/tts_services.py", "images/replay.tar"]
        missing = [name for name in required if not (env / name).is_file()]
        if missing:
            sys.exit("Incomplete replay in task/environment. Restore the matching package first. "
                     "See SETUP.md. Missing " + ", ".join(missing))
    if "--env-file" in args or any(a.startswith("--env-file=") for a in args):
        sys.exit("Use .env beside start.sh to configure both the hub and the judge.")
    if args == ["--setup"] and not path.exists():
        with path.open("xb") as out:
            out.write((HERE / ".env.example").read_bytes())
        print("Created .env. Fill in your own settings before a live trial.", flush=True)
    if args == ["--setup"]:
        python, _ = runtime(pin, path)
        subprocess.run([python, "-I", str(HERE / "runtime/restore.py")], check=True)
        cmd = [python, "-sP", "-c", "import team_harness.harbor, importlib.metadata as m; "
               "print('Team Harness is ready with Harbor', m.version('harbor'))"]
        os.execve(cmd[0], cmd, harbor_env(""))

    url, key, routes, replacements = configure(path)
    for old, new in replacements.items():
        print(f"Team and Open Code Review will replace {old} with {new} where matched.", flush=True)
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
    if not routes and not (url and key) and "--dry-run" not in args:
        sys.exit("Missing proxy URL or key. Copy .env.example to .env and configure the team.")
    if not judge and any((HERE / "task/tests").rglob("judge.toml")) and "--dry-run" not in args:
        sys.exit("Set REWARDKIT_JUDGE in .env for this task's judge.")
    print("Team proxy", "configured" if url and key else "missing",
          "| Judge", judge or "unset", "| Use --check to test the proxy key.", flush=True)
    # The private builder links jobs to the selected round. Give converters the real
    # root so a trusted parent link does not look like a linked session inside it.
    jobs = (HERE / "jobs").resolve()
    python, harbor = runtime(pin, path)
    module = "team_harness.harbor"
    if SERVICE_CONTRACT:
        import hashlib
        directory = service_directory()
        if (not directory.is_absolute() or directory.is_symlink()
                or not (directory / "tts_services.py").is_file()
                or not (directory / "contract.md").is_file()
                or hashlib.sha256((directory / "contract.md").read_bytes()).hexdigest() != SERVICE_CONTRACT):
            sys.exit("Run ./start.sh --setup with the matching local package. See SETUP.md.")
        module = "tts_services"
        harbor = [python, "-sP", "-c",
                  "import sys; sys.path.append(sys.argv.pop(1)); from harbor.cli.main import app; app()",
                  str(directory)]
    # Separate launches from the same checkout can start in the same second.
    if not any(a == "--job-name" or a.startswith("--job-name=") for a in args):
        args = ["--job-name", datetime.now().strftime("%Y-%m-%d__%H-%M-%S-") + secrets.token_hex(6), *args]
    cmd = [*harbor, "run", "-p", str(HERE / "task"), "-o", str(jobs),
           "-e", module + ":TeamEnvironment", "-a", module + ":TeamAgent"]
    env = harbor_env(judge)
    if replacements:
        env["TEAM_MODEL_REPLACEMENTS"] = json.dumps(replacements)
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
        if re.fullmatch(r"JUDGE_ENV_[A-Za-z_][A-Za-z0-9_]*", name):
            env[name] = value
            route[name.removeprefix("JUDGE_ENV_")] = "${" + name + "}"
    # Keep endpoint and credential together. Never pass a direct login to the team proxy.
    proxy = JUDGE_ROUTES.get(judge)
    if url and key and proxy and route.keys().isdisjoint(proxy):
        route.update(proxy)
        cmd.extend(["--allow-verifier-host", endpoint.hostname])
    for name, value in route.items():
        cmd.extend(["--ve", f"{name}={value}"])
    os.execve(cmd[0], [*cmd, *args], env)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
