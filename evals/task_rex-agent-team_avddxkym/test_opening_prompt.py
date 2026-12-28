"""The lead's first message is the recorded request, then the user's words on deciding alone."""

import json
from pathlib import Path
from runpy import run_path
import sys
import unittest

TASK = Path(__file__).parent / "task"
sys.path.insert(0, str(TASK / "runner"))
LAUNCH = run_path(str(TASK / "runner/launch.py"))
MAP = TASK / "environment/operator_inputs/runtime-map.json"


class OpeningPrompt(unittest.TestCase):
    def opening(self, **config):
        """What the launcher sends each seat for the packaged request."""
        given = dict(map=MAP, map_sha256=LAUNCH["sha"](MAP), inputs=TASK / "environment/initial_state", **config)
        return LAUNCH["opening"](given, [dict(name="orchestrator", cli="claude")])

    def test_the_lead_is_told_to_decide_alone(self):
        """In the 28 December Sprint the lead stopped early to ask the user."""
        recorded = self.opening()["orchestrator"]
        sent = self.opening(unattended=True)
        assert list(sent) == ["orchestrator"]
        assert recorded.startswith("/rex-agent-team:start-team ")
        assert sent["orchestrator"].startswith(recorded)
        added = sent["orchestrator"].removeprefix(recorded)
        assert "full discretion" in added and "Nobody is around to answer questions" in added
        assert "wind-down skill" in added and added.endswith("finish with lane-done.")

    def test_the_recorded_request_is_left_as_it_was(self):
        """The packaged request is evidence of the real run, so nothing is written into it."""
        message = json.loads(MAP.read_text())["replay"]["opening"]["message"]
        assert "full discretion" not in message


if __name__ == "__main__":
    unittest.main()
