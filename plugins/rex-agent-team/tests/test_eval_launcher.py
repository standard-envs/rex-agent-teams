"""The roll call runs independently of an unrelated Harbor on PATH."""
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


def test_roll_call_bootstraps_and_routes_seats_and_judge(tmp_path):
    source = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx"
    # A directory-level pin would change the interpreter for unrelated Rex commands.
    assert not (source / ".python-version").exists()
    (tmp_path / "python3").symlink_to(sys.executable)
    folder = tmp_path / "roll call"
    folder.mkdir()
    (folder / ".env").write_text(
        "LANE_PROXY=https://example.org\nLANE_PROXY_KEY=private-key\n"
        "REWARDKIT_JUDGE=claude-code\nREWARDKIT_MODEL=example\n"
    )
    uv = tmp_path / "uv"
    uv.write_text("""#!/bin/sh
set -eu
test -z "${OPENAI_API_KEY:-}${ANTHROPIC_API_KEY:-}${GEMINI_API_KEY:-}"
if [ "$1" = venv ]; then
    printf "venv=%s\\n" "$3"
    mkdir -p "$4/bin"
    touch "$4/bin/python"
    exit 0
fi
test "$1 $2" = "pip sync"
test -f ./task.toml
for wheel in $(grep '^./vendor/.*whl$' "$6"); do test -f "$wheel"; done
test -z "${TEAM_MODEL_UPSTREAM_KEY:-}"
printf '%s\\n' "$@"
bin=$(dirname "$4")
cat > "$bin/harbor" <<'EOF'
#!/bin/sh
set -eu
test -z "${PYTHONHOME:-}${PYTHONPATH:-}"
test "$TEAM_MODEL_UPSTREAM" = https://example.org
test "$TEAM_MODEL_UPSTREAM_KEY" = private-key
printf '%s\\n' "$@"
EOF
chmod +x "$bin/harbor"
""")
    uv.chmod(0o755)
    result = subprocess.run([source / "start.sh", "--dry-run"], cwd=tmp_path,
                            env={"PATH": f"{tmp_path}:{os.environ['PATH']}",
                                 "REX_RUN_DIR": str(folder), "OPENAI_API_KEY": "unused", "ANTHROPIC_API_KEY": "unused",
                                 "GEMINI_API_KEY": "unused",
                                 "PYTHONPATH": "/other/packages", "PYTHONHOME": "/invalid/interpreter",
                                 "TEAM_MODEL_UPSTREAM": "https://incomplete.invalid"},
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    task = source / "task"
    lock = task / "requirements.lock"
    assert "pip\nsync" in result.stdout and str(lock) in result.stdout
    assert f"venv={lock.read_text().splitlines()[0].split()[-1]}" in result.stdout
    assert any(line.startswith("./vendor/team_harness-") for line in lock.read_text().splitlines())
    assert f"-p\n{task}\n-o\n{folder / 'jobs'}" in result.stdout
    assert "team_harness.harbor:TeamAgent" in result.stdout
    assert "ANTHROPIC_AUTH_TOKEN=${TEAM_MODEL_UPSTREAM_KEY}" in result.stdout
    assert "--allow-verifier-host\nexample.org" in result.stdout
    assert "private-key" not in result.stdout + result.stderr


def test_roll_call_rejects_remote_http_before_setup_or_check(tmp_path):
    source = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx"
    (tmp_path / ".env").write_text("LANE_PROXY=http://proxy.invalid\nLANE_PROXY_KEY=test-only\n")
    for flag in ("--dry-run", "--check"):
        result = subprocess.run([source / "start.sh", flag], cwd=tmp_path,
                                env={"PATH": os.environ["PATH"], "REX_RUN_DIR": str(tmp_path)}, text=True, capture_output=True)
        assert result.returncode and "Use HTTPS" in result.stderr
        assert "test-only" not in result.stderr + result.stdout


def test_roll_call_help_before_setup(tmp_path):
    source = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx"
    for flag in ("-h", "--help"):
        result = subprocess.check_output([source / "start.sh", flag],
                                         env={"PATH": os.environ["PATH"], "REX_RUN_DIR": str(tmp_path)}, text=True)
        assert "--setup" in result and "--dry-run" in result
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("package", ["task_rex-agent-team_zjzk2evx", "task_rex-agent-team_avddxkym"])
def test_packaged_launchers_never_install_through_linked_cache(tmp_path, package):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".eval-venv").symlink_to(outside, target_is_directory=True)
    installer = tmp_path / "uv"
    installer.write_text("#!/bin/sh\nexit 77\n")
    installer.chmod(0o755)
    script = Path(__file__).resolve().parents[3] / "evals" / package / "task/run_team.py"
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import runpy, sys; runpy.run_path(sys.argv[1])['runtime']()", script],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "REX_RUN_DIR": str(tmp_path)},
        capture_output=True, text=True,
    )
    assert not list(outside.iterdir()), package
    assert result.returncode and "linked virtual environment" in result.stderr


def test_judge_install_rejects_a_different_patch_with_the_same_prefix(tmp_path, monkeypatch):
    task = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx/task"
    module = runpy.run_path(str(task / "tests/install_judge_clis.py"))
    payload = b"#!/bin/sh\necho '1.4.20'\n"
    monkeypatch.setitem(module["install"].__globals__, "fetch", lambda url: payload)
    artifact = {"digest": "sha256:" + hashlib.sha256(payload).hexdigest()}
    judge = {"judge": "agy", "binary": "agy", "artifacts": {"AMD64": artifact}}
    with pytest.raises(module["InstallRefused"], match="1.4.20"):
        module["install"]({**judge, "version": "1.4.2"}, "AMD64", tmp_path)
    module["install"]({**judge, "version": "1.4.20"}, "AMD64", tmp_path)


def test_judge_install_rejects_invalid_artifacts_before_writing(tmp_path, monkeypatch, capsys):
    import io
    import tarfile

    task = Path(__file__).resolve().parents[3] / "evals/task_rex-agent-team_zjzk2evx/task"
    module = runpy.run_path(str(task / "tests/install_judge_clis.py"))
    monkeypatch.setenv("TARGETARCH", "unsupported")
    assert module["main"](["install", str(tmp_path)]) == 1
    assert "unsupported TARGETARCH" in capsys.readouterr().err

    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz"):
        pass
    payload = archive.getvalue()
    monkeypatch.setitem(module["install"].__globals__, "fetch", lambda url: payload)
    artifact = {"digest": "sha256:" + "0" * 64, "member": "bin/agy"}
    judge = {"judge": "agy", "binary": "agy", "artifacts": {"AMD64": artifact}}
    with pytest.raises(module["InstallRefused"], match="!= pinned"):
        module["install"](judge, "AMD64", tmp_path)
    artifact["digest"] = "sha256:" + hashlib.sha256(payload).hexdigest()
    with pytest.raises(module["InstallRefused"], match="no file bin/agy"):
        module["install"](judge, "AMD64", tmp_path)
    assert not list(tmp_path.iterdir())
