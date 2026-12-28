"""Setup inside a disposable operator-owned lane before any task prompt is sent."""

import json
import os
import re
import shutil
import secrets
import subprocess
import socket
import sys
import time
from pathlib import Path

os.umask(0o077)
home = Path.home()
routes = json.loads(sys.argv[1])
endpoint = Path("/run/rex-start.sock")
while not endpoint.is_socket():
    time.sleep(0.05)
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
configured_clis = set()
for name, route in routes.items():
    cli = route["cli"]
    if cli not in ("claude", "agy", "pi", "codex", "cursor-agent"):
        raise ValueError("Unsupported CLI")
    if (cli, route["proxy"]) in configured_clis:
        continue
    configured_clis.add((cli, route["proxy"]))
    real = shutil.which(cli)
    if not real:
        raise RuntimeError("Missing CLI")
    if cli in {"pi", "cursor-agent"}:
        subprocess.run(
            ["seat-proxy", cli, str(roster)],
            env={
                **os.environ,
                "TEAM_MODEL_PROXY": route["proxy"],
                "TEAM_MODEL_PROXY_KEY": "$TEAM_MODEL_PROXY_KEY",
            },
            check=True,
        )
    if cli == "cursor-agent":
        # When TEAM_MODEL_OVERRIDE / TEAM_MODEL_REPLACEMENTS swaps cursor-agent to a literal model
        # ID (such as "deepseek-flash" without a "-{reasoning}" suffix), ensure its exact config
        # table routes through this seat's Hub proxy.
        grok_cfg = home / ".grok/config.toml"
        existing = grok_cfg.read_text() if grok_cfg.exists() else ""
        proxy_url = route["proxy"] + "/v1"
        base_url_re = re.compile(
            rf"(?m)^[ \t]*base_url[ \t]*=[ \t]*{re.escape(json.dumps(proxy_url))}[ \t]*$"
        )
        env_key_re = re.compile(r'(?m)^[ \t]*env_key[ \t]*=[ \t]*"TEAM_MODEL_PROXY_KEY"[ \t]*$')
        seen_models = {}
        updated = existing
        changed = False
        for row in [profile["orchestrator"], *profile["seats"]]:
            if row.get("cli") != "cursor-agent":
                continue
            raw_model = str(row.get("model") or "")
            effort = str(row.get("reasoning") or "high")
            eff = raw_model.replace("{reasoning}", str(row.get("reasoning") or ""))
            if not eff:
                continue
            # Preserve seat-proxy's upstream model ID (`grok-4.7` for `grok-4.7-{reasoning}` or
            # `grok-4.7-<effort>`), while keeping literal overrides like `deepseek-flash` verbatim.
            api_model = re.sub(r"-\{reasoning\}$", "", raw_model)
            if api_model == raw_model and api_model.startswith("grok-4.7-"):
                api_model = re.sub(r"-(low|medium|high|xhigh)$", "", api_model)
            if eff in seen_models:
                if seen_models[eff] != (api_model, effort):
                    raise ValueError(
                        f"Conflicting cursor-agent config for model {eff!r}: "
                        f"{seen_models[eff]!r} vs {(api_model, effort)!r}"
                    )
                continue
            seen_models[eff] = (api_model, effort)
            header = f"[model.{json.dumps(eff)}]"
            extra = (
                'context_window = 500000\nmodel_family = "xai"\n'
                if api_model.startswith("grok-4.7")
                else ""
            )
            block = (
                f"{header}\nmodel = {json.dumps(api_model)}\nbase_url = {json.dumps(proxy_url)}\n"
                f'env_key = "TEAM_MODEL_PROXY_KEY"\nreasoning_effort = {json.dumps(effort)}\n{extra}'
            )
            section_re = re.compile(
                rf"(?ms)^[ \t]*{re.escape(header)}[ \t]*\r?\n.*?(?=^[ \t]*\[|\Z)"
            )
            matches = list(section_re.finditer(updated))
            if len(matches) == 1:
                section_body = matches[0].group(0)
                has_grok_meta = not api_model.startswith("grok-4.7") or (
                    re.search(
                        r"(?m)^[ \t]*context_window[ \t]*=[ \t]*500000[ \t]*$",
                        section_body,
                    )
                    and re.search(
                        r'(?m)^[ \t]*model_family[ \t]*=[ \t]*"xai"[ \t]*$',
                        section_body,
                    )
                )
                if (
                    re.search(
                        rf"(?m)^[ \t]*model[ \t]*=[ \t]*{re.escape(json.dumps(api_model))}[ \t]*$",
                        section_body,
                    )
                    and base_url_re.search(section_body)
                    and env_key_re.search(section_body)
                    and re.search(
                        rf"(?m)^[ \t]*reasoning_effort[ \t]*=[ \t]*{re.escape(json.dumps(effort))}[ \t]*$",
                        section_body,
                    )
                    and has_grok_meta
                ):
                    continue
            if matches:
                updated = section_re.sub("", updated)
            updated = (updated.rstrip("\n") + "\n\n" if updated.strip() else "") + block
            changed = True
        if changed:
            grok_cfg.parent.mkdir(parents=True, exist_ok=True)
            grok_cfg.write_text(updated.rstrip("\n") + "\n")
    if cli == "pi":
        # Register any overridden non-built-in model ID (e.g. grok-4.7-high) missing from Pi's
        # catalog so `pi --model <provider>/<override>` resolves through the Hub, while never
        # overwriting Pi's built-in DeepSeek catalog entries (which carry 1M context / 384K output).
        models_file = home / ".pi/agent/models.json"
        models_data = json.loads(models_file.read_text())
        pi_providers = models_data.get("providers") or {}
        if isinstance(pi_providers, dict) and pi_providers:
            builtin_by_provider = {"deepseek": {"deepseek-flash", "deepseek-v4-pro"}}
            listed = subprocess.run(
                [real, "--list-models"],
                capture_output=True,
                text=True,
            )
            if listed.returncode == 0:
                for line in listed.stdout.splitlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 2:
                        builtin_by_provider.setdefault(parts[0], set()).add(parts[1])
            pi_models = sorted(
                {
                    str(row.get("model") or "").replace("{reasoning}", str(row.get("reasoning") or ""))
                    for row in [profile["orchestrator"], *profile["seats"]]
                    if row.get("cli") == "pi"
                }
                - {""}
            )
            changed = False
            for prov_name, prov in pi_providers.items():
                if not isinstance(prov, dict):
                    continue
                registered = list(prov.get("models") or [])
                seen_ids = {
                    m.get("id") for m in registered if isinstance(m, dict)
                } | builtin_by_provider.get(prov_name, set())
                prov_changed = False
                for mid in pi_models:
                    bare = mid.split("/", 1)[1] if "/" in mid else mid
                    if bare not in seen_ids:
                        registered.append(
                            {
                                "id": bare,
                                "name": bare,
                                "api": "openai-completions",
                                "reasoning": True,
                            }
                        )
                        seen_ids.add(bare)
                        prov_changed = True
                if prov_changed:
                    prov["models"] = registered
                    changed = True
            if changed:
                models_file.write_text(json.dumps(models_data))
        # Pi treats bare names as literal API keys. Exercise its own resolver with
        # a disposable value before a session can spend credits or miss a turn.
        providers = json.loads(models_file.read_text())["providers"]
        if not providers:
            raise RuntimeError("No Pi proxy provider configured by seat-proxy")
        for provider in providers:
            canary = secrets.token_hex(24)
            checked = subprocess.run(
                [real, "auth", "print-api-key", "--provider", provider],
                env={**os.environ, "TEAM_MODEL_PROXY_KEY": canary},
                capture_output=True,
                text=True,
            )
            if checked.returncode or checked.stdout.strip() != canary:
                raise RuntimeError("Pi could not resolve its seat's Hub key")
    shim = tools / cli
    shim.write_text(
        """#!/usr/bin/python3
import json,os,sys,socket
from pathlib import Path
seat=os.environ.get('TEAM_SEAT')
cli=Path(sys.argv[0]).name
args=sys.argv[1:]
if cli=='codex':
    if args[:5]==['exec','--sandbox','read-only','review','--base'] and Path('/tmp/review-host').is_file():
        os.execv('/usr/bin/python3',['python3','/tmp/local-review.py',*args])
with socket.socket(socket.AF_UNIX) as sock:
    sock.connect("/run/rex-start.sock")
    sock.sendall((seat+"\\n").encode())
    with sock.makefile("rb") as stream:
        route=json.load(stream)
if route["cli"]!=cli:
    sys.exit("Use the assigned CLI for this seat")
os.environ.update(route['env'])
os.environ['LANE_PLUGIN']='/opt/plugin'
if cli=="cursor-agent":
    os.environ["GROK_AGENT_HOST_RUNTIME_DIR"]=str(Path.home()/".gym-grok"/seat)
if cli=='codex':
    args=['-c','model_provider="gym"','-c','model_providers.gym.name="gym"','-c','model_providers.gym.wire_api="responses"','-c','model_providers.gym.env_key="OPENAI_API_KEY"','-c','model_providers.gym.base_url='+json.dumps(os.environ["OPENAI_BASE_URL"]),*args]
opening=Path("/tmp/opening-"+seat)
if opening.exists():
    if cli not in ("claude","pi"):
        sys.exit("Unexpected opening recipient")
    initial_args=json.loads(opening.read_text())
    opening.unlink()
    args.extend(initial_args)
Path("/tmp/started-"+seat).write_text(json.dumps(dict(cli=cli,pid=os.getpid())))
os.execv(BINARY,[BINARY,*args])
""".replace("BINARY", repr(real))
    )
    compile(shim.read_text(), str(shim), "exec")
    shim.chmod(0o700)
if sys.argv[2:] == ["--preflight"]:
    # Exercise the same barrier with unbillable Hub routes, without launching CLIs.
    clients = {}
    for name in routes:
        client = socket.socket(socket.AF_UNIX)
        client.connect(str(endpoint))
        client.sendall((name + "\n").encode())
        clients[name] = client
    for name, client in clients.items():
        with client, client.makefile("rb") as stream:
            response = json.load(stream)
            if (
                response["cli"] != routes[name]["cli"]
                or not response["env"]["TEAM_MODEL_PROXY_KEY"]
            ):
                raise RuntimeError("Bad startup route")
    # Replace shims with zero-model stubs so preflight can start the native Rex
    # lane and inspect the lead's live shell without ever launching a CLI.
    for cli_shim in tools.iterdir():
        cli_shim.write_text("#!/bin/sh\nexit 0\n")
        cli_shim.chmod(0o700)
claude = home / ".claude.json"
config = json.loads(claude.read_text()) if claude.exists() else {}
for folder in ("/workspace", os.path.realpath("/workspace")):
    config.setdefault("projects", {}).setdefault(folder, {})[
        "hasTrustDialogAccepted"
    ] = True
claude.write_text(json.dumps(config))
