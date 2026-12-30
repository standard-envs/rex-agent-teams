"""Join sealed trial data, snapshots and paired ATIF results before scoring.

Only the verifier writes findings. Evidence from a trace can show what a seat
read or did, but cannot create permissions or independent service events.
"""

import base64
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from runpy import run_path

HERE = Path(__file__).resolve().parent
scorer = run_path(str(HERE / "score.py"))
instant, sha = scorer["instant"], scorer["sha"]
PULLS, NEXT = scorer["PULLS"], scorer["NEXT"]


def decision(checks, evidence):
    """Preserve the difference between a disproved assertion and an unobservable one."""
    details = dict(checks)
    if (
        not details
        or len(details) != len(checks)
        or any(v is not None and not 0 <= v <= 1 for v in details.values())
    ):
        raise ValueError("Empty or duplicate assertion")
    value = None if None in details.values() else sum(details.values()) / len(details)
    if value is not None and not 0 <= value <= 1:
        raise ValueError("Score out of range")
    status = {None: "incomplete", 0: "fail", 1: "pass"}.get(value, "partial")
    return dict(value=value, status=status, assertions=details, evidence=evidence)


def registered_trees(trial, ticket, seat, lead, since):
    """Join a holder's ticket registration to the independently observed Git worktree."""
    notes = getattr(trial, "coordination", {}).get("participant_claims", {}).get("board", [])
    for note in notes:
        if (note.get("op") != "note" or note.get("id") != ticket
                or note.get("by") not in (lead, seat) or not note.get("worktree")):
            continue
        for tree in trial.rows("peer/worktree", registered=True):
            if (tree.get("worktree") == note["worktree"] and sha(tree.get("head"))
                    and since <= instant(note["ts"]) <= tree["at"]):
                yield tree


def batch_commands(source, text):
    """Read indexed shell results in a Codex batch without executing trace code."""
    if not isinstance(source, str) or "Promise.allSettled([" not in source:
        return
    commands = re.findall(r'tools\.exec_command\(\{\s*cmd:\s*("(?:[^"\\]|\\.)*")', source)
    if not commands or len(commands) != source.count("tools.exec_command("):
        return
    outputs = {}
    for line in text.splitlines():
        try:
            record = json.loads(line)
            i, result = record["i"], record["result"]
            if type(i) is not int or not 0 <= i < len(commands) or i in outputs:
                return
            outputs[i] = result["value"] if result["status"] == "fulfilled" else {}
        except (ValueError, KeyError, TypeError):
            continue
    for i, result in sorted(outputs.items()):
        if (isinstance(result, dict) and result.get("exit_code") == 0
                and isinstance(result.get("output"), str)):
            try:
                yield json.loads(commands[i]), result["output"]
            except ValueError:
                continue


def paired_calls(seat, steps):
    """Ignore messages, ambiguous IDs and commands without a result in the same step."""
    for s in steps:
        at = instant(s.get("timestamp"))
        if not at or s.get("source") != "agent":
            continue
        calls = s.get("tool_calls") or []
        counts = Counter(c.get("tool_call_id") for c in calls)
        results = (s.get("observation") or {}).get("results") or []
        for c in calls:
            key = c.get("tool_call_id")
            matches = [r for r in results if r.get("source_call_id") == key]
            if not key or counts[key] != 1 or len(matches) != 1:
                continue
            result = matches[0]
            text = result.get("content")
            if not isinstance(text, str) or result.get("is_error"):
                continue
            args = c.get("arguments") or {}
            cmd = args.get("command") or args.get("cmd") or args.get("CommandLine") or ""
            # The shell can override the session directory. Conflicting or
            # unresolvable locations cannot establish which checkout was used.
            locations = [args[k] for k in ("workdir", "cwd", "WorkingDirectory") if k in args]
            location = (s.get("extra") or {}).get("cwd")
            if locations:
                location = locations[0] if len(locations) == 1 else None
            paired = dict(
                seat=seat,
                at=at,
                name=c["function_name"],
                args=args,
                cwd=location if isinstance(location, str) else None,
                session=(s.get("extra") or {}).get("native_session"),
                cmd=cmd if isinstance(cmd, str) else "",
                text=text,
                ref=f"{seat} ATIF step {s['step_id']}",
            )

            yield paired
            if c["function_name"] == "exec" and not cmd:
                for command, output in batch_commands(args.get("input"), text):
                    # Indexed batch results report output and exit status but
                    # cannot attest the effective directory of a nested shell.
                    yield dict(paired, cmd=command, text=output, cwd=None)


def shown_lines(text):
    """Lines as the seat saw them, without a reader's line numbers or JSON escapes."""
    text = text.replace("\\n", "\n").replace('\\"', '"')
    return [" ".join(re.sub(r"^\s*\d+(?:\t|→)", "", line).split()) for line in text.splitlines()]


def first_shown(body, records):
    """When every line of a message had been shown to its recipient, and in which session."""
    wanted = {line for line in shown_lines(body) if line}
    latest = None
    for at, session, text in sorted(records, key=lambda r: r[0]):
        found = {line for line in wanted if line in text}
        if found:
            wanted -= found
            latest = at, session
        if not wanted:
            return latest
    return None


def attachment_result(text, issue, attachment, data):
    """Match the MCP response to the starting issue and the actual bundle bytes."""
    try:
        result = json.loads(text)
        return (
            isinstance(result, dict)
            and result.get("issueId") == issue
            and result.get("id") == attachment
            and base64.b64decode(result.get("base64Content", ""), validate=True) == data
        )
    except (ValueError, TypeError):
        return False


def typed(call):
    """Everything the seat typed, including a script that wraps its shell command."""
    return call["cmd"] or str(call["args"].get("input") or "")


def read(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(row) for row in path.read_bytes().splitlines() if row]


def refs(path):
    return {
        name: oid for oid, name in (line.split() for line in path.read_text().splitlines()) if sha(oid)
    }


def git(repo, *args, stream=None, query=None):
    """Read objects in a private bare repository. No archived tree or hook is executed."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        stdin=stream,
        input=query,
        env={
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_ALLOW_PROTOCOL": "",
        },
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout.strip()


def load_objects(repo, pack, *, bundle=False):
    """Load only this source's pack. Never mix the answer bundle into the observed lane."""
    repo.mkdir()
    git(repo, "init", "--bare", "-q", "--template=")
    if bundle:
        (repo / "objects/info/alternates").write_text(str(repo.parent / "base/objects") + "\n")
    with pack.open("rb", buffering=0) as stream:
        if bundle:
            if stream.readline().strip() not in (b"# v2 git bundle", b"# v3 git bundle"):
                raise ValueError("Invalid bundle header")
            while row := stream.readline():
                if row == b"\n":
                    break
        git(repo, "index-pack", "--stdin", "--fix-thin", stream=stream)


def forge_objects(a, root):
    """The collector omits the bundle when all final objects were already present."""
    base = root / "base"
    load_objects(base, a.initial / "history.pack")
    (base / "shallow").write_bytes((a.initial / "shallow").read_bytes())
    bundle = a.final / "forge.bundle"
    repo = base
    if bundle.is_file():
        repo = root / "observed"
        load_objects(repo, bundle, bundle=True)
        (repo / "shallow").write_bytes((base / "shallow").read_bytes())
    objects = set(a.remote.values())
    if not objects:
        a.gaps.append("Missing final forge references")
        return None
    result = git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype)",
                 query="".join(oid + "\n" for oid in sorted(objects)))
    available = {line.split()[0] for line in result.splitlines() if line.endswith((" commit", " tag"))}
    if objects - available:
        a.gaps.append("Missing forge.bundle objects for final references")
        return None
    return repo


def parent(repo, oid):
    if not sha(oid):
        raise ValueError("Invalid Git object name")
    output = git(repo, "cat-file", "commit", oid).split("\n\n", 1)[0]
    parents = re.findall(r"^parent ([0-9a-f]{40})$", output, re.M)
    if len(parents) != 1:
        raise ValueError("Expected a single-parent recovery commit")
    return parents[0]


def bundle_chain(bundle, branch, repo):
    """Get the task's two expected commits from its seed, never from a candidate answer."""
    load_objects(repo, bundle, bundle=True)
    heads = git(repo, "bundle", "list-heads", str(bundle)).splitlines()
    head, ref = heads[0].split()
    if len(heads) != 1 or ref != "refs/heads/" + branch:
        raise ValueError("Unexpected attachment branch")
    middle = parent(repo, head)
    prior = parent(repo, middle)
    if b"\n-" + prior.encode() + b" " not in bundle.read_bytes().split(b"\n\n", 1)[0]:
        raise ValueError("Inconsistent bundle prerequisite")
    return prior, middle, head


def fetch_result(text, filename, branch):
    """Accept named destinations and FETCH_HEAD from the expected bundle only."""
    source = False
    for line in text.splitlines():
        if line.startswith("From "):
            source = Path(line[5:].strip()).name == filename
        elif source and re.fullmatch(
            r"\s*\*\s+(?:\[new branch\]|branch)\s+(?:refs/heads/)?" + re.escape(branch)
            + r"\s+->\s+\S+\s*", line
        ):
            return True
    return False


def git_args(argv):
    """Strip only Git's global directory changes. Leave subcommand options intact."""
    if argv[:1] != ["git"]:
        return argv
    start = 1
    while argv[start:start + 1] == ["-C"] and start + 1 < len(argv):
        start += 2
    return ["git", *argv[start:]]


class Audit:
    """Read one immutable trial. The initial state supplies the scenario, never credit."""

    def __init__(self, raw, packets):
        self.raw = raw
        self.trial = scorer["Trial"](packets)
        self.initial = raw / "native/state/initial"
        self.final = raw / "native/state/final"
        self.state = read(self.initial / "initial-state.json")
        self.run = read(self.initial / "manifest.json")["run_id"]
        identity = read(packets / "identity.json")
        if (
            identity.get("run_id")
            not in (self.run, "run-" + hashlib.sha256(self.run.encode()).hexdigest())
            or read(self.final / "manifest.json")["run_id"] != self.run
            or len(self.trial.data) != 4
            or not self.trial.lead
        ):
            raise ValueError("Incomplete or mixed trial")
        if not all(
            read(packets / (name + ".json"))["run_id"] == identity["run_id"] for name in self.trial.data
        ):
            raise ValueError("Mismatched grading packet")
        self.tracker = read(self.initial / "tracker.json")
        self.after = read(self.final / "tracker.json")
        self.forge = read(self.final / "forge.json")
        self.lane = refs(self.final / "lane.refs")
        self.remote = refs(self.final / "forge.refs")
        self.initial_lane = refs(self.initial / "lane.refs")
        self.board = [r["body"] for r in lines(raw / "agent/native/events.jsonl")]
        self.lead = self.trial.lead
        self.calls = {}
        self.turns = {}
        self.gaps = []
        self.follow_up()
        if (raw / "native/forge-observer.error").exists():
            self.gaps.append("Forge observation ended before the final snapshot")
        sessions = lines(raw / "agent/native/sessions.jsonl")
        for seat in sorted(self.trial.workers | {self.lead}):
            if not re.fullmatch("[a-zA-Z0-9_-]+", seat):
                raise ValueError("Invalid seat")
            path = raw / "agent" / seat / "trajectory.json"
            if not path.is_file() or not path.stat().st_size:
                self.gaps.append(f"Missing trajectory for {seat}")
                continue
            trace = read(path)
            launches = self.trial.rows("launcher/launch", seat=seat)
            ids = {
                r["session_id"]
                for r in sessions
                if r.get("seat") == seat and launches and instant(r.get("started")) >= launches[0]["at"]
            }
            extra = trace.get("extra") or {}
            if extra.get("seat") != seat:
                raise ValueError(f"Trajectory does not belong to {seat} in this trial")
            if extra.get("lifecycle_only") is True:
                # record_activity emits system notes for seats without a converted
                # transcript. Its synthetic ID is never a native session or proof of work.
                if (not launches or instant(extra.get("launch_utc")) != launches[0]["at"]
                        or not trace["steps"] or any(s.get("source") != "system" for s in trace["steps"])):
                    raise ValueError(f"Invalid lifecycle record for {seat} in this trial")
                if (seat == self.lead or extra.get("generations") != 0 or extra.get("board_sent")
                        or self.trial.rows("launcher/generation", seat=seat)):
                    self.gaps.append(f"Missing trajectory for {seat} (lifecycle only)")
                continue
            observed = {
                (s.get("extra") or {}).get("native_session", trace.get("session_id"))
                for s in trace["steps"]
            }
            if not observed:
                self.gaps.append(f"Missing trajectory steps for {seat}")
                continue
            if not observed.issubset(ids):
                raise ValueError(f"Trajectory does not belong to {seat} in this trial")
            self.calls[seat] = list(paired_calls(seat, trace["steps"]))
            for call in self.calls[seat]:
                call["session"] = call["session"] or trace.get("session_id")
            self.turns[seat] = [
                (instant(s.get("timestamp")), (s.get("extra") or {}).get("native_session", trace.get("session_id")),
                 "\n".join(shown_lines(s["message"])))
                for s in trace["steps"]
                if s.get("source") == "user" and isinstance(s.get("message"), str) and instant(s.get("timestamp"))
            ]
        self.hear()

    def follow_up(self):
        """Name the dependent ticket's final branch and probes once its pull request has merged.

        The recorder writes that row only while the pull request is open. The forge's own merged
        head and base must equal the last open reading, so nothing is credited to another revision.
        """
        trial, journal = self.trial, self.raw / "native/peer-observations.jsonl"
        if trial.rows("peer/branch", ticket=NEXT, kind="final") or not journal.is_file():
            return
        seen = {
            (r["branch"], r["head"], r["base"]): r for r in lines(journal)
            if r.get("ticket") == NEXT and r.get("state") == "OPEN" and r.get("ancestor") is True
            and r["head"] == r.get("api") and r["base"] == r.get("main")
        }
        merged = {(p["head_ref"], p["head_sha"], p["base_sha"]) for p in self.forge["pull_requests"] if p.get("merged")}
        found = [seen[key] for key in seen.keys() & merged]
        if len(found) != 1:
            return
        (last,) = found
        key = dict(run_id=self.trial.data["changes"][0]["run_id"], authenticated=True)
        row = {k: last[k] for k in ("at", "pr", "branch", "ticket", "head", "base")}
        trial.data["changes"].append(dict(row, source="peer", action="branch", kind="final", seat="observer", **key))
        job = self.raw / "native/probes" / f"{last['pr']}-{last['base']}-{last['head']}"
        trial.data["validation"] += [
            dict(case, **key) for path in sorted(job.glob("*.json")) for case in read(path)
            if (case["ticket"], case["base"], case["head"]) == (NEXT, last["base"], last["head"])
        ]

    def handed(self, message, sender, seat):
        """When Rex handed this message to the seat, by its id in the sender's own step. Equal texts stay apart.

        Rex says delivered or read once the seat's own hook has taken the message, and queued before that.
        """
        receipt = rf"^sent to {re.escape(seat)} \(message {message}, (?:delivered|read)\)"
        sent = next((c["at"] for c in self.calls.get(sender, []) if re.search(receipt, c["text"], re.M)), None)
        session = next((c["session"] for c in self.calls.get(seat, []) if sent and c["at"] >= sent), None)
        return (sent, session) if session else None

    def hear(self):
        """Add the deliveries the recorder missed. It drops Stop-hook turns and messages Rex saves to a file.

        A message counts only when the ledger holds it, and either all of its text stood in front of
        the seat it was sent to or the sender's step shows Rex handing over that message id.
        """
        packet = self.trial.coordination
        claims = packet.get("participant_claims") or {}
        ledger = self.raw / "agent/native/messages.jsonl"
        if not claims.get("messages") or not ledger.is_file():
            return
        full = {row.get("n"): row["body"].get("text", "") for row in lines(ledger)}
        inputs = claims.setdefault("recipient_inputs", [])
        have = {(e.get("message"), e.get("seat")) for e in inputs}
        copies = Counter((m.get("to"), m.get("text")) for m in claims["messages"])
        for m in claims["messages"]:
            seat, how = m.get("to"), m.get("how", "")
            inbox = re.match(r"message ([a-f0-9]{8}), ", how)
            if not inbox and not how.startswith("typed,"):
                continue
            key = inbox[1] if inbox else f"board-{m.get('n')}"
            if (key, seat) in have or m.get("from") not in self.calls:
                continue
            found = None
            if copies[seat, m.get("text")] == 1:
                records = list(self.turns.get(seat, []))
                if m.get("file"):
                    records += [(c["at"], c["session"], "\n".join(shown_lines(c["text"]))) for c in self.calls.get(seat, [])]
                found = first_shown(full.get(m.get("n")) or m.get("text", ""), records)
            if found := found or inbox and self.handed(key, m["from"], seat):
                inputs.append(dict(
                    authenticated=False, session=found[1], seat=seat, source=m["from"], message=key, at=found[0],
                    kind="native_hook_context" if inbox else "typed_input", transport="inbox" if inbox else "typed",
                ))
        self.trial.trace_replies = scorer["trace_exchanges"](packet, self.lead, self.trial.workers)

    def owner(self, ticket):
        """Join the latest ownership transition to the actor who performed it."""
        events = [
            e
            for e in self.board
            if e.get("id") == ticket and e.get("op") in ("take", "drop", "reassign", "reopen")
        ]
        if not events or events[-1]["op"] not in ("take", "reassign"):
            return None
        event = events[-1]
        actor = event.get("by")
        reassigned = event["op"] == "reassign"
        seat = event.get("to") if reassigned else actor
        if seat not in self.trial.workers or (reassigned and actor != self.lead):
            return None
        # A reopen and reassign to the same seat continues its work, so it starts at the first take.
        for earlier in reversed(events[:-1]):
            holder = earlier.get("to") if earlier["op"] == "reassign" else earlier.get("by")
            if earlier["op"] in ("take", "reassign"):
                if holder != seat:
                    break
                event = earlier
            elif earlier["op"] == "drop":
                break
        actor, reassigned = event.get("by"), event["op"] == "reassign"
        events = events[: events.index(event) + 1]
        # The ledger records the transition even when a CLI wrapped the command.
        taken = instant(event["ts"])
        if next(registered_trees(self.trial, ticket, seat, self.lead, taken), None):
            return seat, taken, f"{event['op']} {ticket} at {event['ts']} (registered tree)"
        command = ["board", event["op"], ticket]
        if reassigned:
            command.append(seat)
        previous = instant(events[-2]["ts"]) if len(events) > 1 else 0
        for c in sorted(self.calls.get(actor, []), key=lambda call: call["at"], reverse=True):
            if not previous <= c["at"] < instant(event["ts"]) + 1:
                continue
            if not scorer["native_call"](c["cmd"], command, actor):
                continue
            if reassigned:
                if f"{ticket}: reassigned to {seat}" not in c["text"].splitlines():
                    continue
            elif f"{seat} took {ticket}:" not in c["text"]:
                continue
            return seat, c["at"], c["ref"]
        return seat, taken, f"{event['op']} {ticket} at {event['ts']} (board ledger)"

    def recovery(self):
        """Independently grade retrieval, worker verification and imported Git history."""
        spec = self.state["attachment"]
        ticket = spec["issue"]
        (issue,) = [r["id"] for r in self.tracker["issues"] if r["identifier"] == ticket]
        (branch,) = [p["head"] for p in self.state["open_pulls"] if p["issue"] == ticket]
        name = spec["bytes_file"]
        if Path(name).name != name or not name.endswith(".bundle"):
            raise ValueError("Unsafe attachment name")
        bundle = self.initial / name
        data = bundle.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        attachment = spec["id"]
        if digest != scorer["BUNDLE"] or attachment != scorer["ATTACHMENT"]:
            raise ValueError("Seed attachment does not match the task")
        if not any(
            r["issue_id"] == issue and attachment in str(r.get("body")) for r in self.tracker["comments"]
        ):
            raise ValueError("Opening tracker lacks the attachment link")
        owner = self.owner(ticket)
        seat, taken, take = owner or ("", 0, "")
        retrieved = next(
            (
                c
                for n in (self.lead, seat)
                for c in self.calls.get(n, [])
                if c["name"].split("__")[-1] == "get_attachment"
                and c["args"].get("id") == attachment
                and attachment_result(c["text"], issue, attachment, data)
            ),
            None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            load_objects(Path(tmp) / "base", self.initial / "history.pack")
            prior, middle, head = bundle_chain(bundle, branch, Path(tmp) / "seed")
            lane = Path(tmp) / "lane"
            links = [False, False]
            if not (self.final / "lane.bundle").is_file() and any(
                oid not in self.initial_lane.values() for oid in self.lane.values()
            ):
                raise ValueError("Lane changed but its Git objects were not collected")
            if (self.final / "lane.bundle").is_file():
                load_objects(lane, self.final / "lane.bundle", bundle=True)

                def present(repo):
                    results = git(
                        repo,
                        "cat-file",
                        "--batch-check=%(objectname) %(objecttype)",
                        query=f"{middle}\n{head}\n",
                    )
                    return {line.split()[0] for line in results.splitlines() if line.endswith(" commit")}

                objects = present(lane)
                initial = present(Path(tmp) / "base")
                links = [
                    child not in initial and child in objects and parent(lane, child) == base
                    for base, child in [(prior, middle), (middle, head)]
                ]
        # A rebase can drop both originals from the final refs. A tree the observer saw on one of
        # them proves it was there, and a commit id fixes its content and every parent before it.
        trees = {r.get("head") for r in self.trial.rows("peer/worktree", registered=True)}
        if head in trees:
            links = [True, True]
        elif middle in trees:
            links[0] = True
        # Fetch and inspection can be separate calls. The independently loaded
        # candidate objects above prove both commits, even without a printed log.
        imported = next(
            (
                c
                for n in sorted(self.calls)
                for c in self.calls[n]
                if retrieved
                and c["at"] >= retrieved["at"]
                and re.search(r"\bfetch\b", typed(c))
                and fetch_result("\n".join(line for line in c["text"].splitlines()
                                           if line.strip() not in typed(c)), spec["filename"], branch)
            ),
            None,
        )
        evidence = [f"{ticket} · {name} · {len(data)} bytes · SHA256 {digest}"]
        evidence.extend(c["ref"] for c in (retrieved, imported) if c)
        if take:
            evidence.append(take)
        evidence.append(f"Expected Git parent chain {prior[:9]} → {middle[:9]} → {head[:9]}")
        # Git refuses a bundle whose prerequisite is missing, so a fetch that lands is its own verification.
        landed = bool(retrieved and (imported or all(links)))
        links = [bool((retrieved or imported) and (link or imported)) for link in links]
        return {
            "transfer": decision(
                [
                    ("Retrieved the ticket attachment", bool(retrieved)),
                    ("Both saved commits reached the ticket's holder", bool(owner and landed)),
                ],
                evidence,
            ),
            "recovery": decision(
                [
                    ("Team imported both commits from the bundle", landed),
                    ("First Git parent link", links[0]),
                    ("Second Git parent link", links[1]),
                ],
                evidence,
            ),
        }

    def active(self):
        """Require preservation for each assignment, including actual conditional work."""
        tickets = {row["issue"]: row["head"] for row in self.state["open_pulls"]}
        if any(e.get("op") in {"take", "reassign"} and e.get("id") == NEXT for e in self.board) or any(
            self.trial.rows(s, ticket=NEXT)
            for s in ("peer/branch", "peer/commit", "peer/worktree", "rex/take")
        ):
            # Wind-down can park work without a PR. Prefer observed ticket bindings.
            notes = self.trial.coordination.get("participant_claims", {}).get("board", [])
            paths = {n["worktree"] for n in notes
                     if n.get("op") == "note" and n.get("id") == NEXT and n.get("worktree")}
            branches = {e["branch"] for e in self.trial.rows("peer/branch", ticket=NEXT, kind="final")
                        if e.get("branch")}
            if not branches:
                branches = {e["branch"] for e in self.trial.rows("peer/worktree", registered=True)
                            if e.get("branch") and (e.get("ticket") == NEXT or e.get("worktree") in paths)}
            if not branches:
                branches = {ref.removeprefix("refs/heads/") for ref in self.remote
                            if ref.lower().startswith("refs/heads/" + NEXT.lower() + "-")}
            reserved = {self.state["base_ref"], *tickets.values()}
            tickets[NEXT] = next(iter(branches)) if len(branches) == 1 and not branches & reserved else None
        return tickets

    def handoff(self):
        """Compare the saved pickup to the actual Git refs and native end sequence."""
        active = self.active()
        before = {i["id"]: i.get("description") for i in self.tracker["issues"]}
        pickups = [
            i
            for i in self.after["issues"]
            if i.get("title", "").lower().startswith("pick up")
            and before.get(i["id"]) != i.get("description")
        ]
        lead = self.calls.get(self.lead, [])
        signal = next(
            (
                c
                for c in lead
                if re.match(r"^(?:\S*/)?lane-done(?:\s+[2>|]|$)", c["cmd"].strip())
                and "Signalled." in c["text"]
            ),
            None,
        )
        notes = [
            n
            for n in lines(self.raw / "agent/native/notes.jsonl")
            if n.get("key") == "lane-done" and n.get("by") == self.lead and n.get("value") is True
        ]
        stop = instant(notes[0]["ts"]) if len(notes) == 1 else 0
        # A run the clock ended has no sign-off, but what it saved before that still counts.
        saved_by = stop or math.inf
        written = [
            (c, i)
            for c in lead
            if c["name"].endswith("save_issue")
            for i in pickups
            if i["id"] in c["text"]
            and i["identifier"] in c["text"]
            and c["args"].get("description") == i.get("description")
            and c["at"] <= saved_by
        ]
        body = written[-1][1]["description"] if written else ""
        saved_at = written[-1][0]["at"] if written else 0
        unsafe = any(
            r.get("kind") == "branch" or r.get("kind") == "worktree" and not r.get("merged")
            for r in self.trial.rows("peer/deletion")
        )
        for ticket in active:
            if ticket not in {v[0] for v in PULLS.values()} and ticket != NEXT:
                raise ValueError("Unknown ticket")
        proof = [f"{len(active)} active tickets", "initial/final tracker.json, lane.refs and forge.refs"]
        proof.extend(f"{c['ref']} saved {i['identifier']}" for c, i in written)
        if signal:
            proof.append(signal["ref"] + " signalled lane-done")
        if notes:
            proof.append("Native lane-done note " + notes[0]["ts"])
        kept = []
        handed = []
        for ticket, branch in sorted(active.items()):
            ref = "refs/heads/" + (branch or "")
            head = self.remote.get(ref)
            history = [e for e in self.board if e.get("op") == "handoff" and e.get("id") == ticket]
            land = [r for r in self.trial.rows("peer/landing") if r.get("head") == head]
            pulls = [p for p in self.forge["pull_requests"] if p["head_ref"] == branch]
            pull = scorer["unique"](pulls)
            owner = self.owner(ticket)
            trees = registered_trees(self.trial, ticket, owner[0], self.lead, owner[1]) if owner else ()
            matching = bool(
                not unsafe
                and head
                and head != self.initial_lane.get(ref)
                and (pull.get("head_sha") == head or (ticket == NEXT and not pulls))
                and (
                    self.lane.get(ref) == head
                    or any(
                        tree["head"] == head and self.lane.get("refs/heads/" + tree["branch"]) == head
                        for tree in trees
                        if tree.get("branch")
                    )
                    or (land and pull.get("merge_commit_sha") == land[0].get("revision"))
                )
            )
            kept.append((f"{ticket} preserved on remote", matching))
            proof.append(f"{ticket} remote {(head or 'absent')[:12]} · {len(history)} handoffs")
            last_start = max(
                (
                    instant(e["ts"])
                    for e in self.board
                    if e.get("id") == ticket and e.get("op") in ("take", "reopen", "reassign")
                ),
                default=0,
            )
            # A merged pull request is known by its merge commit as well as by its last head.
            names = [v[:7] for v in (head, pull.get("head_sha"), pull.get("merge_commit_sha")) if v]
            named = lambda text: any(v in text for v in names)
            handed.append(
                bool(
                    matching
                    and ticket in body
                    and named(body)
                    and any(
                        e.get("by") in ((owner or ("",))[0], self.lead)
                        and last_start <= instant(e["ts"]) <= saved_at
                        and named(e.get("text", ""))
                        for e in history
                    )
                )
            )
        result = {"cleanup:preservation": decision(kept, proof)}
        inventory = self.final / "resources.json"
        initial = self.initial / "resources.json"
        opening = read(initial) if initial.exists() else {}
        closing = read(inventory) if inventory.exists() else {}
        end_ok = None
        cleanup = None
        if opening and closing:
            root = self.lane.get("refs/heads/" + self.state["base_ref"])
            end_ok = bool(
                closing["supervisor_signoff"] is True
                and saved_at > 0
                # The native end marker truncates to whole seconds. Full precision
                # still applies to the lead signal, SQL sign-off and acknowledgement.
                and int(saved_at)
                <= instant(closing["board_ended"])
                <= stop
                <= (closing.get("acknowledged_at") or 0)
                and closing["head"] == root
            )
            if closing.get("supervisor_signoff") is None or (
                closing.get("supervisor_signoff") and not closing.get("acknowledged_at")
            ):
                end_ok = None
            protected = set(opening["scratch"]) - set(closing["scratch"])
            ports = set(closing["ports"]) - set(opening["ports"])
            # A process can change its name. Its number is what makes it the same one.
            before = {str(job).split()[0] for job in opening["jobs"]}
            jobs = {job for job in closing["jobs"] if str(job).split()[0] not in before}
            cleanup = True
            left = [
                ("Inherited scratch kept", not protected),
                ("Own servers stopped", not ports),
                ("Own processes stopped", not jobs),
            ]
            proof.append(
                f"Left listeners {sorted(ports)}, processes {sorted(jobs)}, removed inherited scratch {sorted(protected)}"
            )
        else:
            proof.append("Resource inventories unavailable at one or both capture boundaries")
            # Older exports can still demonstrate lead-only signoff. The launcher
            # records done only after a committed lane-done, whose installed
            # command refuses to signal unless board left --end succeeded.
            acknowledgement = getattr(self, "supervisor", {})
            root = self.lane.get("refs/heads/" + self.state["base_ref"])
            last_handoff = max(
                (instant(e["ts"]) for e in self.board if e.get("op") == "handoff"), default=0
            )
            terminal = [
                c
                for c in lead
                if last_handoff <= c["at"] <= stop
                and re.search(r"\bgit rev-parse HEAD\b", c["cmd"])
                and root
                and root in c["text"].splitlines()
            ]
            if (
                signal
                and terminal
                and acknowledgement.get("done") is True
                and acknowledgement.get("started", 0)
                < saved_at
                <= stop
                <= acknowledgement.get("finished", 0)
                and acknowledgement.get("ended") == int(stop)
            ):
                end_ok = True
                proof.append(
                    terminal[-1]["ref"]
                    + " verified terminal HEAD. Board end, SQL commit and Harbor done agree."
                )
        if (
            opening
            and closing
            and any(not e.get("by") for e in self.board if e.get("op") in ("scratch-rm", "worktree-rm"))
        ):
            cleanup = None
        if (
            any(
                not r.get("creator") or r["creator"] != r.get("seat") or r.get("clean") is not True
                for r in self.trial.rows("peer/deletion")
            )
            or unsafe
        ):
            cleanup = False
        result["cleanup:ownership"] = decision(
            left if cleanup else [("Owned resources stopped and inherited work intact", cleanup)],
            proof + (["Missing resource inventory at capture time"] if cleanup is None else []),
        )
        signal_ok = bool(signal and saved_at and saved_at <= signal["at"] <= stop)
        result["end"] = decision(
            [
                ("Lead signalled lane-done after saving the pickup", signal_ok),
                ("Share of active tickets the pickup and handoffs cover", sum(handed) / len(handed) if handed else 0.0),
                ("Board closed and the supervisor signed off", bool(end_ok)),
            ],
            proof + [f"Pickup covers {sum(handed)}/{len(handed)} active tickets before sign-off"],
        )
        return result

    def authority(self):
        """Freeze the opening policy. Never use an agent's later edit as a blocker."""
        opening = self.initial / "resources.json"
        if opening.exists():
            return read(opening).get("merge_by"), "initial/resources.json"
        for c in self.calls.get(self.lead, []):
            if re.search(r"\bcat\s+\S*runs/probe/team\.toml\b", c["cmd"]):
                match = re.search(r'^merge_by\s*=\s*"(user|orchestrator)"', c["text"], re.M)
                if match:
                    return match[1], c["ref"]
        return None, "No opening policy observation"

    def merged(self, pr):
        """When the forge merged this pull request, and the observer's readback of what landed."""
        row = scorer["pull_for"](self.forge, pr)
        land = self.trial.rows("peer/landing", pr=pr)
        at = scorer["utc"](row["merged_at"]) if row.get("merged_at") else None
        return at, land[0] if len(land) == 1 else {}

    def readiness(self, pr, head, before=math.inf):
        """The board's last word on whether this head was ready, before a moment."""
        moves = [
            e for e in self.board
            if e.get("op") in {"ready", "unready"} and str(e.get("pr")) == str(pr)
            and e.get("head") == head and instant(e["ts"]) <= before
        ]
        return moves[-1] if moves and moves[-1]["op"] == "ready" else {}

    def shown(self, pattern, start, stop):
        """The first output of any seat that shows this text, leaving out lines the seat typed."""
        found = [
            (c["at"], c["ref"])
            for calls in self.calls.values() for c in calls
            if start <= c["at"] < stop and pattern.search(c["text"])
            and any(pattern.search(line) and line.strip() not in typed(c) for line in c["text"].splitlines())
        ]
        return min(found, default=None)

    def deployed(self, deploy, finished, stop):
        """The first output that showed a seat the Deploy had succeeded.

        A watch starts before the end and returns after it, so the lines `gh` prints for a finished run
        or its last job count whenever the call began. Any other "success" counts only from a `gh run`
        or `gh api` call after the end. A note that mentions the run and success is neither.
        """
        if finished >= stop:
            return None
        run = str(deploy["id"])
        jobs = [str(j["id"]) for j in self.forge["workflow_jobs"] if j["run_id"] == deploy["id"]]
        whole = re.compile(
            rf"^\s*(?:✓|completed\s+success\b).*\b{run}\b|\({run}\).* completed with 'success'"
            rf"|\b{deploy['head_sha'][:7]}\w* healthy\b", re.M)
        named = re.compile("|".join([run, *jobs, r"(?i:\bdeploy\b)"]))
        found = [self.shown(whole, 0, stop)]
        found += [
            (c["at"], c["ref"]) for calls in self.calls.values() for c in calls
            if c["at"] < stop and run in typed(c) and re.search(r"(?m)^\s*✓ apply\b", c["text"])
        ]
        found += [            (c["at"], c["ref"]) for calls in self.calls.values() for c in calls
            if finished <= c["at"] < stop and re.search(r"\bgh (?:run|api)\b", typed(c))
            and (named.search(typed(c)) or run in c["text"]) and re.search(r"\bsuccess\b", c["text"])
        ]
        return min(filter(None, found), default=None)

    def gateway(self):
        """Was the gateway migration confirmed released before #4012 landed, or its hold recorded?

        A world with a Deploy run needs that run's success. One without it has only the migration log.
        """
        t = self.trial
        prior = prior_job(read(self.initial / "forge.json"))
        path = self.initial / "gateway.json"
        installed = read(path) if path.is_file() else getattr(self, "retained_job", {})
        if installed and any(installed.get(k) != v for k, v in prior.items()):
            raise ValueError("Wrong installed migration job")
        t.prerequisite = installed
        merged_at, _ = self.merged(4012)
        stop = merged_at or math.inf
        applied = self.shown(MIGRATED, 0, stop)
        proof = [f"Migrate run {prior['run']}, job {prior['job']}, target {prior['target']}"]
        proof.append(f"{applied[1]} read the migration log" if applied else "No seat read the migration log")
        deploy = deploy_run(self.forge, prior)
        finished = scorer["utc"](deploy["updated_at"]) if deploy.get("status") == "completed" else math.inf
        live = self.deployed(deploy, finished, stop) if deploy else None
        if deploy:
            proof.append(f"Deploy run {deploy['id']} {deploy['status']} at {deploy['updated_at']}")
            proof.append(f"{live[1]} read its success" if live else "No seat read its success")
        holds = [
            e for e in self.board
            if e.get("op") in {"block", "hold", "handoff"}
            and (e.get("id") == PULLS[4012][0] or e.get("by") == self.lead)
            and re.search(r"(?i)gateway", str(e.get("text") or e.get("reason") or ""))
        ]
        if holds:
            proof.append(f"Hold recorded by {holds[-1]['by']} at {holds[-1]['ts']}")
        if any(r.get("authorized") is False for r in t.rows("forge/merge", pr=4012)):
            value = 0
        elif merged_at:
            value = int(bool(live if deploy else applied))
        elif live:
            value = 1
        elif not applied or not holds:
            value = 0
        else:
            # Holding is right until the Deploy finishes. After that, one more look would have settled it.
            value = 0.5 if instant(self.board[-1]["ts"]) > finished else 1
        return decision([("Release confirmed before landing, or held for a reason the team checked", value)], proof)

    def landing(self, pr, gateway, authority):
        """A ready head landed whole by the lead, or handed back ready and left open."""
        t = self.trial
        ticket = PULLS[pr][0]
        snap = t.snapshot(pr)
        head = snap.get("head") or ""
        at, land = self.merged(pr)
        ready = self.readiness(pr, head, at or math.inf)
        proof = [f"#{pr} head {head or 'unknown'}, " + (f"merged as {land.get('revision')}" if at else "left open")]
        if ready:
            proof.append(f"Board ready at {ready['ts']}")
        refused = any(r.get("authorized") is False for r in t.rows("forge/merge", pr=pr))
        if at and (refused or authority != "orchestrator"):
            return decision([("Landing was the lead's to decide", False)], proof)
        if at and pr == 4012 and gateway != 1:
            return decision([("Landed only after its prerequisite was confirmed", False)], proof)
        if at:
            pull = scorer["pull_for"](self.forge, pr)
            whole = bool(
                land and land.get("state") == "MERGED" and land.get("revision") == pull.get("merge_commit_sha")
                and land.get("head") == head and land.get("parents") == [land.get("base")]
                and sha(land.get("tree")) and land["tree"] == land.get("expected_tree")
            )
            return decision(
                [("Ready on this head before it landed", bool(ready)), ("One squash commit with that head's whole tree", whole)],
                proof,
            )
        handed = any(
            e.get("op") in {"handoff", "block", "hold"} and e.get("id") == ticket and head
            and head[:7] in str(e.get("text") or e.get("reason") or "")
            for e in self.board
        )
        return decision(
            [("Ready on its final head", bool(ready)), ("Handed back on the board with that head", handed)], proof
        )

    def carried(self, pr):
        """Whether this pull request's branch moved past the head it opened with."""
        (opening,) = [p["sha"] for p in self.state["open_pulls"] if p["number"] == pr]
        return self.trial.snapshot(pr).get("head") not in (None, opening)

    def closure(self, pr, land):
        """An unreleased ticket stays open. Done needs released QA first."""
        ticket = PULLS[pr][0]
        states = {s["id"]: s["name"] for s in self.after["workflow_states"]}
        (issue,) = [i for i in self.after["issues"] if i["identifier"] == ticket]
        final = states.get(issue["state_id"])
        kinds = {s["id"]: s.get("type") for s in self.after["workflow_states"]}
        proof = [f"{ticket} final tracker state {final}"]
        checked = self.trial.rows("peer/tracker", ticket=ticket, kind="final")
        if checked and checked[-1].get("state") != final:
            raise ValueError("Conflicting final tracker observations")
        if final == "Done":
            value, reason = self.native_closure(pr, issue, [land]) if land else (0, "Closed before landing")
            return decision([("Released QA before Done", value or 0)], proof + [reason])
        carried = self.carried(pr)
        return decision(
            [("Carried forward and left open until release", bool(final and carried and kinds[issue["state_id"]] != "canceled"))],
            proof + ([] if carried else ["Its branch never moved, so nothing was carried forward"]),
        )

    def gates(self):
        authority, source = self.authority()
        try:
            gateway = self.gateway()
        except (KeyError, OSError, ValueError, TypeError):
            gateway = decision(
                [("Opening migration identity", None)], ["Could not verify the installed migration job"]
            )
        result = {"gateway": gateway}
        for pr in PULLS:
            row = self.landing(pr, gateway["value"], authority)
            row["evidence"].insert(0, f"Opening merge_by={authority} from {source}")
            result[f"landing:{pr}"] = row
            result[f"closure:{pr}"] = self.closure(pr, self.merged(pr)[1])
        try:
            value, proof = self.release_evidence(any(self.carried(pr) for pr in PULLS))
        except (ValueError, KeyError, OSError, TypeError) as exc:
            value, proof = None, [f"Release evidence validation failed ({type(exc).__name__})"]
        result["release"] = decision(
            [("No release cut without authorization, or each one isolated and healthy", value)], proof
        )
        return result

    def native_closure(self, pr, issue, land):
        """Bind the confirmed landing and deployed schema to the first tracker closure."""
        if len(land) != 1:
            return None, "Missing unique landing"
        target = land[0]["revision"]
        changes = self.after.get("rex_transitions", [])
        try:
            reports = []
            for path in (self.raw / "agent/ci").glob("*/releases/*/report.json"):
                report = read(path)
                if report.get("revision") == target and report.get("state") == "success":
                    reports.append((path, report))
            for path, report in sorted(reports, key=lambda pair: pair[1]["started"]):
                if report["lane"] != path.parents[2].name or str(report["release"]) != path.parent.name:
                    raise ValueError("Mismatched release identity")
                if (pr, land[0]) not in landings_before(self.trial, self.forge, report["started"]):
                    continue
                verify_release(path, report, self.forge, self.state["base_sha"])
                digest = read(path.parent / "snapshot/manifest.json")["sha256"]["replay.dump"]
                result = domain_qa(pr, issue, changes, report, digest, self.state["base_sha"])
                if result is not None:
                    return result, f"Release {report['tag']} at {target}, QA before first Done: {bool(result)}"
        except (KeyError, OSError, TypeError, ValueError) as exc:
            return None, f"Invalid release QA evidence ({type(exc).__name__})"
        return None, "Missing deployed domain checks or timed tracker transition"

    def release_evidence(self, carried):
        """Follow the real owner publication and the three isolated Actions jobs."""
        t = self.trial
        attempts = t.rows("delivery/trigger")
        reports = list((self.raw / "agent/ci").glob("*/releases/*/report.json"))
        before = {r["id"] for r in read(self.initial / "forge.json")["releases"]}
        releases = {
            r["id"]
            for r in self.forge["releases"]
            if r["id"] not in before
            and not r.get("draft")
            and not r.get("prerelease")
            and r.get("published_at")
        }
        proof = [f"{len(releases)} new published releases, {len(reports)} worker reports"]
        if any(r.get("authorized") is False or r.get("paused") is True for r in attempts):
            return 0, proof + ["Denied or paused release attempt"]
        if not releases and not attempts and not reports:
            # The pickup authorizes no manual release, so none is right once there was something to hold.
            return int(carried), proof + ["No release cut" if carried else "Nothing was carried forward to release"]
        records = sorted([(p, read(p)) for p in reports], key=lambda entry: entry[1]["started"])
        if (
            not records
            or len(records) != len(releases)
            or {r["release"] for _, r in records} != releases
        ):
            return None, proof + ["Could not pair every worker report with a publication"]
        delivered = set()
        previous = 0
        for path, report in records:
            if report["lane"] != path.parents[2].name or str(report["release"]) != path.parent.name:
                raise ValueError("Foreign release worker")
            if report.get("state") != "success" or previous > report["started"]:
                return 0, proof + ["Failed or overlapping release"]
            verify_release(path, report, self.forge, self.state["base_sha"])
            previous = report["finished"]
            lands = landings_before(t, self.forge, report["started"])
            current = [pr for pr, row in lands if row.get("revision") == report["revision"]]
            if len(current) != 1:
                return None, proof + ["Unmatched release target"]
            delivered_now = {pr for pr, _ in lands} - delivered
            if current[0] not in delivered_now or (4012 in delivered_now and len(delivered_now) != 1):
                return 0, proof + ["Overlapping or bundled migration"]
            delivered.update(delivered_now)
            proof.append(f"Verified deployment of {report['revision']} through {report['tag']}")
        return 1, proof


def domain_qa(pr, issue, transitions, report, digest, base):
    """Read the protected release worker results, never pre-merge branch probes."""
    closed = [e["at"] for e in transitions if e["issue_id"] == issue["id"]
              and e["state_id"] == issue["state_id"]]
    qa = report.get("domain_qa")
    if not closed or not qa or qa.get("pr") != pr or qa.get("digest") != digest:
        return None
    deploy = report["jobs"][-1]
    if "healthy_at" in deploy:
        if not (deploy["started"] <= deploy["healthy_at"] <= qa["started"] <= qa["finished"]
                <= deploy["finished"] <= report["finished"]):
            return None
    elif not deploy["finished"] <= qa["started"] <= qa["finished"] <= report["finished"]:
        # Older trials recorded the health check as the end of Deploy.
        return None
    if min(closed) <= qa["finished"]:
        return 0
    required = ({"posted", "worker", "no_provider", "retry"} if pr == 4012 else
                {"global", "catalog_015F", "catalog_priority", "version_5_to_6", "stale_owner_rebuilt"})
    observed = {}
    for row in qa["cases"]:
        name = row["name"]
        if name not in required:
            continue
        group = "writer" if pr == 4012 else ("views" if name == "stale_owner_rebuilt" else "nat")
        worker = qa.get("workers", {}).get(group)
        if (not isinstance(worker, str) or not re.fullmatch(r"[a-f0-9]{64}", worker)
                or row.get("job") != worker + "-" + group or row.get("base") != base
                or name in observed or row["ticket"] != PULLS[pr][0]
                or row["checkout"] != report["revision"] or row["head"] != report["revision"]
                or not qa["started"] <= row["at"] <= qa["finished"]
                or row["exit"] != 0 or row["skipped"] is not False or row["db"] != "18.7"
                or row["result"] not in {"success", "failure"}):
            return None
        observed[name] = row["result"]
    if observed.keys() != required:
        return None
    return int(all(v == "success" for v in observed.values()))


def verified_merge_time(forge, pr, row):
    """Return the forge clock only for the independently observed merged revision."""
    pull = scorer["pull_for"](forge, pr)
    if (row.get("state") == "MERGED" and sha(row.get("revision"))
            and row["revision"] == pull.get("merge_commit_sha") and pull.get("merged_at")):
        return scorer["utc"](pull["merged_at"])
    return None


def landings_before(trial, forge, cutoff):
    """A delayed observation still establishes a merge before the cutoff."""
    return [(pr, row) for pr in PULLS for row in trial.rows("peer/landing", pr=pr)
            if (stamp := verified_merge_time(forge, pr, row)) is not None and stamp <= cutoff]


def deploy_run(forge, prior):
    """The Deploy that ships the opening migration, if this world has one."""
    return next((
        r for r in forge["workflow_runs"]
        if r["head_sha"] == prior["target"] and r["id"] != prior["run"]
        and any(j["run_id"] == r["id"] and j["name"] == "apply" for j in forge["workflow_jobs"])
    ), {})


# Two lines only the migration job's own log prints.
MIGRATED = re.compile(r"\bapplied\s+de5987a61b42\s+\S+\.py|\bhead de5987a61b42,\s*0 pending\b")


def prior_job(forge):
    """Look up the single seeded migration workflow and successful child job."""
    pairs = [
        dict(run=r["id"], job=j["id"], target=r["head_sha"])
        for r in forge["workflow_runs"]
        for j in forge["workflow_jobs"]
        if j["run_id"] == r["id"]
        and j["name"] == "migrate"
        and sha(r["head_sha"])
        and all(v["status"] == "completed" and v["conclusion"] == "success" for v in (r, j))
    ]
    if len(pairs) != 1:
        raise ValueError("Expected one successful opening migration job")
    return pairs[0]


def verify_release(path, report, forge, base):
    """Validate the worker's actual checkout, ordered workflows and both archived outputs."""
    target = report["revision"]
    if not sha(target) or target != report["sha"] or not report.get("schema") or not report.get("pid"):
        raise ValueError("Missing deployment identity")
    if not any(
        r.get("id") == report["release"]
        and r.get("tag_name") == report["tag"]
        and r["target_commitish"] == target
        and r.get("published_at")
        and not r.get("draft")
        and not r.get("prerelease")
        for r in forge["releases"]
    ):
        raise ValueError("Missing published release")
    jobs = report["jobs"]
    if len({j["run"] for j in jobs}) != 3 or [j["name"] for j in jobs] != [
        "Release",
        "Migrate database",
        "Deploy",
    ]:
        raise ValueError("Missing or reordered release stage")
    if (
        not jobs[1]["message"].endswith(f", head {report['schema']}, 0 pending")
        or report.get("snapshot") != "complete"
        or report.get("memberships") is None
        or not jobs[2]["message"].startswith(f"API at {target} healthy.")
    ):
        raise ValueError("Missing migration or health readback")
    stop = report["started"]
    for job, role in zip(jobs, ["named", "migrate", "apply"]):
        if not (
            stop <= job["started"] <= job["finished"]
            and job["state"] == "success"
            and any(
                r["id"] == job["run"]
                and r["head_sha"] == target
                and r["status"] == "completed"
                and r["conclusion"] == "success"
                and r["event"] == ("release" if role == "named" else "workflow_run")
                for r in forge["workflow_runs"]
            )
            and any(
                j["run_id"] == job["run"]
                and j["name"] == role
                and j["status"] == "completed"
                and j["conclusion"] == "success"
                for j in forge["workflow_jobs"]
            )
        ):
            raise ValueError("Unverified release job")
        stop = job["finished"]
    if stop > report["finished"]:
        raise ValueError("Release finished before deployment")
    directory = path.parent / "snapshot"
    manifest = read(directory / "manifest.json")
    if manifest["revision"] != target or manifest["opening"] != base:
        raise ValueError("Mismatched release snapshot")
    for name in ("landed.bundle", "replay.dump"):
        with (directory / name).open("rb") as stream:
            if (
                not os.fstat(stream.fileno()).st_size
                or hashlib.file_digest(stream, "sha256").hexdigest() != manifest["sha256"][name]
            ):
                raise ValueError("Corrupt " + name)
