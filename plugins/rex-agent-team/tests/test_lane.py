"""`./lane` and its helpers with stand-ins for Docker's cloud, its SSH and Postgres. A lane is deleted only when its copy passes every check."""

import hashlib
import io
import json
import os
import re
import shutil
import shlex
import signal
import sqlite3
import subprocess
import sys
import tarfile
import time
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "docker-sandbox-environments"
LOG = ".claude/projects/p/a.jsonl"
GOOD = {LOG: b"log", "lane-saved/counts": b"events|5\n"}


def copy_of(files, listed=None, link=None):
    """The .tgz a lane sends: its files, and the checksums of those it says it sent."""
    sums = {p: hashlib.sha256(b).hexdigest() for p, b in (files if listed is None else listed).items()}
    files = files | {"lane-saved/files.sha256": "".join(f"{s}  {p}\n" for p, s in sums.items()).encode()}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path, body in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
        if link:
            info = tarfile.TarInfo("link")
            info.type, info.linkname = tarfile.SYMTYPE, link
            tar.addfile(info)
    return out.getvalue()


# For a script run where it is, whose .env may be set up for Slack: what is given wins, empty too.
NO_SLACK = {"LANE_SLACK_TOKEN": "", "LANE_SLACK_USER": ""}


def lane_in(tmp):
    """The scripts that run on the Mac, in a folder with no one's own .env."""
    scripts = tmp.parent / "scripts"
    scripts.mkdir(exist_ok=True)
    for f in ("with-python", "workflow_outcomes.py", "secrets_hidden.py", "pg.py"):
        if not (scripts / f).exists():
            shutil.copy(HERE.parent / "scripts" / f, scripts)
    for f in ("lane", "watch", "settings", "secrets-workflow"):
        shutil.copy(HERE / f, tmp)
    shutil.copytree(HERE / "sync", tmp / "sync", ignore=shutil.ignore_patterns("*.log"))


def fake(tmp, **commands):
    """Stand-ins for commands, and an environment that finds them first."""
    (tmp / "bin").mkdir()
    for name, body in ({"security": ""} | commands).items():  # never this Mac's own Keychain
        if not body:
            (tmp / "bin" / name).symlink_to(shutil.which("true"))
            continue
        (tmp / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp / "bin" / name).chmod(0o755)
    return {"PATH": f"{tmp}/bin:{os.environ['PATH']}", "HOME": str(tmp), "LANE_SAVED": str(tmp / "saved")}


STAMP = "2026-01-05-090653"
# The one clock reading lane makes when it saves; any other date call is the real one.
DATE = f'[[ $1 != "+%F-%H%M%S %FT%T%z" ]] || {{ echo "{STAMP} 2026-01-05T09:06:53+0000"; exit; }}; exec /bin/date "$@"'


def end(tmp, tgz, ssh_exit=0, lane_env=None, answers="now\nn\n", **more):
    """Run ./lane rm, saying no to "Delete anyway?", and return what it asked Docker to delete.
    Each saved row it writes is a line in tmp/events; a tmp/rows-fail file makes that write fail."""
    lane_in(tmp)
    (tmp / "tgz").write_bytes(tgz)
    ssh = more.pop("ssh", f'[[ $* != *"bash -s" ]] || cat {tmp}/tgz; cat >/dev/null; exit {ssh_exit}')
    env = fake(
        tmp,
        sbx=f'echo "$*" >> {tmp}/sbx; [[ $* != *"ls --json"* ]] || echo \'[{{"name": "x", "id": "sbx_1"}}]\'',
        ssh=ssh,
        psql='q=$(cat); [[ $q != *shutdown-ready* ]] || { echo worker; [[ ! $ALL_READY ]] || echo lead; }; '
             '[[ $q != *"count(*)"* ]] || echo 5; [[ $q != *"insert into saved"* ]] || '
             f'{{ [[ ! -e {tmp}/rows-fail ]] || exit 1; echo "saved $*" >> {tmp}/events; }}; '
             f'[[ $q != *"jsonb_each(l.agents)"* ]] || cat {tmp}/seats',
        createdb="", rex="", pkill="", date=DATE, **more,
    ) | (lane_env or {})  # fmt: skip
    run = subprocess.run([tmp / "lane", "rm", "x"], check=False, input=answers, env=env, capture_output=True, text=True)
    return [c for c in (tmp / "sbx").read_text().splitlines() if " rm " in c], run


def manual(tmp, answers, **env):
    """The real Mac command and remote script, with a Rex roster and a rate-limited lead."""
    run_dir = tmp / "runs" / "this-run"
    run_dir.mkdir(parents=True)
    (run_dir / "lineup.json").write_text("{}")
    (run_dir / "store.json").write_text(json.dumps({"run": "this-run", "store": "fake", "team": "x"}))
    plugin = tmp / "custom plugin"
    (plugin / "bin").mkdir(parents=True)
    for name, body in {
        "team": """case "$3" in
            roster) echo '[{"tab":"lead"},{"tab":"worker"}]' ;;
            send) echo "$*" >> "$HOME/sent"
                if [[ $4 == lead && ! -e $HOME/attempted ]]; then
                    touch "$HOME/attempted"
                    exit "${LEAD_STATUS:-0}"
                fi ;;
            *) exit 2 ;;
        esac""",
        "board": """[[ $3 == left ]] || exit 2
            [[ -n $CLEAR ]] || { echo 'T67 taken'; exit 1; }
            if [[ $4 == --end ]]; then
                [[ $TEAM_SEAT == user && ! -f "$2/ended" && ! $NEW_WORK ]] || exit 1
                touch "$2/ended"
            fi""",
    }.items():
        cmd = plugin / "bin" / name
        cmd.write_text("#!/bin/bash\n" + body)
        cmd.chmod(0o755)
    ssh = """case "$*" in
        *"bash -s -- "*)
            echo "$*" >> "$HOME/checks"
            [[ ! $OFFLINE ]] || exit 255
            while [[ $1 != bash ]]; do shift; done
            if [[ $DROP && ! -e "$HOME/dropped" ]]; then
                touch "$HOME/dropped"
                if [[ $DROP == presend ]]; then
                    # Stop the remote sender just before the first team send can run.
                    BASH_ENV="$HOME/interrupt" "$@"
                elif [[ $DROP == after ]]; then
                    "$@"
                fi
                exit 255
            fi
            exec "$@" ;;
        *"bash -s") cat "$HOME/tgz" ;;
    esac
    cat >/dev/null"""
    return end(tmp, copy_of(GOOD), answers=answers, ssh=ssh, flock="", lane_env={
        "TEAM_RUNS_ROOT": str(tmp / "runs"), "LANE_PLUGIN": str(plugin), **env,
    })


@pytest.mark.parametrize("drop", ["before", "presend", "after"])
def test_manual_end_reconnects_without_missing_or_repeating_the_request(tmp_path, drop):
    (tmp_path / "interrupt").write_text("""
set -T
trap 'if [[ $BASH_COMMAND == *"/bin/team"*" send "* ]]; then echo stopped >> "$HOME/stops"; exit 1; fi' DEBUG
""")
    deleted, run = manual(tmp_path, "y\n\nq\n", DROP=drop)
    if drop == "presend":
        assert (tmp_path / "stops").exists()
    assert not deleted and "Waiting for: lead" in run.stdout
    sent = (tmp_path / "sent").read_text().splitlines()
    requests = [line for line in sent if "shutdown-ready" in line]
    cancels = [line for line in sent if "Manual shutdown canceled; resume work." in line]
    assert sorted(line.split()[3] for line in requests) == ["lead", "worker"]
    assert len(cancels) == 1 and cancels[0].split()[3] == "orchestrator"


@pytest.mark.parametrize("status,attempts", [(1, 2), (2, 2), (3, 1), (4, 1)])
def test_manual_end_retries_only_undelivered_seats(tmp_path, status, attempts):
    deleted, run = manual(tmp_path, "y\n\n\nq\n", LEAD_STATUS=str(status))
    assert not deleted and "Waiting for: lead" in run.stdout
    sent = (tmp_path / "sent").read_text().splitlines()
    recipients = [line.split()[3] for line in sent if "shutdown-ready" in line]
    cancels = [line for line in sent if "Manual shutdown canceled; resume work." in line]
    assert sorted(recipients) == ["lead"] * attempts + ["worker"]
    assert len(cancels) == 1 and cancels[0].split()[3] == "orchestrator"


def test_manual_end_waits_for_real_replies_and_shows_unfinished_work(tmp_path):
    deleted, run = manual(tmp_path, "y\n\nq\n")
    assert not deleted and not (tmp_path / "saved").exists()
    sent = (tmp_path / "sent").read_text().splitlines()
    requests = [line for line in sent if "shutdown-ready" in line]
    cancels = [line for line in sent if "Manual shutdown canceled; resume work." in line]
    assert len(requests) == 2 and {line.split()[3] for line in requests} == {"lead", "worker"}
    assert len(cancels) == 1 and cancels[0].split()[3] == "orchestrator"
    assert all("--when-idle" in line and "board handoff" in line and "shutdown-ready" in line for line in requests)
    assert "T67 taken" in run.stdout and "Waiting for: lead" in run.stdout
    assert "Waiting for: lead worker" not in run.stdout
    checks = (tmp_path / "checks").read_text().splitlines()
    assert len(checks) == 3 and checks[0].split()[-1] == checks[1].split()[-1]
    assert checks[2].endswith(f"--cancel {checks[0].split()[-1]}")
    for line in requests:
        command = line.split("When safe to stop, run: ")[1].split(" --from minder")[0]
        assert shlex.split(command) == [
            str(tmp_path / "custom plugin/bin/team"), "log", "$TEAM_SEAT", "shutdown-ready", checks[0].split()[-1],
        ]
        assert '"$TEAM_SEAT"' in command


def test_manual_end_closes_board_even_if_ssh_loses_the_reply(tmp_path):
    deleted, run = manual(tmp_path, "y\n\n", CLEAR="1", ALL_READY="1", DROP="after")
    assert deleted and (tmp_path / "runs/this-run/ended").exists(), run.stderr


def test_manual_end_refuses_work_started_during_the_final_check(tmp_path):
    deleted, _ = manual(tmp_path, "y\nq\n", CLEAR="1", ALL_READY="1", NEW_WORK="1")
    assert not deleted and not (tmp_path / "saved").exists()


@pytest.mark.parametrize("answers,env,delete", [
    ("y\nnow\n", {}, True), ("y\n", {"CLEAR": "1", "ALL_READY": "1"}, True),
    ("y\n", {"CLEAR": "1"}, False), ("y\n", {"ALL_READY": "1"}, False),
    ("y\n", {"OFFLINE": "1"}, False), ("y\nnow\n", {"OFFLINE": "1"}, True),
])
def test_manual_end_needs_clear_board_and_every_seat_or_explicit_now(tmp_path, answers, env, delete):
    deleted, run = manual(tmp_path, answers, **env)
    assert bool(deleted) == delete, run.stderr
    assert (tmp_path / "runs/this-run/ended").exists() == bool(env.get("ALL_READY") and env.get("CLEAR"))
    if delete:
        assert next((tmp_path / "saved/x").glob("*/run.json")).is_file()
    else:
        assert not (tmp_path / "saved").exists()


SESSION = "6a79b069-3f65-48d5-bca8-62b402ab8aee"


@pytest.mark.parametrize(
    "files, session, suffix",
    [
        pytest.param(GOOD, None, "sbx_1", id="no orchestrator"),
        pytest.param(
            GOOD | {"lane-saved/session": SESSION.encode(), f".claude/projects/p/{SESSION}.jsonl": b"x"},
            SESSION,
            "6a79b069",
            id="an orchestrator",
        ),
    ],
)
def test_a_good_copy_is_kept_under_its_lane_and_the_lane_deleted(tmp_path, files, session, suffix):
    deleted, run = end(tmp_path, copy_of(files))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (lane,) = (tmp_path / "saved").iterdir()
    (kept,) = lane.iterdir()
    assert lane.name == "x"
    assert kept.name == f"{STAMP}-{suffix}"
    assert (kept / LOG).read_bytes() == b"log"
    saved = json.loads((kept / "run.json").read_text())
    assert {k: saved[k] for k in ("lane", "session", "vm")} == {"lane": "x", "session": session, "vm": "sbx_1"}
    assert saved["saved_at"] == "2026-01-05T09:06:53+0000"
    assert saved["commits"] == {"start": None, "end": None}  # a lane that gave no readings


def test_a_saved_run_keeps_where_the_repo_started_and_ended(tmp_path):
    start = {"at": "2026-01-05T08:00:00Z", "repo": "o/r", "remote": {"ref": "refs/heads/main", "sha": "a" * 40},
             "checkout": {"path": "/home/agent/workspace/r", "sha": "a" * 40, "branch": "main", "dirty": False}}
    finish = start | {"at": "2026-01-05T09:00:00Z", "remote": {"ref": "refs/heads/main", "sha": "b" * 40}}
    files = GOOD | {"lane-saved/commits/start.json": json.dumps(start).encode(),
                    "lane-saved/commits/end.json": json.dumps(finish).encode()}  # fmt: skip
    deleted, run = end(tmp_path, copy_of(files))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert json.loads((kept / "run.json").read_text())["commits"] == {"start": start, "end": finish}


@pytest.mark.parametrize("known", [True, False], ids=["the record has them", "the record cannot be read"])
def test_a_saved_run_lists_each_seat_with_its_chats(tmp_path, known):
    """trace-to-skill ties a chat after a /clear to the run by this list, and a run without one is saved all the same."""
    seats = [{"seat": "orchestrator", "cli": "claude", "model": "m1", "reasoning": "high", "sessions": [{"id": SESSION}]},
             {"seat": "agent1", "cli": "codex", "model": "m2", "reasoning": "high", "sessions": [{"id": "a"}, {"id": "b"}]}]  # fmt: skip
    if known:
        (tmp_path / "seats").write_text(json.dumps(seats))
    deleted, run = end(tmp_path, copy_of(GOOD))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert json.loads((kept / "run.json").read_text())["seats"] == (seats if known else None)
    assert ("run.json has no seats" in (kept / "save.log").read_text()) == (not known)


def test_a_saved_run_records_its_workflow_id_or_null(tmp_path):
    workflow_id = "12345678-1234-4234-8234-123456789abc"
    with_id, without_id = tmp_path / "with", tmp_path / "without"
    with_id.mkdir()
    without_id.mkdir()
    for folder, files, expected in [
        (with_id, GOOD | {"lane-saved/workflow_id": (workflow_id + "\n").encode()}, workflow_id),
        (without_id, GOOD, None),
    ]:
        deleted, run = end(folder, copy_of(files))
        assert deleted == ["--cloud rm x --force"], run.stderr
        (kept,) = (folder / "saved" / "x").iterdir()
        assert json.loads((kept / "run.json").read_text())["workflow_id"] == expected


WORKFLOW = "12345678-1234-4234-8234-123456789abc"
TRACING = f"LANE_WORKFLOW_ID={WORKFLOW}\nLANE_WORKFLOW_URL=https://example.test/api/ge/\nLANE_WORKFLOW_KEY=workflow-secret\n"
TRACED = GOOD | {"lane-saved/workflow_id": f"{WORKFLOW}\n".encode(), "lane-saved/run": b"this run\n"}
EVENT = {"type": "workflow.run.ended", "version": 1, "lane": "x", "run": "this run"}
REPORT = {
    "counts": {"outcome": 1, "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0},
    "seats": [{"seat": "agent1", "models": ["model-a"], "pr_rounds": 2, "outcome": 1,
               "round": 0, "finding": 0, "reopen": 0, "regression": 0, "mistake": 0, "wrong": 0}],
}


def app(tmp, *codes, response='{"detail": "from the app"}'):
    """The workflow's settings in .env, and a curl that stands in for its app: it keeps each request in tmp/sent, adds a
    line to tmp/events, and answers with each of `codes` in turn, then with the last. 000 is no answer."""
    (tmp / ".env").write_text(TRACING)
    (tmp / "sent").mkdir()
    return (f"n=$(ls {tmp}/sent/*.args 2>/dev/null | wc -l | tr -d ' '); printf '%s\\n' \"$@\" > {tmp}/sent/$n.args; "
            f"cat > {tmp}/sent/$n.stdin; echo sent >> {tmp}/events; codes=({' '.join(codes)}); c=${{codes[n]:-{codes[-1]}}}; "
            f"[[ $c != 000 ]] || {{ printf ' 000'; exit 7; }}; printf '%s %s' {shlex.quote(response)} $c")  # fmt: skip


def sent(tmp):
    """Each request the app got, as its address and body. Its key came in on a pipe, never as an argument."""
    out = []
    for f in sorted((tmp / "sent").glob("*.args")):
        args = f.read_text().splitlines()
        assert f.with_suffix(".stdin").read_text() == "Authorization: Bearer workflow-secret\n"
        assert "workflow-secret" not in f.read_text() and "Content-Type: application/json" in args
        out.append((args[-1], json.loads(args[args.index("-d") + 1])))
    return out


END = f"https://example.test/api/ge/workflows/{WORKFLOW}/end"


def test_a_saved_lane_tells_its_workflow_that_the_run_ended_after_its_saved_row(tmp_path):
    deleted, run = end(tmp_path, copy_of(TRACED), curl=app(tmp_path, "200"))
    assert deleted == ["--cloud rm x --force"] and run.returncode == 0, run.stderr
    assert [line.split()[0] for line in (tmp_path / "events").read_text().splitlines()] == ["saved", "sent"]
    assert sent(tmp_path) == [(END, EVENT)]
    assert "workflow-secret" not in run.stdout + run.stderr
    [kept] = (tmp_path / "saved/x").iterdir()
    assert json.loads((kept / "run.json").read_text())["run"] == "this run"


def test_a_saved_lane_sends_its_board_outcomes_with_the_event(tmp_path):
    """The saved report reaches the workflow with the event."""
    files = TRACED | {"lane-saved/outcomes.json": json.dumps(REPORT).encode()}
    deleted, run = end(tmp_path, copy_of(files), curl=app(tmp_path, "200"))
    assert deleted == ["--cloud rm x --force"] and run.returncode == 0, run.stderr
    assert sent(tmp_path) == [(END, EVENT | {"outcomes": REPORT})]


def test_a_saved_event_masks_credential_labels_on_the_mac(tmp_path):
    """A saved report from another collector goes through the local masker."""
    credential_seat = "sk-" + "z" * 24
    credential_model = "ghp_" + "z" * 36
    local_secret = "local-fixture-value"
    configured_secret = "mac-configured-fixture-value"
    [card] = REPORT["seats"]
    models = ["model-a", credential_model, local_secret, configured_secret]
    report = REPORT | {"seats": [card | {"seat": credential_seat, "models": models}]}
    files = TRACED | {"lane-saved/outcomes.json": json.dumps(report).encode()}
    env = {"FIXTURE_API_TOKEN": local_secret}
    curl = app(tmp_path, "200")
    (tmp_path / ".env").write_text(TRACING + f"LANE_PROXY_KEY={configured_secret}\n")
    curl = '[[ ! ${LANE_PROXY_KEY+x} ]] || exit 1\n' + curl
    _, run = end(tmp_path, copy_of(files), lane_env=env, curl=curl)
    assert run.returncode == 0, run.stderr
    masked = "[redacted:credential]"
    expected = REPORT | {"seats": [card | {"seat": masked, "models": ["model-a", masked, masked, masked]}]}
    matched = sent(tmp_path) == [(END, EVENT | {"outcomes": expected})]
    assert matched, "saved event did not preserve counts and safe labels while masking credentials"


def test_an_old_workflow_rejecting_outcomes_gets_the_event_without_them(tmp_path):
    """A legacy unknown-field refusal does not lose the end event."""
    response = json.dumps({"detail": {"code": "bad_field", "message":
        "send only type, version, lane and run; the workflow is in the address, and the event is for the whole run"}})
    files = TRACED | {"lane-saved/outcomes.json": json.dumps(REPORT).encode()}
    deleted, run = end(tmp_path, copy_of(files), curl=app(tmp_path, "422", "200", response=response))
    assert deleted == ["--cloud rm x --force"] and run.returncode == 0, run.stderr
    assert sent(tmp_path) == [(END, EVENT | {"outcomes": REPORT}), (END, EVENT)]


def test_an_unrelated_bad_field_refusal_is_not_retried_without_outcomes(tmp_path):
    """Other invalid payloads keep their error visible."""
    response = json.dumps({"detail": {"code": "bad_field", "message": "run: invalid"}})
    files = TRACED | {"lane-saved/outcomes.json": json.dumps(REPORT).encode()}
    _, run = end(tmp_path, copy_of(files), curl=app(tmp_path, "422", response=response))
    assert sent(tmp_path) == [(END, EVENT | {"outcomes": REPORT})]
    assert "run: invalid" in run.stderr


def test_a_refused_saved_event_can_be_retried_with_its_report(tmp_path):
    """The printed retry retains the saved report path."""
    files = TRACED | {"lane-saved/outcomes.json": json.dumps(REPORT).encode()}
    _, run = end(tmp_path, copy_of(files), curl=app(tmp_path, "403", "200"))
    [command] = re.findall(r"To send it again: (.*)", run.stderr)
    env = {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "HOME": str(tmp_path)}
    again = subprocess.run(["bash", "-c", command], cwd="/", env=env, capture_output=True, text=True)
    assert again.returncode == 0, again.stderr
    assert sent(tmp_path) == [(END, EVENT | {"outcomes": REPORT})] * 2


@pytest.mark.parametrize("content", [
    b"", b"{broken", b"{}", b'{"counts":{},"seats":[]}\n{"counts":{},"seats":[]}',
    json.dumps(REPORT | {"counts": REPORT["counts"] | {"round": True}}).encode(),
    json.dumps(REPORT | {"seats": [REPORT["seats"][0] | {"models": [42]}]}).encode(),
    json.dumps(REPORT | {"extra": "unexpected"}).encode(),
])
def test_a_saved_event_omits_a_missing_or_invalid_report(tmp_path, content):
    """An unreadable report cannot prevent the normal end event."""
    files = TRACED | {"lane-saved/outcomes.json": content}
    _, run = end(tmp_path, copy_of(files), curl=app(tmp_path, "200"))
    assert run.returncode == 0, run.stderr
    assert sent(tmp_path) == [(END, EVENT)]


@pytest.mark.parametrize(("codes", "times"), [
    (["000", "503", "200"], 3), (["000"], 5), (["502"], 5), (["403"], 1), (["404"], 1), (["422"], 1),
], ids=lambda v: "-".join(v) if isinstance(v, list) else None)
def test_a_runs_end_is_sent_again_only_on_no_answer_or_a_5xx_and_never_fails_the_save(tmp_path, codes, times):
    deleted, run = end(tmp_path, copy_of(TRACED), curl=app(tmp_path, *codes), sleep="")
    assert deleted == ["--cloud rm x --force"] and run.returncode == 0, run.stderr
    assert sent(tmp_path) == [(END, EVENT)] * times
    assert ("To send it again" in run.stderr) is (codes[-1] != "200")
    assert ("from the app" in run.stderr) is (codes[-1][0] == "4")  # what a refusal says to fix
    assert "workflow-secret" not in run.stdout + run.stderr


def test_the_command_printed_for_an_end_that_was_refused_sends_the_same_one(tmp_path):
    curl = app(tmp_path, "403", "200")
    _, run = end(tmp_path, copy_of(TRACED), curl=curl)
    [command] = re.findall(r"To send it again: (.*)", run.stderr)
    env = {"PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "HOME": str(tmp_path)}
    again = subprocess.run(["bash", "-c", command], cwd="/", env=env, capture_output=True, text=True)
    assert again.returncode == 0, again.stderr
    assert sent(tmp_path) == [(END, EVENT)] * 2


@pytest.mark.parametrize("files", [
    GOOD, GOOD | {"lane-saved/workflow_id": f"{WORKFLOW}\n".encode()},
    TRACED | {"lane-saved/workflow_id": b"../../keys/12345678-1234-4234-8234-1\n"},
], ids=["not traced", "no run", "an id that is no UUID"])
def test_a_lane_with_no_workflow_run_to_end_sends_nothing(tmp_path, files):
    deleted, run = end(tmp_path, copy_of(files), curl=app(tmp_path, "200"))
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert sent(tmp_path) == [] and "Told" not in run.stdout and "not told" not in run.stderr


@pytest.mark.parametrize(("address", "goes"), [("http://example.test/api/ge", False), ("http://localhost:8001/api/ge", True)])
def test_a_runs_end_takes_the_key_over_plain_http_only_to_this_machine(tmp_path, address, goes):
    curl = app(tmp_path, "200")
    (tmp_path / ".env").write_text(TRACING.replace("https://example.test/api/ge/", address))
    deleted, run = end(tmp_path, copy_of(TRACED), curl=curl)
    assert deleted == ["--cloud rm x --force"] and run.returncode == 0, run.stderr
    assert sent(tmp_path) == ([(f"{address}/workflows/{WORKFLOW}/end", EVENT)] if goes else [])
    assert ("LANE_WORKFLOW_URL in .env must be https://" in run.stderr) is not goes
    assert ("To send it again" in run.stderr) is not goes


def test_a_lane_saved_by_an_earlier_try_still_tells_its_workflow_once_it_is_deleted(tmp_path):
    kept = tmp_path / "saved/x/2026-01-04-090653-sbx_1"
    kept.mkdir(parents=True)
    (kept / "run.json").write_text(json.dumps({"lane": "x", "vm": "sbx_1", "workflow_id": WORKFLOW, "run": "this run"}))
    deleted, run = end(tmp_path, b"", curl=app(tmp_path, "200"))
    assert deleted == ["--cloud rm x --force"] and "x is saved already" in run.stdout, run.stderr
    assert sent(tmp_path) == [(END, EVENT)]


def test_a_kept_save_reuses_its_outcomes_when_deletion_is_retried(tmp_path):
    """The saved report survives an earlier attempt to remove the lane."""
    kept = tmp_path / "saved/x/2026-01-04-090653-sbx_1"
    (kept / "lane-saved").mkdir(parents=True)
    (kept / "run.json").write_text(json.dumps({"lane": "x", "vm": "sbx_1", "workflow_id": WORKFLOW, "run": "this run"}))
    (kept / "lane-saved/outcomes.json").write_text(json.dumps(REPORT))
    deleted, run = end(tmp_path, b"", curl=app(tmp_path, "200"))
    assert deleted == ["--cloud rm x --force"] and run.returncode == 0, run.stderr
    assert sent(tmp_path) == [(END, EVENT | {"outcomes": REPORT})]


def test_a_reading_that_is_not_json_is_null_and_the_run_still_saved(tmp_path):
    files = GOOD | {"lane-saved/commits/start.json": b"{cut off"}
    deleted, run = end(tmp_path, copy_of(files))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert json.loads((kept / "run.json").read_text())["commits"] == {"start": None, "end": None}


def test_a_second_save_of_a_lane_is_a_second_run_beside_the_first(tmp_path):
    lane = tmp_path / "saved" / "x"
    (lane / "2026-01-04-090653-sbx_1").mkdir(parents=True)
    deleted, run = end(tmp_path, copy_of(GOOD))
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert len(list(lane.iterdir())) == 2


def test_a_save_whose_run_name_is_taken_leaves_the_lane_up(tmp_path):
    taken = tmp_path / "saved" / "x" / f"{STAMP}-sbx_1"
    taken.mkdir(parents=True)
    deleted, run = end(tmp_path, copy_of(GOOD))
    assert not deleted
    assert "is already there" in run.stderr
    assert list(taken.iterdir()) == []
    assert not (tmp_path / "events").exists()  # nothing is announced for a run that was not saved


def test_a_saved_run_is_announced_in_its_row_once_its_logs_are_converted(tmp_path):
    """trace-to-skill wakes on the row, so the run's folder must be complete when it lands."""
    convert = f'echo "convert $1" >> {tmp_path}/events'
    deleted, run = end(tmp_path, copy_of(GOOD), lane_env={"LANE_CONVERT": "convert"}, convert=convert)
    assert deleted == ["--cloud rm x --force"], run.stderr
    kept = tmp_path / "saved" / "x" / f"{STAMP}-sbx_1"
    convert, row = (tmp_path / "events").read_text().splitlines()
    assert convert == f"convert {kept}/.claude/projects"
    assert row.startswith("saved ") and f"folder={kept} " in row and "lane=x " in row and "vm=sbx_1 " in row


def test_lane_convert_includes_all_grok_session_directories(tmp_path):
    files = GOOD | {
        ".grok/sessions/s1.jsonl": b"{}\n",
        ".grok/agent-host/projects/p1.jsonl": b"{}\n",
        ".grok/agent-host/sessions/s2.jsonl": b"{}\n",
    }
    convert = f'echo "$1 -> $4" >> {tmp_path}/converted'
    deleted, run = end(tmp_path, copy_of(files), lane_env={"LANE_CONVERT": "convert"}, convert=convert)
    assert deleted == ["--cloud rm x --force"], run.stderr
    kept = tmp_path / "saved" / "x" / f"{STAMP}-sbx_1"
    lines = (tmp_path / "converted").read_text().splitlines()
    assert lines == [
        f"{kept}/.claude/projects -> {kept}/atif/claudeprojects",
        f"{kept}/.grok/sessions -> {kept}/atif/groksessions",
        f"{kept}/.grok/agent-host/projects -> {kept}/atif/grokagent-hostprojects",
        f"{kept}/.grok/agent-host/sessions -> {kept}/atif/grokagent-hostsessions",
    ]


def test_a_run_whose_row_cannot_be_written_is_still_saved_and_says_so(tmp_path):
    (tmp_path / "rows-fail").touch()
    deleted, run = end(tmp_path, copy_of(TRACED), curl=app(tmp_path, "200"))
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert "nothing listening on run_saved was told" in run.stderr
    assert (tmp_path / "saved" / "x" / f"{STAMP}-sbx_1" / LOG).read_bytes() == b"log"
    assert sent(tmp_path) == [(END, EVENT)]  # it names the run in the app, not that row


def test_a_save_waits_while_another_save_holds_the_lock(tmp_path):
    (tmp_path / "saved" / ".saving").mkdir(parents=True)
    # The other save ends while this one waits.
    deleted, run = end(tmp_path, copy_of(GOOD), sleep=f"rmdir {tmp_path}/saved/.saving; echo waited >> {tmp_path}/slept")
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert (tmp_path / "slept").read_text() == "waited\n"
    assert not (tmp_path / "saved" / ".saving").exists()


@pytest.mark.parametrize(
    "tgz, ssh_exit",
    [
        pytest.param(copy_of(GOOD), 255, id="the connection failed"),
        pytest.param(copy_of(GOOD)[:60], 0, id="cut off"),
        pytest.param(copy_of(GOOD, listed=GOOD | {LOG: b"other"}), 0, id="a file changed"),
        pytest.param(copy_of(GOOD, listed=GOOD | {"gone": b""}), 0, id="a file is missing"),
        pytest.param(copy_of(GOOD, listed={}), 0, id="no file is listed"),
        pytest.param(copy_of(GOOD, link="/etc/passwd"), 0, id="a link"),
        pytest.param(copy_of({LOG: b"log"}), 0, id="no counts"),
        pytest.param(copy_of(GOOD | {"lane-saved/counts": b"events|6\n"}), 0, id="the record is short"),
        pytest.param(copy_of(GOOD | {"lane-saved/session": b"0" * 36}), 0, id="no orchestrator log"),
    ],
)
def test_a_bad_copy_never_deletes_the_lane(tmp_path, tgz, ssh_exit):
    deleted, run = end(tmp_path, tgz, ssh_exit)
    assert not deleted
    assert "x was NOT deleted" in run.stderr
    assert not list((tmp_path / "saved").glob("x/*/run.json"))  # not a saved run, which the next try would only delete the lane for
    left = list((tmp_path / "saved").rglob("*"))
    assert not [f for f in left if f.is_symlink() or f.name.startswith(".unchecked")]


PLAN = ".local/state/rex-agent-team/mac/runs/r/plans/audit.md"


@pytest.mark.parametrize("lost", [PLAN, f"lane-saved/same-name/1/{PLAN}", "lane-saved/panes/agent1-1.html"])
def test_a_file_that_is_no_trace_and_did_not_come_is_named_in_the_log_and_holds_nothing_up(tmp_path, lost):
    deleted, run = end(tmp_path, copy_of(GOOD, listed=GOOD | {lost: b"report"}))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert (kept / LOG).read_bytes() == b"log"
    log = (kept / "save.log").read_text()
    assert f"did not come whole: {lost}\n" in log and LOG not in log
    assert (tmp_path / "events").read_text().startswith("saved ")


def test_a_saved_run_has_a_log_of_its_save_with_what_the_lane_said(tmp_path):
    ssh = f'[[ $* != *"bash -s" ]] || {{ echo "some panes could not be captured" >&2; cat {tmp_path}/tgz; }}; cat >/dev/null'
    twin = f"lane-saved/same-name/1/{PLAN}"
    deleted, run = end(tmp_path, copy_of(GOOD | {twin: b"report"}), ssh=ssh)
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    log = (kept / "save.log").read_text()
    assert "some panes could not be captured\n" in log
    assert "3 of 3 files came whole" in log
    assert f"saved under another name: {twin}\n" in log


@pytest.mark.parametrize(
    "listed",
    [
        pytest.param({".claude/projects/p/b.jsonl": b"x"}, id="missing"),
        pytest.param({LOG: b"longer"}, id="changed"),
        pytest.param({"lane-saved/same-name/1/.claude/projects/p/A.jsonl": b"x"}, id="under another name"),
        pytest.param({"lane-saved/unpushed/r/commits.bundle": b"x"}, id="unpushed work"),
    ],
)
def test_a_trace_or_work_that_did_not_come_keeps_the_lane_and_every_file_that_did(tmp_path, listed):
    deleted, run = end(tmp_path, copy_of(GOOD | {PLAN: b"p"}, listed=GOOD | {PLAN: b"p"} | listed))
    assert not deleted
    (some,) = (tmp_path / "saved" / "x").iterdir()
    assert some.name == "incomplete-sbx_1"
    assert (some / LOG).read_bytes() == b"log" and (some / PLAN).read_bytes() == b"p"
    assert f"did not come whole: {next(iter(listed))}\n" in (some / "save.log").read_text()
    assert not (tmp_path / "events").exists()


def test_folders_that_differ_only_in_case_are_one_on_a_mac_and_lose_no_trace(tmp_path):
    files = GOOD | {".claude/projects/-cache-STA-1/a.jsonl": b"1", ".claude/projects/-cache-sta-1/b.jsonl": b"2"}
    deleted, run = end(tmp_path, copy_of(files))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert sorted(f.read_bytes() for f in kept.glob(".claude/projects/-cache*/*")) == [b"1", b"2"]


def test_the_fullest_copy_outlives_a_worse_try_and_goes_once_a_save_passes(tmp_path):
    some = tmp_path / "saved" / "x" / "incomplete-sbx_1"
    (some / "p").mkdir(parents=True)
    for n in range(9):
        (some / "p" / str(n)).write_text("trace")
    (some / "save.log").write_text("first try\n")
    deleted, run = end(tmp_path, copy_of(GOOD)[:60], sleep="")
    assert not deleted
    assert len(list((some / "p").iterdir())) == 9
    log = (some / "save.log").read_text()
    assert log.startswith("first try\n") and "its session logs could not be copied" in log

    shutil.rmtree(tmp_path / "bin")
    shutil.rmtree(tmp_path / "sync")
    deleted, run = end(tmp_path, copy_of(GOOD))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert (kept / "save.log").read_text().startswith("first try\n")  # the run's log tells of every try


def test_a_trace_that_only_an_earlier_try_brought_is_kept_beside_a_later_tries(tmp_path):
    some = tmp_path / "saved" / "x" / "incomplete-sbx_1"
    earlier = some / ".claude/projects/p/earlier.jsonl"
    earlier.parent.mkdir(parents=True)
    earlier.write_text("trace")
    deleted, run = end(tmp_path, copy_of(GOOD, listed=GOOD | {".claude/projects/p/b.jsonl": b"x"}))
    assert not deleted
    assert earlier.read_text() == "trace" and (some / LOG).read_bytes() == b"log"


def test_what_came_is_kept_only_once_no_other_save_holds_the_lock(tmp_path):
    (tmp_path / "saved" / ".saving").mkdir(parents=True)
    deleted, run = end(tmp_path, copy_of(GOOD, listed=GOOD | {".claude/projects/p/b.jsonl": b"x"}),
                       sleep=f"rmdir {tmp_path}/saved/.saving; ls {tmp_path}/saved >> {tmp_path}/slept")
    assert not deleted
    assert (tmp_path / "slept").read_text() == ""  # nothing was put in the lane's folder before the other save ended
    assert (tmp_path / "saved/x/incomplete-sbx_1" / LOG).read_bytes() == b"log"
    assert not (tmp_path / "saved" / ".saving").exists()


def test_work_the_lane_could_not_pack_keeps_the_lane_and_its_traces_come(tmp_path):
    deleted, run = end(tmp_path, copy_of(GOOD | {"lane-saved/not-saved": b"workspace/r\n"}))
    assert not deleted
    assert "work in workspace/r is not on GitHub" in run.stderr
    assert (tmp_path / "saved/x/incomplete-sbx_1" / LOG).read_bytes() == b"log"


def test_a_save_tries_again_when_ssh_does_not_connect(tmp_path):
    # Every other connection fails before it connects, as Docker's certificate does now and then: the copy of the
    # session logs and the copy of the record each fail once, then go through.
    tries = tmp_path / "tries"
    ssh = (f"t=$(cat {tries} 2>/dev/null); printf x >> {tries}; cat >/dev/null; "
           f'(( ${{#t}} % 2 )) || {{ echo "identity_sign: private key does not match" >&2; exit 255; }}; '
           f'[[ $* != *"bash -s" ]] || cat {tmp_path}/tgz')  # fmt: skip
    deleted, run = end(tmp_path, copy_of(GOOD), ssh=ssh, sleep="")
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert len(tries.read_text()) == 4


def test_a_save_stops_trying_when_ssh_never_connects(tmp_path):
    deleted, run = end(tmp_path, b"", ssh=f'printf x >> {tmp_path}/tries; exit 255', sleep="")
    assert not deleted
    assert "its session logs could not be copied" in run.stderr
    assert len((tmp_path / "tries").read_text()) == 5


def test_the_board_is_closed_while_docker_does_not_answer(tmp_path):
    lane_in(tmp_path)
    log, calls = tmp_path / "log", tmp_path / "calls"
    env = fake(
        tmp_path,
        sbx=f"printf x >> {calls}; c=$(<{calls}); ((${{#c}} > 60)) || exit 1; echo answered >> {log}; echo '[]'",
        pkill=f"echo closed >> {log}",
        sleep="", osascript="",
    )  # fmt: skip
    subprocess.run([tmp_path / "lane", "follow", "x", "sbx_1"], check=True, env=env, capture_output=True)
    assert log.read_text().split() == ["closed", "answered", "closed"]


@pytest.mark.parametrize("vm", ["sbx_1", "a9fec819-1a73-46bc-9cca-be54e58f296f@box"], ids=["cloud", "your own machine"])
def test_watch_looks_up_the_orchestrators_pane_each_time(tmp_path, vm):
    lane_in(tmp_path)
    (tmp_path / ".env").write_text("LANE_DB=mine\n")
    log, calls = tmp_path / "log", tmp_path / "calls"
    env = fake(
        tmp_path,
        psql=f"echo \"$*\" >> {tmp_path}/asked; echo >> {calls}; echo block:$(($(wc -l < {calls})))",
        rex=f'echo "$5" >> {log}',
        clear=f"(($(wc -l < {log}) < 2)) || kill $PPID",
        tput="echo 80", pgrep=f'grep -qE "$2" <<<"/r/lane follow x {vm} 2026-01-05"',
    )  # fmt: skip
    subprocess.run([tmp_path / "watch", "x"], check=False, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    first, second = log.read_text().split()[:2]
    assert first != second
    assert (tmp_path / "asked").read_text().startswith("-XqAt -d mine ")


def test_watch_takes_a_lane_name_with_capitals_as_up_does(tmp_path):
    lane_in(tmp_path)
    run = subprocess.run([tmp_path / "watch", "Tests"], env=fake(tmp_path, psql=""), capture_output=True, text=True, timeout=10)
    assert run.stderr == "watch: no orchestrator on record for Tests\n"


def test_lane_repo_refuses_a_folder_that_holds_another_repo(tmp_path):
    env = fake(tmp_path)
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@example.com\n")
    for owner in ("one", "two"):
        repo = tmp_path / owner / "project"
        subprocess.run(["git", "init", "-q", repo], check=True, env=env)
        subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty", "-m", owner], check=True, env=env)

    def lane_repo(owner):
        return subprocess.run([HERE / "bin/lane-repo", f"file://{tmp_path}/{owner}/project"], check=False, env=env, capture_output=True, text=True)  # fmt: skip

    env["LANE_SETUP"] = "echo \"$PWD\" > ~/set-up-in"
    assert lane_repo("one").returncode == 0
    assert (tmp_path / "set-up-in").read_text().strip().endswith("/workspace/project")
    assert lane_repo("one").returncode == 0
    other = lane_repo("two")
    assert other.returncode == 1
    assert "already holds" in other.stderr


def test_lane_repo_points_origin_at_a_renamed_repos_current_name(tmp_path):
    env = fake(tmp_path, gh=f"[[ -e {tmp_path}/gh-fails ]] && exit 1; echo new-owner/project")
    # GitHub's addresses are folders here; the old name still answers, as GitHub redirects it
    (tmp_path / ".gitconfig").write_text(
        f'[user]\n\tname = a\n\temail = a@example.com\n[url "file://{tmp_path}/"]\n\tinsteadOf = https://github.com/\n'
    )
    old = tmp_path / "old-owner" / "project.git"
    subprocess.run(["git", "init", "-q", old], check=True, env=env)
    subprocess.run(["git", "-C", old, "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
    (tmp_path / "new-owner").mkdir()
    (tmp_path / "new-owner" / "project.git").symlink_to(old)
    clone = tmp_path / "workspace" / "project"

    def lane_repo():
        return subprocess.run([HERE / "bin/lane-repo", "old-owner/project"], check=False, env=env, capture_output=True, text=True)  # fmt: skip

    def origin():
        return subprocess.run(["git", "-C", clone, "config", "remote.origin.url"], env=env, capture_output=True, text=True).stdout.strip()  # fmt: skip

    first = lane_repo()
    assert first.returncode == 0 and "did not give" not in first.stderr
    assert origin() == "https://github.com/new-owner/project.git"
    second = lane_repo()  # by the old name again: the same repo, so it pulls
    assert second.returncode == 0, second.stderr
    assert "already holds" not in second.stderr
    shutil.rmtree(clone)
    (tmp_path / "gh-fails").touch()
    unanswered = lane_repo()
    assert unanswered.returncode == 0
    assert origin() == "https://github.com/old-owner/project.git"  # no answer from gh: left as given, and said
    assert "GitHub did not give this repo's current name, so origin keeps old-owner/project;" in unanswered.stderr
    assert unanswered.stdout == f"{clone}\n"  # lane-start reads the folder from it


def test_a_lane_that_cannot_be_copied_is_still_tried_after_ten_minutes(tmp_path):
    lane_in(tmp_path)
    calls, log = tmp_path / "calls", tmp_path / "log"
    running = '[{"id": "sbx_1", "status": "running"}]'
    env = fake(
        tmp_path,
        sbx=f"printf x >> {calls}; c=$(<{calls}); ((${{#c}} > 61)) && echo '[]' || echo '{running}'",
        psql="exit 1",
        osascript=f'echo "$2" >> {log}',
        sleep="", pkill="",
    )  # fmt: skip
    subprocess.run([tmp_path / "lane", "follow", "x", "sbx_1"], check=True, env=env, capture_output=True)
    said = log.read_text().splitlines()
    assert "not been copied" in said[0]
    assert "is deleted" in said[1]


def quiet_lane(tmp, said_after, exec_exit=0, rounds=8, pack=None, then="[]", beats=0,
               activity=("t|1|f|run",), restart=False, broken_marker=None, exec_out="", **more):
    """Follow a running lane that says lane-done on its Nth look (0: never),
    until Docker reports it deleted (or then); a command run in the lane exits exec_exit. With beats, each connection
    then says it is still there that many times, each 10 seconds after follow last looked at the record. Return what it
    printed, what it told the user, what it ran in the lane and typed to it, and closed."""
    lane_in(tmp)
    if broken_marker:
        (tmp / "sync" / f"x.sbx_1.{broken_marker}").symlink_to(tmp / "missing" / "marker")
    stream, clock = 'printf "end\\t1\\t{}\\n"', tmp / "sbx_calls"
    if beats:
        stream, clock = stream + f"; for i in {{1..{beats}}}; do echo; done", tmp / "looked"
    looks, told, typed, closed, sbx_calls, execs = (tmp / n for n in ("looks", "told", "typed", "closed", "sbx_calls", "execs"))
    # One activity result per connection. Heartbeats see the same result.
    rows = " ".join(shlex.quote(row) for row in activity)
    saving = "false"  # saving the lane fails, or with pack, sends that .tgz
    if pack is not None:
        (tmp / "tgz").write_bytes(pack)
        saving = f"cat {tmp}/tgz"
    env = fake(
        tmp,
        sbx=f"[[ $* != *exec* ]] || {{ echo \"$*\" >> {execs}; printf '%s' {shlex.quote(exec_out)}; exit {exec_exit}; }}; printf x >> {sbx_calls}; c=$(<{sbx_calls}); ((${{#c}} > {rounds})) && echo '{then}' || echo '[{{\"id\": \"sbx_1\", \"status\": \"running\"}}]'",
        # Each connection sends one change and drops: a round. Saving the lane is the other bash -s.
        ssh=f'cat >/dev/null; case "$*" in *"bash -s stream") {stream} ;; *"bash -s") echo save >> {tmp}/saves; {saving} ;; esac',
        psql=f'q=$(cat); [[ $* != *"tbl="* ]] || echo 5; [[ $* != *"-F |"* ]] || {{ printf x >> {tmp}/looked; '
             f'rows=({rows}); c=$(<{sbx_calls}); echo "${{rows[${{#c}}-1]:-${{rows[0]}}}}"; }}; [[ $q != *lane-done* ]] || '
             f'{{ printf x >> {looks}; c=$(<{looks}); (({said_after} && ${{#c}} >= {said_after})) && echo late; }}; true',
        rex=f'echo "$*" >> {typed}', osascript=f'echo "$2" >> {told}', pkill=f"echo closed >> {closed}",
        sleep="", createdb="", date=f'[[ $1 != +%s ]] || {{ c=$(cat {clock} 2>/dev/null); echo $((${{#c}} * 10)); exit; }}; ' + DATE,  # 10 seconds a round
        **more,
    ) | {"LANE_IDLE": "-1"}  # fmt: skip
    for _ in range(2 if restart else 1):
        sbx_calls.write_text("")
        run = subprocess.run([tmp / "lane", "follow", "x", "sbx_1"], check=True, capture_output=True, text=True, env=env)
    ran = "".join(f.read_text() for f in (execs, typed) if f.exists())
    return run.stdout, told.read_text(), ran, closed.read_text().split()


STOPPED = '[{"id": "sbx_1", "status": "stopped"}]'


@pytest.mark.parametrize("then", [STOPPED, "[]"], ids=["stopped", "deleted"])
@pytest.mark.parametrize("code", ["200", "404"])
def test_a_lane_that_stops_or_goes_unsaved_ends_its_workflow_run_with_no_event(tmp_path, then, code):
    out, told, *_ = quiet_lane(tmp_path, 0, rounds=2, then=then, curl=app(tmp_path, code))
    assert sent(tmp_path) == [(END, {"lane": "x", "run": "run"})]
    assert "no longer copying" in out and "x is " in told  # a refusal changes neither


def test_a_lane_that_goes_unsaved_ends_its_run_in_the_workflow_that_has_the_name(tmp_path):
    (tmp_path / ".env").write_text(NAMED)
    out, *_ = quiet_lane(tmp_path, 0, rounds=2, then="[]", curl=named_app(tmp_path))
    assert asked(tmp_path) == ["trace-folders", f"workflows/{SHARED}", f"workflows/{WORKFLOW}", f"workflows/{WORKFLOW}/end"]
    assert "Told its workflow that x's run run ended" in out


@pytest.mark.parametrize("traced", [False, True], ids=["no workflow", "no run on record"])
def test_follow_sends_no_end_without_a_workflow_and_a_run(tmp_path, traced):
    curl = app(tmp_path, "200")
    if not traced:
        (tmp_path / ".env").unlink()
    quiet_lane(tmp_path, 0, rounds=0 if traced else 2, curl=curl)  # with 0 rounds the first look finds the lane gone
    assert sent(tmp_path) == []


def test_a_lane_that_follow_saves_sends_the_event_and_no_plain_end(tmp_path):
    lane_in(tmp_path)
    (tmp_path / "tgz").write_bytes(copy_of(TRACED))
    env = fake(
        tmp_path, curl=app(tmp_path, "200"), createdb="", rex="", pkill="", sleep="", osascript="", date=DATE,
        sbx=f"""[[ $* != *"rm x"* ]] || touch {tmp_path}/gone
            [[ -e {tmp_path}/gone ]] && echo '[]' || echo '[{{"name": "x", "id": "sbx_1", "status": "running"}}]'""",
        ssh=f'cat >/dev/null; [[ $* != *"bash -s stream" ]] || printf "end\\t1\\t{{}}\\n"; [[ $* != *"bash -s" ]] || cat {tmp_path}/tgz',
        psql='q=$(cat); [[ $* != *"tbl="* ]] || echo 5; [[ $* != *"-F |"* ]] || echo "t|1|f|this run"; [[ $q != *lane-done* ]] || echo now',
    )  # fmt: skip
    run = subprocess.run([tmp_path / "lane", "follow", "x", "sbx_1"], env=env, capture_output=True, text=True, timeout=30)
    assert "x is saved and deleted: no longer copying" in run.stdout, run.stderr
    assert sent(tmp_path) == [(END, EVENT)]


def test_a_finished_lane_whose_save_failed_is_tried_again_while_its_connection_only_says_it_is_there(tmp_path):
    quiet_lane(tmp_path, 1, rounds=1, beats=100)  # one connection: a change, then 1000 seconds of nothing new
    assert (tmp_path / "saves").read_text().count("save") >= 3  # at once, then every 5 minutes


def test_a_quiet_lane_gets_its_orchestrator_poked_and_keeps_its_board(tmp_path):
    out, told, ran, closed = quiet_lane(tmp_path, 0)
    assert ran.startswith("--cloud exec sbx_1 bash -lc ")  # sent as the minder sends, held till it is idle, whatever its CLI
    assert 'send orchestrator "$0" --from minder --when-idle Nothing new has reached the board' in ran
    assert "-S x send" not in ran  # nothing typed into its pane with rex
    assert "Its orchestrator was poked" in told
    assert closed == ["closed"]  # only once the lane is gone
    assert "is deleted: no longer copying" in out


def test_follow_does_not_poke_unstarted_lane_even_with_carried_board(tmp_path):
    # The old run has activity, but the new run has only helper events. Its last_active is empty.
    _, told, ran, _ = quiet_lane(tmp_path, 0, rounds=2, activity=("f||f|run",))
    assert not ran
    assert told.count("has not been started") == 1
    assert "STILL RUNNING and billing" in told


def test_follow_pokes_once_per_quiet_spell_and_rearms_after_activity(tmp_path):
    # No copy of the poke yet on the second connection, then the copy, then another seat acts.
    activity = ("t|1|f|run", "t|1|f|run", "t|1|t|run", "t|2|f|run")
    _, told, ran, _ = quiet_lane(tmp_path, 0, rounds=4, activity=activity)
    assert ran.count("Nothing new has reached the board") == 2
    assert told.count("Its orchestrator was poked") == 2


def test_restarted_follow_respects_a_poke_in_the_record(tmp_path):
    _, told, ran, _ = quiet_lane(tmp_path, 0, rounds=1, activity=("t|1|t|run",))
    assert not ran
    assert "was poked" not in told


@pytest.mark.parametrize("code", [0, 3, 4])
def test_restarted_follow_remembers_an_accepted_poke_missing_from_the_record(tmp_path, code):
    stopped = '[{"id": "sbx_1", "status": "stopped"}]'
    _, told, ran, _ = quiet_lane(tmp_path, 0, exec_exit=code, rounds=1, then=stopped, restart=True)
    assert ran.count("Nothing new has reached the board") == 1
    assert told.count("Its orchestrator was poked") == 1


def test_follow_remembers_a_poke_when_the_receipt_cannot_be_written(tmp_path):
    out, _, ran, _ = quiet_lane(
        tmp_path, 0, exec_exit=4, rounds=2, beats=1, broken_marker="poked", activity=("t|1|f|run", "t|2|f|run")
    )
    assert "could not write" in out
    assert ran.count("Nothing new has reached the board") == 2


def test_follow_warns_once_when_the_idle_marker_cannot_be_written(tmp_path):
    out, told, ran, _ = quiet_lane(tmp_path, 0, rounds=2, broken_marker="idle", activity=("f||f|run",))
    assert "could not write" in out
    assert told.count("has not been started") == 1
    assert not ran


def test_follow_rearms_for_a_different_run_with_the_same_copy_time(tmp_path):
    _, _, ran, _ = quiet_lane(tmp_path, 0, rounds=2, activity=("t|1|f|a", "t|1|f|b"))
    assert ran.count("Nothing new has reached the board") == 2
    assert not (tmp_path / "sync" / "x.sbx_1.poked").exists()


def test_a_poke_that_finds_no_orchestrator_says_so(tmp_path):
    _, told, *_ = quiet_lane(tmp_path, 0, exec_exit=1)  # "no run folder"
    assert "could NOT be reached" in told and "was poked" not in told


@pytest.mark.parametrize("held_out", [
    "held: orchestrator has a draft in its prompt; delivered when it is empty\n",
    "held for orchestrator, blocked: sent once idle (/tmp/1.json)\n",
])
def test_a_poke_held_behind_a_draft_or_open_prompt_says_so_instead_of_poked(tmp_path, held_out):
    out, told, ran, _ = quiet_lane(tmp_path, 0, rounds=2, exec_out=held_out)
    assert ran.count("Nothing new has reached the board") == 1
    assert "was poked" not in told
    assert "Poke held: its orchestrator's prompt holds a draft or open prompt" in told
    assert "poke was held" in out


def test_a_quiet_lane_that_says_lane_done_late_is_still_ended(tmp_path):
    out, *_ = quiet_lane(tmp_path, 3)
    assert "x says it is finished" in out  # though saving it fails here


def follow_downs(tmp_path, *since):
    """./lane follow over a fake record holding two down rows, one copied in 2000 and one in 2999; what it told."""
    lane_in(tmp_path)
    told, sbx_calls = tmp_path / "told", tmp_path / "sbx_calls"
    (tmp_path / "downs").write_text(
        "2000-01-01 00:00:00+00\tagent7's model keeps failing: old\n"
        '2999-01-01 00:00:00+00\torchestrator\'s model keeps failing: "API error" Error 503 \\ auth_unavailable\n'
    )
    subprocess.run(
        [tmp_path / "lane", "follow", "x", "sbx_1", *since], check=True, capture_output=True,
        env=fake(
            tmp_path,
            sbx=f"""printf x >> {sbx_calls}; c=$(<{sbx_calls}); ((${{#c}} > 4)) && echo '[]' || echo '[{{"id": "sbx_1", "status": "running"}}]'""",
            ssh='cat >/dev/null; [[ $* != *"bash -s stream" ]] || printf "end\\t1\\t{}\\n"',
            # as Postgres would answer: the rows copied after :since
            psql=f"""q=$(cat); for a in "$@"; do [[ $a != since=* ]] || since=${{a#since=}}; done; [[ $* != *"-F |"* ]] || echo 't|1|f|run'
                [[ $q != *"'minder'"*"'down'"*"copied > :'since'"* ]] || while IFS=$'\\t' read -r at text; do
                    [[ $at > $since ]] && printf '%s\\t%s\\n' "$at" "$text"; done < {tmp_path}/downs; true""",
            osascript=f'echo "$2" >> {told}', rex="", pkill="", sleep="", createdb="",
        ),
    )  # fmt: skip
    return [ln for ln in told.read_text().splitlines() if "model keeps failing" in ln]


def test_a_seat_whose_model_is_down_is_told_once_and_only_from_after_follow_started(tmp_path):
    [down] = follow_downs(tmp_path)
    assert "x: orchestrator's model keeps failing: API error Error 503  auth_unavailable. Sign that CLI in again" in down


def test_follow_tells_the_down_rows_copied_after_the_time_it_is_given(tmp_path):
    old, new = follow_downs(tmp_path, "1999-01-01 00:00:00+00")
    assert "agent7's model keeps failing: old" in old and "orchestrator's model keeps failing" in new


def test_sync_has_follow_tell_the_down_rows_its_first_copy_brings(tmp_path):
    lane_in(tmp_path)
    started, copied = tmp_path / "started", tmp_path / "copied"
    env = fake(
        tmp_path,
        sbx="""echo '[{"name": "x", "id": "sbx_1"}]'""",
        ssh="cat >/dev/null",
        psql=f"""cat >/dev/null; for a in "$@"; do [[ $a != *mac.sql ]] || date -u '+%F %T+00' > {copied}; done; true""",
        pgrep="exit 1", nohup=f'printf "%s\\n" "$@" > {started}', createdb="",
        # a clock that moves on a second at each reading
        date=f"""n=$(( $(cat {tmp_path}/clock 2>/dev/null || echo 0) + 1 )); echo $n > {tmp_path}/clock; printf '2000-01-01 00:00:%02d+00\\n' $n""",
    )  # fmt: skip
    subprocess.run([tmp_path / "lane", "sync", "x"], check=True, env=env, capture_output=True)
    for _ in range(100):  # sync starts follow in the background
        if started.exists() and started.read_text().endswith("\n"):
            break
        time.sleep(0.05)
    *_, follow, lane, vm, since = started.read_text().splitlines()
    assert (follow, lane, vm) == ("follow", "x", "sbx_1") and since < copied.read_text().strip()


def test_follow_formats_held_lead_without_proxy_sign_in_suffix(tmp_path):
    lane_in(tmp_path)
    told, sbx_calls = tmp_path / "told", tmp_path / "sbx_calls"
    (tmp_path / "downs").write_text(
        "2999-01-01 00:00:00+00\torchestrator has messages held over 10 minutes; open Rex\theld_lead\n"
        "2999-01-01 00:00:01+00\tagent4's model keeps failing: 503\tdown\n"
    )
    subprocess.run(
        [tmp_path / "lane", "follow", "x", "sbx_1"], check=True, capture_output=True,
        env=fake(
            tmp_path,
            sbx=f"""printf x >> {sbx_calls}; c=$(<{sbx_calls}); ((${{#c}} > 4)) && echo '[]' || echo '[{{"id": "sbx_1", "status": "running"}}]'""",
            ssh='cat >/dev/null; [[ $* != *"bash -s stream" ]] || printf "end\\t1\\t{}\\n"',
            psql=f"""q=$(cat); for a in "$@"; do [[ $a != since=* ]] || since=${{a#since=}}; done; [[ $* != *"-F |"* ]] || echo 't|1|f|run'
                [[ $q != *"'minder'"*"'down'"*"copied > :'since'"* ]] || while IFS=$'\\t' read -r at text op; do
                    [[ $at > $since ]] && printf '%s\\t%s\\t%s\\n' "$at" "$text" "$op"; done < {tmp_path}/downs; true""",
            osascript=f'echo "$2" >> {told}', rex="", pkill="", sleep="", createdb="",
        ),
    )  # fmt: skip
    lines = told.read_text().splitlines()
    [held_msg] = [ln for ln in lines if "messages held over 10 minutes" in ln]
    [down_msg] = [ln for ln in lines if "model keeps failing" in ln]
    assert "x: orchestrator has messages held over 10 minutes; open Rex" in held_msg
    assert "Sign that CLI in again" not in held_msg
    assert "x: agent4's model keeps failing: 503. Sign that CLI in again on your proxy, or restart the seat" in down_msg


def test_a_finished_lane_that_could_not_be_saved_is_tried_again_and_told_once(tmp_path):
    out, told, *_ = quiet_lane(tmp_path, 1, rounds=33)  # rounds of 10 seconds: the save is due at 1, and again 5 minutes on at 31
    assert (tmp_path / "saves").read_text().split() == ["save"] * 2
    assert out.count("x says it is finished") == 1
    assert told.count("could NOT be saved") == 1


def test_a_finished_lane_that_is_saved_but_not_deleted_is_not_saved_again(tmp_path):
    out, told, *_ = quiet_lane(tmp_path, 1, rounds=33, pack=copy_of(GOOD))  # Docker never says which lane is x here
    assert (tmp_path / "saves").read_text().split() == ["save"]
    assert len(list((tmp_path / "saved" / "x").iterdir())) == 1
    assert "x is saved already" in out  # the second try goes straight to deleting it
    assert told.count("could NOT be saved and deleted") == 1


def test_a_finished_lane_that_stops_before_its_save_is_tried_again_says_how_to_save_it(tmp_path):
    _, told, *_ = quiet_lane(tmp_path, 1, rounds=10, then='[{"id": "sbx_1", "status": "stopped"}]')
    assert "x is stopped, and its save failed: ./lane rm x saves and deletes it" in told


def test_a_lane_saved_by_the_other_save_while_this_one_copied_is_not_saved_twice(tmp_path):
    other = tmp_path / "saved" / "x" / "2026-01-04-090653-sbx_1"
    run_json = '{"lane": "x", "session": null, "vm": "sbx_1", "saved_at": "2026-01-04T09:06:53+0000"}'
    deleted, run = end(tmp_path, copy_of(GOOD),
                       ssh=f"""[[ $* != *"bash -s" ]] || {{ mkdir -p {other}; echo '{run_json}' > {other}/run.json; cat {tmp_path}/tgz; }}; cat >/dev/null""")  # fmt: skip
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert [d.name for d in (tmp_path / "saved" / "x").iterdir()] == [other.name]
    assert "x is saved already" in run.stdout
    assert not [d for d in (tmp_path / "saved").iterdir() if d.name.startswith(".unchecked")]


def test_removing_a_lane_saved_already_deletes_it_without_copying_it_again(tmp_path):
    kept = tmp_path / "saved" / "x" / "2026-01-04-090653-sbx_1"
    kept.mkdir(parents=True)
    (kept / "run.json").write_text('{"lane": "x", "session": null, "vm": "sbx_1", "saved_at": "2026-01-04T09:06:53+0000"}')
    deleted, run = end(tmp_path, b"", answers="y\n", ssh=f"echo copied >> {tmp_path}/copied; exit 1")
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert not (tmp_path / "copied").exists()
    assert [d.name for d in (tmp_path / "saved" / "x").iterdir()] == [kept.name]
    assert (tmp_path / "events").read_text().startswith("saved ")  # announced now, as the first try never got that far


def hour_left(tmp, marker=None, exec_exit=0, stream=True, start_on=1, expires=240, refresh=None, omit_once=False, exec_out=""):
    """Follow a lane through four rounds, then Docker reports it deleted. Round 1: made 2 hours ago. Rounds 2 to 4: made
    23h30m ago. Its own expiry is expires minutes away. Without stream, the Mac cannot refresh its copy.
    The team starts in round start_on (0 for never). Return what was run in the lane and what follow printed."""
    lane_in(tmp)
    now, stamp = datetime.fromisoformat("2026-01-01T00:00:00Z"), "%Y-%m-%dT%H:%M:%S.%fZ"
    for name, made in (("early", timedelta(hours=2)), ("late", timedelta(hours=23, minutes=30))):
        row = {"id": "sbx_1", "status": "running", "created_at": (now - made).strftime(stamp), "expires_at": None}
        if expires is not None:
            row["expires_at"] = (now + timedelta(minutes=expires)).strftime(stamp)
        if name == "late" and refresh:
            row.update(refresh)
        (tmp / name).write_text(json.dumps([row]))
    if marker is not None:
        (tmp / "sync" / "x.sbx_1.wrapped").write_text(marker)
    activity = f'(( {start_on} && $(wc -l < {tmp}/looks) >= {start_on} )) && echo "t|1|f|run" || echo "f||f|run"'
    if start_on is None:  # local activity query fails just when the warning comes due
        activity = f'(( $(wc -l < {tmp}/looks) == 1 )) || exit 1; echo "t|1|f|run"'
    env = fake(
        tmp,
        sbx=f"""case "$*" in
            *"ls --json"*) echo x >> {tmp}/looks; n=$(wc -l < {tmp}/looks)
                if ((n == 1)); then cat {tmp}/early
                elif ((n == 2 && {int(omit_once)})); then echo '[]'
                elif ((n <= 4)); then cat {tmp}/late; else echo '[]'; fi ;;
            *exec*) echo "$*" >> {tmp}/execs; printf '%s' {shlex.quote(exec_out)}; exit {exec_exit} ;;
        esac""",
        jq=f'exec {shutil.which("jq")} "${{@:1:$#-1}}" "def now: {int(now.timestamp())}; ${{!#}}"',
        psql=f'q=$(cat); [[ $* != *"-F |"* ]] || {{ {activity}; }}; true',
        ssh='cat >/dev/null; [[ $* != *"bash -s stream" ]] || printf "end\\t1\\t{}\\n\\n"' if stream else "exit 255",
        rex="", osascript=f'echo "$2" >> {tmp}/told', pkill="", sleep="", createdb="",
    )  # fmt: skip
    run = subprocess.run([tmp / "lane", "follow", "x", "sbx_1"], check=True, env=env, capture_output=True, text=True)
    return (tmp / "execs").read_text() if (tmp / "execs").exists() else "", run.stdout


def test_follow_wrap_notifies_mac_without_waking_unstarted_orchestrator(tmp_path):
    execs, _ = hour_left(tmp_path, start_on=0, expires=None)
    assert not execs
    assert (tmp_path / "told").read_text().count("x has 30 minutes left and was never started; ./lane rm x ends it") == 1


@pytest.mark.parametrize("marker", [None, "mac\n"], ids=["same follow", "restarted"])
def test_team_starting_after_mac_warning_still_gets_one_wrap(tmp_path, marker):
    execs, _ = hour_left(tmp_path, start_on=3, marker=marker)
    assert (tmp_path / "told").read_text().count("was never started") == (1 if marker is None else 0)
    assert execs.count("Wrap up now") == 1


def test_left_respects_shorter_expires_at(tmp_path):
    execs, out = hour_left(tmp_path, expires=15)
    assert execs.count("Wrap up now") == 1
    assert "15 minutes left: told its orchestrator" in out


@pytest.mark.parametrize("refresh", [
    {"created_at": "2025-12-31T22:00:00Z", "expires_at": "2026-01-01T04:00:00Z"},
    {"status": "stopped"},
], ids=["extended", "stopped"])
def test_follow_rechecks_docker_before_wrap_on_an_open_stream(tmp_path, refresh):
    execs, _ = hour_left(tmp_path, expires=15, refresh=refresh)
    assert not execs
    assert "was never started" not in (tmp_path / "told").read_text()


def test_follow_retries_a_wrap_refresh_that_omits_the_running_lane(tmp_path):
    execs, _ = hour_left(tmp_path, expires=15, omit_once=True)
    assert execs.count("Wrap up now") == 1


def test_follow_defers_wrap_when_it_cannot_read_local_activity(tmp_path):
    execs, _ = hour_left(tmp_path, start_on=None)
    assert not execs
    assert "was never started" not in (tmp_path / "told").read_text()


def test_the_orchestrator_is_told_to_wrap_up_while_its_record_cannot_be_copied(tmp_path):
    execs, _ = hour_left(tmp_path, stream=False)
    assert "Wrap up now: Docker ends this lane in about an hour." in execs


def test_the_orchestrator_is_told_once_to_wrap_up_an_hour_before_the_limit(tmp_path):
    execs, out = hour_left(tmp_path)
    assert execs.count("Wrap up now: Docker ends this lane in about an hour.") == 1
    assert execs.startswith("--cloud exec sbx_1 bash -lc ")
    assert 'send orchestrator "$0" --from minder --when-idle' in execs  # held for a busy orchestrator, as the minder sends
    assert "told its orchestrator to wrap up" in out
    assert not (tmp_path / "sync" / "x.sbx_1.wrapped").exists()  # the lane is deleted, so its marker goes


def test_a_follow_that_starts_again_does_not_tell_it_twice(tmp_path):
    execs, _ = hour_left(tmp_path, marker="")
    assert execs == ""


def test_a_note_that_could_not_be_sent_stops_nothing_and_is_not_marked_sent(tmp_path):
    execs, out = hour_left(tmp_path, exec_exit=1)
    assert execs.count("Wrap up now") == 1  # the next try is a minute away, past this lane's last round
    assert "could not tell x's orchestrator to wrap up" in out
    assert "told its orchestrator" not in out
    assert "is deleted: no longer copying" in out


def test_a_wrap_up_note_held_behind_a_draft_reports_held_once(tmp_path):
    execs, out = hour_left(tmp_path, exec_out="held: orchestrator has a draft in its prompt\n")
    assert execs.count("Wrap up now") == 1
    assert "wrap-up message held" in out and "told its orchestrator to wrap up" not in out
    assert "wrap-up message is held because its orchestrator's prompt holds a draft or open prompt" in (tmp_path / "told").read_text()


def up(tmp, dotenv, *args, given=None, ssh="cat >/dev/null", sent="", size="8\\n16000", keys="echo '[[]]'", fails="", pgrep="", **more):
    """Run ./lane up x with this .env, and return what it asked Docker for, each with what it piped in.
    A lane command holding `sent` has its input kept in tmp/sent instead, and one holding `fails` fails."""
    lane_in(tmp)
    (tmp / ".env").write_text(dotenv)
    (tmp / "secrets").write_text("#!/bin/bash\necho export KEY=stand-in\n")
    (tmp / "secrets").chmod(0o755)
    log = tmp / "log"
    templates = '[{"name": "lane-20260101-000000"}, {"name": "img-20260101-000000"}]'
    keep = f'[[ -z "{fails}" || $* != *"{fails}"* ]] || exit 1; [[ -n "{sent}" && $* == *"{sent}"* ]] && cat > {tmp}/sent || cat >> $rec'
    env = fake(
        tmp,
        # lane pipes one call into another: each writes its own file, and one cat adds it to the log whole as it exits.
        sbx=f"""rec={tmp}/rec.$$; trap 'cat $rec >> {log}' EXIT; printf '\\n> %s\\n' "$*" > $rec; case "$*" in
            *"template ls"*) echo '{templates}' ;; *"secret ls"*) {keys} ;; *nproc*) printf '{size}\\n' ;; *"ls --json"*) echo '[{{"name": "x", "id": "sbx_1"}}]' ;; *"exec -i"*) {keep} ;; esac""",
        psql="cat >/dev/null", ssh=ssh, createdb="", rex="", pgrep=pgrep,
        date='[[ " $* " != *" -v"* ]] || exit 1; exec /bin/date "$@"',  # as GNU date: no BSD -v, so up runs on Linux too
        **more,
    )  # fmt: skip
    run = subprocess.run([tmp / "lane", "up", "x", *args], check=False, env=env | (given or {}), capture_output=True, text=True)
    return (log.read_text() if log.exists() else ""), run


def test_each_docker_call_reaches_the_log_whole_while_another_runs(tmp_path):
    up(tmp_path, "LANE_REPO=o/r\n")  # for its stand-in
    sbx, log = tmp_path / "bin" / "sbx", tmp_path / "log"
    log.write_text("")
    with subprocess.Popen([sbx, "exec", "-i", "x"], stdin=subprocess.PIPE) as first:
        first.stdin.write(b"x" * 100_000)  # more than a pipe holds: this returns only once the call is reading
        first.stdin.flush()
        subprocess.run([sbx, "secret", "ls"], check=True, capture_output=True)
        first.stdin.write(b"rest\n")
    assert sorted(log.read_text().split("\n> ")[1:]) == ["exec -i x\n" + "x" * 100_000 + "rest\n", "secret ls\n"]


def test_up_warns_of_a_lane_smaller_than_it_asked_for_and_starts_it(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=owner/mine\n", size="4\\n7971")
    assert "got 4 CPUs and 7971 MiB, not the 8/16384 asked for" in run.stderr
    assert "lane-start" in did
    (tmp_path / "full").mkdir()
    _, full = up(tmp_path / "full", "LANE_REPO=owner/mine\n")
    assert "asked for" not in full.stderr


@pytest.mark.parametrize(
    "args, given, repo, ttl",
    [
        ([], {}, "owner/mine", "2h"),
        (["owner/other"], {"LANE_TTL": "8h"}, "owner/other", "8h"),
    ],
    ids=["from .env", "the command line wins"],
)
def test_up_reads_the_build_from_env_file(tmp_path, args, given, repo, ttl):
    did, run = up(tmp_path, 'LANE_REPO=owner/mine\nLANE_TTL=2h\nLANE_SETUP="make it"\nLANE_IMAGE=img\n', *args, given=given)
    assert run.returncode == 0, run.stderr
    assert f"create --name x -t img-20260101-000000 --static-mcp linear --ttl {ttl} " in did
    assert f"</dev/null x {repo}\n" in did
    assert "export KEY=stand-in\nexport LANE_SETUP=make\\ it\n" in did


# Python in place of the one that reads Linear: it says which key it got and where the copy goes. Any other script is run.
READS = '[[ $1 != -c ]] || exit 0; [[ $1 == */sync/linear.py ]] || exec python3 "$@"; '


def linear(tmp, then):
    """An environment whose copy of the Linear board ends as `then` says."""
    (tmp / "py").write_text(f"#!/bin/bash\n{READS}{then}\n")
    (tmp / "py").chmod(0o755)
    return {"AGENT_TEAM_PYTHON": str(tmp / "py")}


COPIES = 'mkdir -p "$2/billing-0a1b" && echo "$LINEAR_API_KEY" > "$2/billing-0a1b/board.json"'


def test_up_keeps_the_linear_board_as_the_team_finds_it_and_the_key_on_the_mac(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\nLANE_LINEAR_KEY=reads\n", given=linear(tmp_path, f"sleep 1; {COPIES}; echo copied >> {tmp_path}/log"))
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "saved/x/linear-sbx_1/billing-0a1b/board.json").read_text() == "reads\n"
    assert did.index("copied") < did.index("lane-start")  # whole before the team can change the board
    assert "reads" not in did and "LANE_LINEAR_KEY" not in did


def test_a_lane_starts_without_a_copy_of_the_linear_board_and_says_so(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\nLANE_LINEAR_KEY=reads\n", given=linear(tmp_path, "exit 1"))
    assert run.returncode == 0 and "lane-start" in did
    assert "this run's eval has no Linear board to start from" in run.stderr
    assert "did not start properly" not in run.stderr


@pytest.mark.parametrize("tools, said", [("linear,notion", True), ("notion", False)])
def test_up_names_the_missing_linear_key_only_to_a_lane_with_linear(tmp_path, tools, said):
    _, run = up(tmp_path, f"LANE_REPO=o/r\nLANE_MCP={tools}\n")
    assert run.returncode == 0, run.stderr
    assert ("LANE_LINEAR_KEY is not set" in run.stdout) is said
    assert not (tmp_path / "saved").exists()


def test_a_saved_run_takes_the_linear_board_its_own_lane_started_from(tmp_path):
    for vm in ("sbx_1", "sbx_0"):
        (tmp_path / f"saved/x/linear-{vm}/billing-0a1b").mkdir(parents=True)
        (tmp_path / f"saved/x/linear-{vm}/billing-0a1b/board.json").write_text(vm)
    deleted, _ = end(tmp_path, copy_of(GOOD))
    assert deleted
    (board,) = (tmp_path / "saved/x").glob("2026*/linear/billing-0a1b/board.json")
    assert board.read_text() == "sbx_1"
    assert [d.name for d in (tmp_path / "saved/x").glob("linear-*")] == ["linear-sbx_0"]


def test_a_saved_run_has_the_linear_board_as_its_team_left_it(tmp_path):
    reads = linear(tmp_path, f"{COPIES} && cat {tmp_path}/sbx {tmp_path}/events > {tmp_path}/before")
    deleted, run = end(tmp_path, copy_of(GOOD), lane_env={"LANE_LINEAR_KEY": "reads"} | reads)
    assert deleted, run.stderr
    (board,) = (tmp_path / "saved/x").glob("2026*/linear-end/billing-0a1b/board.json")
    assert board.read_text() == "reads\n"
    before = (tmp_path / "before").read_text()
    assert " rm " in before  # however slow Linear is, the lane is gone, and bills no more
    assert "saved " not in before and "saved " in (tmp_path / "events").read_text()  # a listener finds the board there


def test_a_save_that_fails_takes_no_linear_board(tmp_path):
    """The team may work on in a lane that was kept, so the board is as it left it only once a save stands."""
    deleted, _ = end(tmp_path, copy_of({LOG: b"log"}), lane_env={"LANE_LINEAR_KEY": "reads"} | linear(tmp_path, COPIES))
    assert not deleted
    assert not [*(tmp_path / "saved").rglob("linear-end")]


def test_a_run_is_saved_without_the_linear_board_when_it_cannot_be_copied_and_says_so(tmp_path):
    fails = linear(tmp_path, "echo 'lane: the Linear board could not be copied: 401' >&2; exit 1")
    deleted, run = end(tmp_path, copy_of(GOOD), lane_env={"LANE_LINEAR_KEY": "reads"} | fails)
    assert deleted
    (saved,) = (tmp_path / "saved/x").glob("2026*")
    assert not (saved / "linear-end").exists()
    for said in (run.stderr, (saved / "save.log").read_text()):
        assert "could not be copied: 401" in said and "./lane linear" in said


def test_lane_linear_copies_the_board_now(tmp_path):
    lane_in(tmp_path)
    env = fake(tmp_path) | linear(tmp_path, COPIES)
    run = lambda *args: subprocess.run([tmp_path / "lane", "linear", *args], check=False, env=env, capture_output=True, text=True)  # noqa: E731
    assert run().returncode == 2  # no key yet
    (tmp_path / ".env").write_text("LANE_LINEAR_KEY=reads\n")
    assert run().returncode == 0 and run(str(tmp_path / "before")).returncode == 0
    for folder in ("saved/linear-boards", "before"):  # each copy in a folder of its own, never over an older one
        (board,) = (tmp_path / folder).glob("20*-*/billing-0a1b/board.json")
        assert board.read_text() == "reads\n"


SANDBOX = "d212c780-3521-4ec3-890a-e203ed600081"


def service_lane(tmp, *args, state="running", answer="", **settings):
    """Run the launcher with one sandbox and record the local and remote commands."""
    lane_in(tmp)
    row = {"name": "x-2", "sandbox_id": SANDBOX, "state": state, "error": None,
           "ready_at": "2026-12-22T12:30:00Z" if state == "running" else None}
    created = row | ({"ssh": f"{SANDBOX}.sandbox"} if state == "running" else {})
    (tmp / "created").write_text(json.dumps(created))
    (tmp / "rows").write_text(json.dumps([row] if state else []))
    (tmp / "build").write_text(
        '#!/bin/bash\necho "stage $*" >> "$HOME/log"\n[[ $1 == stage && -d $2 ]] || exit 1\n'
        f'cp "{HERE}/sandbox.se.toml" "$2/se.toml"\nprintf %s "$LANE_ROSTER" > "$HOME/roster"\nexit "${{STAGE_STATUS:-0}}"\n'
    )
    (tmp / "build").chmod(0o755)
    (tmp / "secrets").write_text('#!/bin/bash\necho secrets >> "$HOME/log"\n')
    (tmp / "secrets").chmod(0o755)
    env = fake(
        tmp,
        se="""echo "se $*" >> "$HOME/log"
            case "$*" in
                "sandbox ls --json") cat "$HOME/rows"; [[ ! -f $HOME/next ]] || mv "$HOME/next" "$HOME/rows" ;;
                "sandbox create "*) [[ -f $3/se.toml ]] || exit 2; [[ $* != *--carry-in* ]] || cp -p "${!#}" "$HOME/carried"
                    cat "$HOME/created"; exit "${CREATE_STATUS:-0}" ;;
                "sandbox secret ls --json") echo "${SAVED_KEYS-[]}"; [[ -n ${SAVED_KEYS-[]} ]] ;;
                "sandbox secret set-custom --env LANES_DATABASE_URL --plain") cat > "$HOME/saved-key"; [[ -z ${OLD_SE-} ]] ;;
                "sandbox build "*) cp "$3/se.toml" "$HOME/built.toml" ;;
                "sandbox exec "*'cat $HOME/.lane-sign-ins'*) echo "$SIGN_INS" ;;
                "sandbox exec "*) cat >> "$HOME/exec-input"; exit "${EXEC_STATUS:-0}" ;;
                "sandbox files "*) [[ -f $HOME/save.tgz && $(grep -c "sandbox files" "$HOME/log") -gt ${SAVE_AFTER:-0} ]] || exit 1
                    mkdir -p "$5/files"; cp "$HOME/save.tgz" "$5/files/.lane-save.tgz"; echo "$$" > "$HOME/rest"; exec /bin/sleep 20 ;;
                "sandbox rm "*) [[ ! -f $HOME/after ]] || mv "$HOME/after" "$HOME/rows"; exit "${REMOVE_STATUS:-0}" ;;
                *) exit 2 ;;
            esac""",
        sbx='echo "sbx $*" >> "$HOME/log"; echo "[]"',
        docker='echo "docker $*" >> "$HOME/log"; exit 1',
        open="",  # never this Mac's own browser
        rex='echo "rex $*" >> "$HOME/log"; [[ $* != "hosts add "* ]] || exit "${REX_STATUS:-0}"',
        ssh="""echo "ssh $*" >> "$HOME/log"; cat >/dev/null
            if [[ $1 == -fN ]]; then exit "${BOARD_STATUS:-0}"; fi
            if [[ -n $DB_STARTING && $* == *psql* ]]; then echo "psql: error: No such file or directory" >&2; exit 2; fi
            if [[ $* == *"bash -s stream" ]]; then
                sed -i.bak s/running/stopped/ "$HOME/rows"
                printf 'notes\\tx-2/lane-done\\t{"team":"x-2","key":"lane-done","value":"true","ts":"2026-12-22T12:31:00Z"}\\nend\\t1\\t{}\\n\\n'
                printf 'notes\\tx-2/status\\t{"team":"x-2","key":"status","value":"finished"}\\nend\\t2\\t{}\\n'
            fi""",
        psql="""echo "psql $*" >> "$HOME/log"; q=$(cat)
            if [[ $* == *mac.sql* ]]; then echo "$q" >> "$HOME/blocks"
            elif [[ $q == *lane-done* && -z $DISCONNECT ]]; then echo 2026-12-22T12:31:00Z
            elif [[ $q == *"select shared"* ]]; then echo "${WRITES_HERE:-f}"
            elif [[ $* == *tbl=events* ]]; then echo 5
            elif [[ $q == *"jsonb_each(l.agents)"* ]]; then echo '[{"seat": "agent1", "sessions": [{"id": "a"}]}]'; fi""",
        pkill="", sleep="", createdb="",
        osascript='echo "$*" >> "$HOME/notices"',
        pgrep='[[ -z $DB_STARTING && -z $CHECK_FOLLOW ]]',
        nohup='echo "$LANE_CLOUD $*" >&"$FOLLOW_FD"',
    )
    read, write = os.pipe()
    with os.fdopen(read) as started:
        with os.fdopen(write, "w"):
            env.update(LANE_CLOUD="se", TMPDIR=str(tmp), FOLLOW_FD=str(write))
            run = subprocess.run([tmp / "lane", *args], input=answer, text=True, capture_output=True,
                                 check=False, pass_fds=(write,), env=env | settings)
        (tmp / "started").write_text(started.read())
    return run, (tmp / "log").read_text().splitlines() if (tmp / "log").exists() else []


def service_calls(calls):
    """The calls without those to this Mac's own database and the look at the saved keys."""
    return [c for c in calls if not c.startswith(("psql ", "se sandbox secret ls"))]


@pytest.mark.parametrize("failure, problem", [("REX_STATUS", "Rex"), ("EXEC_STATUS", "sign-in list"), ("BOARD_STATUS", "tunnel")])
def test_service_up_preserves_the_record_after_setup_failure(tmp_path, failure, problem):
    """A failed host update, sign-in list or tunnel leaves the follower and recovery instructions."""
    run, calls = service_lane(tmp_path, "up", "x", "owner/project", CHECK_FOLLOW="1", **{failure: "7"})
    assert (tmp_path / "started").read_text().startswith(f"se {tmp_path}/lane follow x-2 {SANDBOX} ")
    assert any("sync/mac.sql" in c for c in calls)
    assert not any(" rm " in c for c in calls)
    assert problem in run.stderr
    assert "LANE_CLOUD=se ./lane rm x-2" in run.stdout + run.stderr
    assert f"{SANDBOX}.sandbox" in run.stdout + run.stderr
    assert (run.returncode != 0) == (failure == "BOARD_STATUS")


@pytest.mark.parametrize("taken", [False, True], ids=["both open", "the live view's port is taken"])
def test_the_live_view_opens_beside_the_board_and_never_keeps_it_shut(tmp_path, taken):
    lane_in(tmp_path)
    asked, port = tmp_path / "asked", 20000 + int(subprocess.run(["cksum"], input=b"x", capture_output=True, check=True).stdout.split()[0]) % 10000
    view = port - 10000  # as lane-start has it
    env = fake(tmp_path, pgrep="exit 1", ssh=f'echo "$*" >> {asked}; [[ "$*" != *"{view}:"* ]] || exit {int(taken)}')
    step = (tmp_path / "lane").read_text()
    step = step[step.index("port() {"):step.index("sign_ins=")] + step[step.index("tunnel() {"):step.index("unboard() {")]
    run = subprocess.run(["bash", "-c", f"set -euo pipefail; at() {{ echo lane.host; }}; id() {{ echo vm; }}\n{step}\nboard x"],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0, run.stderr
    assert [line.split(" -L ")[1] for line in asked.read_text().splitlines()] == [f"{p}:127.0.0.1:{p} lane.host" for p in (port, view)]
    assert f"Board of x: http://127.0.0.1:{port}/" in run.stdout
    assert (f"http://127.0.0.1:{view}/" in run.stdout) is not taken and (str(view) in run.stderr) is taken


def test_the_live_view_starts_again_when_it_stops(tmp_path):
    asked = tmp_path / "asked"
    env = fake(tmp_path, sleep=":", **{"playwright-cli": f'echo "$* $NODE_OPTIONS" >> {asked}; [[ $(wc -l < {asked}) -lt 2 ]] || kill $PPID'})
    subprocess.run([HERE / "bin/lane-view", "16592"], env=env, capture_output=True, timeout=5)
    asks = f"show --port 16592 --host 127.0.0.1 --require {HERE}/bin/lane-view.cjs"  # this machine alone can open it
    assert asked.read_text().splitlines() == [asks] * 2


@pytest.mark.skipif(not shutil.which("node"), reason="needs node, which every lane has")
@pytest.mark.parametrize("event", ["request", "upgrade"])
def test_the_live_view_takes_the_address_the_sandbox_service_gives_it_and_no_other(event):
    say = 'require("http").createServer().on(process.argv[1], r => console.log(r.headers.host, r.headers["x-forwarded-host"]))'
    hosts = ["9f9f-31.localhost:16592", "127.0.0.1:16592", "a.localhost.example.com:16592", "example.com:16592"]
    script = f"const s = {say}; for (const host of process.argv.slice(2)) s.emit(process.argv[1], {{ headers: {{ host }} }});"
    run = subprocess.run(["node", "--require", HERE / "bin/lane-view.cjs", "-e", script, event, *hosts], capture_output=True, text=True)
    assert run.stdout.splitlines() == [f"localhost:16592 {hosts[0]}"] + [f"{h} undefined" for h in hosts[1:]], run.stderr


@pytest.mark.parametrize("state", ["", "deleted", "ended", "failed", "stopped", "saving", "stopping", "starting", "resuming"])
def test_service_follow_revokes_host_keys_only_on_terminal_exit(tmp_path, state):
    """Remove the original key on each configured host without SSH to the sandbox."""
    (tmp_path / "save.tgz").write_bytes(copy_of(GOOD))
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, state=state, LANE_SSH_HOSTS="build test")
    assert run.returncode == 0 and calls[0] == "se sandbox ls --json"
    cleanup = [c for c in calls if c.startswith("ssh ")]
    if state in ("", "deleted", "ended", "failed"):
        assert len(cleanup) == 2
        assert all(f" {host} f=~/.ssh/authorized_keys" in c for c, host in zip(cleanup, ("build", "test"), strict=True))
        assert sum(f"rex-lane-{SANDBOX}$" in c for c in calls) == 2
    else:
        assert not cleanup
    assert not any(".sandbox" in c or "se sandbox rm" in c for c in calls)


def test_service_up_starts_follow_before_guest_database_is_ready(tmp_path):
    """The SSH endpoint can be ready while lane-start is still setting up Postgres."""
    run, calls = service_lane(tmp_path, "up", "x", "owner/project", DB_STARTING="1")
    assert run.returncode == 0, run.stderr
    assert any(c.startswith("ssh ") and "psql" in c for c in calls)
    assert (tmp_path / "started").read_text().startswith(f"se {tmp_path}/lane follow x-2 {SANDBOX} ")
    assert any(c.startswith("ssh -fN ") and c.endswith(f"{SANDBOX}.sandbox") for c in calls)
    assert "not copied to this Mac yet" in run.stdout and "sync/x-2.log says" in run.stdout and "Board of x-2:" in run.stdout
    assert "psql: error" not in run.stdout + run.stderr
    assert "psql: error" in (tmp_path / "sync/x-2.log").read_text()


@pytest.mark.parametrize("command", ["sync", "up"])
def test_service_failed_copy_keeps_explicit_sync_and_stopped_launch_unsuccessful(tmp_path, command):
    """Defer the first copy only for a new sandbox still listed as running."""
    if command == "up":
        (tmp_path / "next").write_text(json.dumps([{"name": "x-2", "sandbox_id": SANDBOX, "state": "stopped"}]))
    run, calls = service_lane(tmp_path, command, "x-2", DB_STARTING="1", LANE_REPO="owner/repo")
    assert run.returncode != 0 and "could not copy" in run.stderr
    assert not (tmp_path / "started").read_text()
    assert not any(c.startswith("ssh -fN ") for c in calls)
    if command == "up":
        assert "LANE_CLOUD=se ./lane sync x-2" in run.stdout + run.stderr
        assert "LANE_CLOUD=se ./lane rm x-2" in run.stdout + run.stderr


def test_service_follow_reports_the_handoff_once(tmp_path):
    """Tell the Mac to check completion even if the guest never sends its signal."""
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX)
    assert run.returncode == 0, run.stderr
    notices = (tmp_path / "notices").read_text()
    assert notices.count("x-2 reported completion") == 1
    assert "se sandbox ls" in notices and "billing" in notices
    assert sum("sync/mac.sql" in call for call in calls) == 2


@pytest.mark.parametrize("after", ["running", "stopped", "saving", "", "ambiguous"])
def test_service_failed_rm_cancels_shutdown_on_the_same_running_sandbox(tmp_path, after):
    """Undo a wind-down after failed removal without waking a stopped sandbox."""
    row = {"sandbox_id": SANDBOX, "name": "x-2", "state": "running"}
    if after == "ambiguous":
        other = row | {"sandbox_id": "b212c780-3521-4ec3-890a-e203ed600081"}
        (tmp_path / "next").write_text(json.dumps([other, row]))
    else:
        (tmp_path / "after").write_text(json.dumps([row | {"state": after}] if after else []))
    run, calls = service_lane(tmp_path, "rm", "x-2", answer="y\n", REMOVE_STATUS="7")
    assert run.returncode == (1 if after == "ambiguous" else 7)
    remote = [call for call in calls if call.startswith("ssh ")]
    request = remote[0].split()[-1]
    removals = [c for c in calls if " rm " in c]
    assert removals == ([] if after == "ambiguous" else [f"se sandbox rm --force {SANDBOX}"])
    if after in ("running", "ambiguous"):
        assert len(remote) == 2
        assert remote[1].endswith(f"{SANDBOX}.sandbox bash -s -- --cancel {request}")
        if after == "running":
            assert calls.index(remote[1]) > calls.index(f"se sandbox rm --force {SANDBOX}")
    else:
        assert len(remote) == 1
    assert not any(c.startswith(("sbx ", "rex ", "psql ")) for c in calls)


def test_service_up_uses_returned_name_and_requested_repo(tmp_path):
    """A renamed sandbox gets its own Rex entry, SSH destination, record and board."""
    run, calls = service_lane(tmp_path, "up", "x", "owner/project", LANE_REPO="owner/default", LANE_PROXY="unused")
    assert run.returncode == 0, run.stderr
    stage = Path(calls[0].removeprefix("stage stage "))
    assert service_calls(calls)[1] == f"se sandbox create {stage} --name x --repo owner/project --ttl 1430m --json"
    assert not stage.exists()
    assert f"rex hosts add x-2 ssh://{SANDBOX}.sandbox" in calls
    assert sum("sync/mac.sql" in call and "name=x-2" in call for call in calls) == 1
    assert "Board of x-2:" in run.stdout and f"x-2,ssh://{SANDBOX}.sandbox," in (tmp_path / "lanes.csv").read_text()
    assert not any(word in "\n".join(calls) for word in ("sbx ", "carry-out.sql", ".lane-carry", "lane-start", "lane-join"))


def test_service_up_sends_the_database_address_and_the_first_prompt(tmp_path):
    """The address goes beside the launch, in a file of its own that is gone after it: on no command line, in no image."""
    address = "postgresql://lanes_writer:s3cret@100.64.0.1/lanes"
    (tmp_path / ".env").write_text("LANES_DATABASE_URL=\n")  # as in the example; the one given with the command wins
    run, calls = service_lane(tmp_path, "up", "x", "owner/repo", LANES_DATABASE_URL=address, LANE_PROMPT="Take issue 12, then stop")
    assert run.returncode == 0, run.stderr
    (create,) = [c for c in calls if c.startswith("se sandbox create ")]
    sent = Path(create.split(" --carry-in ")[1])
    assert " --prompt Take issue 12, then stop " in create and not sent.exists() and sent == sent.resolve()
    assert (carried := tmp_path / "carried").read_text() == f"LANES_DATABASE_URL={address}\n"
    assert carried.stat().st_mode & 0o777 == 0o600
    assert "s3cret" not in "\n".join(calls) + run.stdout + run.stderr


@pytest.mark.parametrize("carried, saved, asked", [
    ("LANES_DATABASE_URL=postgresql://w:p%3Aw@h/lanes\n", "postgresql://saved/lanes", "postgresql://w:p%3Aw@h/lanes"),
    ("\\set a 1\n", "", ""), (None, "postgresql://saved/lanes", "postgresql://saved/lanes"), (None, "", "")])
def test_lane_start_takes_the_database_address_its_launch_carried(tmp_path, carried, saved, asked):
    script = (HERE / "bin/lane-start").read_text()
    block = script[script.index("store=$(jq -r .store"):script.index("# The team is the lane's name")]
    if carried:
        (tmp_path / ".lane-carry").write_text(carried)
    env = fake(tmp_path, jq="echo postgresql:///own", **{"lane-database": 'echo "$1 $LANES_DATABASE_URL" > "$HOME/asked"; echo shared'})
    run = subprocess.run(["bash", "-c", "set -euo pipefail; lane=billing; " + block.replace("/opt/lane/plugin/server/setup-db", "true")
                          + '\necho "$store ${LANES_DATABASE_URL-}"'], capture_output=True, text=True, timeout=10,
                         env=env | ({"LANES_DATABASE_URL": saved} if saved else {}))
    assert run.stdout == ("shared \n" if asked else "postgresql:///own \n"), run.stderr
    assert not asked or (tmp_path / "asked").read_text() == f"billing {asked}\n"


@pytest.mark.parametrize("command", ["build", "upload"])
def test_service_build_stages_then_uploads_and_cleans_up(tmp_path, command):
    """Build passes the staged context to se and removes the temporary folder."""
    run, calls = service_lane(tmp_path, command)
    assert run.returncode == 0, run.stderr
    stage = Path(calls[0].removeprefix("stage stage "))
    assert service_calls(calls) == [f"stage stage {stage}", f"se sandbox build {stage}"]
    assert any("sync/setup.sql" in c for c in calls[:-1]) and calls[-1].startswith("se ")  # the shared tables come first
    assert not stage.exists()


@pytest.mark.parametrize("kind, listed", [("plain", ["LANES_DATABASE_URL"]), ("stand_in", []), (None, [])])
def test_service_build_lists_the_database_key_once_a_lane_can_read_it(tmp_path, kind, listed):
    """A listed key that is not saved stops every launch, and a stand-in is no address."""
    saved = [{"name": "LANES_DATABASE_URL", "kind": kind, "selected": True}] if kind else []
    run, _ = service_lane(tmp_path, "build", SAVED_KEYS=json.dumps(saved))
    assert run.returncode == 0, run.stderr
    access = tomllib.loads((tmp_path / "built.toml").read_text())["sandbox"]["access"]
    assert access["secrets"] == ["GITHUB", "ANTHROPIC_PROXY", *listed]


@pytest.mark.parametrize("command, old_se, sent", [("build", False, True), ("build", True, True), ("up", False, False)])
def test_service_build_saves_the_database_address_for_launches_from_the_page(tmp_path, command, old_se, sent):
    """The address is on no command line, and an se that cannot save it stops no build."""
    address = "postgresql://lanes_writer:s3cret@100.64.0.1/lanes"
    args = ["up", "x-2", "o/r"] if command == "up" else ["build"]
    run, calls = service_lane(tmp_path, *args, LANES_DATABASE_URL=address, OLD_SE="1" if old_se else "")
    assert run.returncode == 0, run.stderr
    assert ((tmp_path / "saved-key").exists() and (tmp_path / "saved-key").read_text() == f"{address}\n") == sent
    assert not any("s3cret" in c for c in calls) and "s3cret" not in run.stdout + run.stderr
    assert ("did not save LANES_DATABASE_URL" in run.stderr) == old_se


def test_service_build_stops_when_the_saved_keys_are_not_known(tmp_path):
    """Building on would give every lane of the image a database of its own."""
    run, calls = service_lane(tmp_path, "build", SAVED_KEYS="")
    assert run.returncode == 1 and "which keys are saved" in run.stderr
    assert not any(c.startswith("se sandbox build") for c in calls)


@pytest.mark.parametrize("state", ["", "ended", "failed", "saving", "stopping"])
def test_service_follow_brings_an_ended_lane_s_save_to_this_mac(tmp_path, state):
    """The service saves the lane. That save becomes a run here, and trace-to-skill is told of it, without waking or removing the lane."""
    (tmp_path / "save.tgz").write_bytes(copy_of(GOOD | {"lane-saved/workflow_id": WORKFLOW.encode()}))
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, state=state, SAVE_AFTER="1")
    assert run.returncode == 0, run.stderr
    assert sum("sandbox files" in c for c in calls) == 2  # not there the first time
    (kept,) = (tmp_path / "saved" / "x-2").iterdir()
    facts = json.loads((kept / "run.json").read_text())
    assert (kept / LOG).read_bytes() == b"log" and facts["vm"] == SANDBOX and facts["seats"][0]["seat"] == "agent1"
    assert sum(c.startswith("psql") and f"folder={kept}" in c for c in calls) == 1
    assert not any(c.startswith("ssh ") or " rm " in c for c in calls)
    assert [p.name for p in (tmp_path / "saved").iterdir()] == ["x-2"]
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "rest").read_text()), 0)  # the rest of the download, gigabytes of it, was stopped


def test_a_saved_service_lane_whose_row_was_not_written_gets_it_on_the_next_try(tmp_path):
    kept = tmp_path / "saved/x-2/2026-01-04-090653-d212c780"
    kept.mkdir(parents=True)
    (kept / "run.json").write_text(json.dumps({"lane": "x-2", "vm": SANDBOX}))
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, state="")
    assert run.returncode == 0 and "x-2 is saved already" in run.stdout, run.stderr
    assert sum(c.startswith("psql") and f"folder={kept}" in c for c in calls) == 1
    assert not any("sandbox files" in c for c in calls)


def test_waiting_for_a_service_save_ends_when_the_lane_runs_again(tmp_path):
    """A follower that went on waiting would keep the next ./lane board from starting one."""
    (tmp_path / "next").write_text(json.dumps([{"name": "x-2", "sandbox_id": SANDBOX, "state": "running"}]))
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, state="stopping")
    assert run.returncode == 0, run.stderr
    assert sum("sandbox files" in c for c in calls) == 1 and not any(c.startswith("ssh ") for c in calls)


DUMP = r"""
CREATE TABLE public.seats (
    team text NOT NULL,
    tab text NOT NULL,
    body jsonb NOT NULL,
    ord integer DEFAULT 0 NOT NULL
);
CREATE TABLE public.sessions (
    team text NOT NULL,
    seat text NOT NULL,
    session_id text NOT NULL,
    started timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE public.notes (
    team text NOT NULL,
    key text NOT NULL,
    value text
);
COPY public.seats (team, tab, body, ord) FROM stdin;
x	agent1	{"cli": "claude", "say": "a \\"b\\""}	1
\.
COPY public.sessions (team, seat, session_id, started) FROM stdin;
x	agent1	s1	2026-01-04 09:06:53.5+00
\.
COPY public.notes (team, key, value) FROM stdin;
x	status	two\nlines\tand a \\ slash
x	empty	\N
\.
COPY public.schema_version (n) FROM stdin;
7
\.
"""


def test_a_dump_gives_the_rows_a_lane_sends(tmp_path):
    """As to_jsonb prints them, so a row the Mac has already is left as it is."""
    (tmp_path / "board.sql").write_text(DUMP)
    run = subprocess.run([sys.executable, HERE / "sync/dump_rows.py", tmp_path / "board.sql"], capture_output=True, text=True, check=True)
    lines = [line.split("\t") for line in run.stdout.splitlines()]
    plain = [(table, key, json.loads(row.replace("\\\\", "\\"))) for table, key, row in lines]
    assert plain == [
        ("seats", "x/agent1", {"team": "x", "tab": "agent1", "body": {"cli": "claude", "say": 'a "b"'}, "ord": 1}),
        ("sessions", "x/agent1/s1", {"team": "x", "seat": "agent1", "session_id": "s1", "started": "2026-01-04T09:06:53.5+00:00"}),
        ("notes", "x/status", {"team": "x", "key": "status", "value": "two\nlines\tand a \\ slash"}),
        ("notes", "x/empty", {"team": "x", "key": "empty", "value": None}),
        ("end", "0", {}),
    ]


def test_a_service_lane_s_record_comes_from_its_save(tmp_path):
    """This Mac can have slept through its last rows, or never have followed it."""
    (tmp_path / "save.tgz").write_bytes(copy_of(GOOD | {"lane-saved/board.sql": DUMP.encode()}))
    run, _ = service_lane(tmp_path, "follow", "x-2", SANDBOX, state="")
    assert run.returncode == 0, run.stderr
    assert "sessions\tx/agent1/s1\t" in (tmp_path / "blocks").read_text()


def test_a_service_save_ahead_of_this_mac_s_record_is_kept_and_says_so(tmp_path):
    """A dump that cannot be read costs the record's last rows, never the traces."""
    (tmp_path / "save.tgz").write_bytes(copy_of(GOOD | {"lane-saved/counts": b"events|9\n"}))
    run, _ = service_lane(tmp_path, "follow", "x-2", SANDBOX, state="")
    assert run.returncode == 0, run.stderr
    (kept,) = (tmp_path / "saved" / "x-2").iterdir()
    assert "its record has 9 events, and this Mac 5" in (kept / "save.log").read_text()


def test_service_follow_leaves_a_stopped_sandbox_alone(tmp_path):
    """Following a stopped sandbox ends before SSH can wake it."""
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, state="stopped")
    assert run.returncode == 0, run.stderr
    assert calls == ["se sandbox ls --json"]


def test_service_follow_copies_changes_without_saving_on_done(tmp_path):
    """A finished team leaves the archive and deletion to the service."""
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX)
    assert run.returncode == 0, run.stderr
    assert calls[0] == "se sandbox ls --json"
    assert sum("sync/mac.sql" in call and "name=x-2" in call for call in calls) == 2
    assert "x-2/status" in (tmp_path / "blocks").read_text()
    assert [c.split()[-1] for c in calls if c.startswith("ssh ")] == ["stream"]
    assert not any(" rm " in c or c.startswith("sbx ") for c in calls)
    assert not (tmp_path / "saved").exists()


@pytest.mark.parametrize("result", [0, 1])
def test_service_rm_requests_saving_even_on_failure(tmp_path, result):
    """A rejected removal never falls through to the local save or discard prompt."""
    run, calls = service_lane(tmp_path, "rm", "x-2", answer="now\ny\n", REMOVE_STATUS=str(result))
    assert [c for c in calls if " rm " in c] == [f"se sandbox rm --force {SANDBOX}"]
    assert run.returncode == result
    assert not any(c.startswith(("ssh ", "sbx ", "psql ")) for c in calls)
    assert not (tmp_path / "saved").exists()


def test_stage_distinguishes_empty_from_unset_on_system_bash(tmp_path):
    """The system Bash on a Mac predates the -v test for variable presence."""
    build = HERE / "build"
    assert not re.search(r"\[\[\s*!?\s*-v\s", build.read_text())
    stage = tmp_path / "stage"
    result = subprocess.run(["/bin/bash", build, "stage", stage], text=True, capture_output=True, check=False,
                            env={"HOME": str(tmp_path), "PATH": os.environ["PATH"], "LANE_SETUP": ""} | NO_SLACK)
    assert result.returncode == 0, result.stderr
    assert (stage / "lane.env").read_text() == "[[ -n ${LANE_SETUP+x} ]] || export LANE_SETUP=''\n"


def test_service_up_converts_hours_and_uses_default_repo(tmp_path):
    """The launcher sends whole minutes even when the user sets hours."""
    run, calls = service_lane(tmp_path, "up", "x", LANE_TTL="8h", LANE_REPO="example/main")
    assert run.returncode == 0, run.stderr
    assert any(c.endswith("--name x --repo example/main --ttl 480m --json") for c in calls)


def test_service_up_does_not_connect_to_a_stopped_result(tmp_path):
    """A successful CLI exit can describe a sandbox that has already stopped."""
    run, calls = service_lane(tmp_path, "up", "x", "example/main", state="stopped")
    assert any(c.startswith("se sandbox create ") for c in calls)
    assert run.returncode != 0 and not any(c.startswith(("ssh ", "rex ", "se sandbox exec ")) for c in calls)


def test_service_ls_uses_the_service_list(tmp_path):
    """Listing service sandboxes retrieves their names and states from se."""
    run, calls = service_lane(tmp_path, "ls", state="stopped")
    assert run.returncode == 0 and calls == ["se sandbox ls --json"]
    assert "x-2" in run.stdout and "stopped" in run.stdout


def test_service_rtk_executes_inside_the_sandbox(tmp_path):
    """The rtk report runs through the service command."""
    run, calls = service_lane(tmp_path, "rtk", "x-2")
    assert run.returncode == 0 and f"se sandbox exec {SANDBOX} -- bash -lc lane-rtk" in calls


def test_service_sign_in_reaches_the_returned_sandbox(tmp_path):
    """The sign-in command sends the file without including its contents in argv."""
    (tmp_path / "local").mkdir()
    (tmp_path / "local/auth-user.json").write_text('{"cookies":[{"name":"example"}]}')
    run, calls = service_lane(tmp_path, "sign-in", "x-2", "auth-user")
    assert run.returncode == 0, run.stderr
    assert any(f"se sandbox exec {SANDBOX} -- " in c and 'cat > $HOME/' in c for c in calls)
    assert any("auth-user.json is in" in c for c in calls)
    assert not any("cookies" in c for c in calls)
    assert json.loads((tmp_path / "exec-input").read_text()) == {"cookies": [{"name": "example"}]}


def test_service_follow_does_not_connect_to_a_replacement(tmp_path):
    """The running row must still have the identity sync started with."""
    (tmp_path / "save.tgz").write_bytes(copy_of(GOOD))
    run, calls = service_lane(tmp_path, "follow", "x-2", "b212c780-3521-4ec3-890a-e203ed600081")
    assert run.returncode == 0 and not any(c.startswith("ssh ") for c in calls)


def test_service_rm_respects_cancellation(tmp_path):
    """Declining the existing prompt leaves the sandbox alone."""
    run, calls = service_lane(tmp_path, "rm", "x-2", answer="n\n")
    assert run.returncode != 0 and calls == ["se sandbox ls --json"]


@pytest.mark.parametrize("has,sent", [("", ["auth-owner", "auth-user"]), ("auth-owner", ["auth-user"]), ("auth-owner\nauth-user", [])])
def test_the_board_of_a_lane_its_site_started_sends_the_sign_ins_it_lacks(tmp_path, has, sent):
    (tmp_path / "local").mkdir()
    (tmp_path / "local/auth-owner.json").write_text('{"session": "s"}')
    (tmp_path / "local/sign-in").write_text('#!/bin/bash\n[[ $1 == auth-user ]] && echo "{}"\n')  # one of your own, with no file saved
    (tmp_path / "local/sign-in").chmod(0o755)
    run, calls = service_lane(tmp_path, "board", "x-2", SIGN_INS=has)
    assert run.returncode == 0, run.stderr
    assert [c.rsplit(" ", 1)[1] for c in calls if 'is in, for lane-browser" ' in c] == sent
    assert not sent or [c for c in calls if "send orchestrator" in c and c.endswith(f" {'.json, '.join(sent)}.json is in, for lane-browser")]


def test_service_sync_does_not_wake_a_stopped_lane(tmp_path):
    """An initial sync cannot use SSH to start a stopped sandbox."""
    run, calls = service_lane(tmp_path, "sync", "x-2", state="stopped")
    assert run.returncode != 0 and "could not copy" in run.stderr
    assert not any(c.startswith("ssh ") for c in calls)


def test_service_show_ignores_docker_placement(tmp_path):
    """A Mac's older Docker record cannot change the selected service."""
    (tmp_path / "lanes.csv").write_text("lane,rex,ssh,board,updated\nx-2,ssh://x-2.mac.lane-docker,,,\n")
    run, calls = service_lane(tmp_path, "show", "x-2", LANE_RUNTIME="docker", LANE_HOST="mac")
    assert run.returncode == 0, run.stderr
    assert f"rex hosts add x-2 ssh://{SANDBOX}.sandbox" in calls
    assert "lane-docker" not in (tmp_path / "lanes.csv").read_text()


@pytest.mark.parametrize("failure", ["STAGE_STATUS", "CREATE_STATUS"])
def test_service_up_propagates_failure_and_cleans_the_stage(tmp_path, failure):
    """An incomplete context must never become a paid launch."""
    run, calls = service_lane(tmp_path, "up", "x", "owner/repo", **{failure: "7"})
    assert run.returncode == 7
    assert not Path(calls[0].removeprefix("stage stage ")).exists()
    if failure == "STAGE_STATUS":
        assert len(calls) == 1
    else:
        assert len(service_calls(calls)) == 2 and service_calls(calls)[1].startswith("se sandbox create ")


def test_service_up_stages_the_roster_and_a_compound_duration(tmp_path):
    """Use the selected roster and parse decimal minutes even with a leading zero."""
    (tmp_path / "rosters").mkdir()
    shutil.copy(HERE / "rosters/b.json", tmp_path / "rosters/b.json")
    run, calls = service_lane(tmp_path, "up", "x", "owner/repo", LANE_ROSTER="b", LANE_TTL="1h08m")
    assert run.returncode == 0, run.stderr
    assert service_calls(calls)[1].endswith("--ttl 68m --json")
    assert (tmp_path / "roster").read_text() == "b"


def test_service_follow_rechecks_before_reconnecting(tmp_path):
    """After the stream disconnects, leave a stopped sandbox asleep."""
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, DISCONNECT="1")
    assert run.returncode == 0, run.stderr
    assert calls[0] == calls[-1] == "se sandbox ls --json"
    assert len([c for c in calls if c.startswith("ssh ")]) == 1
    assert "is stopped" in run.stdout


@pytest.mark.parametrize("state", ["running", "stopped"])
def test_service_wind_down_only_contacts_running_lanes(tmp_path, state):
    """Manual wind-down asks running seats before requesting service removal."""
    run, calls = service_lane(tmp_path, "rm", "x-2", state=state, answer="y\n")
    assert run.returncode == 0, run.stderr
    ssh = [c for c in calls if c.startswith("ssh ")]
    if state == "running":
        assert len(ssh) == 1 and f"{SANDBOX}.sandbox bash -s -- " in ssh[0]
        assert calls.index(ssh[0]) < calls.index(f"se sandbox rm --force {SANDBOX}")
    else:
        assert ssh == [] and f"se sandbox rm --force {SANDBOX}" in calls


def test_service_rm_leaves_a_replacement_alone(tmp_path):
    """A recycled name must not receive the old lane's removal request."""
    (tmp_path / "next").write_text(json.dumps([
        {"name": "x-2", "sandbox_id": "b212c780-3521-4ec3-890a-e203ed600081", "state": "running"}
    ]))
    run, calls = service_lane(tmp_path, "rm", "x-2", answer="now\n")
    assert run.returncode != 0
    assert calls == ["se sandbox ls --json", "se sandbox ls --json"]


@pytest.mark.parametrize("args", [("up", "x", "owner/repo"), ("build",), ("upload",), ("ls",)])
def test_service_unknown_cloud_never_dispatches(tmp_path, args):
    """A provider typo must leave both Docker and the sandbox service untouched."""
    run, calls = service_lane(tmp_path, *args, LANE_CLOUD="se1")
    assert calls == []
    assert run.returncode == 2 and "LANE_CLOUD" in run.stderr
    assert "docker" in run.stderr and "se" in run.stderr.split()


@pytest.mark.parametrize("given", [{}, {"LANE_CLOUD": "docker"}])
def test_up_without_a_setting_asks_for_the_longest_time_limit_docker_allows(tmp_path, given):
    did, run = up(tmp_path, "LANE_REPO=owner/mine\nLANE_IMAGE=img\n", given=given, se="exit 1")
    assert run.returncode == 0, run.stderr
    assert "create --name x -t img-20260101-000000 --static-mcp linear --ttl 23h50m --on-timeout stop" in did


SHARED = "22345678-1234-4234-8234-123456789abc"  # another person's workflow, of the same name as WORKFLOW
NAMED = 'LANE_WORKFLOW="Rex Agent Teams"\nLANE_WORKFLOW_URL=https://example.test/api/ge/\nLANE_WORKFLOW_KEY=workflow-secret\n'


def named_app(tmp, listed=None):
    """A curl that stands in for an app with two workflows of one name, of which the key opens one. It adds each address
    it is asked for to tmp/asked, and fails unless the key comes in on a pipe."""
    if listed is None:
        names = [(SHARED, "Rex Agent Teams"), (WORKFLOW, "Rex Agent Teams"), ("../../keys", "Odd")]
        listed = json.dumps([{"folder_id": i, "name": n} for i, n in names])
    (tmp / "listed").write_text(listed)
    return (f"echo \"${{*: -1}}\" >> {tmp}/asked; [[ $* != *workflow-secret* && $(cat) == 'Authorization: Bearer workflow-secret' ]] || exit 2; "
            f"case ${{*: -1}} in */trace-folders) cat {tmp}/listed ;; */{WORKFLOW}) ;; */{WORKFLOW}/end) echo ' 200' ;; "
            "*) echo 'curl: (22) The requested URL returned error: 403' >&2; exit 22 ;; esac")  # fmt: skip


def asked(tmp):
    return [a.removeprefix("https://example.test/api/ge/") for a in (tmp / "asked").read_text().splitlines()]


def test_up_gives_the_lane_the_id_of_the_workflow_its_key_opens_by_name(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\n" + NAMED, curl=named_app(tmp_path))
    assert run.returncode == 0, run.stderr
    assert f"export LANE_WORKFLOW_ID={WORKFLOW}\n" in did and "Rex Agent Teams" not in did
    assert asked(tmp_path) == ["trace-folders", f"workflows/{SHARED}", f"workflows/{WORKFLOW}"]
    assert "workflow-secret" not in did + run.stdout + run.stderr


def test_a_workflow_named_on_the_command_line_wins_over_env(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\n" + NAMED.replace("Rex Agent Teams", "Another"),
                  given={"LANE_WORKFLOW": "Rex Agent Teams"}, curl=named_app(tmp_path))  # fmt: skip
    assert run.returncode == 0 and f"export LANE_WORKFLOW_ID={WORKFLOW}\n" in did, run.stderr


def test_the_copying_that_up_starts_keeps_the_workflow_when_it_is_renamed(tmp_path):
    kept = tmp_path / "kept"
    _, run = up(tmp_path, "LANE_REPO=o/r\n" + NAMED, curl=named_app(tmp_path), pgrep="exit 1", nohup=f'echo "$LANE_WORKFLOW" > {kept}')
    assert run.returncode == 0, run.stderr
    for _ in range(100):  # up starts it in the background
        if kept.exists() and kept.read_text():
            break
        time.sleep(0.05)
    assert kept.read_text() == f"{WORKFLOW}\n"


def test_a_name_with_only_the_letters_of_an_id_is_looked_up(tmp_path):
    name = "abcdef-" * 5 + "a"  # as long as an id
    did, run = up(tmp_path, "LANE_REPO=o/r\n" + NAMED.replace("Rex Agent Teams", name),
                  curl=named_app(tmp_path, json.dumps([{"folder_id": WORKFLOW, "name": name}])))  # fmt: skip
    assert run.returncode == 0 and f"export LANE_WORKFLOW_ID={WORKFLOW}\n" in did, run.stderr


@pytest.mark.parametrize(("name", "listed"), [("Rex Agent Team", None), ("Odd", None), ("Rex Agent Teams", "<html>")],
                         ids=["misspelled", "an id that is no UUID", "not the app"])  # fmt: skip
def test_up_starts_the_lane_untraced_and_says_so_when_no_workflow_has_the_name(tmp_path, name, listed):
    did, run = up(tmp_path, "LANE_REPO=o/r\n" + NAMED.replace("Rex Agent Teams", name), curl=named_app(tmp_path, listed))
    assert run.returncode == 0 and "lane-start" in did
    assert "export LANE_WORKFLOW_ID" not in did and asked(tmp_path) == ["trace-folders"]
    assert f'no workflow named "{name}" opens with LANE_WORKFLOW_KEY' in run.stderr and "not be traced" in run.stderr


def test_a_name_is_looked_up_only_at_an_address_that_may_get_the_key(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\n" + NAMED.replace("https:", "http:"), curl=named_app(tmp_path))
    assert run.returncode == 0 and "export LANE_WORKFLOW_ID" not in did
    assert "LANE_WORKFLOW_URL in .env must be https://" in run.stderr and not (tmp_path / "asked").exists()


def test_up_passes_workflow_id_and_url_and_never_the_key(tmp_path):
    workflow_id = "12345678-1234-4234-8234-123456789abc"
    did, run = up(
        tmp_path,
        f"LANE_REPO=o/r\nLANE_WORKFLOW_ID={workflow_id}\nLANE_WORKFLOW_URL=https://example.test/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n",
    )
    assert run.returncode == 0, run.stderr
    assert f"export LANE_WORKFLOW_ID={workflow_id}\n" in did
    assert "export LANE_WORKFLOW_URL=https://example.test/api/ge\n" in did
    assert "workflow-secret" not in did


@pytest.mark.parametrize("dotenv", [
    "LANE_REPO=o/r\nLANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n",
    "LANE_REPO=o/r\nLANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\nLANE_WORKFLOW_URL=https://example.test/api/ge\n",
    "LANE_REPO=o/r\nLANE_WORKFLOW_KEY=workflow-secret\n",
    "LANE_REPO=o/r\nLANE_WORKFLOW_URL=https://example.test/api/ge\n",
    "LANE_REPO=o/r\nLANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\nLANE_WORKFLOW_KEY=workflow-secret\n",
    "LANE_REPO=o/r\nLANE_WORKFLOW_URL=https://example.test/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n",
    "LANE_REPO=o/r\nLANE_WORKFLOW=rex\n",
], ids=["id only", "no key", "key only", "url only", "no url", "no id", "name only"])
def test_up_refuses_half_workflow_settings_before_making_a_lane(tmp_path, dotenv):
    did, run = up(tmp_path, dotenv)
    assert run.returncode == 2 and "must all be set, or none" in run.stderr
    assert "create" not in did


@pytest.mark.parametrize("workflow", ["LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n", 'LANE_WORKFLOW="Rex Agent Teams"\n'],
                         ids=["id", "name"])  # fmt: skip
def test_secrets_puts_the_workflow_key_on_stdin_for_its_host(tmp_path, workflow):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(
        workflow +
        "LANE_WORKFLOW_URL=https://example.test/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n"
    )
    args_log, stdin_log = tmp_path / "args", tmp_path / "stdin"
    env = fake(tmp_path, gh="echo github-token",
               sbx=f'printf "%s\\n" "$*" >> {args_log}; cat >> {stdin_log}; echo "-" >> {stdin_log}')  # fmt: skip
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    calls = args_log.read_text().splitlines()
    assert any(c == "--cloud secret set-custom --env LANE_WORKFLOW_KEY --host example.test --value-stdin" for c in calls)
    assert "workflow-secret" not in args_log.read_text()
    assert "workflow-secret" in stdin_log.read_text()


@pytest.mark.parametrize("dotenv", [
    "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\nLANE_WORKFLOW_URL=https://example.test/api/ge\n",
    "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\nLANE_WORKFLOW_KEY=workflow-secret\n",
    "LANE_WORKFLOW_URL=https://example.test/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n",
    "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n",
    "LANE_WORKFLOW_URL=https://example.test/api/ge\n",
    "LANE_WORKFLOW_KEY=workflow-secret\n",
    "LANE_WORKFLOW=rex\n",
], ids=["no key", "no url", "no id", "id only", "url only", "key only", "name only"])
def test_secrets_refuses_incomplete_workflow_settings_before_putting_the_key(tmp_path, dotenv):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(dotenv)
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}')
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 1 and "must all be set, or none" in run.stderr
    assert not args_log.exists()


def test_secrets_ignores_workflow_settings_in_the_environment(tmp_path):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text("")
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}') | {
        "LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc",
        "LANE_WORKFLOW_URL": "https://stale.test/api/ge", "LANE_WORKFLOW_KEY": "stale-key",
    }
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "LANE_WORKFLOW_KEY" not in args_log.read_text()


def test_secrets_needs_a_host_in_the_workflow_url(tmp_path):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(
        "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n"
        "LANE_WORKFLOW_URL=https:///api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n"
    )
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}')
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 1
    assert "needs LANE_WORKFLOW_URL to know its host; the address must look like https://host/api/ge" in run.stderr
    assert not args_log.exists() and "workflow-secret" not in run.stdout + run.stderr


def test_secrets_gets_the_workflow_host_from_a_url_with_a_port(tmp_path):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(
        "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n"
        "LANE_WORKFLOW_URL=https://example.test:8443/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n"
    )
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}')
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "--cloud secret set-custom --env LANE_WORKFLOW_KEY --host example.test --value-stdin" in args_log.read_text().splitlines()


def test_secrets_refuses_a_workflow_url_with_userinfo(tmp_path):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(
        "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n"
        "LANE_WORKFLOW_URL=https://user:pass@example.test:8443/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n"
    )
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}')
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 1
    assert "needs LANE_WORKFLOW_URL to know its host; the address must look like https://host/api/ge" in run.stderr
    assert not args_log.exists()
    assert all(s not in run.stdout + run.stderr for s in ("workflow-secret", "user", "pass"))


@pytest.mark.parametrize(("address", "host"), [
    ("http://example.test/api/ge", None), ("http://localhost.example.test/api/ge", None),
    ("http://localhost:8001/api/ge", "localhost"), ("http://127.0.0.1:8001/api/ge", "127.0.0.1"),
])
def test_secrets_takes_a_plain_http_workflow_url_only_on_this_machine(tmp_path, address, host):
    """se refuses the first two as well, so a lane with one would not be traced."""
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(TRACING.replace("https://example.test/api/ge/", address))
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}')
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    if host:
        assert run.returncode == 0, run.stderr
        assert args_log.read_text().splitlines()[-1] == f"--cloud secret set-custom --env LANE_WORKFLOW_KEY --host {host} --value-stdin"
    else:
        assert run.returncode == 1 and "the address must look like https://host/api/ge" in run.stderr
        assert not args_log.exists() and "workflow-secret" not in run.stdout + run.stderr


def test_local_secrets_sources_the_workflow_file_and_ignores_exported_settings(tmp_path):
    lane_in(tmp_path)
    _, recipe, _, workflow, *_ = (HERE / "docs/starting.md").read_text().split("### App keys")[1].split("```")
    (tmp_path / "local").mkdir()
    local = tmp_path / "local/secrets"
    local.write_text("#!/usr/bin/env bash\nset -euo pipefail" + recipe.split("put GitHub")[0] + workflow)
    local.chmod(0o755)
    args_log, stdin_log = tmp_path / "args", tmp_path / "stdin"
    env = fake(tmp_path,
               sbx=f'printf "%s\\n" "$*" >> {args_log}; cat >> {stdin_log}; echo "-" >> {stdin_log}')  # fmt: skip
    for dotenv, stale in [
        ("LANE_WORKFLOW_URL=https://example.test/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n",
         {"LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc"}),
        ("LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\nLANE_WORKFLOW_KEY=workflow-secret\n",
         {"LANE_WORKFLOW_URL": "https://example.test/api/ge"}),
        ("LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\nLANE_WORKFLOW_URL=https://example.test/api/ge\n",
         {"LANE_WORKFLOW_KEY": "stale-secret"}),
    ]:
        (tmp_path / ".env").write_text(dotenv)
        for f in (args_log, stdin_log):
            if f.exists():
                f.unlink()
        run = subprocess.run([local, "--cloud"], env=env | stale, capture_output=True, text=True)
        assert run.returncode == 1 and "must all be set, or none" in run.stderr
        assert not args_log.exists()
    (tmp_path / ".env").write_text(
        "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n"
        "LANE_WORKFLOW_URL=https://example.test/api/ge   # comment\nLANE_WORKFLOW_KEY=workflow-secret   # comment\n"
    )
    for f in (args_log, stdin_log):
        if f.exists():
            f.unlink()
    run = subprocess.run([local, "--cloud"], env=env | {
        "LANE_WORKFLOW_ID": "stale-id", "LANE_WORKFLOW_URL": "https://stale.test/api/ge", "LANE_WORKFLOW_KEY": "stale-key",
    }, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "--cloud secret set-custom --env LANE_WORKFLOW_KEY --host example.test --value-stdin" in args_log.read_text().splitlines()
    assert "workflow-secret" in stdin_log.read_text()
    assert "stale-key" not in stdin_log.read_text() and "stale.test" not in args_log.read_text()


def test_secrets_puts_the_workflow_key_after_the_other_secrets_even_when_sbx_refuses_it(tmp_path):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(
        "ANTHROPIC_API_KEY=anthropic-secret\nOPENAI_API_KEY=openai-secret\nDEEPSEEK_API_KEY=deepseek-secret\nLANE_SLACK_TOKEN=xoxb-secret\n"
        "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n"
        "LANE_WORKFLOW_URL=https://example.test/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n"
    )
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token",
               sbx=f'printf "%s\\n" "$*" >> {args_log}; cat >/dev/null; [[ $* != *LANE_WORKFLOW_KEY* ]]')  # fmt: skip
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 1
    assert args_log.read_text().splitlines() == [
        "--cloud secret set --force github",
        "--cloud secret set --force anthropic",
        "--cloud secret set --force openai",
        "--cloud secret set-custom --env DEEPSEEK_API_KEY --host api.deepseek.com --value-stdin",
        "--cloud secret set-custom --env TEAM_SLACK_TOKEN --host slack.com --value-stdin",
        "--cloud secret set-custom --env LANE_WORKFLOW_KEY --host example.test --value-stdin",
    ]


def test_secrets_refuses_a_workflow_url_with_an_ipv6_host(tmp_path):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path / "secrets")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".env").write_text(
        "LANE_WORKFLOW_ID=12345678-1234-4234-8234-123456789abc\n"
        "LANE_WORKFLOW_URL=https://[2001:db8::1]:8443/api/ge\nLANE_WORKFLOW_KEY=workflow-secret\n"
    )
    args_log = tmp_path / "args"
    env = fake(tmp_path, gh="echo github-token", sbx=f'cat >/dev/null; printf "%s\\n" "$*" >> {args_log}')
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 1
    assert "needs LANE_WORKFLOW_URL to know its host; the address must look like https://host/api/ge" in run.stderr
    assert not args_log.exists() and "workflow-secret" not in run.stdout + run.stderr


PROXY = "LANE_REPO=o/r\nLANE_PROXY=https://Box.example.ts.net:8317/\nLANE_PROXY_KEY=client\n"


# A host the lane may reach, played by this folder: what ./lane runs there runs here, with HOME the test's folder.
HOST = 'if [[ $1 == -G ]]; then printf "hostname build.example.ts.net\\nuser dev\\nport 2222\\n"; else bash -c "${@: -1}"; fi'


def test_a_lane_gets_a_key_of_its_own_on_each_host_it_may_reach(tmp_path):
    (tmp_path / ".ssh").mkdir()
    keys = tmp_path / ".ssh" / "authorized_keys"
    keys.write_text("ssh-ed25519 AAAA mine")  # no last newline: the lane's key still goes on a line of its own
    did, run = up(tmp_path, "LANE_REPO=o/r\nLANE_SSH_HOSTS=build\n", ssh=HOST, sent="lane-key")
    assert run.returncode == 0, run.stderr
    mine, lane = keys.read_text().splitlines()
    assert mine == "ssh-ed25519 AAAA mine" and lane.endswith(" rex-lane-sbx_1")
    until, lane = lane.split(" ", 1)  # the host stops taking it by itself, past Docker's 24 hours
    left = datetime.strptime(until, 'expiry-time="%Y%m%d%H%M%SZ"').replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)
    assert timedelta(hours=24) < left <= timedelta(hours=25)
    with tarfile.open(tmp_path / "sent") as tar:
        got = {m.name: tar.extractfile(m).read().decode() for m in tar if m.isfile()}
    assert got["hosts"] == "build\n"
    assert "Host build\n  HostName build.example.ts.net\n  User dev\n  Port 2222\n  IdentityFile ~/.ssh/lane-key\n" in got["config"]
    assert "ProxyCommand" not in got["config"]  # a lane off Tailscale goes to its hosts directly
    (tmp_path / "held").write_text(got["key"])
    (tmp_path / "held").chmod(0o600)
    held = subprocess.run(["ssh-keygen", "-y", "-f", tmp_path / "held"], capture_output=True, text=True, check=True).stdout
    assert held.split()[:2] == lane.split()[:2]  # the lane holds the key the host lets in
    assert did.index("lane-key") < did.index("lane-start")


def test_a_lane_on_tailscale_reaches_its_hosts_through_tailscale(tmp_path):
    (tmp_path / ".ssh").mkdir()
    did, run = up(tmp_path, PROXY + "LANE_TAILSCALE_KEY=k\nLANE_SSH_HOSTS=build\n", ssh=HOST, sent="lane-key")
    assert run.returncode == 0, run.stderr
    with tarfile.open(tmp_path / "sent") as tar:
        config = tar.extractfile("config").read().decode()
    # Tailscale has no network device in a lane: its SOCKS5 port is the way in, for its machines and the rest alike.
    assert "  ProxyCommand socat - SOCKS5-CONNECT:localhost:1055:%h:%p\n" in config


def test_deleting_a_lane_takes_its_key_off_each_host_and_no_other(tmp_path):
    (tmp_path / ".ssh").mkdir()
    keys = tmp_path / ".ssh" / "authorized_keys"
    keys.write_text("ssh-ed25519 AAAA mine\nssh-ed25519 BBBB rex-lane-sbx_1\nssh-ed25519 CCCC rex-lane-sbx_12\n")
    ssh = f'case "$*" in *"bash -s") cat {tmp_path}/tgz ;; *authorized_keys*) bash -c "${{@: -1}}"; exit ;; esac; cat >/dev/null'
    deleted, run = end(tmp_path, copy_of(GOOD), lane_env={"LANE_SSH_HOSTS": "build"}, ssh=ssh)
    assert deleted == ["--cloud rm x --force"], run.stderr
    assert keys.read_text() == "ssh-ed25519 AAAA mine\nssh-ed25519 CCCC rex-lane-sbx_12\n"


def test_tailscale_starts_again_whenever_it_stops_and_rejoins_with_no_key(tmp_path):
    starts = tmp_path / "starts"
    # The third start ends the loop, as nothing else would.
    env = fake(tmp_path, tailscaled=f'echo "$*" >> {starts}; (( $(wc -l < {starts}) < 3 )) || kill $PPID; exit 2', sleep="")
    subprocess.run([HERE / "bin/lane-tailscaled"], env=env, capture_output=True, text=True, timeout=5)
    started = starts.read_text().splitlines()
    assert len(started) == 3
    # A state in memory is lost with the daemon, and the lane would need its key again.
    assert all("--state=/run/tailscale/" in s and "mem:" not in s for s in started)
    # Sandboxes give root no network device, so the lane reaches the network through Tailscale's own SOCKS5 port.
    assert all("--tun=userspace-networking" in s and "--socks5-server=localhost:1055" in s for s in started)


def test_the_relay_carries_the_proxy_port_through_tailscale_and_starts_again_when_it_stops(tmp_path):
    calls = tmp_path / "calls"
    env = fake(tmp_path, socat=f'echo "$*" >> {calls}; (( $(wc -l < {calls}) < 2 )) || kill $PPID; exit 1', sleep="")
    subprocess.run([HERE / "bin/lane-relay", "100.64.0.9", "8317"], env=env, capture_output=True, text=True, timeout=5)
    assert calls.read_text().splitlines() == ["TCP-LISTEN:8317,bind=127.0.0.1,fork,reuseaddr SOCKS5-CONNECT:localhost:1055:100.64.0.9:8317"] * 2


def test_a_lane_calls_your_proxy_by_its_name_on_the_lane_itself(tmp_path):
    relay = tmp_path / "relay"
    root = tmp_path / "root"
    root.mkdir()
    peers = '{"Peer": {"a": {"DNSName": "box.example.ts.net.", "TailscaleIPs": ["100.64.0.9"]}}}'
    env = fake(
        tmp_path,
        # The lane's own root paths, put under tmp
        sudo=f'set -- "${{@//\\/run\\/tailscale/{root}}}"; set -- "${{@//\\/etc\\/hosts/{root}/hosts}}"; exec "${{@//\\/tmp\\/tailscaled.log/{root}/tailscaled.log}}"',
        mktemp=f': > {tmp_path}/key; echo {tmp_path}/key',
        tailscale=f"[[ $1 != status ]] || echo '{peers}'",
        **{"lane-tailscaled": "", "lane-relay": f'echo "$*" > {relay}'},
    )
    run = subprocess.run([HERE / "bin/lane-join", "x", "box.example.ts.net", "8317"], input="tskey", env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert (root / "hosts").read_text() == "127.0.0.1 box.example.ts.net\n"
    for _ in range(50):
        if relay.exists():
            break
        time.sleep(0.05)
    assert relay.read_text() == "100.64.0.9 8317\n"


def test_tailscale_starts_where_the_sandbox_refuses_to_shield_it_from_the_memory_killer(tmp_path):
    started = tmp_path / "started"
    root = tmp_path / "root"
    root.mkdir()
    env = fake(
        tmp_path,
        # The lane's own root paths, put under tmp
        sudo=f'set -- "${{@//\\/run\\/tailscale/{root}}}"; exec "${{@//\\/tmp\\/tailscaled.log/{root}/tailscaled.log}}"',
        mktemp=f': > {tmp_path}/key; echo {tmp_path}/key',
        choom='echo "choom: failed to set score adjust value: Permission denied" >&2; exit 1',
        tailscale="",
        **{"lane-tailscaled": f": > {started}"},
    )
    run = subprocess.run([HERE / "bin/lane-join", "x", "100.64.0.1", "8317"], input="tskey", env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    for _ in range(50):
        if started.exists():
            break
        time.sleep(0.05)
    assert started.exists()


@pytest.mark.parametrize(
    "proxy, port",
    [(PROXY, "8317"), (PROXY.replace(":8317/", ""), "443"), (PROXY.replace("https://", "http://").replace(":8317/", ""), "80")],
    ids=["its own port", "https's", "http's"],
)
def test_a_lane_joins_the_network_of_your_own_proxy(tmp_path, proxy, port):
    did, run = up(tmp_path, proxy + "LANE_TAILSCALE_KEY=tskey-auth-x\n")
    assert run.returncode == 0, run.stderr
    (join,) = [c for c in did.split("\n> ") if "lane-join" in c]
    (start,) = [c for c in did.split("\n> ") if "lane-start" in c]
    assert join.endswith(f" x box.example.ts.net {port}\ntskey-auth-x")
    assert "export LANE_PROXY_KEY=client\n" in start and "export LANE_PROXY=http" in start
    assert "tskey" not in start and "stand-in" not in start  # the proxy answers every agent: no logins go in
    assert did.index("lane-join") < did.index("lane-start")


@pytest.mark.parametrize(
    "dotenv",
    [PROXY, PROXY.replace(".example.ts.net", "") + "LANE_TAILSCALE_KEY=tskey-auth-x\n"],
    ids=["half its settings", "a short name, which no lane could find"],
)
def test_a_proxy_that_cannot_work_starts_no_lane(tmp_path, dotenv):
    did, run = up(tmp_path, dotenv)
    assert run.returncode == 2
    assert "create" not in did


def test_every_agent_in_a_lane_is_sent_to_your_own_proxy(tmp_path):
    env = fake(tmp_path, sudo=f'echo "$*" > {tmp_path}/sudo; cat > {tmp_path}/etc-codex')
    agy = tmp_path / ".gemini/antigravity-cli/settings.json"
    agy.parent.mkdir(parents=True)
    agy.write_text('{"colorScheme": "dark"}')
    (tmp_path / ".grok").mkdir()
    old = '[network]\nhttp_compatibility = "http1.1"\n\n[model."grok-4.7-medium"]\nmodel = "old"\n\n[ui]\nscroll_speed = 50\n'
    (tmp_path / ".grok/config.toml").write_text(old)
    roster = HERE.parent / "lineups/mac-roster.json"
    proxy = {"LANE_PROXY": "https://box.example.ts.net:8317", "LANE_PROXY_KEY": "client"}
    run = subprocess.run([HERE / "bin/lane-proxy", roster], env=env | proxy, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr

    shell = (tmp_path / ".lane-env").read_text()
    for v in ("LANE_PROXY_KEY", "ANTHROPIC_AUTH_TOKEN", "DEEPSEEK_API_KEY", "GEMINI_API_KEY"):
        assert f"export {v}=client\n" in shell
    assert "export GOOGLE_GEMINI_BASE_URL=https://box.example.ts.net:8317\n" in shell
    assert "export DEEPSEEK_BASE_URL=https://box.example.ts.net:8317/v1\n" in shell
    assert (tmp_path / "sudo").read_text() == "tee /etc/codex/config.toml\n"
    codex = (tmp_path / "etc-codex").read_text()
    codex_cfg = tomllib.loads(codex)
    assert codex_cfg["approval_policy"] == "never"
    assert codex_cfg["sandbox_mode"] == "danger-full-access"
    assert codex_cfg["model_provider"] == "lane"
    assert codex_cfg["model_providers"]["lane"]["base_url"] == "https://box.example.ts.net:8317/v1"
    assert codex_cfg["model_providers"]["lane"]["env_key"] == "LANE_PROXY_KEY"
    assert json.loads(agy.read_text()) == {"colorScheme": "dark", "modelProvider": "gemini"}
    grok = (tmp_path / ".grok/config.toml").read_text()
    assert grok.startswith("[network]\n") and "[ui]\nscroll_speed = 50\n" in grok
    assert grok.count('[model."grok-4.7-medium"]') == 1 and '"old"' not in grok
    assert '[model."grok-4.7-medium"]\nmodel = "grok-4.7"\nbase_url = "https://box.example.ts.net:8317/v1"\n' in grok
    # its own catalog's larger window and family, which a name the catalog lacks would not get
    for e in ("low", "medium", "high", "xhigh"):
        assert f'reasoning_effort = "{e}"\ncontext_window = 500000\nmodel_family = "xai"\n' in grok
    before, after = json.loads(roster.read_text()), json.loads((tmp_path / ".lane-roster.json").read_text())
    for was, now in zip(before["seats"], after["seats"], strict=True):
        moved = "gemini-api://{model}" if was["cli"] == "agy" else "{model}"
        assert now == was | {"command": was["command"].replace("{model}", moved)}
    assert any(s["cli"] == "agy" for s in after["seats"])


def test_etc_codex_config_disables_sandbox_for_headless_reviews():
    codex_cfg = tomllib.loads((HERE / "etc/codex/config.toml").read_text())
    assert codex_cfg["approval_policy"] == "never"
    assert codex_cfg["sandbox_mode"] == "danger-full-access"
    assert codex_cfg["model_provider"] == "lane"


@pytest.mark.parametrize(
    ("keys", "left"),
    [
        (
            (
                "DEEPSEEK_API_KEY api.deepseek.com\nANTHROPIC_API_KEY api.anthropic.com\n"
                "CLAUDE_CODE_OAUTH_TOKEN \nGEMINI_API_KEY generativelanguage.googleapis.com\n"
                "GEMINI_API_KEY_OLD example.com\nSTRIPE_SECRET_KEY api.stripe.com\n"
            ),
            "GEMINI_API_KEY_OLD example.com\nSTRIPE_SECRET_KEY api.stripe.com\n",
        ),
        ("DEEPSEEK_API_KEY api.deepseek.com\n", ""),
        (None, None),
    ],
    ids=["drops-the-names-it-replaces", "every-line-dropped", "no-list-yet"],
)
def test_lane_proxy_takes_the_names_it_replaces_out_of_docker_s_key_list(tmp_path, keys, left):
    env = fake(tmp_path, sudo="cat > /dev/null")
    (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
    (tmp_path / ".gemini/antigravity-cli/settings.json").write_text("{}")
    (tmp_path / ".grok").mkdir()
    (tmp_path / ".grok/config.toml").write_text("")
    if keys is not None:
        (tmp_path / ".lane-keys").write_text(keys)
        (tmp_path / ".lane-keys").chmod(0o600)
    env |= {"LANE_PROXY": "https://box.example.ts.net:8317", "LANE_PROXY_KEY": "client"}
    run = subprocess.run([HERE / "bin/lane-proxy", HERE.parent / "lineups/mac-roster.json"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    if keys is None:
        assert not (tmp_path / ".lane-keys").exists()
    else:
        assert (tmp_path / ".lane-keys").read_text() == left
        assert (tmp_path / ".lane-keys").stat().st_mode & 0o777 == 0o600


def test_without_a_proxy_docker_s_key_list_is_left_as_it_is(tmp_path):
    """Without LANE_PROXY, lane-roster never runs lane-proxy, so a trim moved outside that branch turns this red."""
    env = fake(tmp_path)
    env |= {"PATH": f"{env['PATH']}:{HERE / 'bin'}"}
    keys = "DEEPSEEK_API_KEY api.deepseek.com\nSTRIPE_SECRET_KEY api.stripe.com\n"
    (tmp_path / ".lane-keys").write_text(keys)
    run = subprocess.run([HERE / "bin/lane-roster", HERE.parent / "lineups/mac-roster.json"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert (tmp_path / ".lane-keys").read_text() == keys


def stream_sh(tmp, psql):
    """Run sync/stream.sh as follow sends it (have 7), with this psql, until its 20th wait; return what it printed and how it ended."""
    lane_in(tmp)
    env = fake(tmp, psql=f"cat >> {tmp}/asked; {psql}", sleep=f"echo >> {tmp}/waits; (($(wc -l < {tmp}/waits) < 20)) || kill $PPID")
    script = "have=7\nsql='select 1'\n" + (tmp / "sync" / "stream.sh").read_text()
    run = subprocess.run(["bash", "-s", "stream"], input=script, env=env, capture_output=True, text=True, timeout=10)
    return run.stdout, run.returncode


def test_the_lane_sends_a_change_once_then_only_says_it_is_there(tmp_path):
    out, code = stream_sh(tmp_path, "printf 'messages\\t1\\t{}\\nend\\t9\\t{}\\n'")
    assert out == "messages\t1\t{}\nend\t9\t{}\n\n"  # the block, then after 15 quiet waits an empty line
    assert code == -15  # it runs until the Mac goes away
    asked = (tmp_path / "asked").read_text()
    assert asked.startswith("\\set have '7'\nselect 1")
    assert asked.count("\\set have '9'") == 19  # each copy goes on from the last one's end


def test_the_lane_sends_nothing_while_nothing_is_new(tmp_path):
    out, _ = stream_sh(tmp_path, "printf 'end\\t9\\t{}\\n'")
    assert out == "\n"


@pytest.mark.parametrize("psql", ["exit 1", "printf 'messages\\t1\\t{}\\n'"], ids=["no copy", "a copy with no end"])
def test_the_lane_ends_the_stream_when_its_copy_fails(tmp_path, psql):
    out, code = stream_sh(tmp_path, psql)
    assert (out, code) == ("", 1)
    assert not (tmp_path / "waits").exists()


def test_follow_reads_the_lane_through_a_pipe_only_its_user_can_open(tmp_path):
    lane_in(tmp_path)
    (tmp_path / "t").mkdir()
    (tmp_path / "mode.py").write_text(f"import os, stat\nopen({str(tmp_path / 'mode')!r}, 'w').write(stat.filemode(os.fstat(1).st_mode))\n")
    env = fake(
        tmp_path,
        sbx=f"""printf x >> {tmp_path}/calls; c=$(<{tmp_path}/calls); ((${{#c}} > 1)) && echo '[]' || echo '[{{"id": "sbx_1", "status": "running"}}]'""",
        ssh=f'cat >/dev/null; [[ $* != *"bash -s stream" ]] || python3 {tmp_path}/mode.py',
        psql='q=$(cat); [[ $q != *"max(seen)"* ]] || echo 0; true', osascript="", sleep="", pkill="",
    )  # fmt: skip
    env["TMPDIR"] = str(tmp_path / "t")
    subprocess.run([tmp_path / "lane", "follow", "x", "sbx_1"], check=True, env=env, capture_output=True, timeout=30)
    assert (tmp_path / "mode").read_text() == "prw-------"
    assert not list((tmp_path / "t").iterdir())


ROW = "{0},ssh://{1}@sbx_cloud,ssh {1}@sbx_cloud,http://127.0.0.1:1/,t\n"


def test_lanes_started_at_once_each_keep_a_row(tmp_path):
    lane_in(tmp_path)
    names = [f"l{i}" for i in range(3)]
    listed = json.dumps([{"name": n, "id": f"sbx_{n}"} for n in names])
    env = fake(tmp_path, sbx=f"echo '{listed}'", rex="")
    shows = [subprocess.Popen([tmp_path / "lane", "show", n], env=env, stdout=subprocess.DEVNULL) for n in names]
    assert all(p.wait() == 0 for p in shows)
    rows = (tmp_path / "lanes.csv").read_text().splitlines()[1:]
    assert (tmp_path / "lanes.csv.lock").is_file()
    assert sorted(r.split(",")[:2] for r in rows) == sorted([n, f"ssh://sbx_{n}@sbx_cloud"] for n in names)


@pytest.mark.parametrize(("vm", "kept"), [("sbx_1", []), ("sbx_2", ["x"])], ids=["its own row", "a newer lane's row"])
def test_deleting_a_lane_removes_only_its_own_row(tmp_path, vm, kept):
    (tmp_path / "lanes.csv").write_text("lane,rex,ssh,board,updated\n" + ROW.format("x", vm) + ROW.format("y", "sbx_9"))
    deleted, run = end(tmp_path, copy_of(GOOD))
    assert deleted == ["--cloud rm x --force"], run.stderr
    rows = (tmp_path / "lanes.csv").read_text().splitlines()[1:]
    assert [r.split(",")[0] for r in rows] == [*kept, "y"]


def test_a_lane_deleted_while_it_is_shown_keeps_no_row(tmp_path):
    lane_in(tmp_path)
    calls = tmp_path / "calls"
    env = fake(  # the second look finds another VM by that name: the first was deleted in between
        tmp_path,
        sbx=f'echo >> {calls}; n=$(wc -l < {calls}); echo "[{{\\"name\\": \\"x\\", \\"id\\": \\"sbx_$n\\"}}]"',
        rex="",
    )  # fmt: skip
    subprocess.run([tmp_path / "lane", "show", "x"], check=True, env=env, capture_output=True)
    listed = tmp_path / "lanes.csv"
    assert not listed.exists() or listed.read_text().splitlines()[1:] == []


def test_a_list_in_a_missing_folder_fails_at_once(tmp_path):
    lane_in(tmp_path)
    env = fake(tmp_path, sbx='echo \'[{"name": "x", "id": "sbx_1"}]\'', rex="")
    env["LANE_LIST"] = str(tmp_path / "missing" / "lanes.csv")
    run = subprocess.run([tmp_path / "lane", "show", "x"], env=env, capture_output=True, text=True, timeout=10)
    assert run.returncode == 0  # the lane goes on starting
    assert "is not a folder this can write to" in run.stderr


def test_a_row_is_not_dropped_when_docker_does_not_answer(tmp_path):
    lane_in(tmp_path)
    calls = tmp_path / "calls"
    env = fake(  # Docker answers show's lookup, then fails
        tmp_path,
        sbx=f'echo >> {calls}; (( $(wc -l < {calls}) == 1 )) || exit 1; echo \'[{{"name": "x", "id": "sbx_1"}}]\'',
        rex="",
    )  # fmt: skip
    run = subprocess.run([tmp_path / "lane", "show", "x"], env=env, capture_output=True, text=True, timeout=10)
    assert "Docker did not say which VM x is" in run.stderr


@pytest.mark.parametrize("name", ["my board", "my.board", "my_board"])
def test_a_lane_is_named_after_its_board(tmp_path, name):
    lane_in(tmp_path)
    run = subprocess.run([tmp_path / "lane", "up", name], check=False, env=fake(tmp_path, sbx=f"echo \"$*\" >> {tmp_path}/sbx"),
                         capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 2 and "name a lane after its board" in run.stderr
    assert not (tmp_path / "sbx").exists()  # no lane, no credits


def test_the_boards_history_goes_in_before_the_team_starts(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    (carry,) = [c for c in did.split("\n> ") if ".lane-carry" in c]
    assert carry.startswith("--cloud exec -i x bash -lc umask 077; cat > ~/.lane-carry")
    assert did.index(".lane-carry") < did.index("lane-start")


def saves(tmp, **runs):
    """Saved runs in tmp/saved, each with the unpushed work given: <lane>__<run folder>={file under unpushed/: text}."""
    for name, files in runs.items():
        run = tmp / "saved" / name.replace("__", "/")
        (run / "lane-saved").mkdir(parents=True)
        for path, text in files.items():
            (run / "lane-saved/unpushed" / path).parent.mkdir(parents=True, exist_ok=True)
            (run / "lane-saved/unpushed" / path).write_text(text)


def test_the_newest_saves_unpushed_work_goes_in_before_the_team_starts(tmp_path):
    saves(tmp_path, **{
        "x__2026-01-05-090653-aaaaaaaa": {"project/commits.bundle": "old"},
        "x__2026-01-06-080000-bbbbbbbb": {"project/commits.bundle": "new", "project/workspace/wt.patch": "p"},
        "x__incomplete-sbx_9": {"project/commits.bundle": "cut short"},
        "y__2026-02-01-000000-cccccccc": {"project/commits.bundle": "another lane's"},
    })  # fmt: skip
    did, run = up(tmp_path, "LANE_REPO=o/r\n", sent=".lane-unpushed")
    assert run.returncode == 0, run.stderr
    with tarfile.open(tmp_path / "sent") as tar:
        got = {m.name.removeprefix("./"): tar.extractfile(m).read().decode() for m in tar if m.isfile()}
    assert got == {"project/commits.bundle": "new", "project/workspace/wt.patch": "p"}
    (sends,) = [c for c in did.split("\n> ") if ".lane-unpushed" in c]
    assert did.index(".lane-unpushed") < did.index("lane-start")
    # What the lane runs on that input, run here: the same files, readable by its own user alone.
    home = tmp_path / "home"
    home.mkdir()
    command = sends.partition("bash -lc ")[2].strip()
    with (tmp_path / "sent").open("rb") as tar:
        subprocess.run(["bash", "-c", command], stdin=tar, check=True, env={"PATH": os.environ["PATH"], "HOME": str(home)})
    bundle = home / ".lane-unpushed/project/commits.bundle"
    assert bundle.read_text() == "new" and bundle.stat().st_mode & 0o077 == 0
    assert "Unpushed work of 2026-01-06-080000-bbbbbbbb is in the lane's $HOME/.lane-unpushed\n" in run.stdout


@pytest.mark.parametrize("runs", [
    {},
    {"x__incomplete-sbx_9": {"project/commits.bundle": "b"}, "y__2026-02-01-000000-cccccccc": {"project/commits.bundle": "b"}},
    {"x__2026-01-05-090653-aaaaaaaa": {"project/commits.bundle": "old"}, "x__2026-01-06-080000-bbbbbbbb": {}},
], ids=["nothing saved", "no saved run of this lane", "nothing unpushed in the newest"])  # fmt: skip
def test_with_no_unpushed_work_in_the_newest_save_up_sends_none(tmp_path, runs):
    saves(tmp_path, **runs)
    did, run = up(tmp_path, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    assert "lane-start" in did and ".lane-unpushed" not in did
    assert "npushed work" not in run.stdout + run.stderr


def test_a_lane_starts_when_its_unpushed_work_cannot_be_sent(tmp_path):
    saves(tmp_path, **{"x__2026-01-05-090653-aaaaaaaa": {"project/commits.bundle": "b"}})
    did, run = up(tmp_path, "LANE_REPO=o/r\n", fails=".lane-unpushed")
    assert run.returncode == 0 and "lane-start" in did
    assert "lane: the unpushed work of 2026-01-05-090653-aaaaaaaa did not reach x" in run.stderr
    assert "Unpushed work of" not in run.stdout


@pytest.mark.parametrize("saved", [True, False], ids=["saved in local", "none saved"])
def test_the_browser_sign_ins_in_local_go_in_before_the_team_starts(tmp_path, saved):
    if saved:
        (tmp_path / "local").mkdir()
        for name in ("auth-admin", "auth-user"):
            (tmp_path / "local" / f"{name}.json").write_text(f'{{"session": "{name}"}}\n')
    did, run = up(tmp_path, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    went = [c for c in did.split("\n> ") if 'cat > $HOME/"$0".json' in c]
    if not saved:
        assert went == []
        return
    assert [c.split("\n", 1)[0].rsplit(" ", 1)[1] for c in went] == ["auth-admin", "auth-user"]
    for c, name in zip(went, ("auth-admin", "auth-user")):
        assert c.startswith("--cloud exec -i x bash -lc umask 077;") and f'"session": "{name}"' in c
    assert did.index('cat > $HOME/"$0".json') < did.index("lane-start")


def test_a_local_sign_in_gives_each_lane_a_fresh_session_and_the_saved_one_stands_in(tmp_path):
    (tmp_path / "local").mkdir()
    for name in ("auth-admin", "auth-user"):
        (tmp_path / "local" / f"{name}.json").write_text(f'{{"session": "saved {name}"}}\n')
    sign_in = tmp_path / "local" / "sign-in"
    sign_in.write_text('#!/bin/sh\n[ "$1" = auth-user ] || exit 1\necho \'{"session": "fresh\' "$1\\"}"\n')
    sign_in.chmod(0o755)
    did, run = up(tmp_path, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    went = [c for c in did.split("\n> ") if 'cat > $HOME/"$0".json' in c]
    assert '"session": "saved auth-admin"' in went[0] and "fresh" not in went[0]
    assert '"session": "fresh auth-user"' in went[1] and "saved" not in went[1]


def git(*args, env):
    return subprocess.run(["git", *map(str, args)], check=True, env=env, capture_output=True, text=True).stdout.strip()


def commits(tmp, *args, env):
    return subprocess.run([HERE / "bin/lane-commits", *map(str, args)], check=False, env=env, capture_output=True, text=True)


def test_lane_commits_records_where_the_repo_started_on_github_and_checked_out_and_where_it_ended(tmp_path):
    env = fake(tmp_path)
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@example.com\n[init]\n\tdefaultBranch = main\n")
    origin, work, other = tmp_path / "o" / "r.git", tmp_path / "workspace" / "r", tmp_path / "other"
    git("init", "-q", "--bare", origin, env=env)
    git("clone", "-q", origin, other, env=env)
    git("-C", other, "commit", "-q", "--allow-empty", "-m", "one", env=env)
    git("-C", other, "push", "-q", "origin", "main", env=env)
    git("clone", "-q", origin, work, env=env)
    first = git("-C", work, "rev-parse", "HEAD", env=env)

    run = commits(tmp_path, "start", work, env=env)
    assert run.returncode == 0, run.stderr
    start = json.loads((tmp_path / ".lane-commits/start.json").read_text())
    assert start["repo"] == "o/r"
    assert start["remote"] == {"ref": "refs/heads/main", "sha": first}
    assert {k: start["checkout"][k] for k in ("sha", "branch", "dirty")} == {"sha": first, "branch": "main", "dirty": False}

    # The team merges on GitHub while the lane's clone stays behind, with a change it never committed.
    git("-C", other, "commit", "-q", "--allow-empty", "-m", "two", env=env)
    git("-C", other, "push", "-q", "origin", "main", env=env)
    merged = git("-C", other, "rev-parse", "HEAD", env=env)
    (work / "left.txt").write_text("x")
    assert commits(tmp_path, "start", work, env=env).returncode == 0  # lane-start again: the first start stands
    assert json.loads((tmp_path / ".lane-commits/start.json").read_text()) == start

    run = commits(tmp_path, "end", env=env)
    assert run.returncode == 0, run.stderr
    finish = json.loads((tmp_path / ".lane-commits/end.json").read_text())
    assert finish["remote"]["sha"] == merged
    assert {k: finish["checkout"][k] for k in ("sha", "dirty")} == {"sha": first, "dirty": True}
    assert run.stdout.splitlines()[0].startswith("start ") and f"GitHub refs/heads/main {merged}" in run.stdout
    assert json.loads(commits(tmp_path, "read", env=env).stdout)["remote"]["sha"] == merged


def test_lane_commits_reads_a_linked_worktree_and_a_folder_inside_the_checkout_as_their_repo(tmp_path):
    env = fake(tmp_path)
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@example.com\n[init]\n\tdefaultBranch = main\n")
    work, linked = tmp_path / "r", tmp_path / "linked"
    git("init", "-q", work, env=env)
    git("-C", work, "commit", "-q", "--allow-empty", "-m", "one", env=env)
    git("-C", work, "worktree", "add", "-q", "-b", "side", linked, env=env)
    (linked / "sub").mkdir()
    for folder, top in ((linked, linked), (linked / "sub", linked)):
        reading = json.loads(commits(tmp_path, "read", folder, env=env).stdout)
        assert "error" not in reading
        assert reading["checkout"]["branch"] == "side"
        assert Path(reading["checkout"]["path"]).resolve() == top.resolve()


def test_lane_commits_records_a_github_it_cannot_reach_and_still_succeeds(tmp_path):
    env = fake(tmp_path)
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@example.com\n")
    work = tmp_path / "r"
    git("init", "-q", work, env=env)
    git("-C", work, "commit", "-q", "--allow-empty", "-m", "one", env=env)
    git("-C", work, "remote", "add", "origin", tmp_path / "gone.git", env=env)
    run = commits(tmp_path, "start", work, env=env)
    assert run.returncode == 0, run.stderr
    start = json.loads((tmp_path / ".lane-commits/start.json").read_text())
    assert start["remote"]["error"] and start["checkout"]["sha"] == git("-C", work, "rev-parse", "HEAD", env=env)


def test_lane_start_records_where_the_repo_starts_before_the_team_starts():
    start = (HERE / "bin/lane-start").read_text()
    assert 'lane-commits start "$dir"' in start
    assert start.index('lane-commits start "$dir"') < start.index("exec /opt/lane/plugin/launch/mac")


SEATS = {"codex": "", "agy": "", "pi": "", "cursor-agent": ""}  # the CLIs whose hooks se adds, by their commands


def test_lane_start_connects_workflow_with_key_on_stdin_and_sets_seat_env(tmp_path):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    workflow_id = "12345678-1234-4234-8234-123456789abc"
    env = fake(tmp_path, se=f'''printf '%s\\n' "$*" >> {tmp_path}/se-calls
        if [[ $1 == workflow ]]; then cat > {tmp_path}/connect-stdin; pwd > {tmp_path}/connect-cwd; else cat > {tmp_path}/auth-stdin; fi''',
               timeout=f'echo "$*" >> {tmp_path}/timeout-calls; shift; exec "$@"', **SEATS) | {
        "LANE_WORKFLOW_ID": workflow_id, "LANE_WORKFLOW_URL": "https://example.test/api/ge",
        "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }  # fmt: skip
    run = subprocess.run(["bash", "-c", step + '\nprintf "%s|%s\\n" "${SE_WORKFLOW_ID-}" "${SE_WORKFLOW_LANE-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == f"{workflow_id}|billing"
    calls = ["auth --url https://example.test/api/ge --key-stdin", f"workflow connect {workflow_id} --key-stdin"] + [
        f"workflow connect {workflow_id} --key-stdin --cli {cli}" for cli in ("codex", "antigravity", "pi", "grok")
    ]
    assert (tmp_path / "se-calls").read_text().splitlines() == calls
    assert (tmp_path / "timeout-calls").read_text().splitlines() == [f"10 se {call}" for call in calls]
    assert "workflow-secret" not in (tmp_path / "se-calls").read_text()
    assert (tmp_path / "auth-stdin").read_text() == "workflow-secret\n"
    assert (tmp_path / "connect-stdin").read_text() == "workflow-secret\n"
    connect_cwd = Path((tmp_path / "connect-cwd").read_text().strip())
    assert connect_cwd != tmp_path and not connect_cwd.exists()
    env_file = (tmp_path / ".lane-env").read_text()
    assert f"export SE_WORKFLOW_ID={workflow_id}\n" in env_file and "export SE_WORKFLOW_LANE=billing\n" in env_file
    assert "workflow-secret" not in env_file and "workflow-secret" not in run.stdout + run.stderr


@pytest.mark.parametrize(("se", "warn"), [
    ("exit 1", "se auth failed"),
    ("cat >/dev/null; [[ $1 == workflow ]] && exit 1; exit 0", "se workflow connect failed"),
], ids=["auth fails", "connect fails"])
def test_lane_start_keeps_tracing_off_and_does_not_record_the_workflow_when_se_fails(tmp_path, se, warn):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    env = fake(tmp_path, se=se, timeout=f'echo "$*" >> {tmp_path}/timeout-calls; shift; exec "$@"') | {
        "LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc",
        "LANE_WORKFLOW_URL": "https://example.test/api/ge", "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }
    run = subprocess.run(["bash", "-c", step + '\nprintf "%s|%s\\n" "${SE_WORKFLOW_ID-}" "${SE_WORKFLOW_LANE-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0 and warn in run.stderr and run.stdout == "|\n"
    assert not (tmp_path / ".lane-env").exists() or "SE_WORKFLOW_ID" not in (tmp_path / ".lane-env").read_text()


def start_tracing(tmp, se, **commands):
    """Run lane-start's tracing step on a lane that holds only these commands, with Claude's plugin in the image."""
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    plugin = tmp / ".local/share/live-traces/plugins/live-traces/.claude-plugin"
    plugin.mkdir(parents=True)
    (plugin / "plugin.json").write_text("{}")
    (tmp / "plugins").mkdir()
    env = fake(tmp, se=se, timeout='shift; exec "$@"', **commands) | {
        "LANE_WORKFLOW_ID": WORKFLOW, "LANE_WORKFLOW_URL": "https://example.test/api/ge",
        "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing", "TEAM_PLUGINS_ROOT": str(tmp / "plugins"),
    }  # fmt: skip
    (tmp / "tools").mkdir()
    for cmd in ("bash", "cat", "cp", "mktemp", "rm"):
        (tmp / "tools" / cmd).symlink_to(shutil.which(cmd))
    env["PATH"] = f"{tmp}/bin:{tmp}/tools"
    return subprocess.run(["bash", "-c", step + '\nprintf "%s\\n" "${SE_WORKFLOW_ID-}"'],
                          env=env, capture_output=True, text=True)  # fmt: skip


@pytest.mark.parametrize("broken", ["codex", "antigravity", "pi", "grok"])
def test_lane_start_leaves_only_the_cli_whose_hooks_fail_untraced(tmp_path, broken):
    run = start_tracing(tmp_path, f'cat >/dev/null; echo "$*" >> {tmp_path}/se-calls; [[ $* != *"--cli {broken}" ]]', **SEATS)
    assert run.returncode == 0 and run.stdout == f"{WORKFLOW}\n", run.stderr
    assert f"{broken} seats are not traced" in run.stderr and run.stderr.count("not traced") == 1
    asked = [c.split("--cli ")[1] for c in (tmp_path / "se-calls").read_text().splitlines() if "--cli" in c]
    assert asked == ["codex", "antigravity", "pi", "grok"]
    assert f"export SE_WORKFLOW_ID={WORKFLOW}\n" in (tmp_path / ".lane-env").read_text()


def test_lane_start_skips_the_hooks_of_a_cli_the_lane_does_not_have(tmp_path):
    run = start_tracing(tmp_path, f'cat >/dev/null; echo "$*" >> {tmp_path}/se-calls', codex="", pi="")
    assert run.returncode == 0 and run.stderr == ""
    asked = [c.split("--cli ")[1] for c in (tmp_path / "se-calls").read_text().splitlines() if "--cli" in c]
    assert asked == ["codex", "pi"]


@pytest.mark.parametrize("connected", [True, False])
def test_a_claude_seats_launch_line_loads_the_tracing_plugin_only_on_a_connected_lane(tmp_path, monkeypatch, connected):
    run = start_tracing(tmp_path, "cat >/dev/null" if connected else "cat >/dev/null; [[ $1 != workflow ]]", **SEATS)
    assert run.returncode == 0, run.stderr
    monkeypatch.setenv("TEAM_PLUGINS_ROOT", str(tmp_path / "plugins"))
    monkeypatch.syspath_prepend(HERE.parent / "scripts")
    import orchestra

    line = orchestra.launch_line({"tab": "agent1", "command": "claude --model opus"}, tmp_path / "run", [])
    flags = shlex.split(line[line.rindex("; ") + 2:])
    loaded = [flags[i + 1] for i, f in enumerate(flags) if f == "--plugin-dir"]
    assert loaded == [str(orchestra.PLUGIN_DIR), *([str(tmp_path / "plugins/live-traces")] if connected else [])]


def test_lane_start_says_when_the_image_lacks_claudes_tracing_plugin(tmp_path):
    run = start_tracing(tmp_path, "cat >/dev/null", **SEATS, cp="exit 1")
    assert run.returncode == 0 and "Claude Code seats are not traced" in run.stderr
    assert run.stdout == f"{WORKFLOW}\n"


def test_lane_start_leaves_tracing_off_when_no_workflow_is_configured(tmp_path):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    env = fake(tmp_path, se=f'echo "$*" >> {tmp_path}/se-calls') | {
        "LANE_WORKFLOW_URL": "https://example.test/api/ge", "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }
    run = subprocess.run(["bash", "-c", step + '\nprintf "%s|%s\\n" "${SE_WORKFLOW_ID-}" "${SE_WORKFLOW_LANE-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0 and run.stderr == "" and run.stdout == "|\n"
    assert not (tmp_path / "se-calls").exists()
    assert not (tmp_path / ".lane-env").exists()


@pytest.mark.parametrize("missing", ["LANE_WORKFLOW_KEY", "LANE_WORKFLOW_URL"])
def test_lane_start_turns_tracing_off_when_the_workflow_key_or_url_is_missing(tmp_path, missing):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    env = fake(tmp_path, se=f'echo "$*" >> {tmp_path}/se-calls', timeout='shift; exec "$@"') | {
        "LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc",
        "LANE_WORKFLOW_URL": "https://example.test/api/ge", "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }
    env.pop(missing)
    run = subprocess.run(["bash", "-c", step + '\nprintf "%s|%s\\n" "${SE_WORKFLOW_ID-}" "${SE_WORKFLOW_LANE-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0 and "LANE_WORKFLOW_KEY or LANE_WORKFLOW_URL is missing" in run.stderr
    assert run.stdout == "|\n"
    assert not (tmp_path / "se-calls").exists()
    assert not (tmp_path / ".lane-env").exists()


@pytest.mark.parametrize("mktemp", [
    "exit 1",
    "printf '%s\\n' {tmp}/missing",
], ids=["mktemp fails", "connect dir missing"])
def test_lane_start_turns_tracing_off_when_its_workflow_temp_folder_fails(tmp_path, mktemp):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    env = fake(tmp_path, se=f'echo "$*" >> {tmp_path}/se-calls', timeout='shift; exec "$@"',
               mktemp=mktemp.format(tmp=tmp_path)) | {  # fmt: skip
        "LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc",
        "LANE_WORKFLOW_URL": "https://example.test/api/ge", "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }
    run = subprocess.run(["bash", "-c", step + '\nprintf "%s|%s\\n" "${SE_WORKFLOW_ID-}" "${SE_WORKFLOW_LANE-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0 and "se workflow connect failed; live tracing is off" in run.stderr
    assert run.stdout == "|\n"
    assert (tmp_path / "se-calls").read_text().splitlines() == ["auth --url https://example.test/api/ge --key-stdin"]
    assert not (tmp_path / ".lane-env").exists()


def test_lane_start_turns_tracing_off_when_se_is_missing(tmp_path):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    env = fake(tmp_path) | {
        "PATH": str(tmp_path / "bin"),
        "LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc",
        "LANE_WORKFLOW_URL": "https://example.test/api/ge", "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }
    run = subprocess.run([shutil.which("bash"), "-c", step + '\nprintf "%s|%s\\n" "${SE_WORKFLOW_ID-}" "${SE_WORKFLOW_LANE-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.returncode == 0 and "se is not installed, so live tracing is off" in run.stderr
    assert run.stdout == "|\n"
    assert not (tmp_path / ".lane-env").exists()


def test_lane_start_stops_waiting_for_se_auth_at_the_limit(tmp_path):
    start = (HERE / "bin/lane-start").read_text()
    step = "set -euo pipefail\n" + start[start.index("# Live tracing:"):start.index("# The browser trusts")]
    env = fake(tmp_path, se=f'cat > {tmp_path}/auth-stdin; exit 0',
               timeout=f'echo "$*" >> {tmp_path}/timeout-calls; exit 124') | {  # fmt: skip
        "LANE_WORKFLOW_ID": "12345678-1234-4234-8234-123456789abc",
        "LANE_WORKFLOW_URL": "https://example.test/api/ge", "LANE_WORKFLOW_KEY": "workflow-secret", "lane": "billing",
    }
    run = subprocess.run(["bash", "-c", step], env=env, capture_output=True, text=True)
    assert run.returncode == 0 and "se auth failed; live tracing is off" in run.stderr
    assert (tmp_path / "timeout-calls").read_text() == "10 se auth --url https://example.test/api/ge --key-stdin\n"
    assert not (tmp_path / ".lane-env").exists()


def test_lane_done_records_where_the_repo_ended_once_nothing_is_left(tmp_path):
    (tmp_path / ".lane.json").write_text('{"lineup": "billing-board", "store": "postgresql:///rex_agent_team?port=5433"}')
    env = fake(tmp_path, psql=f"echo psql >> {tmp_path}/did; cat > /dev/null", board="exit 0",
               **{"lane-commits": f'echo "lane-commits $*" >> {tmp_path}/did'})  # fmt: skip
    env |= {"TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(tmp_path)}
    run = subprocess.run([HERE / "bin/lane-done"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "did").read_text().splitlines() == ["lane-commits end", "psql"]


def test_lane_done_is_said_by_the_lanes_own_team(tmp_path):
    (tmp_path / ".lane.json").write_text('{"lineup": "billing-board", "store": "postgresql:///rex_agent_team?port=5433"}')
    env = fake(tmp_path, psql=f'echo "$*" > {tmp_path}/args; cat > {tmp_path}/sql', board="exit 0")
    env |= {"TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(tmp_path)}  # its bin/board: nothing left
    run = subprocess.run([HERE / "bin/lane-done"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "-v team=billing-board" in (tmp_path / "args").read_text()
    assert "values (:'team', 'lane-done'" in (tmp_path / "sql").read_text()


@pytest.mark.parametrize("arg", ["--help", "-h", "now"])
def test_lane_done_with_anything_after_it_ends_nothing(tmp_path, arg):
    (tmp_path / ".lane.json").write_text('{"lineup": "billing-board", "store": "postgresql:///rex_agent_team?port=5433"}')
    env = fake(tmp_path, psql=f"cat > {tmp_path}/sql") | {"TEAM_SEAT": "orchestrator"}
    run = subprocess.run([HERE / "bin/lane-done", arg], env=env, capture_output=True, text=True)
    assert run.returncode == 2 and "usage: lane-done" in run.stderr
    assert not (tmp_path / "sql").exists()


def test_roster_b_goes_in_with_the_settings_and_a_missing_one_starts_nothing(tmp_path):
    (tmp_path / "rosters").mkdir()
    (tmp_path / "rosters" / "b.json").write_text('{"orchestrator": {"cli": "agy", "model": "neon-{reasoning}"}}\n')
    did, run = up(tmp_path, "LANE_REPO=o/r\nLANE_ROSTER=b\n")
    assert run.returncode == 0, run.stderr
    assert 'export LANE_ROSTER_JSON=\\{\\"orchestrator\\":\\{\\"cli\\":\\"agy\\"' in did
    (other := tmp_path / "other").mkdir()
    did, run = up(other, "LANE_REPO=o/r\nLANE_ROSTER=c\n")
    assert run.returncode == 2 and "no rosters/c.json" in run.stderr
    assert "create" not in did  # no lane, no credits
    (two := tmp_path / "two").mkdir()
    (two / "rosters").mkdir()
    (two / "rosters" / "b.json").write_text("{}\n{}\n")  # lane-roster's --argjson takes one, after the lane is made
    did, run = up(two, "LANE_REPO=o/r\nLANE_ROSTER=b\n")
    assert run.returncode == 2 and "not one JSON object" in run.stderr and "create" not in did


@pytest.mark.parametrize("proxy", [False, True], ids=["roster B", "roster B through your proxy"])
def test_roster_b_goes_over_roster_a_for_the_orchestrator_and_keeps_its_seats(tmp_path, proxy):
    roster = HERE.parent / "lineups" / "mac-roster.json"
    a = json.loads(roster.read_text())
    env = fake(tmp_path, sudo=f"cat > {tmp_path}/etc-codex")
    env |= {"PATH": f"{env['PATH']}:{HERE / 'bin'}", "LANE_ROSTER_JSON": (HERE / "rosters" / "b.json").read_text()}
    if proxy:
        env |= {"LANE_PROXY": "https://box.example.ts.net:8317", "LANE_PROXY_KEY": "client"}
        (tmp_path / ".gemini/antigravity-cli").mkdir(parents=True)
        (tmp_path / ".gemini/antigravity-cli/settings.json").write_text("{}")
        (tmp_path / ".grok").mkdir()
        (tmp_path / ".grok/config.toml").write_text("")
    run = subprocess.run([HERE / "bin" / "lane-roster", roster], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr

    used = json.loads(Path(run.stdout.strip()).read_text())
    model = "gemini-api://{model}" if proxy else "{model}"
    assert used["orchestrator"]["command"] == f"agy --dangerously-skip-permissions --model {model}"
    assert [s["model_window"] for s in used["seats"]] == [s["model_window"] for s in a["seats"]]
    assert run.stdout.strip().endswith(".lane-roster.json" if proxy else ".lane-roster-b.json")


def test_lane_roster_takes_a_roster_of_the_image_by_name(tmp_path):
    """LANE_ROSTER=b lane-start x, as a trigger's Command box has it, wins over the roster ./lane sent."""
    (tmp_path / "rosters").mkdir()
    shutil.copy(HERE / "rosters/b.json", tmp_path / "rosters/b.json")
    script = tmp_path / "lane-roster"
    script.write_text((HERE / "bin/lane-roster").read_text().replace("/opt/lane/rosters", str(tmp_path / "rosters")))
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "LANE_ROSTER_JSON": (HERE / "rosters/c.json").read_text()}
    roster = HERE.parent / "lineups" / "mac-roster.json"
    run = subprocess.run(["bash", script, roster], env=env | {"LANE_ROSTER": "b"}, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert json.loads(Path(run.stdout.strip()).read_text())["orchestrator"]["cli"] == "agy"
    run = subprocess.run(["bash", script, roster], env=env | {"LANE_ROSTER": "nope"}, capture_output=True, text=True)
    assert run.returncode == 2 and "nope" in run.stderr and "it has: b" in run.stderr
    (tmp_path / "rosters/none.json").touch()  # an empty one would start roster A
    assert subprocess.run(["bash", script, roster], env=env | {"LANE_ROSTER": "none"}, capture_output=True).returncode == 2


def test_roster_c_puts_a_codex_orchestrator_over_roster_a_and_keeps_its_seats(tmp_path):
    roster = HERE.parent / "lineups" / "mac-roster.json"
    a = json.loads(roster.read_text())
    env = fake(tmp_path, sudo=f"cat > {tmp_path}/etc-codex")
    env |= {"PATH": f"{env['PATH']}:{HERE / 'bin'}", "LANE_ROSTER_JSON": (HERE / "rosters" / "c.json").read_text()}
    run = subprocess.run([HERE / "bin" / "lane-roster", roster], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr

    used = json.loads(Path(run.stdout.strip()).read_text())
    assert (used["orchestrator"]["cli"], used["orchestrator"]["model"]) == ("codex", "gpt-6.3-astra")
    assert used["orchestrator"]["command"].startswith("codex --dangerously-bypass-approvals-and-sandbox ")
    assert used["orchestrator"]["model_window"] == "astra"
    assert [s["model_window"] for s in used["seats"]] == [s["model_window"] for s in a["seats"]]


def test_roster_d_puts_a_grok_orchestrator_over_roster_a_and_keeps_its_seats(tmp_path):
    roster = HERE.parent / "lineups" / "mac-roster.json"
    a = json.loads(roster.read_text())
    env = fake(tmp_path, sudo=f"cat > {tmp_path}/etc-codex")
    env |= {"PATH": f"{env['PATH']}:{HERE / 'bin'}", "LANE_ROSTER_JSON": (HERE / "rosters" / "d.json").read_text()}
    run = subprocess.run([HERE / "bin" / "lane-roster", roster], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr

    used = json.loads(Path(run.stdout.strip()).read_text())
    assert (used["orchestrator"]["cli"], used["orchestrator"]["model"]) == ("cursor-agent", "grok-4.7-{reasoning}")
    assert used["orchestrator"]["command"].startswith("cursor-agent --yolo ") and "--no-subagents" in used["orchestrator"]["command"]
    assert used["orchestrator"]["model_window"] == "grok"
    assert used["seats"] == a["seats"]


def test_a_lane_without_roster_b_starts_roster_a(tmp_path):
    roster = HERE.parent / "lineups" / "mac-roster.json"
    run = subprocess.run([HERE / "bin" / "lane-roster", roster], env=fake(tmp_path), capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == str(roster)
    assert 'roster=$(lane-roster "$(jq -r .roster /opt/lane/lane.json)")' in (HERE / "bin" / "lane-start").read_text()


def usage_root(tmp):
    """A VM's /proc and /dev/shm: 8 GiB, 2 of them available, 512 MiB of swap used, two processes killed since boot."""
    proc = tmp / "root" / "proc"
    (proc / "pressure").mkdir(parents=True)
    (tmp / "root" / "dev" / "shm").mkdir(parents=True)
    (proc / "loadavg").write_text("3.50 2.00 1.00 2/300 4242\n")
    (proc / "meminfo").write_text(
        "MemTotal:        8388608 kB\nMemFree:          524288 kB\nMemAvailable:    2097152 kB\n"
        "SwapTotal:       1048576 kB\nSwapFree:         524288 kB\n"
    )
    (proc / "vmstat").write_text("pgfault 99\noom_kill 2\n")
    (proc / "pressure" / "memory").write_text("some avg10=1.25 avg60=0.50 avg300=0.10 total=9\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n")
    return tmp / "root"


def each_line(tmp_path, script):
    """A `sleep` that runs `script` once for each line lane-usage writes: it sleeps three times between two lines."""
    return f'echo >> {tmp_path}/sleeps; (($(wc -l < {tmp_path}/sleeps) % 3 == 0)) || exit 0\n{script}'


def test_the_usage_sampler_writes_the_vms_readings_and_the_kills_since_it_started(tmp_path):
    root = usage_root(tmp_path)
    # Three more processes are killed for memory after the first line, and the second line is the last.
    sleep = f'[[ ! -e {tmp_path}/slept ]] || kill $PPID; touch {tmp_path}/slept; echo "oom_kill 5" > {root}/proc/vmstat'
    env = fake(tmp_path, sleep=each_line(tmp_path, sleep), df="exit 1") | {"LANE_ROOT": str(root)}
    run = subprocess.run([HERE / "bin" / "lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    head, *rows = (tmp_path / ".local/state/rex-agent-team/usage.tsv").read_text().splitlines()
    assert head.split("\t")[1:] == ["load1", "cpus", "mem_available_mib", "mem_total_mib", "swap_used_mib", "oom_kills", "mem_wait_avg10"]
    assert len(rows) == 2, run.stderr
    for row, kills in zip(rows, ("0", "3")):
        when, load, cpus, *rest = row.split("\t")
        assert datetime.strptime(when, "%Y-%m-%dT%H:%M:%SZ") and load == "3.50" and int(cpus) > 0
        assert rest == ["2048", "8192", "512", kills, "1.25"]


def test_the_usage_sampler_tells_the_orchestrator_once_when_processes_are_killed_for_memory(tmp_path):
    root = usage_root(tmp_path)
    (root / "opt/lane/plugin/bin").mkdir(parents=True)
    team = root / "opt/lane/plugin/bin/team"
    team.write_text(f'#!/bin/bash\nprintf "%s|" "$@" >> {tmp_path}/sent; echo >> {tmp_path}/sent\n')
    team.chmod(0o755)
    run_dir = tmp_path / ".local/state/rex-agent-team/mac/runs/r1"
    run_dir.mkdir(parents=True)
    (run_dir / "lineup.json").write_text("{}")
    (root / "dev/shm/lane-usage.run").write_text(f"{run_dir}\n")
    # Kills go 2, 5, 7 over three lines: the second kill comes inside ten minutes of the first line sent.
    sleep = (
        f'n=$(cat {tmp_path}/n 2>/dev/null || echo 0); echo $((n + 1)) > {tmp_path}/n; ((n < 2)) || kill $PPID; '
        f'echo "oom_kill $((n ? 7 : 5))" > {root}/proc/vmstat'
    )
    env = fake(tmp_path, sleep=each_line(tmp_path, sleep), df="exit 1") | {"LANE_ROOT": str(root)}
    subprocess.run([HERE / "bin" / "lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    (sent,) = (tmp_path / "sent").read_text().splitlines()
    assert sent.startswith(f"--run|{run_dir}|send|orchestrator|VM killed 3 process(es) for memory (total 3, 2048 MiB free")
    assert sent.endswith("|--from|minder|--when-idle|")


@pytest.mark.parametrize("accepted", [0, 3, 4])
def test_disk_warning_retries_until_delivered_and_rearms_only_on_recovery(tmp_path, accepted):
    root = usage_root(tmp_path)
    team = root / "opt/lane/plugin/bin/team"
    team.parent.mkdir(parents=True)
    team.write_text(f"""#!/bin/bash
echo "$(cat "$HOME/n") $*" >> "$HOME/sent"
[[ $5 == *disk* && $(cat "$HOME/n") == 2 ]] && exit 1
exit {accepted}
""")
    team.chmod(0o755)
    (tmp_path / "n").write_text("0")
    df = """[[ $LC_ALL == C && $* == '-Pk /' ]] || exit 1
free=(1 bad 3145727 0 3145728 bad 1 4000000 1 4194304 2)
n=$(cat "$HOME/n")
echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'
echo "root 5000000 1 ${free[n]} 99% /"
(( n != 6 ))"""
    sleep = """n=$(($(cat "$HOME/n") + 1))
echo "$n" > "$HOME/n"
if (( n == 1 )); then mkdir "$HOME/runs/r1"; touch "$HOME/runs/r1/lineup.json"; echo "$HOME/runs/r1" > "$LANE_ROOT/dev/shm/lane-usage.run"; fi
if (( n == 2 )); then echo "oom_kill 5" > "$LANE_ROOT/proc/vmstat"; fi
(( n < 11 )) || kill "$PPID" """
    runs = tmp_path / "runs"
    runs.mkdir()
    env = fake(tmp_path, df=df, sleep=each_line(tmp_path, sleep)) | {"LANE_ROOT": str(root), "TEAM_RUNS_ROOT": str(runs)}
    subprocess.run([HERE / "bin/lane-usage"], env=env, timeout=5)
    sent = (tmp_path / "sent").read_text().splitlines()
    assert len(sent) == 4 and all(f"--run {runs}/r1 send orchestrator " in m and m.endswith("--from minder --when-idle") for m in sent)
    assert [m.split()[0] for m in sent if "disk" in m.split("orchestrator ")[1]] == ["2", "3", "10"]
    assert any(m.startswith("2 ") and "VM killed 3" in m for m in sent)


def test_one_usage_sampler_runs_and_the_save_stops_it_and_nothing_else(tmp_path):
    """A sampler still writing when the save takes its checksums would make the Mac's copy fail its check."""
    root = usage_root(tmp_path)
    env = fake(tmp_path, sleep="exec /bin/sleep 0.05") | {"LANE_ROOT": str(root)}
    usage, pid = tmp_path / ".local/state/rex-agent-team/usage.tsv", root / "dev/shm/lane-usage.pid"
    started = [subprocess.Popen([HERE / "bin" / "lane-usage"], env=env) for _ in range(4)]  # at once
    # Bash running another file named lane-usage, in its own group so its sleep goes with it.
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere/lane-usage").write_text("sleep 30; :\n")
    other = subprocess.Popen(["/bin/bash", tmp_path / "elsewhere/lane-usage"], start_new_session=True)
    try:
        while len(usage.read_text().splitlines() if usage.exists() else []) < 3:
            assert any(p.poll() is None for p in started), "no sampler is running"
        (sampler,) = [p for p in started if p.poll() is None]
        assert all(p.wait(timeout=5) == 0 for p in started if p is not sampler)
        assert pid.read_text().split()[0] == str(sampler.pid)
        assert subprocess.run([HERE / "bin" / "lane-usage", "--stop"], env=env, timeout=5).returncode == 0
        sampler.wait(timeout=5)
        # The next start after a stop runs again.
        again = subprocess.Popen([HERE / "bin" / "lane-usage"], env=env)
        while not pid.exists() or pid.read_text().split()[:1] != [str(again.pid)]:
            assert again.poll() is None
        again.kill()
        again.wait()
        # An id left by a sampler that died may belong to another process by now, even one running a lane-usage.
        pid.write_text(f"{other.pid} Thu Jan 1 00:00:00 2026\n")
        assert subprocess.run([HERE / "bin" / "lane-usage", "--stop"], env=env, timeout=5).returncode == 0
        assert other.poll() is None
    finally:
        for p in started:
            p.kill()
        os.killpg(other.pid, 9)
    pack = (HERE / "sync" / "pack.sh").read_text()
    assert -1 < pack.index("lane-usage --stop") < pack.index("sha256sum")
    start = (HERE / "bin" / "lane-start").read_text()
    assert "export LANE_USAGE_RUN=/dev/shm/lane-usage.run" in start
    assert start.index('rm -f "$LANE_USAGE_RUN"') < start.index("nohup lane-usage ") < start.index("exec /opt/lane/plugin/launch/mac")


def test_the_save_stops_the_usage_sampler_after_the_vms_clock_is_set_again(tmp_path):
    """ps works out a start time from the wall clock: once the VM set its clock, a sampler 23 hours in kept writing
    through the save's checksums, and the Mac's copy failed its check twice."""
    root = usage_root(tmp_path)
    # Every start time ps gives after the clock is set is another one.
    ps = f'[[ -e {tmp_path}/clock-set && $* == *lstart* ]] && {{ echo "Thu Jan  1 00:00:00 2026"; exit; }}; exec /bin/ps "$@"'
    env = fake(tmp_path, sleep="exec /bin/sleep 0.05", ps=ps) | {"LANE_ROOT": str(root)}
    usage = tmp_path / ".local/state/rex-agent-team/usage.tsv"
    sampler = subprocess.Popen([HERE / "bin" / "lane-usage"], env=env)
    try:
        while len(usage.read_text().splitlines() if usage.exists() else []) < 3:
            assert sampler.poll() is None, "the sampler is not running"
        (tmp_path / "clock-set").touch()
        assert subprocess.run([HERE / "bin" / "lane-usage", "--stop"], env=env, timeout=5).returncode == 0
        sampler.wait(timeout=2)
    finally:
        sampler.kill()


def processes(root, rows):
    """/proc/<pid>/stat for each `pid: (parent, name)`, as Linux writes it."""
    for pid, (parent, name) in rows.items():
        (root / "proc" / str(pid)).mkdir(exist_ok=True)
        (root / "proc" / str(pid) / "stat").write_text(f"{pid} ({name}) S {parent} {pid} {pid} 0 -1 4194304 0 0 0 0\n")


# A lane as it runs: Rex, two panes, the agent of each, and a command of each agent.
RUNNING_LANE = {1: (0, "tini"), 10: (1, "rex"), 20: (10, "bash"), 21: (10, "bash"), 30: (20, "claude"), 31: (21, "newcli"),
         40: (30, "bash"), 41: (31, "sh"), 42: (41, "node")}  # fmt: skip


def one_guard_check(tmp_path, root, on_stop="", start=None):
    """Run lane-usage up to its first sleep. Its signals as [name, pids], and what it told the orchestrator."""
    team = root / "opt/lane/plugin/bin/team"
    team.parent.mkdir(parents=True)
    team.write_text(f'#!/bin/bash\nprintf "%s|" "$@" >> {tmp_path}/sent\n')
    team.chmod(0o755)
    (root / "dev/shm/lane-usage.run").write_text("/runs/r1\n")
    env = fake(tmp_path, sleep='command kill "$PPID"', df="exit 1") | {
        "LANE_ROOT": str(root),
        "BASH_FUNC_kill%%": f'() {{ echo "$*" >> {tmp_path}/signals; [[ $1 != -STOP ]] || {{ {on_stop or ":"}; }}; }}',
    }
    run = subprocess.run(start or [HERE / "bin/lane-usage"], env=env, capture_output=True, text=True, timeout=10)
    assert run.returncode == -signal.SIGTERM and run.stderr == ""
    signals, sent = tmp_path / "signals", tmp_path / "sent"
    calls = [line.split() for line in signals.read_text().splitlines()] if signals.exists() else []
    return [(name, {int(p) for p in pids}) for name, *pids in calls], sent.read_text() if sent.exists() else ""


@pytest.mark.parametrize("above, spared", [(40, {30}), (1, {1})])
def test_a_runaway_command_is_stopped_whole_and_its_agent_is_not(tmp_path, above, spared):
    """Every process of it started others, so no part of it alone has 256. A seat's command and a detached one."""
    root = usage_root(tmp_path)
    tree = {100: (above, "py (x) 1")} | {n: (100 + (n - 101) // 4, "pytest") for n in range(101, 441)}
    processes(root, RUNNING_LANE | tree)
    (root / "proc/40/environ").write_bytes(b"A=1\0TEAM_SEAT=agent1\0")
    # While they are being stopped, 440 starts one more, and 439 ends and its number goes to another seat's command.
    on_stop = (f"[[ -e {root}/proc/500 ]] || {{ mkdir {root}/proc/500; echo '500 (pytest) S 440 1 1 0' > {root}/proc/500/stat; "
               f"echo '439 (node) S 41 1 1 0' > {root}/proc/439/stat; }}")  # fmt: skip
    signals, sent = one_guard_check(tmp_path, root, on_stop)
    whole = set(tree) | ({40} if above == 40 else set())
    assert signals == [("-STOP", whole), ("-STOP", {500}), ("-KILL", whole - {439} | {500})]
    assert not spared & signals[0][1]
    assert sent.startswith("--run|/runs/r1|send|orchestrator|Stopped a runaway command") and sent.endswith("|--from|minder|--when-idle|")
    assert f"started {len(whole)} processes" in sent and "pytest" in sent
    assert (" of agent1:" in sent) == (above == 40)


@pytest.mark.parametrize("name", ["rex", "postgres", "sshd", "tailscaled"])
def test_a_protected_name_does_not_save_a_runaway_command(tmp_path, name):
    """It took the name, or each of its last processes runs a Postgres of its own or the tests' stand-in for Rex."""
    root = usage_root(tmp_path)
    tree = {100: (40, name)} | {n: (100 + (n - 101) // 4, name if n > 184 else "pytest") for n in range(101, 441)}
    processes(root, RUNNING_LANE | tree)
    signals, _ = one_guard_check(tmp_path, root)
    assert signals == [("-STOP", {40, *tree}), ("-KILL", {40, *tree})]


def test_a_runaway_command_is_stopped_until_nothing_new_shows(tmp_path):
    """One more starts during each of the first 30 stops."""
    root = usage_root(tmp_path)
    processes(root, RUNNING_LANE | {n: (40, "pytest") for n in range(100, 400)})
    more = f"n=$((500 + $(wc -l < {tmp_path}/signals))); ((n > 530)) || {{ mkdir {root}/proc/$n; echo \"$n (pytest) S 40 1 1 0\" > {root}/proc/$n/stat; }}"
    signals, _ = one_guard_check(tmp_path, root, more)
    assert signals[-1] == ("-KILL", {40, *range(100, 400), *range(501, 531)})


def test_a_stopped_process_whose_parent_ended_is_killed_too(tmp_path):
    root = usage_root(tmp_path)
    processes(root, RUNNING_LANE | {100: (40, "python3")} | {n: (100, "pytest") for n in range(101, 401)})
    gone = f"rm -r {root}/proc/100; for n in {root}/proc/[1-4][0-9][0-9]; do echo \"${{n##*/}} (pytest) T 1 1 1 0\" > $n/stat; done"
    signals, _ = one_guard_check(tmp_path, root, gone)
    assert signals[-1] == ("-KILL", {40, *range(101, 401)})


@pytest.mark.parametrize("size", [255, 256])
def test_a_command_is_stopped_from_256_processes_on(tmp_path, size):
    root = usage_root(tmp_path)
    processes(root, RUNNING_LANE | {n: (40, "pytest") for n in range(100, 99 + size)})  # and 40 itself
    signals, _ = one_guard_check(tmp_path, root)
    assert [name for name, _ in signals] == ([] if size < 256 else ["-STOP", "-KILL"])


@pytest.mark.parametrize("parent, name", [(1, "postgres"), (1, "sshd"), (1, "tailscaled"), (10, "rex"), (10, "bash"), (20, "claude"), (21, "newcli")])
def test_what_the_lane_runs_on_is_never_stopped(tmp_path, parent, name):
    """The lane's services, Rex's own helper, a pane's shell and any CLI in it, each with 300 processes right under it."""
    root = usage_root(tmp_path)
    processes(root, RUNNING_LANE | {60: (parent, name)} | {n: (60, "worker") for n in range(100, 400)})
    assert one_guard_check(tmp_path, root) == ([], "")


def test_the_guard_never_stops_what_started_it(tmp_path):
    root = usage_root(tmp_path)
    processes(root, RUNNING_LANE | {60: (1, "lane-start")} | {n: (60, "worker") for n in range(100, 400)})
    own = f'mkdir {root}/proc/$$; echo "$$ (lane-usage) S 60 1 1 0" > {root}/proc/$$/stat; exec {shlex.quote(str(HERE / "bin/lane-usage"))}'
    assert one_guard_check(tmp_path, root, start=["bash", "-c", own]) == ([], "")


def test_seats_compact_at_400k_tokens_and_antigravity_at_800k():
    """Claude Code and Pi from the image's settings, Antigravity from a variable lane-start hands on."""
    assert json.loads((HERE / "home/.claude/settings.json").read_text())["autoCompactWindow"] == 400_000
    pi = json.loads((HERE / "home/.pi/agent/settings.json").read_text())["compaction"]["modelOverrides"]
    seats = json.loads((HERE.parent / "lineups/mac-roster.json").read_text())["seats"]
    for seat in (s for s in seats if s["cli"] == "pi"):
        assert "--model deepseek/{model}" in seat["command"]
        assert pi[f"deepseek/{seat['model']}"] == {"reserveTokens": 600_000}  # a 1M window, 600k kept free
    assert "ENV AGY_CLI_AUTO_COMPACT_OVERRIDE=800000\n" in (HERE / "lane.dockerfile").read_text()
    assert "AGY_CLI_AUTO_COMPACT_OVERRIDE" in (HERE / "bin/lane-start").read_text().split("for v in")[1].split("; do")[0]


def test_an_eval_installs_each_cli_at_the_version_a_lane_does():
    """se.toml gives each CLI's installer the exact version lane.dockerfile gives it, so a team eval runs a lane's CLIs."""
    # the argument each installer takes its version from; Antigravity's takes none, so both install its newest
    pins = {"claude": r"claude\.ai/install\.sh\b.*?\bbash /tmp/i (\S+)",
            "codex": r"chatgpt\.com/codex/install\.sh\b.*?\s--release (\S+)",
            "cursor-agent": r"x\.ai/cli/unified/install\.sh\b.*?\bbash /tmp/i (\S+)",
            "pi": r"@earendil-works/pi-coding-agent@(\S+)"}
    loads = tomllib.loads((HERE.parent / "se.toml").read_text())["team"]["load"]
    assert set(loads) == set(pins) | {"agy"}  # a new CLI names its installer's version argument here
    runs = [line for line in (HERE / "lane.dockerfile").read_text().replace("\\\n", "").splitlines()
            if line.startswith("RUN ")]
    exact = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")  # one release, never a range or a tag such as latest
    for cli, pin in pins.items():
        [lane] = [m[1] for line in runs if (m := re.search(pin, line))]
        evals = re.findall(pin, loads[cli].get("install", ""))
        assert exact.fullmatch(lane), f"{cli}: lane.dockerfile installs {lane!r}, not one release"
        assert evals == [lane], f"{cli}: lane.dockerfile installs {lane}, se.toml {evals or 'no pinned install'}"
    [agy] = [line for line in runs if "antigravity.google/cli/install.sh" in line]
    assert "install" not in loads["agy"], "agy: se.toml must leave its install to Harbor, which installs the newest"
    assert not re.search(r"\d+\.\d+\.\d+", agy), "agy: its installer takes no version"


def test_the_lane_image_puts_the_postgres_server_binaries_on_path():
    """Two seats searched /usr/lib/postgresql for initdb and pg_ctl before a scratch Postgres (2026-12-16)."""
    lines = (HERE / "lane.dockerfile").read_text().replace("\\\n", "").splitlines()
    links = [(i, line.split()[3:]) for i, line in enumerate(lines) if line.startswith("RUN ln -s ")]
    linked = {Path(src).name: (i, dest) for i, args in links for src in args[:-1] for dest in args[-1:]
              if Path(src).parent.match("/usr/lib/postgresql/*/bin")}  # fmt: skip
    for name in ("initdb", "pg_ctl", "postgres"):
        assert name in linked, f"lane.dockerfile does not link {name} from /usr/lib/postgresql/*/bin"
        at, dest = linked[name]
        assert dest.rstrip("/") in ("/usr/local/bin", "/usr/bin"), f"{name} goes to {dest}, off the image's PATH"
        [user] = [line for line in lines[:at] if line.startswith("USER ")][-1:]
        assert user == "USER root", f"{name} is linked as {user}, who cannot write {dest}"


def test_grok_gets_the_plugins_commands_and_skills_but_not_its_claude_hooks(tmp_path):
    """A lane's image and an eval's se.toml both install it for Grok, then drop the hooks the launcher writes Grok itself."""
    plugin = HERE.parent
    setup = tomllib.loads((plugin / "se.toml").read_text())["team"]["load"]["cursor-agent"]["setup"]
    image = (HERE / "lane.dockerfile").read_text().replace("\\\n", "").split("\nRUN grok plugin install ")[1].split("\n")[0]
    image = "grok plugin install " + image.replace("/opt/lane/plugin", str(plugin))
    for name, shell, line in (("eval", "bash", setup.replace("{plugin}", str(plugin))), ("image", "sh", image)):
        home = tmp_path / name
        home.mkdir()
        # Grok copies the plugin into a folder named by a hash, the way `grok plugin install` does
        put = f'p="$HOME/.grok/installed-plugins/p1"; mkdir -p "$p/hooks"; cp -R {plugin}/.claude-plugin {plugin}/commands "$p/"; touch "$p/hooks/hooks.json"'
        env = fake(home, grok=f'printf "[%s]" "$@" >> {home}/grok; {put}')
        env |= {"TEAM_MODEL_PROXY": "http://hub/proxy", "TEAM_MODEL_PROXY_KEY": "seat"}  # the harness's, in a seat
        other = home / ".grok/installed-plugins/p0"  # another plugin's hooks stay
        (other / ".claude-plugin").mkdir(parents=True)
        (other / ".claude-plugin/plugin.json").write_text('{"name": "other"}')
        (other / "hooks").mkdir()
        (other / "hooks/hooks.json").write_text("{}")
        run = subprocess.run([shell, "-c", line], cwd=plugin, env=env, capture_output=True, text=True)
        assert run.returncode == 0, (name, run.stderr)
        assert (home / "grok").read_text() == f"[plugin][install][{plugin}][--trust]", name
        assert not (home / ".grok/installed-plugins/p1/hooks/hooks.json").exists(), name
        for command in ("start-team.md", "start-backlog.md"):
            assert (home / ".grok/installed-plugins/p1/commands" / command).exists(), name
        assert (other / "hooks/hooks.json").exists(), name
    assert (tmp_path / "eval/.agents/skills/seat-basics/SKILL.md").exists()


def test_seat_proxy_points_each_grok_effort_at_the_teams_proxy_and_replaces_its_old_table(tmp_path):
    """An eval seat's Grok gets one table per roster model and effort on TEAM_MODEL_PROXY; a table of
    that name already there goes, however its header is written, and other tables stay."""
    plugin = HERE.parent
    grok = tmp_path / ".grok/config.toml"
    grok.parent.mkdir()
    grok.write_text('[model .\t"grok-4.7-high"]\nmodel = "stale"\n\n[ model.\'grok-4.7-low\' ] # mine\nmodel = "stale"\n\n[other]\nkeep = 1\n')
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path),
           "TEAM_MODEL_PROXY": "http://hub/proxy", "TEAM_MODEL_PROXY_KEY": "seat"}
    for _ in range(2):  # a seat set up again ends up the same
        run = subprocess.run(["python3", HERE / "bin/seat-proxy", "cursor-agent", plugin / "lineups/mac-roster.json"],
                             env=env, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
    config = tomllib.loads(grok.read_text())
    assert config["other"] == {"keep": 1}
    assert sorted(config["model"]) == [f"grok-4.7-{e}" for e in ("high", "low", "medium", "xhigh")]
    high = config["model"]["grok-4.7-high"]
    assert (high["model"], high["base_url"], high["env_key"], high["reasoning_effort"]) == (
        "grok-4.7", "http://hub/proxy/v1", "TEAM_MODEL_PROXY_KEY", "high")
    assert config["ui"] == {"prompt_suggestions": False}


@pytest.mark.parametrize(
    ("before", "expected_ui"),
    [
        ("", {"prompt_suggestions": False}),
        ("[other]\nkeep = 1\n", {"prompt_suggestions": False}),
        ('[ui]\ntheme = "dark"\n\n[other]\nkeep = 1\n', {"theme": "dark", "prompt_suggestions": False}),
        ('[ ui ] # existing\nprompt_suggestions = true\ntheme = "dark"\n', {"prompt_suggestions": False, "theme": "dark"}),
    ],
    ids=["empty", "no-ui-table", "existing-ui-without-key", "existing-ui-with-true"],
)
def test_seat_proxy_disables_grok_prompt_suggestions_idempotently(tmp_path, before, expected_ui):
    plugin = HERE.parent
    grok = tmp_path / ".grok/config.toml"
    grok.parent.mkdir()
    if before:
        grok.write_text(before)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path),
           "TEAM_MODEL_PROXY": "http://hub/proxy", "TEAM_MODEL_PROXY_KEY": "seat"}
    for _ in range(2):
        run = subprocess.run(["python3", HERE / "bin/seat-proxy", "cursor-agent", plugin / "lineups/mac-roster.json"],
                             env=env, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
    raw = grok.read_text()
    config = tomllib.loads(raw)
    assert config["ui"] == expected_ui
    if "[other]" in before:
        assert config["other"] == {"keep": 1}
    assert sorted(config["model"]) == [f"grok-4.7-{e}" for e in ("high", "low", "medium", "xhigh")]


def test_lane_grok_config_and_dockerfile_disable_prompt_suggestions():
    config = tomllib.loads((HERE / "home/.grok/config.toml").read_text())
    assert config["ui"]["prompt_suggestions"] is False
    dockerfile = (HERE / "lane.dockerfile").read_text()
    assert "GROK_PROMPT_SUGGESTIONS=0" in dockerfile


@pytest.mark.parametrize("extra", [True, False], ids=["local plugins", "none"])
def test_build_puts_the_plugins_in_local_into_the_image_and_hands_their_root_on(tmp_path, extra):
    """The build context holds local/plugins/ as plugins/, and Claude seats find it through TEAM_PLUGINS_ROOT."""
    here = tmp_path / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    if extra:
        (here / "local/plugins/demo/skills/x").mkdir(parents=True)
        (here / "local/plugins/demo/skills/x/SKILL.md").write_text("x")
    docker = f'[[ $1 != build || -e {tmp_path}/context ]] || (cd "${{@: -1}}" && find plugins -type f) > {tmp_path}/context'
    env = fake(tmp_path, docker=docker, git="exec tar -cf - -T /dev/null") | {"TMPDIR": str(tmp_path)}
    run = subprocess.run([here / "build"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    context = (tmp_path / "context").read_text().split()
    assert context == (["plugins/demo/skills/x/SKILL.md"] if extra else [])
    image = (HERE / "lane.dockerfile").read_text()
    assert "COPY --chown=agent:agent plugins/ /opt/lane/plugins/\n" in image
    assert "ENV TEAM_PLUGINS_ROOT=/opt/lane/plugins\n" in image
    assert "TEAM_PLUGINS_ROOT" in (HERE / "bin/lane-start").read_text().split("for v in")[1].split("; do")[0]


def repo_for_the_hook(tmp, node=False, packages=None, **commands):
    """A clone with a pre-push hook, default legacy packages and lane tool fakes.
    `node` is the .nvmrc line (True: 24.22.1); more fakes come in as commands.
    Each fake is a process the OS checks the first time it runs, so a repo that names a Node pays for it only where `node` says."""
    env = fake(
        tmp,
        # pnpm is the pinned version once corepack has been told to make it the default, as a fresh lane's is not.
        corepack=f'echo "$*" >> {tmp}/corepack; case $1 in enable) touch {tmp}/pnpm-shim;; prepare) [[ -f {tmp}/pnpm-shim ]] && touch {tmp}/pnpm-ok;; esac',
        pnpm=f'printf "%s|" "$@" >> {tmp}/pnpm-calls; echo >> {tmp}/pnpm-calls; [[ -f {tmp}/pnpm-ok ]] || {{ echo ERR_PNPM_BAD_PM_VERSION >&2; exit 1; }}; [[ $1 != --version ]] || echo 10.32.1; [[ $1 != --config.verify-deps-before-run=error ]] || [[ -f node_modules/.modules.yaml ]]',
        node=f"[[ -f {tmp}/node-ok ]] && echo v24.22.1 || echo v22.0.0",
        n=f"touch {tmp}/node-ok",
        **commands,
    )  # fmt: skip
    (tmp / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@example.com\n")
    repo = tmp / "clone"
    legacy_packages = {
        "web/package.json": '{"packageManager": "pnpm@10.32.1+sha512.abc"}',
        "landing/package.json": '{"packageManager": "pnpm@10.32.1"}',
        "tool/package.json": '{"packageManager": "pnpm@10.32.1"}',
        "tool/pnpm-lock.yaml": "",
        "tool/setup.sh": "mkdir -p node_modules && touch node_modules/.modules.yaml\n",
        "other/setup.sh": "exit 1\n",  # no package.json beside it: not a tool package
    }
    files = {
        ".githooks/pre-push": "#!/bin/sh\n",
        **({".nvmrc": f"{node if isinstance(node, str) else '24.22.1'}\n"} if node else {}),
        **(legacy_packages if packages is None else packages),
    }
    for name, body in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(body)
    (repo / ".githooks/pre-push").chmod(0o755)  # git skips a hook it cannot run
    subprocess.run(["git", "init", "-q", repo], check=True, env=env)
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", "x"], check=True, env=env)
    return repo, env


def lane_ready(repo, env, *args):
    return subprocess.run([HERE / "bin/lane-ready", *args], cwd=repo, check=False, env=env, capture_output=True, text=True)


def hooks_path(repo, env):
    return subprocess.run(["git", "-C", repo, "config", "core.hooksPath"], check=False, env=env, capture_output=True, text=True).stdout.strip()


def bun_repo(tmp, **commands):
    """A Bun-only checkout with required and optional packages and a tool setup."""
    manifest = {
        "name": "lane-tool",
        "dependencies": {"@example/dep": "1.2.3"},
        "devDependencies": {"tool-lint": "4.5.6"},
        "optionalDependencies": {"tool-native": "7.8.9"},
    }
    lock = {
        "lockfileVersion": 1,
        "configVersion": 1,
        "workspaces": {"": manifest},
        "packages": {
            "@example/dep": ["@example/dep@1.2.3", "", {}, "sha512-ZGVw"],
            "tool-lint": ["tool-lint@4.5.6", "", {}, "sha512-bGludA=="],
            "tool-native": ["tool-native@7.8.9", "", {"os": "darwin"}, "sha512-bmF0aXZl"],
        },
    }
    return repo_for_the_hook(
        tmp,
        packages={
            ".bun-version": "1.4.5\n",
            "tool/package.json": json.dumps(manifest) + "\n",
            "tool/bun.lock": json.dumps(lock) + "\n",
            "tool/setup.sh": "mkdir -p node_modules/@example/dep node_modules/tool-lint\n"
            "printf '%s\\n' '{\"name\":\"@example/dep\",\"version\":\"1.2.3\"}' > node_modules/@example/dep/package.json\n"
            "printf '%s\\n' '{\"name\":\"tool-lint\",\"version\":\"4.5.6\"}' > node_modules/tool-lint/package.json\n"
            "touch setup-ran\n",
        },
        **({"bun": '[[ $* == --version ]] && echo 1.4.5', "npm": 'touch "$HOME/npm-called"; exit 1'} | commands),
    )


def test_a_bun_tool_without_a_receipt_is_not_ready_and_check_runs_no_setup(tmp_path):
    repo, env = bun_repo(tmp_path)
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", ".githooks"], check=True, env=env)
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1 and "tool/" in run.stderr and "bun.lock" in run.stderr
    assert not (repo / "tool/setup-ran").exists()
    assert not (repo / "tool/node_modules").exists()
    assert not (tmp_path / "npm-called").exists()
    assert not (tmp_path / "corepack").exists()


@pytest.mark.parametrize(
    "change",
    ["bun.lock", "bunfig.toml", "package.json", "missing direct package", "changed direct version"],
)
def test_a_bun_receipt_checks_the_tool_inputs_and_installed_packages(tmp_path, change):
    repo, env = bun_repo(tmp_path)
    tool = repo / "tool"
    receipt = tool / "node_modules/.bun-install-receipt.json"
    installed = tool / "node_modules/@example/dep/package.json"
    config = tool / "bunfig.toml"
    config.write_text("[install]\nexact = true\n")
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert (tool / "setup-ran").is_file()
    assert not (tmp_path / "corepack").exists()
    assert not (tmp_path / "npm-called").exists()
    before = receipt.read_bytes()
    assert json.loads(before) == {
        "schema": 1,
        "manifest": hashlib.sha256((tool / "package.json").read_bytes()).hexdigest(),
        "lock": hashlib.sha256((tool / "bun.lock").read_bytes()).hexdigest(),
        "config": hashlib.sha256(config.read_bytes()).hexdigest(),
        "packages": {
            "@example/dep": {"name": "@example/dep", "version": "1.2.3"},
            "tool-lint": {"name": "tool-lint", "version": "4.5.6"},
        },
    }
    (tool / "setup-ran").unlink()
    assert lane_ready(repo, env, "--check").returncode == 0
    if change == "missing direct package":
        (tool / "node_modules/tool-lint/package.json").unlink()
    elif change == "changed direct version":
        installed.write_text('{"name":"@example/dep","version":"1.2.4"}')
    else:
        changed_file = tool / change
        changed_file.write_text(changed_file.read_text() + "\n")
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1 and "tool/ is not installed" in run.stderr
    assert receipt.read_bytes() == before and not (tool / "setup-ran").exists()


@pytest.mark.parametrize("failed_setup", [True, False])
def test_a_bun_tool_refresh_drops_the_receipt_on_failure_or_a_wrong_exact_pin(tmp_path, failed_setup):
    repo, env = bun_repo(tmp_path)
    tool = repo / "tool"
    receipt = tool / "node_modules/.bun-install-receipt.json"
    assert lane_ready(repo, env).returncode == 0
    before = receipt.read_text()
    assert json.loads(before)["config"] is None
    setup = tool / "setup.sh"
    if failed_setup:
        setup.write_text(setup.read_text() + f"printf '%s' '{before}' > {receipt.name}.tmp\n"
                         f"mv {receipt.name}.tmp node_modules/{receipt.name}\nexit 1\n")
    else:
        setup.write_text(setup.read_text().replace('1.2.3', '1.2.4'))
    assert lane_ready(repo, env).returncode == 1
    assert (tool / "node_modules/@example/dep/package.json").is_file()
    assert not receipt.exists()
    assert lane_ready(repo, env, "--check").returncode == 1


def test_bun_is_provisioned_at_the_exact_package_manager_pin_only_on_setup(tmp_path):
    repo, env = bun_repo(
        tmp_path,
        bun='[[ $* == --version ]] && cat "$HOME/bun-version"',
        npm='printf "%s\n" "$*" > "$HOME/npm-called"; [[ ${*: -1} == bun@1.4.5 ]] && echo 1.4.5 > "$HOME/bun-version"',
    )
    (repo / ".bun-version").unlink()
    package = repo / "tool/package.json"
    package.write_text(json.dumps(json.loads(package.read_text()) | {"packageManager": "bun@1.4.5"}))
    (tmp_path / "bun-version").write_text("1.3.0\n")
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1 and "1.3.0" in run.stderr and "1.4.5" in run.stderr
    assert not (tmp_path / "npm-called").exists() and not (repo / "tool/setup-ran").exists()
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "npm-called").read_text() == f"install --global --prefix {tmp_path}/.local --no-fund --no-audit bun@1.4.5\n"
    assert lane_ready(repo, env, "--check").returncode == 0


@pytest.mark.parametrize("pin, error", [("latest", "x.y.z"), ("1.3.0", "Bun pins disagree")])
def test_bun_conflicting_or_inexact_pins_are_reported_without_installing(tmp_path, pin, error):
    repo, env = bun_repo(tmp_path)
    package = repo / "tool/package.json"
    package.write_text(json.dumps(json.loads(package.read_text()) | {"packageManager": f"bun@{pin}"}))
    run = lane_ready(repo, env)
    assert run.returncode == 1 and error in run.stderr
    assert not (tmp_path / "npm-called").exists() and not (repo / "tool/setup-ran").exists()


def test_a_legacy_pnpm_tool_can_share_a_checkout_with_a_bun_tool(tmp_path):
    repo, env = bun_repo(tmp_path)
    legacy = repo / "legacy"
    legacy.mkdir()
    (legacy / "package.json").write_text('{"packageManager":"pnpm@10.32.1"}')
    (legacy / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    (legacy / "bun.lock").write_text((repo / "tool/bun.lock").read_text())
    (legacy / "setup.sh").write_text("mkdir -p node_modules && touch node_modules/.modules.yaml\n")
    subprocess.run(["git", "-C", repo, "add", "legacy"], check=True, env=env)
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert (legacy / "node_modules/.modules.yaml").is_file()
    assert not (legacy / "node_modules/.bun-install-receipt.json").exists()
    assert (repo / "tool/node_modules/.bun-install-receipt.json").is_file()
    assert lane_ready(repo, env, "--check").returncode == 0


def test_unpinned_pnpm_tool_gets_the_default_shim_only_during_setup(tmp_path):
    repo, env = repo_for_the_hook(
        tmp_path,
        packages={
            "tool/package.json": '{"name":"legacy-tool"}',
            "tool/pnpm-lock.yaml": "lockfileVersion: '9.0'\nimporters:\n  .: {}\n",
            "tool/setup.sh": "pnpm install --frozen-lockfile && touch setup-ran\n",
        },
    )
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", ".githooks"], check=True, env=env)
    fake_bin = tmp_path / "bin"
    for command in ("bash", "sh", "dirname", "git", "python3", "cut", "sort", "sed", "ln", "mkdir", "touch"):
        (fake_bin / command).symlink_to(shutil.which(command))
    shim = tmp_path / ".local/bin/pnpm"
    shim.parent.mkdir(parents=True)
    env["PATH"] = f"{shim.parent}:{fake_bin}"
    default_pnpm = tmp_path / "default-pnpm"
    (fake_bin / "pnpm").rename(default_pnpm)
    default_pnpm.write_text(
        "#!/bin/bash\ncase $1 in\n"
        "  --version) echo 10.32.1;;\n"
        "  install) mkdir -p node_modules && touch node_modules/.modules.yaml;;\n"
        "  --config.verify-deps-before-run=error) [[ -f node_modules/.modules.yaml ]];;\n"
        "  *) exit 1;;\nesac\n"
    )
    (fake_bin / "corepack").write_text(
        '#!/bin/bash\n[[ $1 == enable && $2 == --install-directory && $4 == pnpm ]] && ln -s "$HOME/default-pnpm" "$3/pnpm"\n'
    )

    check = lane_ready(repo, env, "--check")
    assert check.returncode == 1 and "tool/ is not installed" in check.stderr
    assert not shim.exists() and not (repo / "tool/node_modules").exists()
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert shim.is_symlink() and (repo / "tool/node_modules/.modules.yaml").is_file()
    setup_marker = repo / "tool/setup-ran"
    setup_marker.unlink()
    assert lane_ready(repo, env, "--check").returncode == 0
    assert not setup_marker.exists()


def test_a_check_names_what_the_pre_push_hook_lacks_and_changes_nothing(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, node=True)
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1
    for said in ("node is v22.0.0; .nvmrc names 24.22.1", "pnpm in web/ is not 10.32.1", "pnpm --dir web/ fails from the repo root",
                 "has no pre-push", "tool/ is not installed as its pnpm-lock.yaml says"):  # fmt: skip
        assert said in run.stderr
    assert "other/" not in run.stderr
    assert not (tmp_path / "corepack").exists() and not (repo / "tool/node_modules").exists() and not hooks_path(repo, env)


def test_a_lane_is_made_ready_for_the_pre_push_hook_and_then_checks_clean(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, node=True)
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "node-ok").exists()  # n ran, for the Node .nvmrc names
    # All three packages pin one pnpm, so it is the default as well.
    assert (tmp_path / "corepack").read_text().splitlines() == [
        f"enable --install-directory {tmp_path}/.local/bin pnpm", "prepare pnpm@10.32.1 --activate",
    ]
    assert hooks_path(repo, env) == ".githooks"
    assert (repo / "tool/node_modules").is_dir()
    assert lane_ready(repo, env, "--check").returncode == 0


def test_pnpm_versions_that_differ_are_each_fetched_and_none_is_made_the_default(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "landing/package.json").write_text('{"packageManager": "pnpm@9.0.0"}')
    lane_ready(repo, env)
    assert sorted((tmp_path / "corepack").read_text().splitlines()) == [
        f"enable --install-directory {tmp_path}/.local/bin pnpm", "prepare pnpm@10.32.1", "prepare pnpm@9.0.0",
    ]
    # From the root corepack picks one version for every --dir, so no folder is asked about from there.
    assert "--dir|" not in (tmp_path / "pnpm-calls").read_text()


def test_a_worktree_is_made_ready_in_itself_and_the_hook_is_set_in_the_clone_it_belongs_to(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    tree = tmp_path / "tree"
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", tree], check=True, env=env)
    run = lane_ready(tree, env)
    assert run.returncode == 0, run.stderr
    assert (tree / "tool/node_modules").is_dir() and not (repo / "tool/node_modules").exists()
    assert hooks_path(repo, env)
    assert lane_ready(tree, env, "--check").returncode == 0


def test_pnpm_is_asked_only_about_the_folders_that_pin_it(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    assert lane_ready(repo, env).returncode == 0
    calls = (tmp_path / "pnpm-calls").read_text()
    assert "--dir|web/|root|" in calls
    assert "--dir||" not in calls  # no empty last record, so no folder named ""


@pytest.mark.parametrize(
    "nvmrc, node_ok, said",
    [
        pytest.param("22", False, "", id="a major matches the major node already has"),
        pytest.param("lts/*", True, "", id="an alias is always resolved by n"),
        pytest.param("v22.0", False, "", id="a minor, with its v"),
        pytest.param("22.0.0", False, "", id="an exact version matches"),
        pytest.param("24", True, "", id="a major node lacks is installed by n"),
        pytest.param("20", True, "node is v24.22.1; .nvmrc names 20", id="a major n did not give is still named"),
        pytest.param("22.0.1", True, "node is v24.22.1; .nvmrc names 22.0.1", id="an exact version is not a prefix"),
    ],
)  # fmt: skip
def test_nvmrc_is_compared_by_what_it_names(tmp_path, nvmrc, node_ok, said):
    repo, env = repo_for_the_hook(tmp_path, node=nvmrc)
    run = lane_ready(repo, env)
    assert (tmp_path / "node-ok").exists() == node_ok  # n runs only when node does not match
    assert (said in run.stderr) if said else (run.returncode == 0 and "node is" not in run.stderr), run.stderr


def test_a_mise_listing_that_fails_is_a_problem_not_an_empty_list(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, mise="[[ $1 != ls ]] || exit 3")
    (repo / "mise.toml").write_text("[tools]\n")
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1
    assert "mise ls --missing failed" in run.stderr


def test_mise_tools_that_are_missing_are_named(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, mise='[[ $1 != ls ]] || echo "python 3.14 missing"')
    (repo / "mise.toml").write_text("[tools]\n")
    run = lane_ready(repo, env, "--check")
    assert "mise tools not installed: python 3.14 missing" in run.stderr


@pytest.mark.parametrize("set_to", ["/nonexistent", "elsewhere"])
def test_a_hooks_path_that_does_not_hold_the_hook_is_replaced(tmp_path, set_to):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "elsewhere").mkdir()
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", set_to], check=True, env=env)
    assert "has no pre-push" in lane_ready(repo, env, "--check").stderr
    assert hooks_path(repo, env) == set_to  # a check changes nothing
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert hooks_path(repo, env) == ".githooks"


def test_a_folder_that_is_not_there_stops_it(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    run = lane_ready(repo, env, "--check", str(tmp_path / "nonexistent"))
    assert run.returncode == 1
    assert "ready for the pre-push hook" not in run.stderr + run.stdout


def test_a_hooks_path_with_some_other_hook_is_replaced(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    other = tmp_path / "other-hooks"
    other.mkdir()
    (other / "pre-push").write_text("#!/bin/sh\nexit 0  # not the repo's\n")
    (other / "pre-push").chmod(0o755)
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", str(other)], check=True, env=env)
    assert "which is not the repo's .githooks/pre-push" in lane_ready(repo, env, "--check").stderr
    assert lane_ready(repo, env).returncode == 0
    assert hooks_path(repo, env) == ".githooks"


def test_check_passes_an_alias_only_once_n_has_resolved_it(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, node="lts/*")
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1
    assert "not what n last resolved .nvmrc's alias lts/* to" in run.stderr
    assert lane_ready(repo, env).returncode == 0
    assert lane_ready(repo, env, "--check").returncode == 0


def test_a_failed_n_leaves_no_record_for_check(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, node="lts/*")
    assert lane_ready(repo, env).returncode == 0
    (tmp_path / "bin/n").write_text("#!/bin/bash\nexit 1\n")
    assert lane_ready(repo, env).returncode == 1
    assert lane_ready(repo, env, "--check").returncode == 1


def test_a_pnpm_older_than_10_is_named_not_trusted(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    assert lane_ready(repo, env).returncode == 0
    (tmp_path / "bin/pnpm").write_text("#!/bin/bash\n[[ $1 != --version ]] || echo 9.15.0\n")  # ignores the setting
    run = lane_ready(repo, env, "--check")
    assert run.returncode != 0 and "tool/ pins pnpm 9.15.0, older than 10" in run.stderr


def test_check_does_not_read_the_makefile(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "Makefile").write_text(f"X := $(shell touch {tmp_path}/made)\ninstall-hooks:\n\ttrue\n")
    assert lane_ready(repo, env, "--check").returncode == 1
    assert not (tmp_path / "made").exists()


def test_check_keeps_corepack_offline(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (tmp_path / "bin/pnpm").write_text(f'#!/bin/bash\necho "$COREPACK_ENABLE_NETWORK" > {tmp_path}/net; exit 1\n')
    lane_ready(repo, env, "--check")
    assert (tmp_path / "net").read_text() == "0\n"


def test_a_hook_without_its_execute_bit_is_named(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / ".githooks" / "pre-push").chmod(0o644)
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", ".githooks"], check=True, env=env)
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1
    assert "pre-push: it is not executable" in run.stderr


def test_a_worktree_whose_branch_changes_the_hook_runs_its_own(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    tree = tmp_path / "tree"
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", tree], check=True, env=env)
    (tree / ".githooks/pre-push").write_text("#!/bin/sh\nexit 1  # this branch's hook\n")
    assert lane_ready(tree, env).returncode == 0
    run = subprocess.run(["git", "-C", tree, "hook", "run", "pre-push"], check=False, env=env)
    assert run.returncode == 1  # the branch's hook ran, not the clone's


def test_a_failed_make_install_hooks_is_not_counted_when_the_hook_runs_anyway(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "Makefile").write_text("install-hooks:\n\tfalse\n")
    assert lane_ready(repo, env).returncode == 0
    assert hooks_path(repo, env) == ".githooks"


def test_a_venv_that_does_not_match_the_lock_is_named(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, uv='[[ " $* " != *" --check "* ]] || exit 1')
    (repo / "uv.lock").write_text("")
    run = lane_ready(repo, env, "--check")
    assert "does not match uv.lock" in run.stderr


def test_a_hooks_path_that_holds_the_hook_is_left_alone(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", ".githooks"], check=True, env=env)
    assert lane_ready(repo, env).returncode == 0
    assert hooks_path(repo, env) == ".githooks"


@pytest.mark.parametrize(
    "shebang",
    [
        pytest.param("#!/usr/bin/env bash\n", id="bash named, not executable"),
        pytest.param("#!{tmp}/bin/interp\n", id="another interpreter, executable, run as itself"),
    ],
)  # fmt: skip
def test_setup_sh_runs_under_its_own_interpreter(tmp_path, shebang):
    # Under sh, a bash in posix mode or a dash with no [[ at all, the second line fails and no node_modules appears.
    repo, env = repo_for_the_hook(tmp_path, interp="mkdir -p node_modules && touch node_modules/.modules.yaml")
    setup = repo / "tool/setup.sh"
    setup.write_text(shebang.format(tmp=tmp_path) + "[[ $SHELLOPTS != *posix* ]] && mkdir -p node_modules && touch node_modules/.modules.yaml\n")
    setup.chmod(0o755 if "interp" in shebang else 0o644)
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert (repo / "tool/node_modules").is_dir()


def test_the_repos_setup_gets_none_of_the_lanes_logins(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "tool/setup.sh").write_text(f"env > {tmp_path}/seen; mkdir -p node_modules && touch node_modules/.modules.yaml\n")
    logins = ["GH_TOKEN", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY",
              "CLAUDE_CODE_OAUTH_TOKEN", "LANE_CODEX_TOKEN", "LANE_AGY_TOKEN", "CURSOR_AUTH_TOKEN", "LANE_PROXY_KEY", "LANE_TAILSCALE_KEY", "LANES_DATABASE_URL"]  # fmt: skip
    run = lane_ready(repo, env | {v: "s3cret" for v in logins} | {"NODE_EXTRA_CA_CERTS": "/etc/ca.pem"})
    assert run.returncode == 0, run.stderr
    seen = (tmp_path / "seen").read_text()
    assert [v for v in logins if f"{v}=" in seen] == []
    assert "s3cret" not in seen and "s3cret" not in run.stderr
    assert "NODE_EXTRA_CA_CERTS=/etc/ca.pem" in seen  # only the logins go


def test_a_repo_is_prepared_where_docker_hands_git_a_setting_in_the_environment(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    run = lane_ready(repo, env | {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "include.path", "GIT_CONFIG_VALUE_0": f"{tmp_path}/none"})
    assert run.returncode == 0, run.stderr


def test_git_uses_the_login_gh_saved_where_the_environments_own_needs_a_dropped_token(tmp_path):
    """The sandbox service clears the saved helpers and sets one that reads GITHUB_TOKEN, which the repo's setup never sees."""
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "tool/setup.sh").write_text(
        f"printf 'protocol=https\\nhost=github.com\\n\\n' | git credential fill > {tmp_path}/login; mkdir -p node_modules && touch node_modules/.modules.yaml\n"
    )
    commands = tmp_path / "commands"
    commands.mkdir()
    for name, body in {"gh": "echo username=x; echo password=saved", "service": 'test -z "$GITHUB_TOKEN" || { echo username=x; echo password=token; }'}.items():
        (commands / name).write_text(f"#!/bin/sh\n{body}\n")
        (commands / name).chmod(0o755)
    helper = "credential.https://github.com.helper"
    service = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": helper, "GIT_CONFIG_VALUE_0": "", "GIT_CONFIG_KEY_1": helper, "GIT_CONFIG_VALUE_1": f"{commands}/service"}
    run = lane_ready(repo, env | service | {"PATH": f"{commands}:{env['PATH']}", "GITHUB_TOKEN": "s3cret", "GIT_TERMINAL_PROMPT": "0"})
    assert run.returncode == 0, run.stderr
    assert "password=saved" in (tmp_path / "login").read_text()


@pytest.mark.parametrize("args", [("--help",), ("-h",), ("--check", "--help"), ("--check", "-h"), ("--help", "--check"), ("-h", "--check")])
def test_lane_ready_help_prints_usage_and_exits_zero_without_cd(tmp_path, args):
    run = lane_ready(tmp_path, {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}, *args)
    assert run.returncode == 0
    assert run.stdout.strip() == "Usage: lane-ready [--check] [folder]"
    assert run.stderr == ""


def test_a_seats_shell_goes_out_through_dockers_proxy_where_there_is_one(tmp_path):
    """On a machine of your own Docker adds a key only to a request sent through its proxy, which its cloud does not name."""
    start = (HERE / "bin/lane-start").read_text()
    step = "for v in HTTP_PROXY" + start.split("for v in HTTP_PROXY")[1].split("\ndone > ~/.lane-env\n")[0] + "\ndone > ~/.lane-env\n"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
    shell = ["bash", "-c", '. ~/.lane-env; echo "${HTTPS_PROXY-none} ${http_proxy-none} ${NO_PROXY-none}"']
    for names, out in (({"HTTPS_PROXY": "http://p:1", "http_proxy": "http://p:1", "NO_PROXY": "a,b"}, "http://p:1 http://p:1 a,b"), ({}, "none none none")):
        subprocess.run(["bash", "-c", step], env=env | names, check=True)
        assert subprocess.run(shell, env=env, capture_output=True, text=True, check=True).stdout.strip() == out


def test_a_lanes_shells_have_what_its_slack_tab_needs(tmp_path):
    start = (HERE / "bin/lane-start").read_text()
    step = "for v in HTTP_PROXY" + start.split("for v in HTTP_PROXY")[1].split("\ndone > ~/.lane-env\n")[0] + "\ndone > ~/.lane-env\n"
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"]}
    subprocess.run(["bash", "-c", step], env=env | {"TEAM_SLACK_TOKEN": "xoxb-made-up", "TEAM_SLACK_USER": "U1"}, check=True)
    shell = ["bash", "-c", '. ~/.lane-env; echo "${TEAM_SLACK_TOKEN-none} ${TEAM_SLACK_USER-none}"']
    assert subprocess.run(shell, env=env, capture_output=True, text=True, check=True).stdout.strip() == "xoxb-made-up U1"


def test_a_lane_prepares_its_repo():
    assert '"$ready" ||' in (HERE / "bin" / "lane-repo").read_text()  # the absolute path, resolved before lane-repo changes folder


def setup_check(tmp_path: Path, gateway: str) -> str:
    """The setup_check lane-start writes into the run's team.toml, for a lane with or without an MCP gateway."""
    start = (HERE / "bin/lane-start").read_text().splitlines()
    first = next(i for i, x in enumerate(start) if x.startswith('check="lane-ready --check"'))
    run = tmp_path / "team.toml"
    run.write_text((HERE.parent / "templates/team-run/team.toml").read_text())
    script = "\n".join([f"run={run}", *start[first : first + 4]])
    subprocess.run(["bash", "-c", script], env={"PATH": os.environ["PATH"], "MCP_GATEWAY_URL": gateway}, check=True)
    return tomllib.loads(run.read_text())["setup_check"]


@pytest.mark.parametrize("mcp, ready", [(0, 0), (1, 0), (0, 1)], ids=["both pass", "a CLI lacks the tracker", "the hook lacks a tool"])
def test_the_runs_setup_check_runs_both_checks_and_fails_on_either(tmp_path, mcp, ready):
    check = setup_check(tmp_path, "http://gateway")
    env = fake(tmp_path, **{"lane-mcp": f"echo mcp $* >> {tmp_path}/ran; exit {mcp}", "lane-ready": f"echo ready $* >> {tmp_path}/ran; exit {ready}"})
    run = subprocess.run(["bash", "-c", check], env=env, capture_output=True, text=True)
    assert (run.returncode == 0) == (mcp == ready == 0)
    assert (tmp_path / "ran").read_text() == "mcp --check\nready --check\n"  # each says what it finds, whatever the other did


def test_a_lane_made_with_no_mcp_servers_checks_only_the_hook(tmp_path):
    check = setup_check(tmp_path, "")
    env = fake(tmp_path, **{"lane-mcp": f"echo mcp $* >> {tmp_path}/ran; exit 1", "lane-ready": f"echo ready $* >> {tmp_path}/ran"})
    assert subprocess.run(["bash", "-c", check], env=env).returncode == 0
    assert (tmp_path / "ran").read_text() == "ready --check\n"


def test_a_tool_whose_setup_failed_halfway_is_not_ready_because_node_modules_exists(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "tool/setup.sh").write_text("mkdir -p node_modules\nexit 1\n")
    assert lane_ready(repo, env).returncode == 1
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1
    assert "tool/ is not installed as its pnpm-lock.yaml says" in run.stderr


def test_a_package_json_that_splits_packagemanager_across_lines_still_pins_pnpm(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "landing/package.json").write_text('{\n  "packageManager":\n    "pnpm@9.0.0"\n}\n')
    (repo / "tool/package.json").write_text("not json at all")  # pins nothing, and does not stop the rest
    lane_ready(repo, env)
    assert sorted((tmp_path / "corepack").read_text().splitlines()) == [
        f"enable --install-directory {tmp_path}/.local/bin pnpm", "prepare pnpm@10.32.1", "prepare pnpm@9.0.0",
    ]


def test_a_copy_of_the_hook_in_the_shared_hooks_folder_is_not_the_checkouts_own(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    shutil.copy(repo / ".githooks/pre-push", repo / ".git/hooks/pre-push")  # what a `make install-hooks` that copies leaves
    (repo / ".git/hooks/pre-push").chmod(0o755)
    run = lane_ready(repo, env, "--check")
    assert run.returncode == 1
    assert "a copy of the repo's hook" in run.stderr
    assert lane_ready(repo, env).returncode == 0
    assert hooks_path(repo, env) == ".githooks"


def test_a_setup_script_that_moves_the_hooks_path_does_not_leave_the_hook_unrun(tmp_path):
    repo, env = repo_for_the_hook(tmp_path)
    (repo / "tool/setup.sh").write_text("mkdir -p node_modules && touch node_modules/.modules.yaml\ngit config core.hooksPath /nonexistent\n")
    run = lane_ready(repo, env)
    assert run.returncode == 0, run.stderr
    assert hooks_path(repo, env) == ".githooks"
    assert lane_ready(repo, env, "--check").returncode == 0


def test_worktrees_with_different_node_aliases_each_keep_their_own_record(tmp_path):
    repo, env = repo_for_the_hook(tmp_path, node="lts/*")
    tree = tmp_path / "tree"
    subprocess.run(["git", "-C", repo, "worktree", "add", "-q", tree], check=True, env=env)
    (tree / ".nvmrc").write_text("node\n")
    assert lane_ready(repo, env).returncode == 0
    assert lane_ready(tree, env).returncode == 0
    assert lane_ready(repo, env, "--check").returncode == 0  # the tree's record did not replace the clone's
    assert lane_ready(tree, env, "--check").returncode == 0


def test_lane_repo_prepares_the_repo_when_it_is_run_by_a_relative_path(tmp_path):
    env = fake(tmp_path)
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = a\n\temail = a@example.com\n")
    repo = tmp_path / "one/project"
    subprocess.run(["git", "init", "-q", repo], check=True, env=env)
    subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
    run = subprocess.run(["./lane-repo", f"file://{repo}"], cwd=HERE / "bin", check=False, env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "lane-ready: ready for the pre-push hook" in run.stderr


def test_lane_done_refuses_while_the_board_has_work_left(tmp_path):
    (tmp_path / ".lane.json").write_text('{"lineup": "billing-board", "store": "postgresql:///rex_agent_team?port=5433"}')
    (tmp_path / "plugin" / "bin").mkdir(parents=True)
    board = tmp_path / "plugin" / "bin" / "board"
    board.write_text('#!/bin/bash\n[[ $* == "left --end" ]] && echo "- PR 7 (T2) is not merged" && exit 1\n')
    board.chmod(0o755)
    env = fake(tmp_path, psql=f"cat > {tmp_path}/sql") | {"TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(tmp_path / "plugin")}
    run = subprocess.run([HERE / "bin/lane-done"], env=env, capture_output=True, text=True)
    assert run.returncode == 1 and "PR 7 (T2) is not merged" in run.stderr
    assert not (tmp_path / "sql").exists()


@pytest.mark.parametrize(
    "check, says, board_calls",
    [
        ("echo 0", "the end was not recorded", ["left --end", "left --resume"]),
        ("echo 1", "board stays closed", ["left --end"]),  # the insert committed after all
        ("exit 2", "board stays closed", ["left --end"]),  # the note could not be checked
    ],
)
def test_lane_done_opens_the_board_again_only_when_its_end_is_surely_not_recorded(tmp_path, check, says, board_calls):
    (tmp_path / ".lane.json").write_text('{"lineup": "billing-board", "store": "postgresql:///rex_agent_team?port=5433"}')
    psql = f'q=$(cat); [[ $q == *"count(*)"* ]] || exit 3; {check}'
    env = fake(tmp_path, psql=psql, board=f'echo "$*" >> {tmp_path}/board')
    env |= {"TEAM_SEAT": "orchestrator", "LANE_PLUGIN": str(tmp_path)}
    run = subprocess.run([HERE / "bin/lane-done"], env=env, capture_output=True, text=True)
    assert run.returncode == 1 and says in run.stderr
    assert (tmp_path / "board").read_text().splitlines() == board_calls


@pytest.mark.parametrize("origin", [
    "https://github.com/o/r.git", "git@github.com:o/r.git", "ssh://git@github.com/o/r.git", "https://github.com/o/r",
])  # fmt: skip
def test_lane_start_keeps_the_repo_for_every_seat(origin):
    """board ready and board outcome read GH_REPO when a carried worktree is gone: a given one is kept, else
    it comes from the clone's origin, in each form lane-repo clones."""
    start = (HERE / "bin/lane-start").read_text()
    assert "GH_REPO" in start.split("for v in")[1].split("; do")[0]
    (test,) = [line.strip() for line in start.splitlines() if "$origin =~" in line]
    line = test.removeprefix("if ").removesuffix("; then")
    got = subprocess.run(["bash", "-c", f'origin={origin}; {line} && echo "${{BASH_REMATCH[2]%.git}}"'],
                         capture_output=True, text=True)  # fmt: skip
    assert got.stdout.strip() == "o/r"


GATEWAY = "http://gateway.example:8811/mcp"
SEAT_CLIS = ("codex", "agy", "grok", "pi")


def mcp_env(tmp_path, cli=None, broken=False):
    """An isolated PATH with system helpers and at most one agent CLI."""
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in ("bash", "jq", "awk", "mkdir", "touch", "mktemp", "cp", "rm"):
        (commands / name).symlink_to(shutil.which(name))
    if cli:
        binary = commands / cli
        binary.write_text(f'#!/bin/bash\necho "$*" >> "$HOME/calls"\n'
                          f'[[ $* != "mcp list" ]] || {{ {"exit 1" if broken else "echo docker; exit 0"}; }}\n'
                          f'exit {1 if broken else 0}\n')
        binary.chmod(0o755)
    return {"PATH": str(commands), "HOME": str(tmp_path)}


def test_mcp_with_only_claude_creates_its_missing_config(tmp_path):
    """A partial image gets Claude's server without attempts to set up other CLIs."""
    env = mcp_env(tmp_path, "claude")
    script = HERE / "bin/lane-mcp"
    setup = subprocess.run([script, GATEWAY], env=env, capture_output=True, text=True)
    assert (setup.returncode, setup.stdout, setup.stderr) == (0, "", "")
    assert json.loads((tmp_path / ".claude.json").read_text()) == {
        "mcpServers": {"docker": {"type": "http", "url": GATEWAY}}
    }
    assert not (tmp_path / ".codex").exists()
    check = subprocess.run([script, "--check"], env=env, capture_output=True, text=True)
    assert (check.returncode, check.stdout, check.stderr) == (0, "", "")


@pytest.mark.parametrize("cli", SEAT_CLIS)
def test_mcp_with_one_non_claude_cli_skips_absent_clis(tmp_path, cli):
    env = mcp_env(tmp_path, cli)
    script = HERE / "bin/lane-mcp"
    setup = subprocess.run([script, GATEWAY], env=env, capture_output=True, text=True)
    assert (setup.returncode, setup.stdout, setup.stderr) == (0, "", "")
    assert not (tmp_path / ".claude.json").exists()
    if cli == "codex":
        assert tomllib.loads((tmp_path / ".codex/config.toml").read_text()) == {"mcp_servers": {"docker": {"url": GATEWAY}}}
    else:
        args = {"agy": "mcp add docker", "grok": "mcp add --scope user --transport http docker", "pi": "mcp add docker --url"}
        assert (tmp_path / "calls").read_text().splitlines() == [f"{args[cli]} {GATEWAY}"]
        assert not (tmp_path / ".codex").exists()
    check = subprocess.run([script, "--check"], env=env, capture_output=True, text=True)
    assert (check.returncode, check.stdout, check.stderr) == (0, "", "")


@pytest.mark.parametrize("arg", [GATEWAY, "--check"])
def test_mcp_says_when_no_cli_is_installed(tmp_path, arg):
    env = mcp_env(tmp_path)
    run = subprocess.run([HERE / "bin/lane-mcp", arg], env=env, capture_output=True, text=True)
    assert (run.returncode, run.stdout, run.stderr) == (0, "", "lane-mcp: no supported CLIs installed\n")
    assert not (tmp_path / ".claude.json").exists()
    assert not (tmp_path / ".codex").exists()


def test_mcp_preserves_existing_claude_settings_on_repeated_setup(tmp_path):
    env = mcp_env(tmp_path, "claude")
    settings = tmp_path / ".claude.json"
    settings.write_text('{"projects": {"example": {}}, "mcpServers": {"other": {"url": "http://other"}}}')
    script = HERE / "bin/lane-mcp"
    for _ in range(2):
        run = subprocess.run([script, GATEWAY], env=env, capture_output=True, text=True)
        assert (run.returncode, run.stderr) == (0, "")
    assert json.loads(settings.read_text()) == {
        "projects": {"example": {}}, "mcpServers": {"other": {"url": "http://other"}, "docker": {"type": "http", "url": GATEWAY}}
    }


@pytest.mark.parametrize(("cli", "name"), [("codex", "Codex"), ("agy", "Antigravity"), ("grok", "Grok"), ("pi", "pi")])
def test_mcp_reports_an_installed_cli_that_lacks_the_server(tmp_path, cli, name):
    env = mcp_env(tmp_path, cli, broken=True)
    script = HERE / "bin/lane-mcp"
    setup = subprocess.run([script, GATEWAY], env=env, capture_output=True, text=True)
    assert (setup.returncode, setup.stderr) == (0, f"lane-mcp: {name} seats have no MCP servers\n")
    check = subprocess.run([script, "--check"], env=env, capture_output=True, text=True)
    assert (check.returncode, check.stderr) == (1, f"lane-mcp: {name} seats have no tracker tools\n")


@pytest.mark.parametrize(
    ("broken", "named"), [(None, None), ("agy", "Antigravity")], ids=["every CLI takes it", "one CLI refuses"]
)
def test_every_seats_cli_gets_the_lanes_mcp_servers(tmp_path, broken, named):
    said = tmp_path / "said"
    lists = 'if [[ $* == "mcp list" ]]; then echo "NAME  URL"; [[ %s == %s ]] || echo "docker  %s"; exit 0; fi; '
    env = fake(tmp_path, claude="", **{c: lists % (c, broken, GATEWAY) + f'echo "{c} $*" >> {said}; [[ {c} != {broken} ]]' for c in SEAT_CLIS})
    (tmp_path / ".claude.json").write_text('{"projects": {}}')
    run = subprocess.run([HERE / "bin/lane-mcp", GATEWAY], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert json.loads((tmp_path / ".claude.json").read_text())["mcpServers"]["docker"] == {"type": "http", "url": GATEWAY}
    calls = said.read_text().splitlines()
    assert [c.split()[0] for c in calls] == [c for c in SEAT_CLIS if c != "codex"]
    assert all(GATEWAY in c and " mcp add " in f" {c} " for c in calls)
    assert "--transport http" in next(c for c in calls if c.startswith("grok "))  # whatever Grok's default
    assert run.stderr == (f"lane-mcp: {named} seats have no MCP servers\n" if named else "")


def test_codex_gets_the_gateway_without_its_add_waiting_for_a_browser(tmp_path):
    """Codex's `mcp add --url` signs in to a server that offers OAuth, and waits for a browser a lane lacks."""
    lists = 'echo "Name  Url"; grep -qx "\\[mcp_servers.docker\\]" "$HOME/.codex/config.toml" && echo "docker  x"; exit 0'
    codex = f'if [[ $* == "mcp list" ]]; then {lists}; fi; [[ $1 != mcp ]] || sleep 30'
    env = fake(tmp_path, claude="", codex=codex, agy="", grok="", pi="")
    (tmp_path / ".claude.json").write_text("{}")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/config.toml").write_text(
        'model = "m"\n\n[mcp_servers.docker]\nurl = "http://old/mcp"\n\n[mcp_servers.docker.env]\nA = "1"\n\n[tools]\nweb = true\n'
    )
    run = subprocess.run([HERE / "bin/lane-mcp", GATEWAY], env=env, capture_output=True, text=True, timeout=10)
    assert (run.returncode, run.stderr) == (0, "")
    config = tomllib.loads((tmp_path / ".codex/config.toml").read_text())
    assert config == {"model": "m", "tools": {"web": True}, "mcp_servers": {"docker": {"url": GATEWAY}}}


@pytest.mark.parametrize(
    "seeded",
    ['mcp_servers.docker.url = "http://old/mcp"\nmodel = "m"\n\n\n', '[mcp_servers]\ndocker = { url = "http://old/mcp" }\n\n\n'],
    ids=["dotted", "inline"],
)
def test_a_codex_file_codex_cannot_read_after_the_edit_is_put_back(tmp_path, seeded):
    """A second `docker` server beside a dotted or inline one left Codex unable to read its settings at all."""
    reads = f"'{sys.executable}' -c 'import sys, tomllib; tomllib.load(sys.stdin.buffer)'"
    env = fake(tmp_path, claude="", codex=f'{reads} < "$HOME/.codex/config.toml" && echo "docker  x"', agy="", grok="", pi="")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/config.toml").write_text(seeded)
    run = subprocess.run([HERE / "bin/lane-mcp", GATEWAY], env=env, capture_output=True, text=True)
    assert (run.returncode, run.stderr) == (0, "lane-mcp: Codex seats have no MCP servers\n")
    assert (tmp_path / ".codex/config.toml").read_bytes() == seeded.encode()


def test_codex_keeps_the_new_file_when_it_lists_the_server_and_still_fails(tmp_path):
    """A listed `docker` server proves Codex read the new file, whatever its exit status."""
    env = fake(tmp_path, claude="", codex='echo "docker  x"; exit 1', agy="", grok="", pi="")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/config.toml").write_text('model = "m"\n')
    run = subprocess.run([HERE / "bin/lane-mcp", GATEWAY], env=env, capture_output=True, text=True)
    assert (run.returncode, run.stderr) == (0, "")
    config = tomllib.loads((tmp_path / ".codex/config.toml").read_text())
    assert config == {"model": "m", "mcp_servers": {"docker": {"url": GATEWAY}}}


@pytest.mark.parametrize(
    ("before", "inside"),
    [
        ("a = '''\n[mcp_servers.docker]\nkeep this example\n[example]\n'''\n", ""),
        ('a = """\n[mcp_servers.docker]\nkeep this example\n[example]\n"""\n', ""),
        ('a = """\n\\"""\n[mcp_servers.docker]\n"""\n', ""),
        ('a = """ends in a quote""""\nb = \'\'\'one line\'\'\'\n', ""),
        ('# """ in a comment\na = \'holds """\'\nb = "holds \'\'\'"\n', ""),
        ("", 'note = """\n[mcp_servers.other]\n"""\n'),
    ],
    ids=["literal", "basic", "escaped-quote", "closed-on-its-line", "not-a-string", "in-the-docker-table"],
)
def test_codex_table_headers_are_not_read_inside_a_multiline_string(tmp_path, before, inside):
    """A header written in a multiline string is that string's text; only the real `docker` table is replaced."""
    env = fake(tmp_path, claude="", codex='echo "docker  x"', agy="", grok="", pi="")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/config.toml").write_text(
        f'{before}\n[mcp_servers.docker]\nurl = "http://old/mcp"\n{inside}\n[tools]\nweb = true\n'
    )
    run = subprocess.run([HERE / "bin/lane-mcp", GATEWAY], env=env, capture_output=True, text=True)
    assert (run.returncode, run.stderr) == (0, "")
    config = tomllib.loads((tmp_path / ".codex/config.toml").read_text())
    assert config == tomllib.loads(before) | {"tools": {"web": True}, "mcp_servers": {"docker": {"url": GATEWAY}}}


BARE = ". %s/.lane-env" % "~"  # the line a lane made before the fix wrote


def put_in_shells(persist):
    """lane-start's step that has every shell read $HOME/.lane-env, run on a stand-in for the sandbox's persistent file."""
    start = (HERE / "bin/lane-start").read_text()
    step = start[start.index("persist=/etc/sandbox-persistent.sh") : start.index("# Linear and whatever")]
    run = subprocess.run(["bash", "-c", step.replace("/etc/sandbox-persistent.sh", str(persist))], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_persistent_shell_finds_installed_shims_last_once(tmp_path):
    persist = tmp_path / "persistent.sh"
    persist.touch()
    put_in_shells(persist)
    shims = tmp_path / ".local/share/mise/shims"
    shims.mkdir(parents=True)
    for name in ("installed", "existing"):
        (shims / name).symlink_to(shutil.which("true"))
    env = fake(tmp_path, existing="echo first", mise='touch "$HOME/invoked"')
    script = '. "$1"; . "$1"; existing; command -v installed; echo "$PATH"'
    run = subprocess.run(["bash", "-ec", script, "_", persist], env=env, capture_output=True, text=True)
    assert run.stdout.splitlines() == ["first", str(shims / "installed"), f"{env['PATH']}:{shims}"]
    assert not (tmp_path / "invoked").exists()


@pytest.mark.parametrize("tool", ["file", "lsof"])
def test_lane_image_supplies_tool(tool):
    lines = (HERE / "lane.dockerfile").read_text().replace("\\\n", "").splitlines()
    [step] = [line for line in lines if line.startswith("RUN apt-get update && apt-get install ")]  # every build's own
    assert tool in step.split("apt-get install ", 1)[1].split("&&", 1)[0].split()


def test_a_shell_whose_home_has_no_lane_env_still_starts(tmp_path):
    """A repo's test that starts a shell with its own HOME failed the pre-push hook in every lane (2026-12-13)."""
    persist = tmp_path / "persistent.sh"
    persist.touch()
    put_in_shells(persist)
    line = persist.read_text().strip()
    assert len(line.splitlines()) == 2
    (tmp_path / "empty").mkdir()
    run = subprocess.run(["bash", "-c", line], env={"HOME": str(tmp_path / "empty")}, capture_output=True, text=True)
    assert (run.returncode, run.stderr) == (0, "")
    (tmp_path / "lane").mkdir()
    (tmp_path / "lane/.lane-env").write_text("export X=1\n")
    run = subprocess.run(["bash", "-c", f'{line}; echo "$X"'], env={"HOME": str(tmp_path / "lane")}, capture_output=True, text=True)
    assert run.stdout == "1\n"


def test_a_lane_made_before_swaps_its_bare_line_for_the_guarded_one(tmp_path):
    persist = tmp_path / "persistent.sh"
    persist.write_text(f"export A=1\n{BARE}\nexport B=2\n")
    for _ in range(2):
        put_in_shells(persist)
        lines = persist.read_text().splitlines()
        assert lines[:2] == ["export A=1", "export B=2"]
        assert BARE not in lines
        assert [x for x in lines if "lane-env" in x] == ['if [ -r "$HOME/.lane-env" ]; then . "$HOME/.lane-env"; fi']


def mcp_lists(tmp_path, lacking=None):
    """lane-mcp --check, with each seat CLI's list as it prints one; pi's exits 1, as it does when a server fails."""
    lists = {c: f"echo 'NAME  TYPE  URL'; echo '{'linear' if c == lacking else 'docker'}  http  {GATEWAY}'" for c in SEAT_CLIS}
    lists["pi"] += "; exit 1"
    env = fake(tmp_path, claude="", **{c: f'[[ $* == "mcp list" ]] || exit 9; {body}' for c, body in lists.items()})
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"docker": {"type": "http", "url": GATEWAY}}}))
    return subprocess.run([HERE / "bin/lane-mcp", "--check"], env=env, capture_output=True, text=True)


def test_the_setup_check_names_a_cli_whose_seats_have_no_tracker_tools(tmp_path):
    run = mcp_lists(tmp_path, lacking="grok")
    assert run.returncode == 1
    assert (run.stdout, run.stderr) == ("", "lane-mcp: Grok seats have no tracker tools\n")


def test_the_setup_check_is_quiet_when_every_cli_has_the_tracker(tmp_path):
    run = mcp_lists(tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "", "")


@pytest.mark.parametrize(("arg", "code"), [("--help", 0), ("-h", 0), ("not-a-url", 2)])
def test_lane_mcp_writes_nothing_for_help_or_a_non_url(tmp_path, arg, code):
    """`lane-mcp --help` once wrote '--help' as Claude's gateway URL, and every later Claude seat lost Linear."""
    said = tmp_path / "said"
    env = fake(tmp_path, **{c: f'echo "{c} $*" >> {said}' for c in SEAT_CLIS})
    seeded = json.dumps({"mcpServers": {"docker": {"type": "http", "url": GATEWAY}}})
    (tmp_path / ".claude.json").write_text(seeded)
    run = subprocess.run([HERE / "bin/lane-mcp", arg], env=env, capture_output=True, text=True)
    assert run.returncode == code
    assert (tmp_path / ".claude.json").read_text() == seeded
    assert not said.exists()
    assert ("lane-mcp <gateway url>" in run.stdout) if code == 0 else (run.stderr == f"lane-mcp: {arg} is not a gateway URL\n")


def test_the_setup_check_names_claude_when_its_docker_url_is_not_one(tmp_path):
    env = fake(tmp_path, claude="", **{c: f"echo 'NAME  TYPE  URL'; echo 'docker  http  {GATEWAY}'" for c in SEAT_CLIS})
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"docker": {"type": "http", "url": "--help"}}}))
    run = subprocess.run([HERE / "bin/lane-mcp", "--check"], env=env, capture_output=True, text=True)
    assert (run.returncode, run.stderr) == (1, "lane-mcp: Claude seats have no tracker tools\n")


def build_with_origin(tmp, origin):
    """Run ./build with git's origin `origin` (None: no origin), and return the lane.json it staged."""
    here = tmp / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    url = f'[[ $* != *"remote get-url origin"* ]] || {{ {"echo " + origin if origin else "exit 2"}; exit; }}'
    url += '; [[ $* != *"rev-parse HEAD" ]] || { echo abc123; exit; }; [[ $* != *"rev-parse --show-prefix" ]] || { echo plugins/team/; exit; }'
    docker = f'[[ $1 != build || -e {tmp}/staged.json ]] || cp "${{@: -1}}/lane.json" {tmp}/staged.json'
    env = fake(tmp, docker=docker, git=f"{url}; exec tar -cf - -T /dev/null") | {"TMPDIR": str(tmp)}
    run = subprocess.run([here / "build"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    return json.loads((tmp / "staged.json").read_text())


def test_build_records_where_the_plugin_comes_from_without_its_login(tmp_path):
    staged = build_with_origin(tmp_path, "https://user:tok@example.com/o/plugin.git")
    assert staged["plugin_repo"] == "https://example.com/o/plugin.git"
    assert (staged["plugin_commit"], staged["plugin_path"]) == ("abc123", "plugins/team/")
    assert staged["roster"] == json.loads((HERE / "lane.json").read_text())["roster"]  # the rest as it was


@pytest.mark.parametrize("origin", ["git@github.com:o/plugin.git", "ssh://git@github.com/o/plugin.git"])
def test_build_records_a_github_ssh_origin_as_https(tmp_path, origin):
    assert build_with_origin(tmp_path, origin)["plugin_repo"] == "https://github.com/o/plugin.git"


def test_build_with_no_origin_records_no_plugin_repo(tmp_path):
    assert "plugin_repo" not in build_with_origin(tmp_path, None)


@pytest.mark.parametrize(("platform", "tag"), [("", "lane:latest"), ("linux/amd64", "lane:linux-amd64")],
                         ids=["unset", "amd64"])  # fmt: skip
def test_build_for_another_platform_keeps_its_own_tag(tmp_path, platform, tag):
    """./lane upload sends $image:latest, so a LANE_PLATFORM build never takes that tag; unset, both builds are as before."""
    here = tmp_path / "env"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env", "saved", "*.log"))
    env = fake(tmp_path, docker=f'echo "$*" >> {tmp_path}/docker', git='[[ $* != *"rev-parse HEAD" ]] || { echo abc123; exit; }; exec tar -cf - -T /dev/null')
    env |= {"TMPDIR": str(tmp_path)} | ({"LANE_PLATFORM": platform} if platform else {})
    run = subprocess.run([here / "build", "check"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    # an upload after this build sends an older image, or none, so the build says which tag goes
    assert ("./lane upload sends only lane:latest" in run.stdout) == bool(platform)
    built, checked = re.sub(r"\S*lane-build\.\w+", "STAGE", (tmp_path / "docker").read_text()).splitlines()
    flag = f"--platform {platform} " if platform else ""
    # the commit it packs: ./lane upload reads it back from the image
    assert built == f"build {flag}--pull --progress=plain -f STAGE/lane.dockerfile --target lane --label plugin_commit=abc123 -t {tag} STAGE"
    assert checked == (f"build {flag}--progress=plain -f STAGE/lane.dockerfile --target check --no-cache-filter check "
                       "--output type=cacheonly STAGE")  # fmt: skip


@pytest.mark.parametrize(("cpuinfo", "emulated"), [("vendor_id\t: VirtualApple\n", True), ("CPU implementer\t: 0x61\n", False)],
                         ids=["rosetta", "native"])  # fmt: skip
def test_the_lane_image_borrows_a_working_tar_only_while_rosetta_builds_it(tmp_path, cpuinfo, emulated):
    """Ubuntu's updated tar cannot make nested folders under Rosetta, so Codex's installer failed the linux/amd64 build (2026-12-22)."""
    lines = (HERE / "lane.dockerfile").read_text().replace("\\\n", "").splitlines()
    steps = [i for i, line in enumerate(lines) if line.startswith("RUN ") and "VirtualApple" in line]
    assert len(steps) == 2, "one step puts a working tar on PATH, one takes it away"
    installs = [i for i, line in enumerate(lines) if line.startswith("RUN ") and re.search(r"curl -fsSL|npm install", line)]
    [versions] = [i for i, line in enumerate(lines) if line.startswith("RUN lane-versions")]
    assert steps[0] < min(installs) and max(installs) < steps[1] < versions
    (tmp_path / "cpuinfo").write_text(cpuinfo)
    borrowed = tmp_path / "tar"
    env = fake(tmp_path, sudo='exec "$@"', **{
        "apt-get": f'echo "$*" >> {tmp_path}/apt; [[ $1 != download ]] || echo deb > tar_x_amd64.deb',
        "dpkg-deb": 'cat "${@: -1}"',
        "usr-bin-tar": '[[ $* == "-xO ./usr/bin/tar" ]] && sed "s/^/unpacked /"'})  # fmt: skip
    stand_ins = {"/proc/cpuinfo": tmp_path / "cpuinfo", "/usr/local/bin/tar": borrowed, "/usr/bin/tar": tmp_path / "bin/usr-bin-tar",
                 "/var/lib/apt/lists": tmp_path / "lists", "/tmp": tmp_path}  # fmt: skip
    found = []
    for i in steps:
        real = r"(?<![\w.])(" + "|".join(map(re.escape, stand_ins)) + ")"  # ./usr/bin/tar names a file in the package
        step = re.sub(real, lambda m: str(stand_ins[m[1]]), lines[i].removeprefix("RUN "))
        assert not re.search(r"(^|\s)/(usr|var|etc|proc)/", step), f"this test would run it on the real machine: {step}"
        run = subprocess.run(["sh", "-c", step], cwd=tmp_path, env=env, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
        found.append(borrowed.read_text() if borrowed.exists() and os.access(borrowed, os.X_OK) else None)
    assert found == ["unpacked deb\n" if emulated else None, None] and not borrowed.exists()
    if not emulated:
        assert not (tmp_path / "apt").exists()
        return
    update, download = (tmp_path / "apt").read_text().splitlines()
    # the release's own version: every update of it (…ubuntu0.N) is the one that fails
    assert update == "update" and re.fullmatch(r"download tar=[\d.]+\+dfsg-\d+", download)


@pytest.mark.parametrize("clones", [True, False], ids=["cloned", "clone failed"])
def test_lane_plugin_hands_seats_the_plugin_clone_or_says_why_not(tmp_path, clones):
    repo = f'echo "$LANE_SETUP" > {tmp_path}/setup; echo "Cloning into x..." >&2; echo "$HOME/workspace/plugin"' if clones else 'echo "lane-repo: no GitHub access in this lane" >&2; exit 1'
    env = fake(tmp_path, **{"lane-repo": repo})
    (tmp_path / "lane.json").write_text('{"plugin_repo": "https://example.com/o/plugin.git"}')
    run = subprocess.run([HERE / "bin/lane-plugin", tmp_path / "lane.json"], env=env, capture_output=True, text=True)
    assert run.returncode == 0  # lane-start goes on to start the team either way
    if clones:
        assert run.stdout == f"export LANE_PLUGIN_CHECKOUT={tmp_path}/workspace/plugin\n" and run.stderr == ""
        assert (tmp_path / "setup").read_text() == ":\n"  # the project's own setup is not run in the plugin's clone
    else:
        assert run.stdout == ""
        assert run.stderr == ("lane-start: no clone of the plugin repo https://example.com/o/plugin.git: lane-repo: no GitHub"
                              " access in this lane\n")  # fmt: skip
    start = (HERE / "bin/lane-start").read_text()
    assert start.index('lane-plugin >> "$HOME/.lane-env"') < start.index("exec /opt/lane/plugin/launch/mac")


@pytest.mark.parametrize(("since", "behind"), [("two", 2), ("level", 0), ("unknown", 0), ("elsewhere", 0), ("unrecorded", 0)])
def test_lane_plugin_says_when_the_images_plugin_is_behind_its_repo(tmp_path, since, behind):
    def git(*argv, cwd=tmp_path):
        return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *argv], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout.strip()  # fmt: skip

    def commit(folder):
        (repo / folder).mkdir(parents=True, exist_ok=True)
        (repo / folder / "f").open("a").write("x\n")
        git("add", ".", cwd=repo)
        git("commit", "-qm", folder, cwd=repo)
        return git("rev-parse", "HEAD", cwd=repo)

    repo, clone = tmp_path / "repo", tmp_path / "clone"
    git("init", "-q", "-b", "main", str(repo))
    built = commit("plugins/team")
    for folder in {"two": ["plugins/team"] * 2, "elsewhere": ["plugins/other"]}.get(since, []):
        commit(folder)
    git("clone", "-q", str(repo), str(clone))
    lane = {"plugin_repo": str(repo), "plugin_commit": "f" * 40 if since == "unknown" else built, "plugin_path": "plugins/team/"}
    if since == "unrecorded":  # an image built before this
        lane = {"plugin_repo": str(repo)}
    (tmp_path / "lane.json").write_text(json.dumps(lane))
    env = fake(tmp_path, **{"lane-repo": f"echo {clone}"})
    run = subprocess.run([HERE / "bin/lane-plugin", tmp_path / "lane.json"], env=env, capture_output=True, text=True)
    commit_line = f"export LANE_PLUGIN_COMMIT={lane['plugin_commit']}\n" if since != "unrecorded" else ""
    assert (run.returncode, run.stdout) == (0, f"export LANE_PLUGIN_CHECKOUT={clone}\n{commit_line}")
    assert run.stderr == (f"lane-start: this lane's team plugin is {behind} commits behind its repo; `./build && ./lane upload`,"
                          " then a new lane, runs the newest\n" if behind else "")  # fmt: skip


def test_lane_plugin_with_no_plugin_repo_clones_nothing(tmp_path):
    env = fake(tmp_path, **{"lane-repo": f"touch {tmp_path}/cloned"})
    (tmp_path / "lane.json").write_text("{}")
    run = subprocess.run([HERE / "bin/lane-plugin", tmp_path / "lane.json"], env=env, capture_output=True, text=True)
    assert (run.returncode, run.stdout) == (0, "") and not (tmp_path / "cloned").exists()


def test_up_names_a_missing_sign_in_and_lists_those_that_went_in(tmp_path):
    (tmp_path / "local").mkdir()
    for name in ("auth-admin", "auth-user"):
        (tmp_path / "local" / f"{name}.json").write_text(f'{{"session": "{name}"}}\n')
    did, run = up(tmp_path, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    assert "auth-owner: none from local/sign-in or local/; QA that needs it will block" in run.stderr
    (listed,) = [c for c in did.split("\n> ") if ".lane-sign-ins" in c]
    assert listed == "--cloud exec -i x bash -lc umask 077; cat > $HOME/.lane-sign-ins\nauth-admin\nauth-user\n"
    assert did.index(".lane-sign-ins") < did.index("lane-start")


def test_up_hands_in_every_other_auth_name_saved_in_local_after_the_three(tmp_path):
    (tmp_path / "local").mkdir()
    for name in ("auth-member-a", "auth-user", "auth-Member-b", "auth-admin"):  # auth-Member-b: not a name it takes
        (tmp_path / "local" / f"{name}.json").write_text(f'{{"session": "{name}"}}\n')
    did, run = up(tmp_path, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    went = [c for c in did.split("\n> ") if 'cat > $HOME/"$0".json' in c]
    assert [c.split("\n", 1)[0].rsplit(" ", 1)[1] for c in went] == ["auth-admin", "auth-user", "auth-member-a"]
    assert '"session": "auth-member-a"' in went[2]
    (listed,) = [c for c in did.split("\n> ") if ".lane-sign-ins" in c]
    assert listed.endswith("cat > $HOME/.lane-sign-ins\nauth-admin\nauth-user\nauth-member-a\n")


DOCKER_KEYS = json.dumps([[  # as `sbx secret ls --json` prints them, nested
    {"scope": "global", "name": "github", "secret_type": "token"},
    {"scope": "global", "name": "api-stripe-com", "secret_type": "custom", "hosts": ["api.stripe.com"],
     "env": "STRIPE_SECRET_KEY", "placeholder": "sk_test_lane-placeholder"},
    {"scope": "global", "name": "api-example-com", "secret_type": "custom", "hosts": ["api.example.com", "up.example.com"],
     "env": "EXAMPLE_KEY", "placeholder": "sbx-cs-abc"},
    {"scope": "other-lane", "name": "api-other-com", "secret_type": "custom", "hosts": ["api.other.com"], "env": "OTHER_KEY"},
]])  # fmt: skip


def test_up_lists_each_key_dockers_proxy_holds_by_its_variable_and_hosts_and_never_its_value(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\n", keys=f"echo '{DOCKER_KEYS}'", sent=".lane-keys")
    assert run.returncode == 0, run.stderr
    listed = (tmp_path / "sent").read_text()  # kept apart: the list and the exec that writes it run at once
    assert listed == "STRIPE_SECRET_KEY api.stripe.com\nEXAMPLE_KEY api.example.com up.example.com\n"
    assert "placeholder" not in listed and "sbx-cs" not in listed
    assert did.index(".lane-keys") < did.index("lane-start")


@pytest.mark.parametrize(("dotenv", "on"), [("LANE_SLACK_TOKEN=xoxb-REAL\nLANE_SLACK_USER=U1\n", True), ("LANE_SLACK_TOKEN=xoxb-REAL\n", False)])
def test_up_tells_an_sbx_lane_who_its_slack_bot_asks_and_no_agent_of_its_key(tmp_path, dotenv, on):
    """Docker gives the lane the token's stand-in itself; the list of keys is what agents are told they can use."""
    held = json.dumps([[{"scope": "global", "hosts": ["slack.com"], "env": "TEAM_SLACK_TOKEN"}, {"scope": "global", "hosts": ["a.test"], "env": "A_KEY"}]])
    did, run = up(tmp_path, "LANE_REPO=o/r\n" + dotenv, keys=f"echo '{held}'")
    assert run.returncode == 0, run.stderr
    assert ("export TEAM_SLACK_USER=U1\n" in did) is on
    assert "\nA_KEY a.test\n" in did and "TEAM_SLACK_TOKEN" not in did and "xoxb-REAL" not in did


def test_up_starts_the_lane_when_dockers_keys_cannot_be_listed(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=o/r\n", keys="exit 1")
    assert run.returncode == 0, run.stderr
    assert "lane: could not list Docker's keys for x" in run.stderr
    assert "lane-start" in did


def sign_in(tmp, *args, lanes='[{"name": "x", "id": "sbx_1"}]', owner=None, send_out=""):
    """Run ./lane sign-in with auth-admin, auth-owner (`owner`, when given) and auth-member-a saved in local/; what it
    asked Docker for, and the run."""
    lane_in(tmp)
    (tmp / "local").mkdir()
    for name in ("auth-admin", "auth-owner", "auth-member-a"):
        (tmp / "local" / f"{name}.json").write_text(f'{{"session": "{name}"}}\n')
    if owner is not None:
        (tmp / "local" / "auth-owner.json").write_text(owner)
    log = tmp / "log"
    env = fake(tmp, sbx=f"""/usr/bin/printf '\\n> %s\\n' "$*" >> {log}; case "$*" in *"ls --json"*) echo '{lanes}' ;; *"exec -i"*) cat >> {log} ;; *"send orchestrator"*) printf '%s' {shlex.quote(send_out)} ;; esac""")
    run = subprocess.run([tmp / "lane", "sign-in", *args], check=False, env=env, capture_output=True, text=True)
    return (log.read_text() if log.exists() else ""), run


def test_sign_in_reports_when_its_notice_to_the_lead_was_held(tmp_path):
    _, run = sign_in(tmp_path, "x", "auth-owner", send_out="held: orchestrator has a draft in its prompt\n")
    assert run.returncode == 0
    assert "notice that auth-owner is in was held because x's orchestrator's prompt holds a draft or open prompt" in run.stderr
    assert "could not tell" not in run.stderr


@pytest.mark.parametrize("name", ["auth-owner", "auth-member-a"])  # one of the three, and any other auth-<name>
def test_sign_in_hands_a_running_lane_one_sign_in_and_tells_its_orchestrator(tmp_path, name):
    did, run = sign_in(tmp_path, "x", name)
    assert run.returncode == 0, run.stderr
    went = [c for c in did.split("\n> ") if 'cat > $HOME/"$0".json' in c]
    assert went == [f'--cloud exec -i x bash -lc umask 077; cat > $HOME/"$0".json && echo "$0.json is in, for lane-browser" {name}\n{{"session": "{name}"}}\n']
    (listed,) = [c for c in did.split("\n> ") if ".lane-sign-ins" in c]
    assert listed.startswith("--cloud exec x bash -lc umask 077;") and listed.rstrip().endswith(f" {name}")
    (told,) = [c for c in did.split("\n> ") if "send orchestrator" in c]
    assert "--from minder --when-idle" in told and told.rstrip().endswith(f"{name}.json is in, for lane-browser")


@pytest.mark.parametrize(
    "saved,empty",
    [
        ('{"cookies": [], "origins": []}', True),
        ('{"cookies": [], "note": "marker-7"}', True),  # no origins at all
        ('{"cookies": [{"name": "s", "value": "marker-7"}], "origins": []}', False),
        ('{"cookies": [], "origins": [{"origin": "https://a.example", "localStorage": [{"name": "t", "value": "marker-7"}]}]}', False),
        ("not json marker-7", False),
        ('{"session": "marker-7"}', False),
    ],
)
def test_sign_in_says_when_the_one_it_sends_is_empty_and_sends_it_all_the_same(tmp_path, saved, empty):
    did, run = sign_in(tmp_path, "x", "auth-owner", owner=saved)
    assert run.returncode == 0, run.stderr
    assert ("auth-owner: this sign-in is empty" in run.stderr) == empty
    assert "marker-7" not in run.stderr + run.stdout and f"auth-owner\n{saved}\n" in did
    assert "send orchestrator" in did


@pytest.mark.parametrize(
    "args,code",
    [
        (["x", "root"], 2),
        (["x", "auth-../a"], 2),  # a name that would leave $HOME
        (["x", "auth-Member-a"], 2),
        (["auth-member-a", "x"], 2),  # swapped; the command takes no options, so these are every order
        (["x"], 2),
        (["x", "auth-owner", "more"], 2),
        (["auth-owner", "x"], 2),  # swapped
        (["gone", "auth-owner"], 1),
        (["x", "auth-user"], 1),  # none saved, and no local/sign-in
        (["x", "auth-member-b"], 1),
    ],
)
def test_sign_in_refuses_a_wrong_name_lane_or_argument_count_and_sends_nothing(tmp_path, args, code):
    did, run = sign_in(tmp_path, *args)
    assert run.returncode == code
    assert 'cat > $HOME/"$0".json' not in did and "send orchestrator" not in did
    if code == 2:
        assert "./lane sign-in <lane> <name>" in run.stderr


def test_save_packs_a_registered_worktree_once_and_preserves_its_edits(tmp_path):
    # Exercise the VM's actual Git and tar commands, with no access to the host's processes.
    repo = tmp_path / "workspace/r"
    tree = repo / ".worktrees/fix"
    env = fake(tmp_path, flock="", pg_isready="",
               psql="cat >/dev/null; echo 'events|1'") | {"COPYFILE_DISABLE": "1"}
    (tmp_path / ".lane-env").write_text("export SE_WORKFLOW_ID=wf-id\n")
    (tmp_path / ".gitconfig").write_text("[user]\n name = a\n email = a@example.com\n")
    git("init", "-q", repo, env=env)
    (repo / "tracked").write_text("start\n")
    git("-C", repo, "add", "tracked", env=env)
    git("-C", repo, "commit", "-qm", "base", env=env)
    git("-C", repo, "worktree", "add", "-qb", "fix", tree, env=env)
    (tree / "tracked").write_text("edited\n")
    (tree / "new file").write_text("unsaved")
    (repo / "other").write_text("keep")
    nested = repo / "other checkout"
    git("init", "-q", nested, env=env)
    (nested / ".gitignore").write_text(".env\n")
    git("-C", nested, "add", ".gitignore", env=env)
    git("-C", nested, "commit", "-qm", "local only", env=env)
    (nested / ".env").write_text("ignored")
    (nested / "unfinished").write_text("keep")
    (tmp_path / LOG).parent.mkdir(parents=True)
    (tmp_path / LOG).write_text("trace")
    shm = tmp_path / "shm"
    shm.mkdir()
    script = (HERE / "sync/pack.sh").read_text().replace("/dev/shm", str(shm))
    script = script[:script.index("seat_of()")] + script[script.index("export GIT_OPTIONAL_LOCKS"):]
    packed = subprocess.run(["bash", "-s"], input=script.encode(), capture_output=True, env=env)
    assert packed.returncode == 0, packed.stderr
    with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as saved:
        base = "lane-saved/unpushed/r/workspace/r"
        assert b"+edited" in saved.extractfile(base + "/.worktrees/fix.patch").read()
        child = "lane-saved/unpushed/r/nested/workspace/r/other checkout"
        for name, expected in [(base, "other"), (base + "/.worktrees/fix", "new file"),
                               (child + "/workspace/r/other checkout", "unfinished")]:
            with tarfile.open(fileobj=saved.extractfile(name + ".new-files.tar")) as added:
                assert added.getnames() == [expected]
        assert saved.extractfile(child + "/commits.bundle").read().startswith(b"# v")
        # On the Mac bsdtar reads only the last -T. Check the trace in the VM manifest.
        assert hashlib.sha256(b"trace").hexdigest().encode() in saved.extractfile("lane-saved/files.sha256").read()
        assert saved.extractfile("lane-saved/unpushed/r/commits.bundle").read().startswith(b"# v")
        assert saved.extractfile("lane-saved/workflow_id").read() == b"wf-id\n"


@pytest.mark.parametrize("traced", [True, False])
def test_pack_keeps_the_newest_runs_name_only_on_a_traced_lane(tmp_path, traced):
    env = fake(tmp_path, flock="", pg_isready="", psql="cat >/dev/null; echo 'events|1'") | {"COPYFILE_DISABLE": "1"}
    (tmp_path / ".lane-env").write_text(f"export SE_WORKFLOW_ID={WORKFLOW}\n" if traced else "export GH_REPO=o/r\n")
    for age, name in enumerate(["the last", "the first"]):
        lineup = tmp_path / ".local/state/rex-agent-team/mac/runs" / name / "lineup.json"
        lineup.parent.mkdir(parents=True)
        lineup.write_text("{}")
        os.utime(lineup, (1000 - age, 1000 - age))
    (tmp_path / "shm").mkdir()
    script = (HERE / "sync/pack.sh").read_text().replace("/dev/shm", str(tmp_path / "shm"))
    script = script[:script.index("seat_of()")] + script[script.index("export GIT_OPTIONAL_LOCKS"):]
    packed = subprocess.run(["bash", "-s"], input=script.encode(), capture_output=True, env=env)
    assert packed.returncode == 0, packed.stderr
    with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as saved:
        names = {n for n in saved.getnames() if n in ("lane-saved/workflow_id", "lane-saved/run")}
        assert names == ({"lane-saved/workflow_id", "lane-saved/run"} if traced else set())
        assert not traced or saved.extractfile("lane-saved/run").read() == b"the last\n"


def test_pack_keeps_a_full_save_when_a_lane_env_line_fails(tmp_path):
    (tmp_path / ".lane-env").write_text("export SE_WORKFLOW_ID=wf-id\nexit 1\n")
    sent, _ = packed(tmp_path)
    assert sent[LOG] == b"trace"
    assert "lane-saved/counts" in sent and "lane-saved/files.sha256" in sent
    assert "lane-saved/workflow_id" not in sent


def single_list_pack(script):
    """Give bsdtar both archive lists together because it reads only the last -T."""
    return script.replace('tar -cz --null -C ~ -T "$stage/lane-home" -C "$stage" -T "$stage/lane-shm"',
                          'cp -R lane-saved ~ && cat lane-home lane-shm > all && tar -cz --null -C ~ -T "$stage/all"')


def packed(tmp, **commands):
    """What pack.sh sends from tmp as a lane's home, past the part that stops the team: {name: content}."""
    env = fake(tmp, flock="", pg_isready="", **({"psql": "cat >/dev/null; echo 'events|1'"} | commands)) | {"COPYFILE_DISABLE": "1"}
    (tmp / LOG).parent.mkdir(parents=True, exist_ok=True)
    (tmp / LOG).write_text("trace")
    shm = tmp / "shm"
    shm.mkdir()
    script = (HERE / "sync/pack.sh").read_text().replace("/dev/shm", str(shm))
    script = script.replace("/opt/lane/plugin/scripts/", str(HERE.parent / "scripts") + "/")
    script = script[:script.index("seat_of()")] + script[script.index("export GIT_OPTIONAL_LOCKS"):]
    run = subprocess.run(["bash", "-s"], check=False, input=single_list_pack(script).encode(), capture_output=True, env=env)
    assert run.returncode == 0, run.stderr
    with tarfile.open(fileobj=io.BytesIO(run.stdout)) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}, run.stderr.decode()


@pytest.mark.parametrize(("events", "expected"), [
    ('{"id":"T1","op":"outcome","for_seat":"/home/private","rounds":2}\n', 1),
    ('{"id":"T1","op":"note"}\n', 0),
    ("", None),
    ("{broken\n", None),
])
def test_pack_collects_a_traced_runs_masked_outcomes(tmp_path, events, expected):
    """Archive a nonempty readable board and omit empty or unreadable ones."""
    run = tmp_path / ".local/state/rex-agent-team/mac/runs/current"
    run.mkdir(parents=True)
    (run / "lineup.json").write_text("{}")
    (run / "tickets.jsonl").write_text(events)
    (tmp_path / ".lane-env").write_text(f"export SE_WORKFLOW_ID={WORKFLOW}\n")
    files, _ = packed(tmp_path, timeout='shift; exec "$@"')
    if expected is None:
        assert "lane-saved/outcomes.json" not in files
    else:
        assert "lane-saved/outcomes.json" in files
        report = json.loads(files["lane-saved/outcomes.json"])
        assert report["counts"]["outcome"] == expected
        assert report["seats"] == ([{"seat": "other", "models": [], "pr_rounds": 2,
                                    "outcome": 1, "round": 0, "finding": 0, "reopen": 0,
                                    "regression": 0, "mistake": 0, "wrong": 0}] if expected else [])
        assert hashlib.sha256(files["lane-saved/outcomes.json"]).hexdigest().encode() in files["lane-saved/files.sha256"]


def test_pack_omits_outcomes_from_a_flag_blind_helper(tmp_path):
    """An older image answers every command with a report instead of a capability."""
    run = tmp_path / ".local/state/rex-agent-team/mac/runs/current"
    run.mkdir(parents=True)
    (run / "lineup.json").write_text("{}")
    (tmp_path / ".lane-env").write_text(f"export SE_WORKFLOW_ID={WORKFLOW}\n")
    old_report = shlex.quote(json.dumps(REPORT))
    files, _ = packed(tmp_path, timeout=f"printf '%s\\n' {old_report}")
    assert "lane-saved/outcomes.json" not in files
    assert b"lane-saved/outcomes.json" not in files["lane-saved/files.sha256"]
    assert files[LOG] == b"trace"


def test_the_save_sends_the_second_of_two_names_a_mac_cannot_tell_apart_under_a_name_of_its_own(tmp_path):
    # Two files on Linux, and on a Mac one that both names open, so find is made to name both on either.
    twin = LOG.replace("a.jsonl", "A.jsonl")
    (tmp_path / twin).parent.mkdir(parents=True)
    (tmp_path / twin).write_text("trace")
    sent, _ = packed(tmp_path, find=f"""[[ $* == *auth.json* ]] || exec {shutil.which("find")} "$@"; printf '%s\\0' {LOG} {twin}""")
    assert sent["lane-saved/same-name/1/" + twin] == b"trace" == sent[LOG]
    assert twin not in sent
    listed = [ln.split("  ", 1)[1] for ln in sent["lane-saved/files.sha256"].decode().splitlines()]
    assert sorted(listed) == sorted(set(sent) - {"lane-saved/files.sha256"})


def test_a_trace_the_lane_cannot_read_is_on_its_list_with_a_checksum_no_copy_has(tmp_path):
    lost = ".claude/projects/p/lost.jsonl"  # find names it and nothing can open it, as with a file whose mode is 000
    sent, _ = packed(tmp_path, find=f"""{shutil.which("find")} "$@"; [[ $* != *auth.json* ]] || printf '%s\\0' {lost}""")
    assert sent[LOG] == b"trace" and lost not in sent
    listed = sent["lane-saved/files.sha256"].decode().splitlines()
    assert f"{'0' * 64}  {lost}" in listed
    assert f"{hashlib.sha256(b'trace').hexdigest()}  {LOG}" in listed


def test_a_folder_the_lane_cannot_list_is_on_its_list_and_every_other_trace_comes(tmp_path):
    sent, _ = packed(tmp_path, find=f"""{shutil.which("find")} "$@"; [[ $* != *auth.json* ]]""")  # find's exit code then
    assert sent[LOG] == b"trace"
    assert f"{'0' * 64}  a folder that could not be listed\n" in sent["lane-saved/files.sha256"].decode()


def test_a_repo_the_lane_cannot_save_never_keeps_its_traces_back(tmp_path):
    (tmp_path / "workspace/broken/.git").mkdir(parents=True)  # git reads no repo here
    sent, _ = packed(tmp_path)
    assert sent[LOG] == b"trace"
    assert sent["lane-saved/not-saved"] == b"workspace/broken\n"
    assert "lane-saved/counts" not in sent  # which keeps the lane for a ./lane that does not read not-saved


def test_a_record_the_lane_cannot_count_never_keeps_its_traces_back(tmp_path):
    sent, _ = packed(tmp_path, psql="cat >/dev/null; exit 1")
    assert sent[LOG] == b"trace"
    assert not {"lane-saved/counts", "lane-saved/not-saved"} & set(sent)


def test_pack_panes_captures_detached_blocks_with_null_window_id(tmp_path):
    fake_rex = """case "$1" in
  --autostart=false) echo "sess-1" ;;
  window) echo '{"windows":[{"window_id":"w-1","label":"agent 1/main"},{"window_id":null,"label":"orphan"},{"window_id":"w-2","label":null}]}' ;;
  block) echo '{"blocks":[{"block_id":"block:1-aaa","window_id":"w-1"},{"block_id":"block:1-bbb","window_id":null},{"block_id":"block:1-ccc","window_id":"w-2"}]}' ;;
  capture) printf '<html>%s</html>\\n' "$3" ;;
  *) exit 1 ;;
esac"""
    env = fake(tmp_path, rex=fake_rex)
    pack = (HERE / "sync/pack.sh").read_text()
    panes_fn = pack[pack.index("panes() {"):pack.index("\npanes ||")]
    keep = tmp_path / "keep"
    script = f"set -euo pipefail\nkeep={shlex.quote(str(keep))}\n{panes_fn}\npanes\n"
    run = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr
    files = {p.name: p.read_text() for p in (keep / "panes").glob("*.html")}
    assert files == {
        "agent_1_main-aaa.html": "<html>block:1-aaa</html>\n",
        "pane-bbb.html": "<html>block:1-bbb</html>\n",
        "pane-ccc.html": "<html>block:1-ccc</html>\n",
    }

    # Boundary: empty blocks list still exits 0 without errors
    empty_tmp = tmp_path / "empty"
    empty_tmp.mkdir()
    empty_env = fake(
        empty_tmp,
        rex='case "$1" in --autostart=false) echo "sess-1" ;; window) echo \'{"windows":[]}\' ;; block) echo \'{"blocks":[]}\' ;; *) exit 1 ;; esac',
    )
    empty_keep = empty_tmp / "keep"
    empty_run = subprocess.run(
        ["bash", "-c", f"set -euo pipefail\nkeep={shlex.quote(str(empty_keep))}\n{panes_fn}\npanes\n"],
        capture_output=True, text=True, env=empty_env,
    )
    assert empty_run.returncode == 0, empty_run.stderr
    assert list((empty_keep / "panes").glob("*.html")) == []


def test_disk_warning_follows_the_new_run_when_starting_on_low_disk(tmp_path):
    root = usage_root(tmp_path)
    team = root / "opt/lane/plugin/bin/team"
    team.parent.mkdir(parents=True)
    team.write_text('#!/bin/bash\necho "$2" >> "$HOME/sent"\n')
    team.chmod(0o755)
    runs = tmp_path / "runs"
    (runs / "old").mkdir(parents=True)
    old = runs / "old/lineup.json"
    old.write_text("{}")
    os.utime(old, (2_000_000_000, 2_000_000_000))  # VM clock moved back since the previous run
    (tmp_path / ".lane.json").write_text("{}")  # lane-start writes this before the sampler starts
    df = "echo header; echo 'root 5000000 1 12 99% /'"
    sleep = """if [[ ! -d $HOME/runs/first ]]; then
        mkdir "$HOME/runs/first"; touch "$HOME/runs/first/lineup.json"
        echo "$HOME/runs/first" > "$LANE_ROOT/dev/shm/lane-usage.run"
    elif [[ ! -d $HOME/runs/next ]]; then
        mkdir "$HOME/runs/next"; touch "$HOME/runs/next/lineup.json"
        echo "$HOME/runs/next" > "$LANE_ROOT/dev/shm/lane-usage.run"
    elif [[ ! -f $HOME/again ]]; then touch "$HOME/again"
    else kill "$PPID"; fi"""
    env = fake(tmp_path, df=df, sleep=each_line(tmp_path, sleep)) | {"LANE_ROOT": str(root), "TEAM_RUNS_ROOT": str(runs)}
    subprocess.run([HERE / "bin/lane-usage"], env=env, timeout=5)
    assert (tmp_path / "sent").read_text().splitlines() == [str(runs / "first"), str(runs / "next")]


@pytest.mark.parametrize(
    ("du", "says"),
    [
        # du says 1 when it may not read a folder in /tmp, and the sizes of the others still stand
        ("printf '%s\\t%s\\n' 1048576 /a 3040870 /b 524288 /c 10 /d 9 /e 8 /f 7 /g; exit 1",
         " Largest: /b 2.9 GB, /a 1.0 GB, /c 0.5 GB, /d 0.0 GB, /e 0.0 GB, /f 0.0 GB."),
        ("exit 1", ""),
        ("printf '9\\t/a\\n'; exit 124", ""),  # as `timeout` ends it: not every folder was seen
    ],
    ids=["sizes", "fails", "out of time"],
)  # fmt: skip
def test_disk_warning_names_the_largest_folders(tmp_path, du, says):
    root = usage_root(tmp_path)
    team = root / "opt/lane/plugin/bin/team"
    team.parent.mkdir(parents=True)
    team.write_text('#!/bin/bash\necho "$5" >> "$HOME/sent"\n')
    team.chmod(0o755)
    (root / "dev/shm/lane-usage.run").write_text(f"{tmp_path}/r1\n")
    for folder in (".cache/T1", "workspace/repo/.worktrees/wt", "workspace/repo/.claude/worktrees/wt"):
        (tmp_path / folder).mkdir(parents=True)
    env = fake(tmp_path, df="echo header; echo 'root 5000000 1 12 99% /'", timeout=f'echo "$*" >> {tmp_path}/asked; shift; exec "$@"',
               du=du, sleep=each_line(tmp_path, f'[[ ! -e {tmp_path}/slept ]] || kill $PPID; touch {tmp_path}/slept')) | {"LANE_ROOT": str(root)}  # fmt: skip
    subprocess.run([HERE / "bin/lane-usage"], env=env, timeout=5)
    (sent,) = (tmp_path / "sent").read_text().splitlines()
    assert sent.endswith(f"ask owners to clean up merged worktrees and finished scratch.{says}")
    assert (tmp_path / "asked").read_text().split() == [
        "60", "du", "-xsk", f"{tmp_path}/.cache/T1", f"{tmp_path}/workspace/repo/.worktrees/wt",
        f"{tmp_path}/workspace/repo/.claude/worktrees/wt", f"{root}/tmp/*"]  # fmt: skip


# LANE_RTK: bin/rtk stands in front of the image's rtk; a fake one here says what it was asked and for which record.
RTK_GAIN = {"summary": {"total_commands": 3, "total_input": 900, "total_output": 300, "total_saved": 600, "avg_savings_pct": 66.7},
            "output_accounting": {"scope": "long text", "retrieved_output_tokens": 40}, "commands": [{"id": 1}]}


def rtk_root(tmp):
    """A LANE_ROOT whose /opt/rtk/rtk logs each call with its RTK_DB_PATH, and answers `gain` as rtk does."""
    root = tmp / "root"
    (root / "opt/rtk").mkdir(parents=True)
    fake_rtk = root / "opt/rtk/rtk"
    fake_rtk.write_text(f'#!/bin/bash\n[[ " $* " != *" ${{RTK_FAIL:-@}} "* ]] || exit 1\necho "$RTK_DB_PATH $*" >> {tmp}/rtk-calls\n'
                        f"[[ $1 != gain ]] || echo '{json.dumps(RTK_GAIN)}'\n[[ $1 != hook ]] || echo rewritten\n")
    fake_rtk.chmod(0o755)
    run = tmp / "run"
    run.mkdir()
    (run / "lineup.json").write_text(json.dumps({"agents": {"orchestrator": {}, "agent1": {"model_window": "opus"},
                                                            "agent2": {"model_window": "sonnet"}}}))
    return root, run


def rtk_hook(tmp, seat, lane_rtk, *args, command="git status"):
    root, run = (tmp / "root", tmp / "run") if (tmp / "root").exists() else rtk_root(tmp)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "LANE_ROOT": str(root), "TEAM_RUN": str(run), "TEAM_SEAT": seat}
    return subprocess.run([HERE / "bin" / "rtk", *args], env=env | ({"LANE_RTK": lane_rtk} if lane_rtk else {}),
                          input=json.dumps({"tool_input": {"command": command}}), capture_output=True, text=True)


def rtk_calls(tmp):
    return (tmp / "rtk-calls").read_text().splitlines() if (tmp / "rtk-calls").exists() else []


@pytest.mark.parametrize("lane_rtk", [None, "opus,agent3"])
def test_a_seat_lane_rtk_does_not_name_runs_its_commands_as_typed(tmp_path, lane_rtk):
    hook = rtk_hook(tmp_path, "agent2", lane_rtk, "hook", "claude")
    assert (hook.returncode, hook.stdout) == (0, "")  # a hook's answer when it has nothing to change
    assert rtk_hook(tmp_path, "agent2", lane_rtk, "rewrite", "--", "git status").returncode == 1  # Pi's: no rewrite
    assert rtk_calls(tmp_path) == []


@pytest.mark.parametrize(("seat", "lane_rtk"), [("agent1", "opus, agent3"), ("agent3", "opus,agent3"), ("agent2", "true")],
                         ids=["by roster name", "by tab", "every seat"])
def test_a_seat_lane_rtk_names_gets_rtk_with_a_record_of_its_own(tmp_path, seat, lane_rtk):
    hook = rtk_hook(tmp_path, seat, lane_rtk, "hook", "codex")
    assert (hook.returncode, hook.stdout) == (0, "rewritten\n")
    assert rtk_calls(tmp_path) == [f"{tmp_path}/.local/share/rtk/seats/{seat}.db hook codex"]


@pytest.mark.parametrize("command", ["pnpm exec eslint src", "cd web && npx eslint ."])
def test_a_command_that_runs_eslint_is_left_as_typed(tmp_path, command):
    hook = rtk_hook(tmp_path, "agent2", "true", "hook", "claude", command=command)
    assert (hook.returncode, hook.stdout) == (0, "")
    assert rtk_hook(tmp_path, "agent2", "true", "rewrite", "--", command).returncode == 1
    assert rtk_hook(tmp_path, "agent2", "true", "rewrite", command).returncode == 1
    assert rtk_calls(tmp_path) == []
    assert rtk_hook(tmp_path, "agent2", "true", "hook", "claude").stdout == "rewritten\n"
    assert rtk_hook(tmp_path, "agent2", "true", "rewrite", "--", "git status").returncode == 0


def test_rtk_s_hook_reads_the_whole_call(tmp_path):
    root, _ = rtk_root(tmp_path)
    (root / "opt/rtk/rtk").write_text("#!/bin/bash\ncat\n")
    assert json.loads(rtk_hook(tmp_path, "agent2", "true", "hook", "claude", command="echo 'a\\n%s' \"$x\"").stdout) == {
        "tool_input": {"command": "echo 'a\\n%s' \"$x\""}}


def test_the_command_rtk_rewrote_runs_in_rtk_whatever_the_seat(tmp_path):
    assert rtk_hook(tmp_path, "agent2", "opus", "git", "status").returncode == 0
    assert rtk_calls(tmp_path) == [f"{tmp_path}/.local/share/rtk/seats/agent2.db git status"]


@pytest.mark.parametrize(("cli", "answer"), [
    ("claude", lambda c: {"hookSpecificOutput": {"updatedInput": {"command": c}}}),
    ("antigravity", lambda c: {"decision": "allow", "overwrite": {"CommandLine": c}}),
], ids=["claude", "antigravity"])  # as rtk 1.4.0 answers each
@pytest.mark.parametrize(("rewritten", "dropped"), [
    ("rtk P=/x; sed -n 1p $P/a", True),
    ("rtk P+=/x git status", True),
    ("rtk A[0]=/x git status", True),
    ("cd /repo && rtk proxy D=a V=b; cmp $D/x $V/x", True),
    ("rtk git status", False),
    ("FOO=1 rtk git status", False),
])
def test_bin_rtk_drops_rewrites_that_put_rtk_before_a_shell_assignment(tmp_path, rewritten, dropped, cli, answer):
    root, run = rtk_root(tmp_path)
    hook_json = json.dumps(answer(rewritten))
    fake_rtk = root / "opt/rtk/rtk"
    fake_rtk.write_text(
        f'#!/bin/bash\necho "$RTK_DB_PATH $*" >> {tmp_path}/rtk-calls\n'
        f"if [[ $1 == hook ]]; then printf '%s\\n' {shlex.quote(hook_json)}; "
        f"elif [[ $1 == rewrite ]]; then printf '%s\\n' {shlex.quote(rewritten)}; exit 3; fi\n"  # its code for a rewrite
    )
    fake_rtk.chmod(0o755)
    hook = rtk_hook(tmp_path, "agent1", "true", "hook", cli)
    assert hook.returncode == 0
    assert hook.stdout == ("" if dropped else f"{hook_json}\n")
    rw = rtk_hook(tmp_path, "agent1", "true", "rewrite", "--", "P=/x; sed -n 1p")
    assert rw.returncode == (1 if dropped else 3)
    assert rw.stdout == ("" if dropped else f"{rewritten}\n")
    assert rtk_calls(tmp_path) == [
        f"{tmp_path}/.local/share/rtk/seats/agent1.db hook {cli}",
        f"{tmp_path}/.local/share/rtk/seats/agent1.db rewrite -- P=/x; sed -n 1p",
    ]


@pytest.mark.parametrize(("cli", "answer"), [
    ("claude", lambda c: {"hookSpecificOutput": {"updatedInput": {"command": c}}}),
    ("antigravity", lambda c: {"decision": "allow", "overwrite": {"CommandLine": c}}),
], ids=["claude", "antigravity"])
@pytest.mark.parametrize(("rewritten", "dropped"), [
    ("rtk vitest --version", True),
    ("rtk vitest -v", True),
    ("rtk vitest --help", True),
    ("rtk vitest -h", True),
    ("cd web && node --version && rtk vitest --version", True),
    ("rtk vitest --config vitest.json --version", True),
    ("rtk vitest run src/a.test.ts", False),
    ("rtk vitest run src/a-v2.test.ts", False),
    ("rtk vitest run src/a.test.ts && node --version", False),
    ("rtk git status", False),
])
def test_bin_rtk_drops_vitest_version_and_help_probe_rewrites(tmp_path, rewritten, dropped, cli, answer):
    root, _ = rtk_root(tmp_path)
    hook_json = json.dumps(answer(rewritten))
    fake_rtk = root / "opt/rtk/rtk"
    fake_rtk.write_text(
        f'#!/bin/bash\necho "$RTK_DB_PATH $*" >> {tmp_path}/rtk-calls\n'
        f"if [[ $1 == hook ]]; then printf '%s\\n' {shlex.quote(hook_json)}; "
        f"elif [[ $1 == rewrite ]]; then printf '%s\\n' {shlex.quote(rewritten)}; exit 3; fi\n"
    )
    fake_rtk.chmod(0o755)
    hook = rtk_hook(tmp_path, "agent1", "true", "hook", cli)
    assert hook.returncode == 0
    assert hook.stdout == ("" if dropped else f"{hook_json}\n")
    for rw_args in (("rewrite", "--", "pnpm exec vitest --version"), ("rewrite", "pnpm exec vitest --version")):
        rw = rtk_hook(tmp_path, "agent1", "true", *rw_args)
        assert rw.returncode == (1 if dropped else 3)
        assert rw.stdout == ("" if dropped else f"{rewritten}\n")


def test_a_sample_is_a_line_per_seat_with_its_roster_name_and_the_save_keeps_each_record(tmp_path):
    root, run = rtk_root(tmp_path)
    seats = tmp_path / ".local/share/rtk/seats"
    seats.mkdir(parents=True)
    for seat in ("agent1", "orchestrator"):
        with sqlite3.connect(seats / f"{seat}.db") as db:
            db.execute("create table t (seat text)")
            db.execute("insert into t values (?)", (seat,))
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LANE_ROOT": str(root), "TEAM_RUNS_ROOT": str(tmp_path)}
    run_ = subprocess.run([HERE / "bin" / "lane-rtk", "final"], env=env, capture_output=True, text=True)
    assert run_.returncode == 0, run_.stderr
    state = tmp_path / ".local/state/rex-agent-team"
    lines = [json.loads(line) for line in (state / "rtk.jsonl").read_text().splitlines()]
    assert [(r["seat"], r["name"]) for r in lines] == [("agent1", "opus"), ("orchestrator", "")]
    assert lines[0]["summary"] == RTK_GAIN["summary"]
    assert lines[0]["output_accounting"] == {"retrieved_output_tokens": 40} and "commands" not in lines[0]
    for seat in ("agent1", "orchestrator"):
        with sqlite3.connect(state / "rtk" / f"{seat}.db") as db:
            assert db.execute("select seat from t").fetchall() == [(seat,)]


def test_the_report_shows_each_seats_savings(tmp_path):
    root, run = rtk_root(tmp_path)
    (tmp_path / ".local/share/rtk/seats").mkdir(parents=True)
    (tmp_path / ".local/share/rtk/seats/agent1.db").touch()
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LANE_ROOT": str(root), "TEAM_RUNS_ROOT": str(tmp_path)}
    out = subprocess.run([HERE / "bin" / "lane-rtk"], env=env, capture_output=True, text=True, check=True).stdout
    head, row = out.splitlines()[:2]
    assert dict(zip(head.split(), row.split())) == {"seat": "agent1", "name": "opus", "commands": "3", "raw": "900",
                                                    "read": "300", "saved": "600", "saved%": "66", "recalled": "40"}


@pytest.mark.parametrize("own", [None, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}],
                                                  "Stop": [{"hooks": [{"type": "command", "command": "done"}]}]}}],
                         ids=["no hooks of its own", "hooks of its own"])
def test_setting_up_gives_codex_rtk_s_hook_once_beside_the_image_s_own(tmp_path, own):
    root, _ = rtk_root(tmp_path)
    if own:
        (tmp_path / ".codex").mkdir()
        (tmp_path / ".codex/hooks.json").write_text(json.dumps(own))
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LANE_ROOT": str(root), "LANE_RTK": "true"}
    for _ in range(2):  # a lane that starts again
        setup = subprocess.run([HERE / "bin" / "lane-rtk", "setup"], env=env, capture_output=True, text=True)
        assert setup.returncode == 0, setup.stderr
    hooks = json.loads((tmp_path / ".codex/hooks.json").read_text())["hooks"]
    commands = [h["command"] for m in hooks["PreToolUse"] for h in m["hooks"]]
    assert commands == (["mine"] if own else []) + ["rtk hook codex"]
    assert hooks.get("Stop") == (own and own["hooks"]["Stop"])


def test_a_cli_whose_hook_cannot_be_set_up_leaves_the_others_with_rtk(tmp_path):
    root, _ = rtk_root(tmp_path)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LANE_ROOT": str(root), "LANE_RTK": "true", "RTK_FAIL": "pi"}
    setup = subprocess.run([HERE / "bin" / "lane-rtk", "setup"], env=env, capture_output=True, text=True)
    assert setup.returncode == 0, setup.stderr
    assert setup.stdout == "lane-rtk: rtk is on for true, except in pi, whose hook could not be set up\n"
    agents = [(w := c.split())[w.index("--agent") + 1] for c in rtk_calls(tmp_path)]
    assert agents == ["claude", "antigravity"]  # pi's init failed, and the rest went on
    assert "rtk hook codex" in (tmp_path / ".codex/hooks.json").read_text()


@pytest.mark.parametrize("set_up", [True, False], ids=["set up", "setup failed"])
def test_a_lane_whose_rtk_setup_fails_runs_every_seat_without_rtk(tmp_path, set_up):
    start = (HERE / "bin/lane-start").read_text()
    step = start[start.index("# LANE_RTK: rtk's hooks") : start.index("rex server start")]
    (tmp_path / ".lane-env").write_text("export LANE_RTK=true\n")
    env = fake(tmp_path, **{"lane-rtk": "exit 0" if set_up else "exit 1"}) | {"LANE_RTK": "true"}
    run = subprocess.run(["bash", "-c", step + 'echo "here=${LANE_RTK-}"; . ~/.lane-env; echo "shell=${LANE_RTK-}"'],
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert run.stdout.split() == (["here=true", "shell=true"] if set_up else ["here=", "shell="]), run.stderr
    root, _ = rtk_root(tmp_path)  # and so the hooks it did install hand every command back as typed
    gate = subprocess.run([HERE / "bin" / "rtk", "hook", "claude"], input="{}", capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LANE_ROOT": str(root), "TEAM_SEAT": "agent1"}
                          | ({"LANE_RTK": "true"} if set_up else {}))  # fmt: skip
    assert (gate.stdout == "rewritten\n") is set_up


# "impeccable": true in a roster: the design skill for that team alone. lane-start reads the key, and lane-impeccable
# installs it from the copy in the image, where home/ puts this lane's own files in lane/.
IMPECCABLE = HERE / "home/.local/share/impeccable/lane"


@pytest.mark.parametrize(("key", "works", "runs"), [({"impeccable": True}, True, True), ({"impeccable": True}, False, True),
                                                    ({"impeccable": False}, True, False), ({}, True, False)],
                         ids=["asked for", "setup failed", "turned off", "not asked for"])  # fmt: skip
def test_only_a_roster_that_asks_for_impeccable_gets_it_and_a_failed_setup_still_starts(tmp_path, key, works, runs):
    start = (HERE / "bin/lane-start").read_text()
    step = start[start.index('# "impeccable": true in the roster') : start.index("# LANE_RTK: rtk's hooks")]
    env = fake(tmp_path, **{"lane-impeccable": f"echo set up; exit {0 if works else 1}"})
    env |= {"PATH": f"{tmp_path}/bin:{HERE / 'bin'}:{os.environ['PATH']}", "LANE_ROSTER_JSON": json.dumps(key)}
    script = f'set -euo pipefail; roster=$(lane-roster "{HERE.parent / "lineups/mac-roster.json"}"); {step} echo started'
    run = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    assert run.stdout.split("\n") == (["set up"] if runs else []) + ["started", ""], run.stderr
    assert ("impeccable could not be set up" in run.stderr) is not works


@pytest.mark.parametrize("sandbox", [True, False], ids=["Chromium may sandbox itself", "the machine forbids it"])
def test_impeccable_is_installed_from_the_image_for_every_cli_and_told_to_every_seat_once(tmp_path, sandbox):
    home, root = tmp_path / "home", tmp_path / "root"
    shutil.copytree(IMPECCABLE, home / ".local/share/impeccable/lane")
    brief = root / "opt/lane/plugin/templates/team-run/brief.md"
    brief.parent.mkdir(parents=True)
    brief.write_text("# Brief\n\n## The board\n\nWork.\n")
    asked = tmp_path / "asked"
    env = fake(tmp_path, impeccable=f'echo "$IMPECCABLE_BUNDLE_PATH ${{IMPECCABLE_NO_UPDATE_CHECK-}} $*" >> {asked}',
               unshare=f"exit {0 if sandbox else 1}")  # fmt: skip
    for _ in range(2):  # a lane that starts again
        run = subprocess.run([HERE / "bin/lane-impeccable"], env=env | {"HOME": str(home), "LANE_ROOT": str(root)}, capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
    install, telemetry = asked.read_text().splitlines()[:2]
    assert install.startswith(f"{home}/.local/share/impeccable 1 install --scope=global ") and telemetry.endswith(" telemetry off")
    clis = {s["cli"] for s in json.loads((HERE.parent / "lineups/mac-roster.json").read_text())["seats"]}
    named = {"claude": "claude", "codex": "codex", "agy": "antigravity", "pi": "pi"}  # Grok has a hook file of its own
    assert set(re.search(r"--providers=(\S+)", install)[1].split(",")) == {named[c] for c in clis - {"cursor-agent", "grok"}}
    assert (home / ".grok/hooks/impeccable.json").read_bytes() == (IMPECCABLE / "grok-hooks.json").read_bytes()
    told = (IMPECCABLE / "team.md").read_text()
    assert brief.read_text() == f"# Brief\n\n{told}\n## The board\n\nWork.\n"
    shell = subprocess.run(["bash", "-c", f". {home}/.lane-env; env"], env={}, capture_output=True, text=True).stdout.split()
    assert "IMPECCABLE_NO_UPDATE_CHECK=1" in shell
    assert not [s for s in shell if s.startswith("IMPECCABLE_QUESTION")]  # off, a seat could not show the user its choices
    assert ("PUPPETEER_DANGEROUS_NO_SANDBOX=true" in shell) is not sandbox  # as lane-browser


@pytest.mark.parametrize(("event", "sent", "heard"), [
    ("PostToolUse", {"toolName": "search_replace", "toolInput": {"file_path": "/w/a.tsx", "old_string": "a", "new_string": "b"}},
     {"tool_name": "Edit", "tool_input": {"file_path": "/w/a.tsx", "old_string": "a", "new_string": "b"}}),
    ("Stop", {"stopHookActive": True, "lastAssistantMessage": "done"}, {"stop_hook_active": True}),
])  # fmt: skip
def test_groks_hook_hands_impeccable_the_call_under_the_names_it_reads(tmp_path, event, sent, heard):
    checker = tmp_path / ".agents/skills/impeccable/scripts/impeccable"
    checker.parent.mkdir(parents=True)
    checker.write_text('#!/bin/sh\n[ "$1 $IMPECCABLE_HOOK_HARNESS" = "hook claude" ] && cat\n')
    checker.chmod(0o755)
    [group] = json.loads((IMPECCABLE / "grok-hooks.json").read_text())["hooks"][event]
    if event == "PostToolUse":  # Grok's own names for its edit tools
        assert all(re.fullmatch(group["matcher"], tool) for tool in ("search_replace", "hashline_edit", "write"))
    call = {"hookEventName": event, "hook_event_name": event, "sessionId": "g1", "cwd": "/w"} | sent
    out = subprocess.run(["sh", "-c", group["hooks"][0]["command"]], input=json.dumps(call), capture_output=True, text=True,
                         env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})  # fmt: skip
    got = {k: v for k, v in json.loads(out.stdout).items() if v is not None}
    assert got == {"hook_event_name": event, "session_id": "g1", "cwd": "/w"} | heard


def test_the_save_keeps_rtk_s_records_once_no_seat_can_add_to_them():
    pack = (HERE / "sync" / "pack.sh").read_text()
    assert pack.index('kill -s "$signal"') < pack.index("lane-rtk final") < pack.index("stage=$(mktemp")


def test_the_usage_sampler_samples_rtk_every_ten_minutes_only_with_lane_rtk(tmp_path):
    root = usage_root(tmp_path)
    sleep = f'[[ ! -e {tmp_path}/slept ]] || kill $PPID; touch {tmp_path}/slept'
    env = fake(tmp_path, sleep=each_line(tmp_path, sleep), df="exit 1", **{"lane-rtk": f'echo "$*" >> {tmp_path}/sampled'}) | {"LANE_ROOT": str(root)}
    subprocess.run([HERE / "bin" / "lane-usage"], env=env, capture_output=True, text=True, timeout=5)
    assert not (tmp_path / "sampled").exists()
    (tmp_path / "slept").unlink()
    (root / "dev/shm/lane-usage.pid").unlink(missing_ok=True)
    subprocess.run([HERE / "bin" / "lane-usage"], env=env | {"LANE_RTK": "true"}, capture_output=True, text=True, timeout=5)
    assert (tmp_path / "sampled").read_text() == "sample\n"  # two passes 15 seconds apart: one sample


def test_up_hands_lane_rtk_to_the_lane_and_refuses_one_that_is_not_seat_names(tmp_path):
    did, run = up(tmp_path, "LANE_REPO=owner/mine\nLANE_IMAGE=img\nLANE_RTK=opus,agent3\n")
    assert run.returncode == 0, run.stderr
    assert "export LANE_RTK=opus\\,agent3\n" in did
    bad = tmp_path / "bad"
    bad.mkdir()
    did, run = up(bad, "LANE_REPO=owner/mine\nLANE_IMAGE=img\nLANE_RTK='opus;rm -rf'\n")
    assert run.returncode == 2 and "LANE_RTK" in run.stderr and "create" not in did


def locked_checkout(tmp, *folders, **files):
    files = {".gitignore": "node_modules/\n"} | files  # as a repo that installs pnpm packages has
    for folder in folders:
        files.setdefault(folder + "package.json", "{}")
        files[folder + "pnpm-lock.yaml"] = ""
    repo, env = repo_for_the_hook(tmp, packages=files)
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", ".githooks"], check=True, env=env)
    (tmp / "bin/pnpm").write_text("""#!/bin/bash
echo "$PWD $* net=${COREPACK_ENABLE_NETWORK-} auth=${GH_TOKEN-}${API_KEY-}" >> "$HOME/calls"
case "$*" in
    --dir*) exit 0;;
    --version) echo "${VERSION-10.1.0}";;
    "--config.verify-deps-before-run=error exec true") [[ -f ready ]];;
    'install --frozen-lockfile')
        echo opaque >&2
        case $FAIL in install) exit 1;; stale) exit 0;; esac
        touch ready;;
    *) exit 1;;
esac
""")
    return repo, env | {"GH_TOKEN": "opaque", "API_KEY": "opaque"}


@pytest.mark.parametrize("args", [("--check",), ("--check", "a tool"), ("a tool", "--check")])
@pytest.mark.parametrize("clean", [False, True])
def test_locked_package_checks_offline(tmp_path, args, clean):
    repo, env = locked_checkout(tmp_path, "a tool/")
    if clean:
        (repo / "a tool/ready").touch()
    result = lane_ready(repo, env, *args)
    assert result.returncode == (0 if clean else 1)
    if not clean:
        assert "pnpm-lock.yaml" in result.stderr
    log = (tmp_path / "calls").read_text()
    assert "verify-deps-before-run=error" in log and "opaque" not in log
    assert all("net=0" in line and "install" not in line for line in log.splitlines())


@pytest.mark.parametrize("folder", ["", "a tool/"])
def test_locked_package_prepares_once(tmp_path, folder):
    repo, env = locked_checkout(tmp_path, folder)
    args = [repo / folder] if folder else []
    for _ in range(2):
        result = lane_ready(repo, env, *args)
        assert result.returncode == 0 and "opaque" not in result.stdout + result.stderr
    log = (tmp_path / "calls").read_text()
    assert "opaque" not in log and log.count("install --frozen-lockfile") == 1
    assert log.count("verify-deps-before-run=error") == 3 and (repo / folder / "ready").exists()


def test_locked_package_workspace_owns_its_members(tmp_path):
    repo, env = locked_checkout(tmp_path, "workspace/", "workspace/member/",
                                **{"workspace/pnpm-workspace.yaml": "packages: ['member']"})
    assert lane_ready(repo, env).returncode == 0
    assert (repo / "workspace/ready").exists() and "member" not in (tmp_path / "calls").read_text()


@pytest.mark.parametrize("version,fail", [("9.0.0", ""), ("", ""), ("10.0.0", "install"), ("10.0.0", "stale")])
def test_locked_package_cannot_pass_without_verification(tmp_path, version, fail):
    repo, env = locked_checkout(tmp_path, "")
    result = lane_ready(repo, env | {"VERSION": version, "FAIL": fail})
    assert result.returncode == 1 and "pnpm" in result.stderr
    assert "opaque" not in result.stdout + result.stderr
    assert ("install" in (tmp_path / "calls").read_text()) == bool(fail)


def test_locked_package_respects_scripts_bun_and_tracked_files(tmp_path):
    repo, env = locked_checkout(tmp_path, "script/", "bun/", "link/", "lock/", "mixed/",
        **{"script/setup.sh": "touch ready script-ran", "bun/bun.lock": "", "mixed/bun.lock": "",
           "mixed/package.json": '{"packageManager":"pnpm@10.1.0"}', ".gitignore": "ignored/\nnode_modules/\n"})
    for name in ("link/package.json", "lock/pnpm-lock.yaml"):
        path = repo / name
        path.unlink()
        path.symlink_to(repo / "mixed" / path.name)
    (repo / "ignored").mkdir()
    for name in ("package.json", "pnpm-lock.yaml"):
        (repo / "ignored" / name).touch()
    result = lane_ready(repo, env)
    assert result.returncode == 0, result.stderr
    assert (repo / "script/script-ran").exists() and (repo / "mixed/ready").exists()
    assert (tmp_path / "calls").read_text().count("install") == 1


@pytest.mark.parametrize("example", ["example/", "an [example]/"])
def test_a_standalone_pnpm_folder_whose_node_modules_git_would_list_is_left_alone(tmp_path, example):
    repo, env = locked_checkout(tmp_path, "tool/", example, **{".gitignore": "/tool/node_modules/\n"})
    for args in ((), ("--check",)):
        result = lane_ready(repo, env, *args)
        assert result.returncode == 0, result.stderr
    assert (repo / "tool/ready").exists() and not (repo / example / "ready").exists()
    assert example.rstrip("/") not in (tmp_path / "calls").read_text()
    status = subprocess.run(["git", "-C", repo, "status", "--porcelain"], env=env, capture_output=True, text=True).stdout
    assert status == "?? tool/ready\n"


NPM_LOCK = '{"lockfileVersion": 3, "packages": {"": {}, "node_modules/zod": {"version": "4.0.0"}}}'


def npm_checkout(tmp, npm="mkdir -p node_modules && touch node_modules/.package-lock.json", **files):
    files = {".gitignore": "node_modules/\n"} | files  # as a repo that installs npm packages has
    repo, env = repo_for_the_hook(tmp, packages=files, npm=f'echo "$PWD $* auth=${{GH_TOKEN-}}" >> "$HOME/calls"; {npm}')
    subprocess.run(["git", "-C", repo, "config", "core.hooksPath", ".githooks"], check=True, env=env)
    return repo, env | {"GH_TOKEN": "opaque"}


@pytest.mark.parametrize("folder", ["", "a tool/"])
def test_an_npm_folder_is_installed_once_and_again_when_its_lockfile_is_newer(tmp_path, folder):
    repo, env = npm_checkout(tmp_path, **{folder + "package.json": "{}", folder + "package-lock.json": NPM_LOCK})
    for _ in range(2):
        result = lane_ready(repo, env)
        assert result.returncode == 0, result.stderr
    calls = tmp_path / "calls"
    assert calls.read_text() == f"{(repo / folder).resolve()} ci --no-fund --no-audit auth=\n"
    os.utime(repo / folder / "node_modules/.package-lock.json", (1, 1))
    assert lane_ready(repo, env).returncode == 0 and calls.read_text().count(" ci ") == 2


@pytest.mark.parametrize("args", [("--check",), ("--check", "tool"), ("tool", "--check")])
def test_a_check_names_an_npm_folder_that_is_not_installed_and_installs_nothing(tmp_path, args):
    repo, env = npm_checkout(tmp_path, **{"tool/package.json": "{}", "tool/package-lock.json": NPM_LOCK})
    result = lane_ready(repo, env, *args)
    assert result.returncode == 1 and "tool/package.json is not installed as its package-lock.json says" in result.stderr
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize("npm", ["exit 1", "mkdir node_modules; touch node_modules/.package-lock.json; exit 1", "exit 0"])
def test_a_failed_npm_install_is_one_problem_that_names_the_folder(tmp_path, npm):
    repo, env = npm_checkout(tmp_path, npm, **{"tool/package.json": "{}", "tool/package-lock.json": NPM_LOCK})
    for again in ((), (), ("--check",)):  # npm writes its record before the project's own install scripts run
        result = lane_ready(repo, env, *again)
        assert result.returncode == 1 and "1 thing(s) not ready" in result.stderr
        if again == ("--check",) or npm == "exit 0":
            assert result.stderr.count("tool/package.json is not installed") == 1
        else:
            assert result.stderr.count("npm ci failed in tool/") == 1 and "Run lane-ready" not in result.stderr


def test_an_npm_folder_with_another_lockfile_a_setup_script_or_no_tracked_lockfile_is_left_alone(tmp_path):
    lock = {"package.json": "{}", "package-lock.json": NPM_LOCK}
    repo, env = npm_checkout(tmp_path, **{f"{d}/{n}": text for d in ("bun", "script", "link") for n, text in lock.items()},
                             **{"bun/bun.lock": "", "script/setup.sh": "exit 1", "untracked/package.json": "{}",
                                "empty/package.json": "{}",  # npm writes no record of an install with no packages
                                "empty/package-lock.json": '{"lockfileVersion": 3, "packages": {"": {}}}'})  # fmt: skip
    (repo / "untracked/package-lock.json").write_text(NPM_LOCK)
    (repo / "link/package-lock.json").unlink()
    (repo / "link/package-lock.json").symlink_to(repo / "bun/package-lock.json")
    result = lane_ready(repo, env)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize("example", ["example/", "an [example]/"])
def test_an_npm_folder_whose_node_modules_git_would_list_is_left_alone(tmp_path, example):
    lock = {"package.json": "{}", "package-lock.json": NPM_LOCK}
    repo, env = npm_checkout(tmp_path, **{d + n: text for d in ("tool/", example) for n, text in lock.items()},
                             **{".gitignore": "/tool/node_modules/\n"})  # fmt: skip
    for args in ((), ("--check",)):
        result = lane_ready(repo, env, *args)
        assert result.returncode == 0, result.stderr
    assert (tmp_path / "calls").read_text() == f"{(repo / 'tool').resolve()} ci --no-fund --no-audit auth=\n"
    assert subprocess.run(["git", "-C", repo, "status", "--porcelain"], env=env, capture_output=True, text=True).stdout == ""


def test_an_npm_folder_that_also_has_a_pnpm_lockfile_is_pnpms(tmp_path):
    repo, env = locked_checkout(tmp_path, "tool/", **{"tool/package-lock.json": NPM_LOCK})
    (tmp_path / "bin/npm").write_text('#!/bin/bash\ntouch "$HOME/npm-called"\n')
    (tmp_path / "bin/npm").chmod(0o755)
    assert lane_ready(repo, env).returncode == 0
    assert (repo / "tool/ready").exists() and not (tmp_path / "npm-called").exists()


@pytest.mark.parametrize("example", ["examples/vendor/", "an [example]/vendor/"])
@pytest.mark.parametrize("args", [(), ("--check",), ("--check", "."), (".", "--check")])
def test_vendored_npm_folder_ignored_only_by_its_own_gitignore_is_skipped(tmp_path, example, args):
    files = {
        ".gitignore": "*.pyc\n",
        example + ".gitignore": "node_modules/\n",
        example + "package.json": "{}",
        example + "package-lock.json": NPM_LOCK,
    }
    repo, env = npm_checkout(tmp_path, "echo 'npm error EUSAGE out of sync' >&2; exit 1", **files)
    result = lane_ready(repo, env, *args)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize("example", ["examples/vendor/", "an [example]/vendor/"])
@pytest.mark.parametrize("args", [(), ("--check",), ("--check", "."), (".", "--check")])
def test_vendored_pnpm_folder_ignored_only_by_its_own_gitignore_is_skipped(tmp_path, example, args):
    repo, env = locked_checkout(tmp_path, example, **{".gitignore": "*.pyc\n", example + ".gitignore": "node_modules/\n"})
    result = lane_ready(repo, env, *args)
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize("folder,ignores", [
    ("", {".gitignore": "node_modules/\n"}),
    ("tool/", {".gitignore": "/tool/node_modules/\n"}),
    ("tool/", {".gitignore": "/tool/node_modules/\n", "tool/.gitignore": "node_modules/\n"}),
    ("apps/web/", {".gitignore": "*.pyc\n", "apps/.gitignore": "node_modules/\n"}),
    ("apps/web/", {".gitignore": "*.pyc\n", "apps/.gitignore": "/web/node_modules/\n", "apps/web/.gitignore": "node_modules/\n"}),
    ("apps/web/", {".gitignore": "node_modules/\n", "apps/web/.gitignore": "node_modules/\n"}),
    ("an [example]/vendor/", {".gitignore": "/an \\[example\\]/vendor/node_modules/\n", "an [example]/vendor/.gitignore": "node_modules/\n"}),
])
def test_enclosing_gitignore_still_installs_and_verifies_npm_and_pnpm_folders(tmp_path, folder, ignores):
    (tmp_path / "npm").mkdir()
    (tmp_path / "pnpm").mkdir()
    repo, env = npm_checkout(tmp_path / "npm", **{**ignores, folder + "package.json": "{}", folder + "package-lock.json": NPM_LOCK})
    for check_args in (("--check",), ("--check", str(repo)), (str(repo), "--check")):
        res = lane_ready(repo, env, *check_args)
        assert res.returncode == 1 and f"{folder}package.json is not installed" in res.stderr
    assert lane_ready(repo, env).returncode == 0
    assert (repo / folder / "node_modules/.package-lock.json").exists()
    assert lane_ready(repo, env, "--check").returncode == 0

    prepo, penv = locked_checkout(tmp_path / "pnpm", folder, **ignores)
    assert lane_ready(prepo, penv, "--check").returncode == 1
    assert lane_ready(prepo, penv).returncode == 0
    assert (prepo / folder / "ready").exists()
    assert lane_ready(prepo, penv, str(prepo), "--check").returncode == 0


def test_npm_ci_failure_reports_stderr_without_run_lane_ready_on_non_check(tmp_path):
    npm_cmd = "echo 'npm error EUSAGE: package.json and lockfile out of sync' >&2; exit 1"
    repo, env = npm_checkout(tmp_path, npm_cmd, **{"tool/package.json": "{}", "tool/package-lock.json": NPM_LOCK})
    result = lane_ready(repo, env)
    assert result.returncode == 1
    assert "npm ci failed in tool/" in result.stderr
    assert "package.json and lockfile out of sync" in result.stderr
    assert "Run lane-ready" not in result.stderr
    check = lane_ready(repo, env, "--check")
    assert check.returncode == 1 and "tool/package.json is not installed as its package-lock.json says. Run lane-ready" in check.stderr


def test_interrupted_list_owner_leaves_a_reusable_lock(tmp_path):
    lane_in(tmp_path)
    env = fake(tmp_path, sbx="""echo '[{"name":"x","id":"sbx_1"}]'""", rex="") | {"LANE_LIST": "local.csv"}
    lock = tmp_path / "local.csv.lock"
    import fcntl

    with lock.open("w") as fd:
        owner = subprocess.Popen(["bash", "-c", 'exec 9>&1; "$1" "$2" && echo ready >&2 && read -r x',
                                  "bash", HERE.parent / "scripts/with-python", HERE / "sync/lock.py"],
                                 stdin=subprocess.PIPE, stdout=fd, stderr=subprocess.PIPE)
        assert owner.stderr.readline() == b"ready\n"
        try:
            with lock.open("a") as other, pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            owner.kill()
            owner.wait()
    subprocess.run([tmp_path / "lane", "show", "x"], cwd=tmp_path, env=env, check=True, timeout=5)
    assert (tmp_path / "local.csv").read_text().splitlines()[1].startswith("x,ssh://sbx_1@sbx_cloud,ssh sbx_1@sbx_cloud,")


def test_lane_image_checks_the_seats_tools():
    image = (HERE / "lane.dockerfile").read_text()
    root, seat = image.split("USER agent", 1)
    assert " file " in root and "command -v uvx" in seat
    assert "file --version" in seat and "uvx --version" in seat and "uv tool run --help" in seat


def test_the_lane_image_installs_the_pinned_workflow_cli():
    image = (HERE / "lane.dockerfile").read_text()
    _, seat = image.split("USER agent", 1)
    assert "RUN uv tool install standardenvs==0.2.15\n" in seat


def stage_workflow(tmp_path, env=None, dotenv="", curl=None):
    """Run ./build stage from a copy of the lane folder with stand-in git and app commands."""
    here = tmp_path / "lane"
    shutil.copytree(HERE, here, ignore=shutil.ignore_patterns("local", ".env"))
    (here / ".env").write_text(dotenv)
    commands = tmp_path / "bin"
    commands.mkdir()
    (commands / "git").write_text(
        '#!/bin/bash\ncase "$*" in *" archive "*) tar -cf - -T /dev/null ;; *" remote get-url "*) exit 1 ;; *) echo abc ;; esac\n'
    )
    (commands / "git").chmod(0o755)
    if curl is not None:
        (commands / "curl").write_text(f"#!/bin/bash\n{curl}\n")
        (commands / "curl").chmod(0o755)
    stage = tmp_path / "stage"
    run = subprocess.run(
        [here / "build", "stage", str(stage)],
        check=False,
        env={"HOME": str(tmp_path), "PATH": f"{commands}:{os.environ['PATH']}", "TMPDIR": str(tmp_path)} | (env or {}),
        text=True,
        capture_output=True,
    )
    return run, stage


@pytest.mark.parametrize("variable", ["LANE_WORKFLOW_ID", "LANE_WORKFLOW"])
def test_stage_bakes_a_workflow_uuid_for_the_sandbox_service(tmp_path, variable):
    """A service image carries the chosen workflow id as an env var in its final stage."""
    run, stage = stage_workflow(tmp_path, {variable: WORKFLOW})
    assert run.returncode == 0, run.stderr
    dockerfile = (stage / "lane.dockerfile").read_text()
    assert f"ENV SE_WORKFLOW_ID={WORKFLOW}\n" in dockerfile.rsplit("FROM lane AS sandbox", 1)[1]
    assert "workflow-secret" not in dockerfile


@pytest.mark.parametrize("env", [{}, {"LANE_WORKFLOW": "", "LANE_WORKFLOW_ID": ""}])
def test_stage_leaves_the_setup_workflow_when_no_workflow_is_set(tmp_path, env):
    """Unset stays optional: the service falls back to the setup's own workflow."""
    run, stage = stage_workflow(tmp_path, env)
    assert run.returncode == 0, run.stderr
    assert "SE_WORKFLOW_ID" not in (stage / "lane.dockerfile").read_text()


def test_stage_resolves_a_workflow_name_and_never_stages_its_key(tmp_path):
    """A name is resolved with the key on stdin; only the UUID reaches the stage."""
    dotenv = (
        'LANE_WORKFLOW="Rex Agent Teams"\n'
        "LANE_WORKFLOW_URL=https://example.test/api/ge/\n"
        "LANE_WORKFLOW_KEY=workflow-secret\n"
    )
    run, stage = stage_workflow(tmp_path, dotenv=dotenv, curl=named_app(tmp_path))
    assert run.returncode == 0, run.stderr
    assert f"ENV SE_WORKFLOW_ID={WORKFLOW}\n" in (stage / "lane.dockerfile").read_text()
    assert asked(tmp_path) == ["trace-folders", f"workflows/{SHARED}", f"workflows/{WORKFLOW}"]
    assert all(b"workflow-secret" not in p.read_bytes() for p in stage.rglob("*") if p.is_file())
    assert "workflow-secret" not in run.stdout + run.stderr


def test_stage_stops_when_no_workflow_opens_with_the_name(tmp_path):
    """An unresolved name fails the stage instead of routing traces to the setup workflow."""
    dotenv = (
        'LANE_WORKFLOW="Rex Agent Team"\n'
        "LANE_WORKFLOW_URL=https://example.test/api/ge/\n"
        "LANE_WORKFLOW_KEY=workflow-secret\n"
    )
    run, stage = stage_workflow(tmp_path, dotenv=dotenv, curl=named_app(tmp_path))
    assert run.returncode != 0
    assert 'no workflow named "Rex Agent Team" opens with LANE_WORKFLOW_KEY' in run.stderr
    assert "workflow-secret" not in run.stdout + run.stderr
    assert not stage.exists()


def test_the_lane_image_holds_claudes_tracing_plugin_outside_the_folder_every_claude_seat_loads():
    image = (HERE / "lane.dockerfile").read_text()
    [where] = re.findall(r"git clone -q https://github.com/standard-envs/live-traces (\S+)", image)
    assert f"git -C {where} checkout -q e0ce33b8f1418a52fb8e6cf9aed1226b012b1572\n" in image
    assert f"{where}/plugins/live-traces" in (HERE / "bin/lane-start").read_text()
    assert not where.startswith("/opt/lane/plugins")


def test_a_lock_that_cannot_be_taken_still_lets_the_list_be_written(tmp_path):
    lane_in(tmp_path)
    env = fake(tmp_path, sbx="""echo '[{"name":"x","id":"sbx_1"}]'""", rex="")
    (tmp_path / "lanes.csv.lock").mkdir()  # a lock file nothing can open
    run = subprocess.run([tmp_path / "lane", "show", "x"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=5)
    assert run.returncode == 0 and "without its lock" in run.stderr
    assert (tmp_path / "lanes.csv").read_text().splitlines()[1].startswith("x,ssh://sbx_1@sbx_cloud,")


# A machine of yours (LANE_HOST=box), played by this folder: what ./lane sends it over ssh runs here, with no input when
# ssh is told -n, and its own sbx answers as sbx 0.57 does: bare uuids, templates by repository and tag, keys in custom_secrets.
UUID = "a9fec819-1a73-46bc-9cca-be54e58f296f"
OWN_SBX = f"""printf '> %s\\n' "$*" >> $HOME/log; case "$*" in
    "ls --json") echo '[{{"name": "x", "id": "{UUID}", "status": "running", "created_at": "2026-01-01T00:00:00.5Z"}}]' ;;
    "template ls --json") echo '[{{"repository": "docker.io/library/lane", "tag": "20260101-000000", "name": null}},
        {{"repository": "docker.io/library/lane", "tag": "20260102-000000", "name": null}},
        {{"repository": "docker.io/library/lane", "tag": "latest", "name": null}},
        {{"repository": "docker.io/library/sandbox-kit-assembled", "tag": "913aa93c241ecaf6", "name": null}}]' ;;
    "secret ls --json") echo '{{"secrets": [{{"name": "github", "scope": "global"}}], "env_only_count": 0,
        "custom_secrets": [{{"env": "SOME_KEY", "scope": "global", "targets": ["a.example.com", "b.example.com"]}}]}}' ;;
    "create "*) echo "disk $DOCKER_SANDBOXES_ROOT_SIZE" >> $HOME/log ;;
    *nproc*) printf '8\\n16063\\n' ;;
    "exec -i"* | "secret set"* | "template load"*) cat >> $HOME/log ;;
esac"""
TO_BOX = """if [[ " $* " == *" box "* ]]; then
    [[ " $* " != *" -n "* ]] || exec </dev/null
    while [[ $1 != box ]]; do shift; done
    exec bash -c "${*:2}"
fi
"""
ON_BOX = "lane,rex,ssh,board,updated\nx,ssh://x.box.lane-host,ssh x.box.lane-host,http://127.0.0.1:1/,t\n"


@pytest.mark.parametrize("machine", ["box", "mac"])  # mac is this Mac, which no ssh reaches here
def test_up_on_your_own_machine_makes_the_lane_there_and_keeps_it_up(tmp_path, machine):
    lane_in(tmp_path)
    (tmp_path / ".env").write_text(f"LANE_REPO=o/r\nLANE_SSH_HOSTS=build\nLANE_HOST={machine}\n")
    (tmp_path / "secrets").write_text("#!/bin/bash\n")
    (tmp_path / "secrets").chmod(0o755)
    (tmp_path / ".ssh").mkdir()
    no_mac = '[[ " $* " != *" mac "* ]] || exit 255\n'
    env = fake(tmp_path, sbx=OWN_SBX, ssh=no_mac + TO_BOX + HOST, psql="cat >/dev/null", createdb="", rex="",
               pgrep='[[ $* != *"sbx exec"* ]]', nohup='echo "$*" >> $HOME/held')  # fmt: skip
    run = subprocess.run([tmp_path / "lane", "up", "x"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    did = (tmp_path / "log").read_text(errors="replace")  # the bundle with its key is a .tar
    assert ("> create --name x -t docker.io/library/lane:20260102-000000 --static-mcp linear --pull never --cpus 8 -m 16384m shell\ndisk 60g\n"
            in did)  # fmt: skip
    assert "--cloud" not in did
    assert "SOME_KEY a.example.com b.example.com\n" in did
    assert (tmp_path / "held").read_text().splitlines()[0] == "sbx exec x sleep infinity"  # else it stops within a minute
    assert f"x,ssh://x.{machine}.lane-host,ssh x.{machine}.lane-host," in (tmp_path / "lanes.csv").read_text()
    # No limit ends a lane there, so neither does its key: the line starts with the key itself.
    assert re.fullmatch(rf"ssh-ed25519 \S+ rex-lane-{UUID}@{machine}\n", (tmp_path / ".ssh/authorized_keys").read_text())


def test_a_lane_on_your_own_machine_is_saved_and_deleted_there(tmp_path):
    (tmp_path / "lanes.csv").write_text(ON_BOX)  # the row says where it is: LANE_HOST is not set
    ssh = TO_BOX + f'echo "$*" >> {tmp_path}/reached; [[ $* != *"bash -s" ]] || cat {tmp_path}/tgz; cat >/dev/null'
    lane_in(tmp_path)
    (tmp_path / "tgz").write_bytes(copy_of(GOOD))
    env = fake(tmp_path, sbx=OWN_SBX, ssh=ssh, psql='q=$(cat); [[ $q != *"count(*)"* ]] || echo 5', createdb="", rex="",
               pkill=f'echo "$*" >> {tmp_path}/closed', date=DATE)  # fmt: skip
    run = subprocess.run([tmp_path / "lane", "rm", "x"], input="now\n", env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    kept = tmp_path / "saved" / "x" / f"{STAMP}-e58f296f"
    assert (kept / LOG).read_bytes() == b"log"
    assert json.loads((kept / "run.json").read_text())["vm"] == f"{UUID}@box"
    did = (tmp_path / "log").read_text()
    assert "> rm x --force\n" in did and "--cloud" not in did
    assert all(" x.box.lane-host " in line for line in (tmp_path / "reached").read_text().splitlines())
    assert (tmp_path / "closed").read_text().endswith(" x.box.lane-host\n")
    assert (tmp_path / "lanes.csv").read_text().splitlines()[1:] == []


def test_a_cloud_lane_is_still_found_there_once_lane_host_is_set(tmp_path):
    (tmp_path / "lanes.csv").write_text("lane,rex,ssh,board,updated\n" + ROW.format("x", "sbx_1"))
    deleted, run = end(tmp_path, copy_of(GOOD), lane_env={"LANE_HOST": "box"})
    assert deleted == ["--cloud rm x --force"], run.stderr


def test_a_quiet_lane_on_your_own_machine_is_poked_by_name_and_never_told_docker_ends_it(tmp_path):
    lane_in(tmp_path)
    calls = tmp_path / "calls"
    sbx = f'[[ $* != "ls --json" ]] || {{ echo >> {calls}; (( $(wc -l < {calls}) <= 2 )) || {{ echo "[]"; exit; }}; }}\n' + OWN_SBX
    env = fake(tmp_path, sbx=sbx, ssh=TO_BOX + 'cat >/dev/null; printf "end\\t1\\t{}\\n"',
               psql='q=$(cat); [[ $* != *"-F |"* ]] || echo "t|1|f|run"', osascript=f'echo "$2" >> {tmp_path}/told',
               pkill="", sleep="", createdb="") | {"LANE_IDLE": "-1"}  # fmt: skip
    run = subprocess.run([tmp_path / "lane", "follow", "x", f"{UUID}@box"], env=env, capture_output=True, text=True, timeout=20)
    assert run.returncode == 0, run.stderr
    did, told = (tmp_path / "log").read_text(), (tmp_path / "told").read_text()
    assert "> exec x bash -lc " in did and "Nothing new has reached the board" in did
    assert "Wrap up now" not in did  # made months ago by its created_at: in the cloud its time would be long up
    assert "is STILL RUNNING. Its orchestrator was poked" in told and "billing" not in told
    assert "x is deleted" in told


def upload_to_box(tmp, mac, its, build=0):
    """Run ./lane upload to an AMD64 machine from an ARM Mac: when each image was built ("" for none), and ./build's exit code."""
    lane_in(tmp)
    for tag, made in {"latest": mac, "linux-amd64": its}.items():
        if made:
            (tmp / f"made-{tag}").write_text(made)
    (tmp / "build").write_text(f"""#!/bin/bash
echo "${{LANE_PLATFORM-}}" >> $HOME/builds
(( {build} )) || echo 2026-01-05T11:00:00.5Z > $HOME/made-${{LANE_PLATFORM//\\//-}}
exit {build}\n""")
    (tmp / "build").chmod(0o755)
    docker = """echo "$*" >> $HOME/docker; case "$*" in
        *inspect*) tag=${*: -1}; tag=${tag##*:}; [[ -f $HOME/made-$tag ]] || exit 1
            [[ $* != *Architecture* ]] || { [[ $tag == *amd64 ]] && echo amd64 || echo arm64; }
            [[ $* != *Created* ]] || cat $HOME/made-$tag ;;
        save*) echo "the image" ;;
    esac"""
    env = fake(tmp, docker=docker, sbx=OWN_SBX, ssh=TO_BOX, uname="[[ $* == -m ]] && echo x86_64") | {"LANE_HOST": "box"}
    run = subprocess.run([tmp / "lane", "upload"], env=env, capture_output=True, text=True)
    read = lambda name: (tmp / name).read_text() if (tmp / name).exists() else ""
    return run, read("builds").splitlines(), read("log"), read("docker")


@pytest.mark.parametrize(("mac", "its", "builds"), [
    ("2026-01-05T09:06:53.446Z", "2026-01-05T09:06:53.44Z", []),
    ("2026-01-05T09:06:53.446Z", "2026-01-05T10:00:00Z", []),
    ("", "2026-01-05T09:06:53.446Z", []),
    ("2026-01-05T10:00:00Z", "2026-01-05T09:06:53.446Z", ["linux/amd64"]),
    ("2026-01-05T10:00:00Z", "", ["linux/amd64"]),
    ("", "", ["linux/amd64"]),
], ids=["same second", "newer", "no image for the Mac", "older", "none", "no image at all"])  # fmt: skip
def test_upload_to_your_own_machine_sends_a_current_image_for_its_processor(tmp_path, mac, its, builds):
    run, built, did, docker = upload_to_box(tmp_path, mac, its)
    assert run.returncode == 0, run.stderr
    assert built == builds
    made = "2026-01-05T11:00:00" if builds else its.split(".")[0].rstrip("Z")
    assert f"Sending lane:linux-amd64, built {made} UTC, to box" in run.stdout
    (new,) = re.findall(r"^tag lane:linux-amd64 (docker\.io/library/lane:[0-9]{8}-[0-9]{6})$", docker, re.M)
    assert "> policy init allow-all\n" in did and "> template load /dev/stdin\nthe image\n" in did
    assert {f"docker.io/library/lane:2026010{n}-000000" for n in (1, 2)} == set(re.findall(r"^> template rm (\S+) --force$", did, re.M))
    assert f"rmi {new}" in docker  # its extra name on this Mac


def test_upload_to_your_own_machine_sends_no_old_image_when_the_build_fails(tmp_path):
    run, built, did, _ = upload_to_box(tmp_path, "2026-01-05T10:00:00Z", "2026-01-05T09:06:53.446Z", build=1)
    assert run.returncode == 1 and built == ["linux/amd64"]
    assert "template load" not in did and "Sending" not in run.stdout


def test_upload_teaches_ssh_the_address_of_a_lane_on_your_own_machine_once(tmp_path):
    lane_in(tmp_path)
    (tmp_path / ".ssh").mkdir()
    mine = "Host box\n  HostName box.example.com\n"
    (tmp_path / ".ssh/config").write_text(mine)
    docker = '[[ $* != *Architecture* ]] || echo amd64; [[ $* != *Created* ]] || echo t'
    env = fake(tmp_path, docker=docker, sbx=OWN_SBX, ssh=TO_BOX + f'printf "%s\\n" "$@" > {tmp_path}/went', uname="[[ $* == -m ]] && echo x86_64")
    for _ in range(2):
        subprocess.run([tmp_path / "lane", "upload"], env=env | {"LANE_HOST": "box"}, check=True, capture_output=True)
    assert (tmp_path / ".ssh/config").read_text() == "Include rex-lane-hosts\n" + mine
    # The real ssh reads the rule and asks for the lane by name, on the machine: a lane's name may hold dots.
    (tmp_path / "bin/ssh").write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" > {tmp_path}/went\n')
    subprocess.run(["/usr/bin/ssh", "-F", tmp_path / ".ssh/rex-lane-hosts", "my.lane.box.lane-host", "true"],
                   env=env | {"SHELL": "/bin/bash"}, capture_output=True, timeout=5)  # fmt: skip
    assert (tmp_path / "went").read_text().splitlines()[-6:] == ["box", "PATH=$PATH:/opt/homebrew/bin:/usr/local/bin;", "sbx", "ssh", "proxy", "my.lane.sbx"]
    # An address in a repo's .gitmodules is anyone's: its machine is never an option of ssh, nor a * in it a file's name here.
    (tmp_path / "x;id.box.lane-host").touch()
    for address, last in ("a.-Fevil.lane-host", ["--", "-Fevil", "PATH=$PATH:/opt/homebrew/bin:/usr/local/bin;", "sbx", "ssh", "proxy", "a.sbx"]), (
        "x*.box.lane-host", ["--", "box", "PATH=$PATH:/opt/homebrew/bin:/usr/local/bin;", "sbx", "ssh", "proxy", "x*.sbx"]):  # fmt: skip
        subprocess.run(["/usr/bin/ssh", "-F", tmp_path / ".ssh/rex-lane-hosts", address, "true"],
                       env=env | {"SHELL": "/bin/bash"}, cwd=tmp_path, capture_output=True, timeout=5)  # fmt: skip
        assert (tmp_path / "went").read_text().splitlines()[-7:] == last
    # A lane on this Mac takes no ssh to a machine: its own sbx is asked.
    (tmp_path / "went").unlink()
    (tmp_path / "bin/sbx").write_text(f'#!/bin/bash\necho "$*" > {tmp_path}/asked\n')
    subprocess.run(["/usr/bin/ssh", "-F", tmp_path / ".ssh/rex-lane-hosts", "my.lane.mac.lane-host", "true"],
                   env=env | {"SHELL": "/bin/bash"}, capture_output=True, timeout=5)  # fmt: skip
    assert (tmp_path / "asked").read_text() == "ssh proxy my.lane.sbx\n" and not (tmp_path / "went").exists()
    # Rex tries a Unix socket, which Docker's ssh refuses, and goes another way once ssh tells it so: at INFO, not at ERROR.
    rule = subprocess.run(["/usr/bin/ssh", "-G", "-F", tmp_path / ".ssh/rex-lane-hosts", "x.box.lane-host"], capture_output=True, text=True)
    assert "loglevel INFO" in rule.stdout.splitlines()


@pytest.mark.parametrize("own", [False, True], ids=["ours", "your own local/secrets"])
def test_secrets_go_to_the_machine_in_lane_host(tmp_path, own):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path)
    (tmp_path / ".env").write_text(f"LANE_HOST=box\nDEEPSEEK_API_KEY=deep\n{TRACING}")
    if own:
        (tmp_path / "local").mkdir()
        (tmp_path / "local/secrets").write_text('#!/bin/bash\necho "own $*"\n')
        (tmp_path / "local/secrets").chmod(0o755)
    env = fake(tmp_path, sbx=OWN_SBX, ssh=TO_BOX, gh="echo token")
    run = subprocess.run([tmp_path / "secrets"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    if own:
        assert run.stdout == "own --host box\n"
        return
    did = (tmp_path / "log").read_text()
    assert did == "> secret set --force github\ntoken> secret set-custom --env DEEPSEEK_API_KEY --host api.deepseek.com --value-stdin\ndeep" \
        "> secret set-custom --env LANE_WORKFLOW_KEY --host example.test --value-stdin\nworkflow-secret"
    assert "token" not in run.stdout and "GitHub: sent to Docker on box" in run.stdout


# Another Mac over ssh: its Keychain opens for the connection that unlocked it (ssh -S) and stays locked to every other one,
# and its sbx needs it to make a lane and for the keys.
KEYCHAIN = {
    "ssh": '[[ " $* " != *" -S "* ]] || export SHARED=1\n' + TO_BOX + "cat >/dev/null\n",
    "security": """if [[ $1 == unlock-keychain ]]; then
    echo asked >> $HOME/asked; read -r typed; [[ $typed == right && -n ${SHARED-} ]] && touch $HOME/open
elif [[ -z ${SHARED-} || ! -e $HOME/open ]]; then echo "security: User interaction is not allowed."; exit 36; fi""",
    "sbx": """case "$*" in
    create* | secret*) [[ -n ${SHARED-} && -e $HOME/open ]] || { echo "macOS Keychain denied access" >&2; exit 1; } ;;
    *) [[ -z ${SHARED-} ]] || echo "$*" >> $HOME/strays ;;
esac
""" + OWN_SBX,
}


@pytest.mark.parametrize("password", ["right", "wrong"])
@pytest.mark.parametrize("command", [["secrets"], ["lane", "up", "x"]], ids=["secrets", "up"])
def test_another_macs_keychain_is_opened_with_its_password_for_the_calls_that_need_it(tmp_path, command, password):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path)
    (tmp_path / ".env").write_text("LANE_REPO=o/r\nLANE_HOST=box\nOPENAI_API_KEY=key\n")
    env = fake(tmp_path, psql="cat >/dev/null", createdb="", rex="", pgrep="", gh="echo token", **KEYCHAIN)
    (tmp_path / "log").touch()  # a wrong password may stop it before anything reaches sbx
    runs = [subprocess.run([tmp_path / command[0], *command[1:]], env=env, input=f"{password}\n", capture_output=True, text=True)
            for _ in range(2 if password == "right" else 1)]  # fmt: skip
    did = (tmp_path / "log").read_text(errors="replace")
    needs = "> secret set --force openai\nkey" if command == ["secrets"] else "> create --name x "
    if password == "wrong":
        assert runs[0].returncode == 1 and f"{command[0]}: the Keychain of box is still locked" in runs[0].stderr
        assert needs not in did and "may be running" not in runs[0].stderr
        return
    assert [run.returncode for run in runs] == [0, 0], runs[0].stderr
    assert did.count(needs) == 2 and (tmp_path / "asked").read_text() == "asked\n"  # the second run found it open
    assert not (tmp_path / "strays").exists()  # else the copying keeps an open Keychain's connection alive all day
    if command != ["secrets"]:
        assert did.count("SOME_KEY a.example.com b.example.com\n") == 2


@pytest.mark.parametrize("own", [False, True], ids=["ours", "your own local/secrets"])
def test_secrets_asked_for_the_cloud_go_there_whatever_lane_host_says(tmp_path, own):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path)
    (tmp_path / ".env").write_text("LANE_HOST=box\n")
    if own:
        (tmp_path / "local").mkdir()
        (tmp_path / "local/secrets").write_text('#!/bin/bash\necho "own $*"\n')
        (tmp_path / "local/secrets").chmod(0o755)
    env = fake(tmp_path, sbx=OWN_SBX, ssh="echo reached >> $HOME/log", gh="echo token")
    run = subprocess.run([tmp_path / "secrets", "--cloud"], env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    if own:
        assert run.stdout == "own --cloud\n"
        return
    assert (tmp_path / "log").read_text().startswith("> --cloud secret set --force github\n")
    assert "GitHub: sent to Docker\n" in run.stdout


@pytest.mark.parametrize("host", ["", "box"], ids=["cloud", "your own machine"])
def test_the_app_keys_recipe_sends_each_key_where_the_lanes_run(tmp_path, host):
    lane_in(tmp_path)
    shutil.copy(HERE / "secrets", tmp_path)
    (tmp_path / ".env").write_text(f"LANE_HOST={host}\n")
    recipe = (HERE / "docs/starting.md").read_text().split("### App keys")[1].split("```")[1]
    (tmp_path / "local").mkdir()
    (tmp_path / "local/secrets").write_text("#!/usr/bin/env bash\nset -euo pipefail" + recipe.replace("<app>", "app"))
    (tmp_path / "local/secrets").chmod(0o755)
    (tmp_path / "app").mkdir()
    (tmp_path / "app/.env").write_text("STRIPE_SECRET_KEY=stripe-key\n")
    env = fake(tmp_path, sbx=OWN_SBX.replace('"secret set"*', '*"secret set"*'), ssh=TO_BOX, gh="echo token")
    run = subprocess.run([tmp_path / "secrets"], env=env | {"LINEAR_API_KEY": "linear-key"}, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    cloud = "" if host else "--cloud "
    did = (tmp_path / "log").read_text()
    assert f"> {cloud}secret set-custom --env STRIPE_SECRET_KEY --host api.stripe.com --value-stdin\nstripe-key" in did
    assert f"> {cloud}secret set-custom --env LINEAR_API_KEY --host uploads.linear.app --value-stdin\nlinear-key" in did
    assert "-key" not in run.stdout


def test_every_command_and_roster_is_in_the_usage_and_on_the_commands_page(tmp_path):
    lane_in(tmp_path)
    usage = subprocess.run([tmp_path / "lane"], env=fake(tmp_path), capture_output=True, text=True).stderr
    page = (HERE / "docs/commands.md").read_text()
    dispatch = (HERE / "lane").read_text().rsplit('case "${1-}" in', 1)[1]
    groups = re.findall(r"^    ([a-z-]+(?: \| [a-z-]+)*)\)", dispatch, re.MULTILINE)
    commands = {name for group in groups for name in group.split(" | ")}
    commands -= {"follow", "ended"}  # what sync leaves running, and what a failed send prints
    assert {"up", "sign-in", "rm", "build", "upload"} <= commands
    for command in commands:
        assert f"  ./lane {command}" in usage and f"./lane {command}" in page, command
    assert usage.splitlines()[-1] == "and every command with examples in docs/commands.md."
    for roster in (HERE / "rosters").glob("*.json"):
        assert f"| `{roster.stem}` |" in page, roster.name


def test_every_setting_the_lane_scripts_read_is_in_the_example_and_on_the_settings_page():
    read = {s for f in ("lane", "settings", "build", "secrets") for s in re.findall(r"\$\{(LANE_[A-Z_]+)", (HERE / f).read_text())}
    assert "LANE_HOST" in read
    example = set(re.findall(r"^([A-Z_]+)=", (HERE / ".env.example").read_text(), re.M))
    assert read - example == set()
    rows = "".join(re.findall(r"^\| `.*", (HERE / "docs/settings.md").read_text(), re.M))
    assert example - set(re.findall(r"`([A-Z_]+)`", rows)) == set()


def test_the_settings_page_names_every_seat_of_roster_a():
    seats = {s["model_window"] for s in json.loads((HERE.parent / "lineups/mac-roster.json").read_text())["seats"]}
    names = (HERE / "docs/settings.md").read_text().split("### Seat names")[1].split("\n## ")[0]
    assert seats - set(re.findall(r"`([a-z]+)`", names)) == set()


@pytest.mark.parametrize("own", [False, True], ids=["cloud", "own machine"])  # an image's name differs between them
@pytest.mark.parametrize("made, newer", [("2026-01-05T00:00:00Z", 1), ("2025-12-31T00:00:00Z", 0), (None, 0)],
                         ids=["newer commit", "older commits", "no history"])  # fmt: skip
def test_up_says_before_it_makes_a_lane_that_its_image_is_older_than_the_plugin_here(tmp_path, own, made, newer):
    plugin = tmp_path / "plugin"
    lane = plugin / "docker-sandbox-environments"
    lane.mkdir(parents=True)
    if made:
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
        git = ["git", "-C", plugin, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        (plugin / "README.md").write_text("x")
        subprocess.run([*git, "init", "-q"], check=True, env=env)
        subprocess.run([*git, "add", "README.md"], check=True, env=env)
        subprocess.run([*git, "commit", "-q", "-m", "x"], check=True, env=env | {"GIT_COMMITTER_DATE": made})
        # The newest commit changes nothing in the plugin's folder, so it never counts.
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "elsewhere"], check=True, env=env | {"GIT_COMMITTER_DATE": "2026-01-06T00:00:00Z"})
    if own:
        lane_in(lane)
        (lane / ".env").write_text("LANE_REPO=o/r\nLANE_HOST=box\n")
        (lane / "secrets").write_text("#!/bin/bash\n")
        (lane / "secrets").chmod(0o755)
        (lane / ".ssh").mkdir()
        env = fake(lane, sbx=OWN_SBX, ssh=TO_BOX + HOST, psql="cat >/dev/null", createdb="", rex="",
                   pgrep='[[ $* != *"sbx exec"* ]]', nohup="")  # fmt: skip
        run = subprocess.run([lane / "lane", "up", "x"], env=env, capture_output=True, text=True)
        did = (lane / "log").read_text()
    else:
        did, run = up(lane, "LANE_REPO=o/r\n")
    assert run.returncode == 0, run.stderr
    assert "create --name x" in did  # it refuses nothing
    said = [line for line in run.stderr.splitlines() if "newer commits" in line]
    sent = "2026-01-02" if own else "2026-01-01"  # the newest image each stand-in has
    to = "LANE_HOST=box " if own else ""  # without it the upload goes to Docker's cloud
    assert said == [f"lane: the image was uploaded {sent}T00:00:00Z and the plugin here has {newer} newer commits;"
                    f" ./build && {to}./lane upload first gives x the newest"] * bool(newer)  # fmt: skip


@pytest.mark.parametrize("own", [False, True], ids=["cloud", "own machine"])
@pytest.mark.parametrize("built, lacks", [(0, 2), (2, 0), (None, 0)], ids=["older build", "this build", "no commit on it"])
def test_upload_says_when_its_image_was_built_before_the_newest_commits(tmp_path, own, built, lacks):
    """The commits came before the upload, so its time, all that up sees, never shows that the image lacks them."""
    plugin = tmp_path / "plugin"
    lane = plugin / "docker-sandbox-environments"
    lane.mkdir(parents=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    git = ["git", "-C", plugin, "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True, env=env)
    commits = []
    for text in "abc":
        (plugin / "README.md").write_text(text)
        subprocess.run([*git, "add", "README.md"], check=True, env=env)
        subprocess.run([*git, "commit", "-q", "-m", text], check=True, env=env)
        commits.append(subprocess.run([*git, "rev-parse", "HEAD"], check=True, env=env, capture_output=True, text=True).stdout.strip())
    lane_in(lane)
    label = "" if built is None else commits[built]  # an image from before ./build put its commit on it has none
    docker = f"""case "$*" in *Architecture*) echo amd64 ;; *Created*) echo t ;; *plugin_commit*) echo "{label}" ;; save*) echo "the image" ;; esac"""
    env = fake(lane, docker=docker, sbx=OWN_SBX, ssh=TO_BOX, uname="[[ $* == -m ]] && echo x86_64")
    run = subprocess.run([lane / "lane", "upload"], env=env | {"LANE_HOST": "box" if own else ""}, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert "template load" in (lane / "log").read_text()  # it refuses nothing
    to = "LANE_HOST=box " if own else ""
    assert run.stderr == f"lane: lane:latest was built without the plugin's {lacks} newest commits; ./build && {to}./lane upload sends them\n" * bool(lacks)


def test_lane_wind_down_cancels_when_operator_quits(tmp_path):
    deleted, _ = manual(tmp_path, "y\nq\n")
    assert not deleted
    checks = (tmp_path / "checks").read_text().splitlines()
    assert any("--cancel" in line for line in checks)
    req = checks[0].split()[-1]
    assert any(line.endswith(f"--cancel {req}") for line in checks)
    assert not (tmp_path / f"runs/this-run/locks/shutdown-{req}").exists()
    sent = (tmp_path / "sent").read_text().splitlines()
    assert any("send orchestrator Manual shutdown canceled; resume work. --from minder --when-idle" in line for line in sent)


@pytest.mark.parametrize("answers,extra", [
    ("y\nnow\nn\n", {}),
    ("y\nn\n", {"CLEAR": "1", "ALL_READY": "1"}),
], ids=["now then failed save kept", "ready then failed save kept"])
def test_lane_rm_cancels_shutdown_when_save_fails_and_vm_is_kept(tmp_path, answers, extra):
    run_dir = tmp_path / "runs" / "this-run"
    run_dir.mkdir(parents=True)
    (run_dir / "lineup.json").write_text("{}")
    (run_dir / "store.json").write_text(json.dumps({"run": "this-run", "store": "fake", "team": "x"}))
    plugin = tmp_path / "custom plugin"
    (plugin / "bin").mkdir(parents=True)
    for name, body in {
        "team": """case "$3" in
            roster) echo '[{"tab":"lead"},{"tab":"worker"}]' ;;
            send) echo "$*" >> "$HOME/sent" ;;
            *) exit 2 ;;
        esac""",
        "board": """[[ $3 == left ]] || exit 2
            if [[ $4 == --resume ]]; then rm -f "$2/ended"; exit 0; fi
            [[ -n $CLEAR ]] || { echo 'T67 taken'; exit 1; }
            if [[ $4 == --end ]]; then touch "$2/ended"; fi""",
    }.items():
        cmd = plugin / "bin" / name
        cmd.write_text("#!/bin/bash\n" + body)
        cmd.chmod(0o755)
    ssh = """case "$*" in
        *"bash -s -- "*)
            echo "$*" >> "$HOME/checks"
            while [[ $1 != bash ]]; do shift; done
            exec "$@" ;;
        *"bash -s") exit 1 ;;
    esac
    cat >/dev/null"""
    deleted, _ = end(tmp_path, copy_of(GOOD), answers=answers, ssh=ssh, flock="", lane_env={
        "TEAM_RUNS_ROOT": str(tmp_path / "runs"), "LANE_PLUGIN": str(plugin), **extra,
    })
    assert not deleted
    checks = (tmp_path / "checks").read_text().splitlines()
    req = checks[0].split()[-1]
    assert any(line.endswith(f"--cancel {req}") for line in checks)
    assert not (run_dir / f"locks/shutdown-{req}").exists()
    assert not (run_dir / "ended").exists()
    sent = (tmp_path / "sent").read_text().splitlines()
    assert any("send orchestrator Manual shutdown canceled; resume work. --from minder --when-idle" in line for line in sent)


NON_CLAUDE_ORCH_LOGS = [
    pytest.param(f".gemini/antigravity-cli/brain/{SESSION}/.system_generated/logs/transcript.jsonl", id="antigravity-brain"),
    pytest.param(f".gemini/antigravity-cli/conversations/{SESSION}.pb", id="antigravity-pb"),
    pytest.param(f".codex/sessions/2026/12/29/rollout-2026-12-29-{SESSION}.jsonl", id="codex"),
    pytest.param(f".pi/agent/sessions/proj/2026-12-29_{SESSION}.jsonl", id="pi"),
    pytest.param(f".grok/sessions/proj/{SESSION}/transcript.jsonl", id="grok"),
    pytest.param(f".grok/agent-host/sessions/{SESSION}/events.jsonl", id="grok-agent-host"),
]


@pytest.mark.parametrize("log_path", NON_CLAUDE_ORCH_LOGS)
def test_pack_captures_non_claude_orchestrator_session_from_postgres(tmp_path, log_path):
    (tmp_path / log_path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / log_path).write_text("trace")
    lineup = tmp_path / ".local/state/rex-agent-team/mac/runs/this-run/lineup.json"
    lineup.parent.mkdir(parents=True)
    lineup.write_text("{}")
    fake_psql = (
        f'q=$(cat); '
        f'if [[ $q == *"from sessions"* ]]; then '
        f'[[ $* == *"run=this-run"* ]] || exit 1; '
        f'echo "{SESSION}"; '
        f'else echo "events|1"; fi'
    )
    sent, _ = packed(tmp_path, psql=fake_psql)
    assert sent.get("lane-saved/session") == f"{SESSION}\n".encode()
    assert sent[log_path] == b"trace"


def test_pack_omits_orchestrator_session_when_no_matching_trace_exists(tmp_path):
    fake_psql = (
        f'q=$(cat); '
        f'if [[ $q == *"from sessions"* ]]; then echo "{SESSION}"; else echo "events|1"; fi'
    )
    sent, _ = packed(tmp_path, psql=fake_psql)
    assert "lane-saved/session" not in sent


@pytest.mark.parametrize("log_path", NON_CLAUDE_ORCH_LOGS)
def test_lane_verifies_orchestrator_log_for_every_supported_cli(tmp_path, log_path):
    files = GOOD | {"lane-saved/session": SESSION.encode(), log_path: b"x"}
    deleted, run = end(tmp_path, copy_of(files))
    assert deleted == ["--cloud rm x --force"], run.stderr
    (kept,) = (tmp_path / "saved" / "x").iterdir()
    assert kept.name == f"{STAMP}-6a79b069"
    saved = json.loads((kept / "run.json").read_text())
    assert saved["session"] == SESSION


def test_lane_keeps_lane_when_named_orchestrator_session_has_no_supported_log(tmp_path):
    files = GOOD | {
        "lane-saved/session": SESSION.encode(),
        ".codex/sessions/2026/12/29/rollout-other.jsonl": b"x",
    }
    deleted, run = end(tmp_path, copy_of(files))
    assert not deleted
    assert "the orchestrator's own log is missing" in run.stderr
    assert "x was NOT deleted" in run.stderr


@pytest.mark.parametrize("host", ["100.64.0.1", "[fd7a::1]"])
def test_a_lane_on_the_shared_database_keeps_its_password_out_of_the_address(tmp_path, host):
    env = fake(tmp_path, psql=f'echo "$*" > {tmp_path}/args; cat > {tmp_path}/sql')
    run = subprocess.run([HERE / "bin/lane-database", "billing"], capture_output=True, text=True, timeout=10, env=env | {
        "LANE_PLUGIN": str(HERE.parent), "LANE_VM": "vm-1", "LANES_DATABASE_URL": f"postgresql://writer:p%3Aw@{host}/lanes?sslmode=require"})
    assert run.returncode == 0, run.stderr
    assert run.stdout.startswith(f"postgresql://writer@{host}:5432/lanes?sslmode=require&options=-c%20search_path%3Dteam%20-c%20lanes.vm%3Dvm-1&")
    assert "p:w" not in (said := run.stdout + run.stderr + (tmp_path / "args").read_text()) and "p%3Aw" not in said
    passes = tmp_path / ".pgpass"
    assert passes.read_text() == "*:*:*:writer:p\\:w\n" and passes.stat().st_mode & 0o777 == 0o600


def test_follow_copies_nothing_from_a_lane_that_writes_here_itself(tmp_path):
    (tmp_path / "next").write_text(json.dumps([{"name": "x-2", "sandbox_id": SANDBOX, "state": "stopped"}]))
    run, calls = service_lane(tmp_path, "follow", "x-2", SANDBOX, WRITES_HERE="t")
    assert run.returncode == 0, run.stderr
    assert not [c for c in calls if c.startswith("ssh ") or "mac.sql" in c]


def test_a_save_takes_no_rows_of_a_database_every_lane_shares(tmp_path):
    (tmp_path / ".lane.json").write_text('{"lineup": "x", "store": "postgresql://writer@mac/lanes"}')
    files, _ = packed(tmp_path, pg_dump="echo every lane", env='export SE_NAME=x; exec /usr/bin/env "$@"')
    assert LOG in files and not {"lane-saved/board.sql", "lane-saved/counts"} & set(files)
