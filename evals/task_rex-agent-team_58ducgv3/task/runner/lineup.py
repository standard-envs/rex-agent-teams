"""Materialize the operator's roster for the installed Rex lineup."""

import json
from pathlib import Path
import sys

p = Path("/opt/plugin/lineups")
group = json.loads((p / "mac.json").read_text())
base = json.loads((p / group["roster"]).read_text())
group["roster"] = "trial-roster.json"
models = json.loads(sys.argv[1])
for name, seat in [
    ("orchestrator", base["orchestrator"]),
    *[(f"agent{i}", s) for i, s in enumerate(base["seats"], 1)],
]:
    if seat["cli"] == "claude" and seat["model"] != models[name]:
        seat.update(
            model=models[name],
            reasoning="",
            command=seat["command"].replace(" --effort {reasoning}", ""),
        )
Path("/tmp/trial-roster.json").write_text(json.dumps(base))
Path("/tmp/trial-lineup.json").write_text(json.dumps(group))
