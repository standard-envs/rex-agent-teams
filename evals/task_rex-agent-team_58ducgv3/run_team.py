"""Run this eval with its real roster, every agent and the judge on your CLI API proxy.

The proxy's address and key come from .env here, or from the file it names. They are never printed, and the
file that hands them to the agents is removed when the run ends."""
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent


def settings(path):
    found = {}
    for line in Path(path).expanduser().read_text().splitlines():
        name, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and value.strip():
            found[name.strip()] = value.strip().strip("'\"")
    return found


if not (HERE / ".env").is_file():
    sys.exit("Copy .env.example to .env and fill it in.")
own = settings(HERE / ".env")
lane = own if own.get("LANE_PROXY") else settings(HERE / Path(own.get("LANE_PROXY_ENV_FILE", ".env")).expanduser())
if missing := [name for name in ("LANE_PROXY", "LANE_PROXY_KEY") if not lane.get(name)]:
    sys.exit("Set " + " and ".join(missing) + " in .env, or name the file that holds them in LANE_PROXY_ENV_FILE.")
if missing := [name for name in ("REWARDKIT_JUDGE", "REWARDKIT_MODEL") if not own.get(name)]:
    sys.exit("Set " + " and ".join(missing) + " in .env.")
url, key = lane["LANE_PROXY"].rstrip("/"), lane["LANE_PROXY_KEY"]
team = tomllib.loads((HERE / "task/task.toml").read_text())["metadata"]["team"]


def entry(member):
    model, effort = member["model"], member.get("reasoning")
    return {
        "claude": lambda: {"name": "claude-code", "model_name": model,
                           "env": {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_AUTH_TOKEN": key, "ANTHROPIC_API_KEY": ""}},
        "codex": lambda: {"name": "codex", "model_name": model, "kwargs": {"reasoning_effort": effort},
                          "env": {"OPENAI_BASE_URL": url + "/v1", "OPENAI_API_KEY": key}},
        # As the lane does: agy knows a model it reaches this way only by its gemini-api:// name.
        "agy": lambda: {"name": "antigravity-cli", "model_name": "gemini-api://" + model, "skip_model_parsing": True,
                        "env": {"GOOGLE_GEMINI_BASE_URL": url, "GEMINI_API_KEY": key}},
        "cursor-agent": lambda: {"name": "grok-build", "model_name": model.removesuffix("-" + effort),
                                 "kwargs": {"reasoning_effort": effort},
                                 "env": {"XAI_BASE_URL": url + "/v1", "XAI_API_KEY": key}},
        "pi": lambda: {"name": "pi", "model_name": "openai/" + model, "kwargs": {"model_api": "openai-completions"},
                       "env": {"OPENAI_BASE_URL": url + "/v1", "OPENAI_API_KEY": key}},
    }[member["cli"]]() | {"picked": False}


seats = HERE / "jobs/seats.json"
seats.parent.mkdir(exist_ok=True)
with os.fdopen(os.open(seats, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w") as out:
    json.dump({"team": team, "seats": {m["name"]: entry(m) for m in team["members"] if m["cli"] != "script"}}, out)
env = {**os.environ, "PYTHON_DOTENV_DISABLED": "1",
       "JUDGE_URL": url, "JUDGE_KEY": key,
       "REWARDKIT_JUDGE": own["REWARDKIT_JUDGE"], "REWARDKIT_MODEL": own["REWARDKIT_MODEL"]}
try:
    sys.exit(subprocess.run([
        "harbor", "run", "-p", HERE / "task", "-o", HERE / "jobs", "-a", "team_harness.harbor:PlainTeam",
        "--yes", "--ae", f"TEAM_SEATS_FILE={seats}",
        "--allow-verifier-host", urlsplit(url).hostname,
        "--ve", "ANTHROPIC_BASE_URL=${JUDGE_URL}", "--ve", "ANTHROPIC_AUTH_TOKEN=${JUDGE_KEY}",
        "--ve", "ANTHROPIC_API_KEY=", "--ve", "CLAUDE_CODE_OAUTH_TOKEN=", *sys.argv[1:]], env=env).returncode)
finally:
    seats.unlink(missing_ok=True)
