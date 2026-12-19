"""Setup inside a disposable operator-owned lane before any task prompt is sent."""

import json
import os
import shutil
import subprocess
from pathlib import Path

os.umask(0o077)
home = Path.home()
source = Path("/tmp/hub-routes.json")
routes = json.loads(source.read_text())
tools = home / ".gym-bin"
tools.mkdir()
lineup = Path("/tmp/trial-lineup.json")
roster = Path("/tmp/trial-roster.json")
plan = json.loads(lineup.read_text())
plan["roster"] = str(roster)
(home / ".lane.json").write_text(json.dumps(plan))
profile = json.loads(roster.read_text())
if any(route["cli"] == "agy" for route in routes.values()):
    # Match lane-proxy without replacing the native plugin and MCP settings.
    settings = home / ".gemini/antigravity-cli/settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    values = json.loads(settings.read_text()) if settings.exists() else {}
    values["modelProvider"] = "gemini"
    settings.write_text(json.dumps(values))
for row in [profile["orchestrator"], *profile["seats"]]:
    cli = row["cli"]
    if not row["command"].startswith(cli + " "):
        raise ValueError("Unrecognized launcher")
    row["command"] = str(tools / cli) + row["command"][len(cli) :]
    if cli == "agy":
        row["command"] = row["command"].replace("{model}", "gemini-api://{model}")
roster.write_text(json.dumps(profile))
for name, route in routes.items():
    cli = route["cli"]
    if cli not in ("claude", "agy", "pi", "codex", "cursor-agent"):
        raise ValueError("Unsupported CLI")
    real = shutil.which(cli)
    if not real:
        raise RuntimeError("Missing CLI")
    route["binary"] = real
    if cli in {"pi", "cursor-agent"}:
        subprocess.run(
            ["seat-proxy", cli, str(roster)],
            env={**os.environ, **route["env"]},
            check=True,
        )
    shim = tools / cli
    shim.write_text("""#!/usr/bin/python3
import json,os,sys
from pathlib import Path
seat=os.environ.get('TEAM_SEAT')
cli=Path(sys.argv[0]).name
routes=json.loads(Path('/tmp/hub-routes.json').read_text())
if seat not in routes or routes[seat]['cli']!=cli:
    sys.exit("Use the assigned CLI for this seat")
route=routes[seat]
os.environ.update(route['env'])
os.environ['LANE_PLUGIN']='/opt/plugin'
args=sys.argv[1:]
if cli=="cursor-agent":
    os.environ["GROK_AGENT_HOST_RUNTIME_DIR"]=str(Path.home()/".gym-grok"/seat)
if cli=='codex':
    if args[:5]==['exec','--sandbox','read-only','review','--base'] and Path('/tmp/review-host').is_file():
        os.execv('/usr/bin/python3',['python3','/tmp/local-review.py',*args])
    args=['-c','model_provider="gym"','-c','model_providers.gym.name="gym"','-c','model_providers.gym.wire_api="responses"','-c','model_providers.gym.env_key="OPENAI_API_KEY"','-c','model_providers.gym.base_url='+json.dumps(os.environ["OPENAI_BASE_URL"]),*args]
opening=Path("/tmp/opening-"+seat)
if opening.exists():
    if cli!="claude":
        sys.exit("Unexpected opening recipient")
    initial_args=json.loads(opening.read_text())
    opening.unlink()
    args.extend(initial_args)
Path("/tmp/started-"+seat).write_text(json.dumps(dict(cli=cli,pid=os.getpid())))
os.execv(route["binary"],[route["binary"],*args])
""")
    shim.chmod(0o700)
source.write_text(json.dumps(routes))
claude = home / ".claude.json"
config = json.loads(claude.read_text()) if claude.exists() else {}
for folder in ("/workspace", "/home/agent/workspace/general-environments"):
    config.setdefault("projects", {}).setdefault(folder, {})[
        "hasTrustDialogAccepted"
    ] = True
claude.write_text(json.dumps(config))
