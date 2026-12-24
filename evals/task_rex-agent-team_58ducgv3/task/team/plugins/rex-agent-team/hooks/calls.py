"""calls: one reading of a hook call, and one way to answer it, for every CLI a seat runs.

Claude Code, Codex, Grok (`cursor-agent`), Antigravity (`agy`) and Pi each call a hook with the same
facts under other names. The team's hooks know Claude Code's names; this file knows the rest. Pi has
no hook commands, so pi.ts calls the hooks.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

# a CLI's name for a tool -> Claude Code's
TOOLS = {
    **dict.fromkeys(("run_command", "run_terminal_command", "Shell", "bash"), "Bash"),
    **dict.fromkeys(("read_file", "view_file", "read"), "Read"),
    **dict.fromkeys(("edit_file", "search_replace", "hashline_edit", "StrReplace", "EditNotebook", "edit"), "Edit"),
    **dict.fromkeys(("write_file", "write"), "Write"),
    **dict.fromkeys(("invoke_subagent", "define_subagent", "spawn_subagent", "spawn_agent", "subagent"), "Agent"),
}
# a CLI's name for what a tool is given -> Claude Code's
GIVEN = {
    "CommandLine": "command",
    **dict.fromkeys(("Path", "AbsolutePath", "target_file", "path"), "file_path"),
}


@dataclass
class Call:
    tool: str = ""
    given: dict[str, Any] = field(default_factory=dict)
    session: str = ""
    cwd: str = ""
    transcript: str = ""  # the file the CLI saves this session in
    result: Any = None  # what the tool gave back
    again: bool = False  # a hook already kept this turn going
    agy: bool = False  # Antigravity, which takes its own answers
    grok: bool = False  # Grok, which reads only a tool call's hooks for what to tell the model
    source: str = ""  # SessionStart: startup, resume, clear or compact
    prompt: str = ""  # the message a prompt hook (team_prompt.py) is called for


def read() -> Call | None:
    """The call on stdin, inside a team run; None anywhere else."""
    if not os.environ.get("TEAM_RUN"):
        return None
    try:
        raw = json.load(sys.stdin)
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    agy = "conversationId" in raw
    tool = raw.get("toolCall") or {} if agy else raw
    # Grok's own hook files name them toolName and toolInput
    name = str((tool.get("name") if agy else tool.get("tool_name") or tool.get("toolName")) or "")
    given = tool.get("args") if agy else tool.get("tool_input") or tool.get("toolInput")
    given = {GIVEN.get(k, k): v for k, v in given.items()} if isinstance(given, dict) else {}
    saved = Path(raw.get("transcriptPath" if agy else "transcript_path") or "")
    grok = saved.with_name("chat_history.jsonl") if saved.name else saved
    here = Path(str(raw.get("cwd") or os.getcwd()))
    return Call(
        tool=TOOLS.get(name, name),
        given=given,
        session=str(raw.get("conversationId" if agy else "session_id") or ""),
        # Antigravity and Grok run a command in a folder it names
        cwd=str(here / str(given.get("Cwd") or given.get("cwd") or "")),
        # Grok names its stream of updates; the conversation is the file beside it
        transcript=str(grok if grok.is_file() else saved) if saved.name else "",
        result=raw.get("result" if agy else "tool_response"),
        # Grok counts the times instead
        again=bool(raw.get("continuationActive" if agy else "stop_hook_active") or raw.get("loop_count")),
        agy=agy,
        grok="toolResult" in raw,  # Grok's other name for tool_response, which only Grok sends
        source=str(raw.get("source") or ""),
        # Antigravity sends the last one with every call; pi.ts passes Pi's as `prompt`
        prompt=str(raw.get("lastUserInput" if agy else "prompt") or ""),
    )


def answer(body: dict[str, Any]) -> int:
    print(json.dumps(body))
    return 0


def deny(call: Call, reason: str) -> int:
    """Refuse a tool call."""
    if call.agy:
        return answer({"decision": "deny", "reason": reason})
    out = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
    return answer({"hookSpecificOutput": out})


def tell(call: Call, text: str) -> int:
    """Put `text` in front of the model as its session starts."""
    if call.agy:
        return answer({"injectSteps": [{"systemMessage": {"systemMessage": text}}]})
    return answer({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}})


def keep_going(call: Call, reason: str) -> int:
    """Have the seat carry on when it is about to end its turn."""
    return answer({"decision": "continue" if call.agy else "block", "reason": reason})
