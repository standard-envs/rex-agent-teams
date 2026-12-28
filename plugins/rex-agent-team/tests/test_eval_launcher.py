"""The eval launchers set up only in their own folder, build for the chip they run on and start the agents a run picks."""
import copy
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tomllib

import pytest


def test_user_model_launcher_never_installs_through_a_linked_cache(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".eval-venv").symlink_to(outside, target_is_directory=True)
    installer = tmp_path / "uv"
    installer.write_text("#!/bin/sh\nexit 77\n")
    installer.chmod(0o755)
    script = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_avddxkym/task/run_team.py"
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import runpy, sys; runpy.run_path(sys.argv[1])['runtime']()", script],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "REX_RUN_DIR": str(tmp_path)},
        capture_output=True, text=True,
    )
    assert not list(outside.iterdir())
    assert result.returncode and "linked virtual environment" in result.stderr


@pytest.mark.parametrize("chip", ["linux/arm64", "linux/amd64"])
def test_eval_images_are_built_for_the_chip_docker_runs_on(tmp_path, chip):
    docker = tmp_path / "docker"
    docker.write_text(f'#!/bin/sh\n[ "$1" = version ] && echo {chip}\n[ "$1" = build ] && echo "$3" >>"{tmp_path}/built"\nexit 0\n')
    docker.chmod(0o755)
    script = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_58ducgv3/task/build.py"
    subprocess.run([sys.executable, "-I", script], env={"PATH": f"{tmp_path}:{os.environ['PATH']}"}, check=True)
    assert (tmp_path / "built").read_text().split() == [chip, chip]


STARTUP, SPRINT = "task_rex-agent-team_58ducgv3", "task_rex-agent-team_avddxkym"


def started(edits, name=STARTUP):
    """An eval's roster before and after its task.toml rows, with *edits*, are applied."""
    task = Path(__file__).resolve().parents[3] / "evals" / name / "task"
    before = json.loads((task / "environment/plugin/lineups/mac-roster.json").read_text())
    rows = tomllib.loads((task / "task.toml").read_text())["metadata"]["team"]["members"]
    picks = {r["name"]: {k: r.get(k, "") for k in ("cli", "model", "reasoning")} | edits.get(r["name"], {}) for r in rows}
    after = copy.deepcopy(before)
    changed = runpy.run_path(str(task / "runner/lineup.py"))["pick"](after, picks)
    return before, after, changed


def test_the_authored_rows_start_the_roster_as_it_is():
    before, after, changed = started({})
    assert after == before and changed == {}


def test_the_sprint_moves_only_its_claude_agents_to_their_model():
    before, after, changed = started({}, SPRINT)
    assert changed == {name: {"cli": "claude", "model": "deepseek-flash"} for name in ("orchestrator", "agent1", "agent2", "agent3")}
    assert after["seats"][3:] == before["seats"][3:]
    assert all("--effort" not in seat["command"] for seat in (after["orchestrator"], *after["seats"][:3]))


@pytest.mark.parametrize("name", [STARTUP, SPRINT])
@pytest.mark.parametrize("agent", ["agent7", "agent8", "agent6"])
def test_an_effort_changed_alone_reaches_the_start_line(name, agent):
    before, after, changed = started({agent: {"reasoning": "low"}}, name)
    old, new = (roster["seats"][int(agent[5:]) - 1] for roster in (before, after))
    line = new["command"].replace("{model}", new["model"]).replace("{reasoning}", new["reasoning"])
    assert agent in changed and new["reasoning"] == "low" != old["reasoning"]
    assert "low" in line and old["reasoning"] not in line


@pytest.mark.parametrize("model", ["gemini-4-neon-high", "gemini-4-neon-low", "gemini-4-neon"])
def test_a_picked_level_replaces_the_one_in_the_models_name(model):
    for name in (STARTUP, SPRINT):
        _, after, changed = started({"agent7": {"model": model, "reasoning": "low"}}, name)
        assert changed["agent7"] == {"cli": "agy", "model": "gemini-4-neon-low"}
        assert after["seats"][6]["model"] == "gemini-4-neon-{reasoning}"


def test_one_pick_changes_only_its_own_agent():
    before, after, changed = started({"agent3": {"cli": "codex", "model": "gpt-6-luna", "reasoning": "low"}})
    seat = after["seats"].pop(2)
    before["seats"].pop(2)
    assert after == before
    assert changed == {"agent3": {"cli": "codex", "model": "gpt-6-luna"}}
    line = seat["command"].replace("{model}", seat["model"]).replace("{reasoning}", seat["reasoning"])
    assert line.startswith("codex ") and "gpt-6-luna" in line and "low" in line and "claude" not in line


def test_a_cli_the_lane_does_not_have_is_refused_by_name():
    with pytest.raises(SystemExit, match="agent3: this lane has no start command for opencode"):
        started({"agent3": {"cli": "opencode", "model": "gpt-6-luna", "reasoning": ""}})


@pytest.mark.parametrize("name", [STARTUP, SPRINT])
def test_a_run_with_no_judge_set_grades_with_the_evals_own(name):
    script = Path(__file__).resolve().parents[3] / "evals" / name / "task/run_team.py"
    pick = runpy.run_path(str(script))["pick_judge"]
    unset = {}
    assert pick(unset) == "claude-code"
    assert unset == {"REWARDKIT_JUDGE": "claude-code", "REWARDKIT_MODEL": "claude-opus-5-5", "CLAUDE_CODE_MODEL_EFFORT": "medium"}
    chosen = {"REWARDKIT_JUDGE": "codex", "REWARDKIT_MODEL": "gpt-6-luna"}
    assert pick(chosen) == "codex"
    assert chosen == {"REWARDKIT_JUDGE": "codex", "REWARDKIT_MODEL": "gpt-6-luna"}
