"""A fake `rex` for the launcher and board tests: a model of Rex servers, sessions, windows and
terminal blocks kept in $FAKE_REX_STATE/state.json, with every call logged to calls.jsonl.

Each call's `-S HOST` picks the server ("" is the local one); a session lives on one server.
It answers the calls rexcli.py makes, in the JSON shapes the real CLI prints:

  ls --json                          {"sessions": [{session_id, label}]}
  session inspect S --json           {session_id, label, windows: [{window_id, label, layers:
                                      [{blocks: [{block_id, label, creator_name}]}]}]}
  new LABEL -c DIR --window W --json {session_id, label, initial_windows: [{window_id, block_ids}]}
  window new L -s S -c DIR ... --json {window_id, block_ids}
  split -s A -b A --split=right|below --ratio N --label L -c DIR --focus=false --json
                                      {block_ids}: a pane beside block A, in A's window
  block rename -s B B LABEL           the block's label (a block nobody named is `shell`)
  window rename -s S W LABEL / window close -s S W / kill S
  send -s B -b B -- TEXT              appends TEXT to the block's input
  send-key -s B -b B enter            the input becomes a typed line (block["lines"])
  open URL                            exits 1 when the state dir holds `open-refused`
  capture / block call program_status for team.py, from screens/<block>.txt and status/<block>

A block of a window with label `` is unlabelled; `S` may be a session's id or label, as in Rex.
Anything else exits 3, so a call the code was not meant to make fails the test.
"""

import json
import os
import sys
from pathlib import Path

state_dir = Path(os.environ["FAKE_REX_STATE"])
state_dir.mkdir(parents=True, exist_ok=True)
path = state_dir / "state.json"
st = json.loads(path.read_text()) if path.exists() else {"next": 100, "sessions": []}
argv = sys.argv[1:]
with (state_dir / "calls.jsonl").open("a") as f:
    f.write(json.dumps(argv) + "\n")

server = ""
if argv[:1] == ["-S"]:
    server, argv = argv[1], argv[2:]
# --json is an option only before `--`; after it, it belongs to the block's command
cut = argv.index("--") if "--" in argv else len(argv)
argv = [a for a in argv[:cut] if a != "--json"] + argv[cut:]


def fail(msg, code=1):
    sys.stderr.write(f"Error: {msg}\n")
    sys.exit(code)


def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None


def new_id(kind):
    st["next"] += 1
    return f"{kind}:0000-{st['next']}"


def here():
    return [s for s in st["sessions"] if s.get("server", "") == server]


def session(ref):
    hits = [s for s in here() if ref in (s["session_id"], s["label"])]
    if not hits:
        fail(f'session target "{ref}" not found')
    return hits[0]


def window_of(ref):
    for s in here():
        for w in s["windows"]:
            for b in w["blocks"]:
                if b["block_id"] == ref:
                    return w
    fail(f'block target "{ref}" not found', 3)


def block_of(ref):
    return next(b for b in window_of(ref)["blocks"] if b["block_id"] == ref)


def make_block(cwd, command, label="shell"):
    return {"block_id": new_id("block"), "label": label, "cwd": cwd, "input": "", "lines": [],
            "command": command}


def make_window(label, cwd, command):
    b = make_block(cwd, command)
    return {"window_id": new_id("window"), "label": label, "blocks": [b]}


def after_dashes():
    return argv[argv.index("--") + 1 :] if "--" in argv else []


def save_and_print(obj=None):
    path.write_text(json.dumps(st))
    if obj is not None:
        print(json.dumps(obj))


cmd = argv[0]
if cmd == "ls":
    save_and_print({"sessions": [{"session_id": s["session_id"], "label": s["label"]} for s in here()]})
elif cmd == "session" and argv[1] == "inspect":
    s = session(argv[2])
    windows = [
        {
            "window_id": w["window_id"],
            "label": w["label"],
            "layers": [{"blocks": [{"block_id": b["block_id"], "label": b.get("label", "shell"),
                                    "creator_name": "rex.terminal"}
                                   for b in w["blocks"]]}],
        }
        for w in s["windows"]
    ]
    save_and_print({"session_id": s["session_id"], "label": s["label"], "windows": windows})
elif cmd == "new":
    label = argv[1]
    w = make_window(opt("--window") or "", opt("-c"), after_dashes())
    s = {"session_id": new_id("session"), "label": label, "server": server, "cwd": opt("-c"),
         "windows": [w]}
    st["sessions"].append(s)
    save_and_print({"session_id": s["session_id"], "label": label,
                    "initial_windows": [{"window_id": w["window_id"],
                                         "block_ids": [w["blocks"][0]["block_id"]]}]})
elif cmd == "window" and argv[1] == "new":
    s = session(opt("-s"))
    w = make_window(argv[2], opt("-c"), after_dashes())
    w["focus"] = "--focus=false" not in argv
    s["windows"].append(w)
    save_and_print({"window_id": w["window_id"], "block_ids": [w["blocks"][0]["block_id"]]})
elif cmd == "split":
    anchor = opt("-b")
    if opt("-s") != anchor:  # rexcli passes the anchor block for both
        fail(f'session target "{opt("-s")}" is not block "{anchor}"', 3)
    split = next((a.split("=", 1)[1] for a in argv if a.startswith("--split=")), None)
    if split not in ("right", "below") or not opt("--ratio") or not opt("--label"):
        sys.exit(3)
    w = window_of(anchor)
    b = make_block(opt("-c"), [], opt("--label"))
    b["split"], b["ratio"], b["beside"] = split, int(opt("--ratio")), anchor
    w["blocks"].append(b)
    save_and_print({"block_ids": [b["block_id"]]})
elif cmd == "block" and argv[1] == "rename":
    if argv[-3] != opt("-s"):
        fail(f'session target "{opt("-s")}" is not block "{argv[-3]}"', 3)
    block_of(argv[-2])["label"] = argv[-1]
    save_and_print()
elif cmd == "window" and argv[1] == "rename":
    s = session(opt("-s"))
    for w in s["windows"]:
        if w["window_id"] == argv[-2]:
            w["label"] = argv[-1]
    save_and_print()
elif cmd == "window" and argv[1] == "close":
    s = session(opt("-s"))
    s["windows"] = [w for w in s["windows"] if w["window_id"] != argv[-1]]
    save_and_print()
elif cmd == "kill":
    s = session(argv[1])
    st["sessions"].remove(s)
    save_and_print()
elif cmd == "send":
    b = block_of(opt("-b"))
    b["input"] += after_dashes()[0]
    save_and_print()
elif cmd == "send-key":
    b = block_of(opt("-b"))
    if argv[-1] == "enter":
        b["lines"].append(b["input"])
        b["input"] = ""
    save_and_print()
elif cmd == "open":
    if (state_dir / "open-refused").exists():
        fail("remote control is off")
    save_and_print()
elif cmd == "capture":
    b = block_of(opt("-b"))
    p = state_dir / "screens" / (b["block_id"] + ".txt")
    sys.stdout.write(p.read_text() if p.exists() else "> \n")
elif cmd == "block" and argv[1] == "call" and "program_status" in argv:
    b = block_of(opt("-b"))
    p = state_dir / "status" / b["block_id"]
    print(json.dumps({"records": [{"state": p.read_text().strip()}] if p.exists() else []}))
else:
    sys.exit(3)
