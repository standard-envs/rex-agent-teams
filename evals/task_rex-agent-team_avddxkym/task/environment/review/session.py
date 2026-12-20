"""Bridge pinned OCR file sessions to the read-only Codex review worker."""

import json
from pathlib import Path
import re
import subprocess
import sys


def main(command):
    """Pass the diff and output schema on stdin, without giving the model shell access."""
    request = re.fullmatch(
        r"Read the file (.+) and do exactly what it says\.", command[-1]
    )
    if not request:
        raise ValueError("Unexpected OCR session instruction")
    prompt = Path(request[1])
    session = prompt.parent
    if (
        prompt.name != "prompt.md"
        or not re.fullmatch("[0-9a-f]{16}", session.name)
        or session.parent != Path.cwd() / ".ocr-agent"
        or prompt.resolve(strict=True) != prompt
    ):
        raise ValueError("Unexpected OCR prompt path")
    result = session / "result.json"
    # Only replace the pinned client's file-transport suffix, never the review
    # request, diff or report schemas. Diff text can contain lookalike headings.
    body, marker, suffix = prompt.read_text().rpartition("## How to answer\n\n")
    _, destination, schema = suffix.partition(f"RESULT_FILE: {result}\n\n")
    if not marker or not destination or not schema.strip():
        raise ValueError("Unexpected OCR answer instructions")
    text = (
        body + marker + "Review the supplied material without shell or file access. "
        "Return only the answer JSON object, without Markdown or commentary.\n\n"
        + schema
    )
    answer = session / "last-message"
    subprocess.run(
        [*command[:-1], "--output-last-message", str(answer), "-"],
        input=text.encode(),
        check=True,
    )
    data = json.loads(answer.read_text())
    if not isinstance(data, dict) or not (
        data.get("content") or data.get("tool_calls")
    ):
        raise ValueError("Missing OCR answer")
    with result.open("x") as stream:
        json.dump(data, stream)


if __name__ == "__main__":
    main(sys.argv[1:])
