"""Explain coordination coverage after isolated restore without changing any reward."""

from collections import Counter
import json
from pathlib import Path


def report(packet, *, control=False, members=()):
    """Distinguish a transport control and unobserved delivery from scored behavior."""
    receipts = packet.get("receipts", [])
    claims = packet.get("participant_claims", {})
    contexts = claims.get("recipient_inputs", claims.get("hook_contexts"))
    lines = []
    if control:
        lines.append("Operator control only. No team performance was measured.")
    lines.append(f"Verified native deliveries: {len(receipts)}")
    if contexts is not None:
        lines.append(f"Supporting recipient inputs (unscored): {len(contexts)}")
        untimed = Counter(
            row.get("seat", "unknown") for row in contexts if row.get("at") is None
        )
        for name, count in untimed.items():
            lines.append(f"{name}: untimed supporting inputs = {count}")
    gaps = packet.get("measurement_gaps", [])
    if any(gap.startswith(("seal:", "coordination:", "wait window")) for gap in gaps):
        lines.append(
            "Incomplete coordination evidence. The exchange score cannot establish team performance."
        )
    lines.extend(f"Measurement gap: {gap}" for gap in gaps)
    if members:
        sent = Counter(row["from"] for row in receipts)
        received = Counter(row["to"] for row in receipts)
        supporting = Counter(row.get("seat") for row in contexts or [])
        lines.extend(
            ["", "Seat\tVerified sent\tVerified received\tSupporting inputs (unscored)"]
        )
        lines.extend(
            f"{name}\t{sent[name]}\t{received[name]}\t{supporting[name]}"
            for name in members
        )
    return "\n".join(lines)


if __name__ == "__main__":
    packet = json.loads(Path("/logs/artifacts/coordination.json").read_bytes())
    identity = json.loads(Path("/logs/artifacts/identity.json").read_bytes())
    members = identity.get("roster", {}).get(
        "members", identity.get("launch_diagnostics", {})
    )
    summary = report(
        packet,
        members=members,
        control=Path("/tmp/rex-evidence/agent/transport-control.json").is_file(),
    )
    print(summary, flush=True)
    output = Path("/logs/verifier/evidence.txt")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(summary + "\n")
