"""Run one team eval. Read only the declared settings and never execute an env file."""
import hashlib
import fcntl
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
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
HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("REX_RUN_DIR", HERE.parent)).expanduser().resolve()
FIELDS = {
    "TEAM_HARNESS_DOCKER_CIDR",
    "LANE_PROXY_ENV_FILE", "LANE_PROXY", "LANE_PROXY_KEY", "TEAM_MODEL_UPSTREAM",
    "TEAM_MODEL_UPSTREAM_KEY", "TEAM_MODEL_UPSTREAM_AUTH", "REWARDKIT_JUDGE",
    "REWARDKIT_MODEL", "CLAUDE_CODE_MODEL_EFFORT", "AGY_MODEL_EFFORT",
    "REWARDKIT_JUDGE_EFFORT", "REWARDKIT_REASONING_EFFORT",
}


def settings(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and name.strip() in FIELDS:
            value = value.strip()
            if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
                value = value[1:-1]
            if value:
                values[name.strip()] = value
    return values


def installer_env():
    # Only pass settings needed for Git, network access and local tool discovery.
    names = {
        "HOME", "PATH", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "SSH_AUTH_SOCK",
        "GIT_ASKPASS", "GIT_TERMINAL_PROMPT", "GH_CONFIG_DIR",
        "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "no_proxy",
    }
    return {k: os.environ[k] for k in names if k in os.environ}


def runtime():
    """Install the task's reviewed wheels and locked public dependencies outside the task."""
    if not shutil.which("uv"):
        sys.exit("Install uv first.")
    lock = HERE / "requirements.lock"
    version = lock.read_text().splitlines()[0].removeprefix("# Python ")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit("Expected a Python release in the requirements.lock header.")
    wheels = (HERE / "wheels.json").read_bytes()
    for name, record in json.loads(wheels).items():
        path = HERE / name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != record['sha256']:
            sys.exit(f"Missing or changed wheel: {name}")
    identity = hashlib.sha256(wheels + lock.read_bytes()).hexdigest()
    root = STATE / ".eval-venv" / identity
    python = root / "bin/python"
    env = installer_env()
    if root.parent.is_symlink() or root.is_symlink():
        sys.exit("Refusing a linked virtual environment.")
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Serialize the first install when concurrent trials share a launcher.
    with (root.parent / (identity + ".lock")).open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        if not python.is_file():
            subprocess.run(["uv","venv","--python",version,str(root),"--no-config"],check=True,env=env)
        subprocess.run(["uv","pip","sync","--python",str(python),"--strict","--no-config",str(lock)],
                       check=True,cwd=HERE,env=env)
    return str(python)


def proxy_pair(values):
    # Never combine an inherited key with a different host from a file.
    for source in (os.environ, values):
        for prefix in ("TEAM_MODEL_UPSTREAM", "LANE_PROXY"):
            if source.get(prefix) and source.get(prefix + "_KEY"):
                return source[prefix].rstrip("/"), source[prefix + "_KEY"]
    path = os.environ.get("LANE_PROXY_ENV_FILE") or values.get("LANE_PROXY_ENV_FILE")
    if path:
        try:
            lane = settings(STATE / Path(path).expanduser())
        except (OSError, ValueError):
            sys.exit("Cannot read LANE_PROXY_ENV_FILE. Check its path and permissions.")
        return lane.get("LANE_PROXY", "").rstrip("/"), lane.get("LANE_PROXY_KEY", "")
    return "", ""


def configure(path):
    values = settings(path) if path.is_file() else {}
    url, key = proxy_pair(values)
    for name, value in values.items():
        if name not in ("LANE_PROXY", "LANE_PROXY_KEY", "LANE_PROXY_ENV_FILE"):
            os.environ.setdefault(name, value)
    os.environ.update(TEAM_MODEL_UPSTREAM=url, TEAM_MODEL_UPSTREAM_KEY=key)
    return url, key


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


def main(args):
    # The entry point uses -I, but the Harbor executable starts a new interpreter.
    os.environ.pop("PYTHONHOME", None)
    os.environ.pop("PYTHONPATH", None)
    if "-h" in args or "--help" in args:
        print("""Usage: ./start.sh [--setup | --check | --dry-run | Harbor run options]
  --setup    Prepare the locked runtime and create .env if missing.
  --check    Check CLI API access without starting a trial.
  --dry-run  Validate the Harbor job without starting a trial.
With no arguments, run a live trial. See README.md for configuration.""")
        return
    STATE.mkdir(parents=True,mode=0o700,exist_ok=True)
    path = STATE / ".env"
    if "--env-file" in args or any(a.startswith("--env-file=") for a in args):
        sys.exit("Use .env in the run directory to configure both the hub and the judge.")
    if args == ["--setup"] and not path.exists():
        with path.open("xb") as out:
            out.write((HERE / ".env.example").read_bytes())
        print("Created .env. Fill in your own settings before a live trial.", flush=True)
    if args == ["--setup"]:
        python = runtime()
        cmd = [python, "-c", "import team_harness.harbor, importlib.metadata as m; "
               "print('Team Harness is ready with Harbor', m.version('harbor'))"]
        os.execvp(cmd[0], cmd)

    url, key = configure(path)
    try:
        endpoint = urlsplit(url)
        _ = endpoint.port
    except ValueError:
        sys.exit("Invalid proxy URL or port.")
    if url and (endpoint.scheme not in ("http", "https") or not endpoint.hostname
                or endpoint.username is not None or endpoint.query or endpoint.fragment):
        sys.exit("Set the proxy root URL without credentials, query parameters or a fragment.")
    if endpoint.scheme == "http":
        try:
            local = ipaddress.ip_address(endpoint.hostname).is_loopback
        except ValueError:
            local = endpoint.hostname == "localhost"
        if not local:
            sys.exit("Use HTTPS for remote CLI API proxies. HTTP is limited to loopback.")
    judge = os.environ.get("REWARDKIT_JUDGE", "")
    if args == ["--check"]:
        if not (url and key):
            sys.exit("Set LANE_PROXY and LANE_PROXY_KEY in .env before checking the proxy.")
        return check_proxy(endpoint, key)
    if not (url and key) and "--dry-run" not in args:
        sys.exit("Missing proxy URL or key. Copy .env.example to .env and configure the team.")
    if not judge and any((HERE / "tests").rglob("judge.toml")) and "--dry-run" not in args:
        sys.exit("Set REWARDKIT_JUDGE in .env for this task's judge.")
    print("Team proxy", "configured" if url and key else "missing",
          "| Judge", judge or "unset", "| Use --check to test the proxy key.", flush=True)
    # The private builder links jobs to the selected round. Give converters the real
    # root so a trusted parent link does not look like a linked session inside it.
    jobs = (STATE / "jobs").resolve()
    harbor = [str(Path(runtime()).with_name("harbor"))]
    cmd = [*harbor, "run", "-p", str(HERE), "-o", str(jobs),
           "-e", "team_harness.harbor:TeamEnvironment", "-a", "team_harness.harbor:TeamAgent"]
    if url and key and judge in ("claude-code", "agy"):
        # Preserve references in job configs. Harbor resolves them inside the verifier.
        route = JUDGE_ROUTES[judge]
        cmd.extend(["--allow-verifier-host", endpoint.hostname])
        for name, value in route.items():
            cmd.extend(["--ve", f"{name}={value}"])
    os.execvp(cmd[0], [*cmd, *args])


if __name__ == "__main__":
    main(sys.argv[1:])
