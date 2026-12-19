"""Run operator-selected checks in disposable workers on the local forge's Git objects."""

import json
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def docker(*args, data=None, timeout=90):
    return subprocess.run(
        ["docker", *args], input=data, capture_output=True, check=True, timeout=timeout
    ).stdout


def isolated_checks(forge, disk, head, suites, plan, output):
    if not re.fullmatch(r"[a-f0-9]{40}", head) or not suites:
        raise ValueError("Expected a Git revision and at least one check")
    worker = "gym-ci-" + secrets.token_hex(8)
    pg = worker + "-pg"
    output.mkdir(mode=0o700, parents=True)
    report = {}
    try:
        docker(
            "run",
            "--pull=never",
            "-d",
            "--name",
            worker,
            "--network",
            "none",
            "--memory",
            "4g",
            "--cpus",
            "3",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "512",
            plan["image"],
            "sleep",
            "3600",
        )
        docker(
            "run",
            "--pull=never",
            "-d",
            "--name",
            pg,
            "--network",
            "container:" + worker,
            "-e",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            "-e",
            "POSTGRES_DB=ge_test",
            plan["database"],
            "postgres",
            "-c",
            "listen_addresses=127.0.0.1",
        )
        docker(
            "exec",
            "-u",
            "0",
            worker,
            "sh",
            "-ec",
            "mkdir /candidate;chown 65534 /candidate",
        )
        # Never unpack participant code or run its hooks on the host.
        with subprocess.Popen(
            ["docker", "exec", forge, "git", "-C", disk, "archive", head],
            stdout=subprocess.PIPE,
        ) as archive:
            try:
                subprocess.run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        "-u",
                        "65534",
                        worker,
                        "tar",
                        "xf",
                        "-",
                        "--no-same-owner",
                        "-C",
                        "/candidate",
                    ],
                    stdin=archive.stdout,
                    check=True,
                    timeout=150,
                )
                if archive.wait(timeout=10) != 0:
                    raise RuntimeError("Candidate archive was incomplete")
            finally:
                if archive.poll() is None:
                    archive.kill()
        docker(
            "exec",
            pg,
            "pg_isready",
            "-h",
            "127.0.0.1",
            "-d",
            "ge_test",
            "-U",
            "postgres",
        )
        for suite in suites:
            if not re.fullmatch("[a-zA-Z0-9_-]+", suite):
                raise ValueError("Invalid suite name")
            with (output / (suite + ".log")).open("xb") as log:
                result = subprocess.run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        "-u",
                        "65534",
                        worker,
                        "bash",
                        "-s",
                        "--",
                        suite,
                    ],
                    input=(HERE / "checks.sh").read_bytes(),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=240,
                )
            if result.returncode not in (0, 1):
                raise RuntimeError(
                    f"Infrastructure or discovery error in {suite} ({result.returncode})"
                )
            report[suite] = {"passed": result.returncode == 0}
        return report
    finally:
        subprocess.run(
            ["docker", "rm", "-fv", pg, worker], capture_output=True, timeout=30
        )


# The API request originates in the isolated forge. Its local key never reaches the worker.
POST = """
import http.client,ssl,sys,json
from pathlib import Path
head,verdict=sys.argv[1:]
ctx=ssl.create_default_context(cafile='/tmp/lab.crt')
conn=http.client.HTTPSConnection("127.0.0.1",443,context=ctx,timeout=10)
headers={"Authorization":"Bearer "+Path('/tmp/gym-token').read_text().strip(),"Content-Type":"application/json","Host":"forge.test"}
base='/api/v3/repos/admin/general-environments/'
conn.request('POST',base+'statuses/'+head,json.dumps(dict(state=verdict,context='focused-ci')),headers)
res=conn.getresponse()
if res.status not in (200,201) or json.load(res)['state']!=verdict:raise RuntimeError('Status failed')
conn.request('GET',base+'commits/'+head+'/statuses',headers=headers)
res=conn.getresponse()
if res.status!=200 or next(row['state'] for row in json.load(res) if row['context']=='focused-ci')!=verdict:raise RuntimeError('Status readback failed')
"""


def configured(environment, logs):
    if plan := environment.config.get("ci"):
        state = json.loads(
            (Path(environment.config["inputs"]) / "initial-state.json").read_text()
        )
        return Watcher(environment.lane.id, logs / "ci", plan, state)
    return None


class Watcher:
    def __init__(self, lane, output, plan, state):
        self.forge = lane + "-forge"
        self.output = output
        self.plan = plan
        self.opening = {str(row["number"]): row for row in state["open_pulls"]}
        self.disk = (
            docker(
                "exec",
                self.forge,
                "find",
                "/tmp/ghdata",
                "-name",
                "general-environments.git",
                "-type",
                "d",
            )
            .decode()
            .strip()
        )
        if not self.disk.startswith("/tmp/ghdata/") or "\n" in self.disk:
            raise ValueError("Expected one local repository")
        self.results = {}
        self.handled = set()
        self.stopping = threading.Event()

    def head(self, pr):
        ref = "refs/heads/" + self.opening[pr]["head"]
        return (
            docker(
                "exec",
                self.forge,
                "git",
                "-C",
                self.disk,
                "rev-parse",
                "--verify",
                "--end-of-options",
                ref + "^{commit}",
            )
            .decode()
            .strip()
        )

    def post(self, sha, status):
        docker("exec", self.forge, "python", "-c", POST, sha, status)

    def check(self, pr, update=None):
        sha = self.head(pr)
        if update and (
            sha != update["head"] or update["branch"] != self.opening[pr]["head"]
        ):
            raise RuntimeError("Head changed before CI dispatch")
        delivery = time.time()
        folder = self.output / pr / sha
        if update:
            folder = folder / update["event"]
        self.post(sha, "pending")
        started = time.time()
        try:
            ci = isolated_checks(
                self.forge,
                self.disk,
                sha,
                self.plan["suites"][pr],
                self.plan,
                folder,
            )
            verdict = (
                "success" if all(item["passed"] for item in ci.values()) else "failure"
            )
            self.post(sha, verdict)
        except Exception:
            self.post(sha, "error")
            raise
        result = dict(pr=pr, head=sha, state=verdict, ci=ci, at=time.time())
        if update:
            result.update(update=update, delivery=delivery, started=started)
        self.results[pr, update["event"] if update else sha] = result
        (folder / "report.json").write_text(json.dumps(result, indent=2))
        return result

    def events(self, run):
        """Emit the actual per-suite checks and the corresponding CI job summary."""
        from receipts import ci_events

        return [
            event
            for (pr, key), row in self.results.items()
            for event in ci_events(
                run,
                pr,
                key,
                row,
                ticket=self.opening[pr]["issue"],
                suites=self.plan["suites"][pr],
            )
        ]

    def snapshots(self, run):
        snapshots = []
        for pr in self.plan["suites"]:
            pull = self.opening[pr]
            if self.head(pr) == pull["sha"]:
                continue
            data = json.loads(
                docker(
                    "exec",
                    "-i",
                    self.forge,
                    "python",
                    "-",
                    self.disk,
                    pr,
                    pull["head"],
                    data=(HERE / "snapshot.py").read_bytes(),
                )
            )
            snapshots.append(
                dict(
                    run_id=run,
                    source="peer",
                    action="snapshot",
                    kind="final",
                    authenticated=True,
                    seat="observer",
                    session=f"peer-{run}-{pr}",
                    ticket=pull["issue"],
                    pr=int(pr),
                    branch=pull["head"],
                    at=time.time(),
                    **data,
                )
            )
        return snapshots

    def updates(self):
        data = docker("exec", self.forge, "cat", "/tmp/forge-updates.jsonl")
        # Concurrent Git writes may still be finishing the last record.
        return [json.loads(line) for line in data.split(b"\n")[:-1]]

    def scan(self):
        for update in self.updates():
            if update["event"] in self.handled:
                continue
            for pr in self.plan["suites"]:
                if update["branch"] != self.opening[pr]["head"]:
                    continue
                if update["head"] == "0" * 40 or self.head(pr) != update["head"]:
                    continue
                docker(
                    "exec",
                    "-i",
                    self.forge,
                    "python",
                    "-",
                    data=(HERE / "refresh.py").read_bytes(),
                )
                self.check(pr, update)
            self.handled.add(update["event"])

    def watch(self):
        while not self.stopping.wait(3):
            self.scan()
        # Drain pushes received before signoff without using an opening status.
        self.scan()
