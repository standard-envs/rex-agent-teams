"""The roll call runs independently of an unrelated Harbor on PATH."""
import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib


def test_roll_call_bootstraps_and_routes_seats_and_judge(tmp_path):
    source = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx"
    # A directory-level pin would change the interpreter for unrelated Rex commands.
    assert not (source / ".python-version").exists()
    (tmp_path / "python3").symlink_to(sys.executable)
    folder = tmp_path / "roll call"
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns("task", "jobs", ".env", ".eval-venv", ".venv"))
    (folder / ".env").write_text(
        "TEAM_HARNESS_GIT_URL=https://example.org/org/runtime.git\n"
        "HARBOR_GIT_URL=https://example.org/org/harbor.git\n"
        "LANE_PROXY=https://example.org\nLANE_PROXY_KEY=private-key\n"
        "REWARDKIT_JUDGE=claude-code\nREWARDKIT_MODEL=example\n"
    )
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
test -z "${OPENAI_API_KEY:-}${ANTHROPIC_API_KEY:-}${GEMINI_API_KEY:-}"
if [ "$1" = venv ]; then
    test "$3" = "$(head -n 1 "$(dirname "$4")/requirements.lock" | cut -d " " -f 3)"
    mkdir -p "$4/bin"
    touch "$4/bin/python"
    exit 0
fi
test "$1 $2" = "pip sync"
test "$HARBOR_GIT_URL" = https://example.org/org/harbor.git
test -z "${TEAM_MODEL_UPSTREAM_KEY:-}"
printf '%s\\n' "$@"
bin=$(dirname "$4")
cat > "$bin/harbor" <<'EOF'
#!/bin/sh
set -eu
test "$TEAM_MODEL_UPSTREAM" = https://example.org
test "$TEAM_MODEL_UPSTREAM_KEY" = private-key
printf '%s\\n' "$@"
EOF
chmod +x "$bin/harbor"
""")
    uv.chmod(0o755)
    result = subprocess.run([folder / "start.sh", "--dry-run"], cwd=tmp_path,
                            env={"PATH": f"{tmp_path}:{os.environ['PATH']}",
                                 "OPENAI_API_KEY": "unused", "ANTHROPIC_API_KEY": "unused",
                                 "GEMINI_API_KEY": "unused",
                                 "TEAM_MODEL_UPSTREAM": "https://incomplete.invalid"},
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert "pip\nsync" in result.stdout and str(folder / "requirements.lock") in result.stdout
    assert "team-harness @ git+${TEAM_HARNESS_GIT_URL}@" in (folder / "requirements.lock").read_text()
    assert "team_harness.harbor:TeamAgent" in result.stdout
    assert "ANTHROPIC_AUTH_TOKEN=${TEAM_MODEL_UPSTREAM_KEY}" in result.stdout
    assert "--allow-verifier-host\nexample.org" in result.stdout
    assert "private-key" not in result.stdout + result.stderr


def test_roll_call_rejects_remote_http_before_setup_or_check(tmp_path):
    source = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx"
    for name in ("run_team.py", "start.sh"):
        shutil.copy2(source / name, tmp_path / name)
    (tmp_path / ".env").write_text("LANE_PROXY=http://proxy.invalid\nLANE_PROXY_KEY=test-only\n")
    for flag in ("--dry-run", "--check"):
        result = subprocess.run([tmp_path / "start.sh", flag], cwd=tmp_path,
                                env={"PATH": os.environ["PATH"]}, text=True, capture_output=True)
        assert result.returncode and "Use HTTPS" in result.stderr
        assert "test-only" not in result.stderr + result.stdout


def test_roll_call_help_before_setup(tmp_path):
    source = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx"
    for name in ("run_team.py", "start.sh"):
        shutil.copy2(source / name, tmp_path / name)
    tests = tmp_path / "task/tests"
    tests.mkdir(parents=True)
    (tests / "judge.toml").touch()
    for flag in ("-h", "--help"):
        result = subprocess.check_output([tmp_path / "start.sh", flag],
                                         env={"PATH": os.environ["PATH"]}, text=True)
        assert "--setup" in result and "--dry-run" in result
    assert not (tmp_path / ".env").exists()


def test_roll_call_approves_every_base_image_by_digest():
    task = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx/task"
    bases = set()
    for recipe in ("environment/Dockerfile", "tests/Dockerfile"):
        bases |= set(re.findall(r"^FROM (\S+)", (task / recipe).read_text(), re.M))
    # A hosted build refuses a base image missing from this table, and a row no recipe uses.
    approved = tomllib.loads((task / "task.toml").read_text())["metadata"]["ge"]["source_images"]
    assert len(bases) == 3 and set(approved) == bases
    for base, image in approved.items():
        assert re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+/[a-z0-9/_-]+@sha256:[0-9a-f]{64}", image)
        if "@" in base:
            assert image.endswith("/" + base.split(":")[0] + "@" + base.split("@")[1])


def test_roll_call_grader_expects_the_lineup():
    task = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx/task"
    members = tomllib.loads((task / "task.toml").read_text())["metadata"]["team"]["members"]
    grader = ast.parse((task / "tests/rubric/initialization/registration.py").read_text())
    roster = next(ast.literal_eval(node.value) for node in grader.body
                  if isinstance(node, ast.Assign) and node.targets[0].id == "ROSTER")
    assert roster == {member["name"]: (member["cli"], member["model"]) for member in members}
