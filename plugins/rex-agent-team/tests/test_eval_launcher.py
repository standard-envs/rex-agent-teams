"""The eval launchers set up only in their own folder and build for the chip they run on."""
import os
from pathlib import Path
import subprocess
import sys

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
