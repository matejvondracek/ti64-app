"""Claude Code hooks of the Claude panel (phase 6.8), run by Claude Code as `python -m ti64app.claude_hook <event>`
with the hook's JSON on stdin (code.claude.com/docs/en/hooks). The project is TI64_PROJECT_ROOT, set by the panel when it
starts Claude Code.

  prompt   (UserPromptSubmit) adds the app state - project, sample, map, tab, recipe summary - to the turn
  pretool  (PreToolUse, ti64 tools) allows the call, or asks the user first (deletes / overwrites / runs of about a
           minute or more), or denies a tool the panel may not use; see claude_chat.gate

A hook never breaks the chat: on any error it prints nothing and exits 0 (the turn goes on without the extra context
and the tool call falls back to Claude Code's normal permission prompt).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _out(event: str, **fields) -> None:
    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    event = argv[0] if argv else ""
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    root = os.environ.get("TI64_PROJECT_ROOT")
    try:
        from . import claude_chat as cc  # noqa: PLC0415

        if event == "prompt":
            if root and (Path(root) / "project.json").is_file():
                _out("UserPromptSubmit", additionalContext=cc.context_text(Path(root)))
        elif event == "pretool":
            decision, reason = cc.gate(Path(root) if root else None, data.get("tool_name", ""),
                                       data.get("tool_input") or {})
            fields = {"permissionDecision": decision}
            if reason:
                fields["permissionDecisionReason"] = reason
            _out("PreToolUse", **fields)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"ti64 hook {event}: {type(e).__name__}: {e}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
