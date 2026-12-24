"""Explain grading coverage after isolated restore without changing any reward."""

import json
from collections import Counter
from pathlib import Path
from runpy import run_path


def report(packet, *, control=False, members=(), trial=None):
    """Distinguish a transport control and unobserved delivery from scored behavior."""
    receipts = packet.get("receipts", [])
    claims = packet.get("participant_claims", {})
    contexts = claims.get("recipient_inputs", claims.get("hook_contexts"))
    lines = []
    if control:
        lines.append("Operator control only. No team performance was measured.")
    lines.append(f"Verified native deliveries: {len(receipts)}")
    traced = set()
    if trial is not None:
        verified = trial.verified_replies()
        traced = trial.trace_replies - verified
        lines.append(
            f"Round trips by worker: {len(verified)} verified, {len(traced)} trace-backed, {len(trial.workers)} configured"
        )
        lines.append("Trace-backed workers: " + (", ".join(sorted(traced)) or "none"))
    if contexts is not None:
        label = (
            "Recipient inputs" if traced else "Supporting recipient inputs (unscored)"
        )
        lines.append(f"{label}: {len(contexts)}")
        untimed = Counter(
            row.get("seat", "unknown") for row in contexts if row.get("at") is None
        )
        for name, count in untimed.items():
            lines.append(f"{name}: untimed supporting inputs = {count}")
    gaps = packet.get("measurement_gaps", [])
    if any(gap.startswith(("seal:", "coordination:", "wait window")) for gap in gaps):
        lines.append(
            "Incomplete coordination evidence. Trace matches do not authenticate delivery."
        )
    lines.extend(f"Measurement gap: {gap}" for gap in gaps)
    if members:
        sent = Counter(row["from"] for row in receipts)
        received = Counter(row["to"] for row in receipts)
        supporting = Counter(row.get("seat") for row in contexts or [])
        lines.extend(["", "Seat\tVerified sent\tVerified received\tRecipient inputs"])
        lines.extend(
            f"{name}\t{sent[name]}\t{received[name]}\t{supporting[name]}"
            for name in members
        )
    if hasattr(trial, "coverage") and not control:  # a task's own grader may add it
        lines.extend(["", "Grading evidence at the scored revisions"])
        lines.extend(trial.coverage())
    return "\n".join(lines)


if __name__ == "__main__":
    packet = json.loads(Path("/logs/artifacts/coordination.json").read_bytes())
    identity = json.loads(Path("/logs/artifacts/identity.json").read_bytes())
    members = identity.get("roster", {}).get(
        "members", identity.get("launch_diagnostics", {})
    )
    summary = report(
        packet,
        trial=globals().get("trial") or run_path(str(Path(__file__).with_name("evidence.py")))["Evidence"](
            Path("/logs/artifacts")
        ),
        members=members,
        control=Path("/tmp/rex-evidence/agent/transport-control.json").is_file(),
    )
    print(summary, flush=True)
    output = Path("/logs/verifier/evidence.txt")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(summary + "\n")
