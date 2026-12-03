#!/usr/bin/env python3
"""Claude Code hook for the "claude-code" source: records each session's state for the status light.

  claude_code_hook.py install      add the hooks to ~/.claude/settings.json
  claude_code_hook.py uninstall    remove them

Run it once in each place you use Claude Code (Windows, WSL).
"""
import json
import os
import shutil
import sys
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
SETTINGS = Path.home() / ".claude" / "settings.json"
HOOKS = {  # event: matcher
    "UserPromptSubmit": None, "PermissionRequest": None, "PostToolUse": None, "PostToolUseFailure": None,
    "Stop": None, "StopFailure": None, "SessionEnd": None,
    "PreToolUse": "AskUserQuestion|ExitPlanMode",
    "Notification": "permission_prompt|elicitation_dialog|elicitation_url_dialog",
}
QUESTION_TOOLS = {"AskUserQuestion", "ExitPlanMode"}
WAITING_NOTIFICATIONS = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog"}


def step(event, prev):
    """Return the session's next {"state", "pending"}. pending = prompts you haven't answered;
    "reply" in it means a finished reply left you a question, which only your next message clears."""
    name = event["hook_event_name"]
    tool = event.get("tool_name", "")
    key = f"{event.get('agent_id', '')}:{tool}"
    state, pending = prev.get("state", "idle"), set(prev.get("pending", []))

    if name == "UserPromptSubmit":
        return {"state": "idle", "pending": []}
    if name in ("Stop", "StopFailure") and not event.get("agent_id"):
        pending &= {"reply"}
        if (event.get("last_assistant_message") or "").rstrip(" \n*_`\")").endswith("?"):
            pending.add("reply")
        return {"state": "waiting" if pending else "unread", "pending": sorted(pending)}

    if name == "PermissionRequest" or (name == "PreToolUse" and tool in QUESTION_TOOLS):
        pending.add(key)
    elif name == "Notification" and event.get("notification_type") in WAITING_NOTIFICATIONS:
        pending = pending or {"*"}
    elif name in ("PostToolUse", "PostToolUseFailure"):
        pending -= {key, "*"}
        # The desktop app's next-step box under a reply
        if tool == "mcp__ccd_turn__wrap_up" and (event.get("tool_input") or {}).get("ask"):
            pending.add("reply")

    if pending:
        state = "waiting"
    elif state == "waiting":
        state = "idle"
    return {"state": state, "pending": sorted(pending)}


def record(event):
    path = STATE / f"code-{event['session_id']}.json"
    # Set by the Claude desktop app; its notifications carry the same ID.
    host = os.environ.get("CLAUDE_CODE_HOST_SESSION_ID", "")
    try:
        prev = json.loads(path.read_text())
    except (OSError, ValueError):
        prev = {}

    if event["hook_event_name"] == "SessionEnd":
        # The desktop app stops idle sessions itself; that doesn't mean you read the reply.
        if not (host and (prev.get("state") == "unread" or "reply" in prev.get("pending", []))):
            path.unlink(missing_ok=True)
        return

    new = {**step(event, prev), "host": host, "cwd": event.get("cwd", "")}
    # Always rewrite on Stop: the file time marks when the reply finished.
    if new != prev and (prev or new["state"] != "idle") or event["hook_event_name"] == "Stop":
        STATE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(new))


def change_settings(install):
    settings = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    if SETTINGS.exists():
        backup = SETTINGS.with_name("settings.json.before-nova-kine-light")
        if not backup.exists():
            shutil.copy(SETTINGS, backup)
    hooks = settings.setdefault("hooks", {})
    for event in list(hooks):  # remove ours, keep everyone else's
        hooks[event] = [e for e in hooks[event]
                        if not any(Path(__file__).name in str(h.get("command")) for h in e.get("hooks", []))]
        if not hooks[event]:
            del hooks[event]
    if install:
        python = Path(sys.executable).as_posix() if os.name == "nt" else "python3"
        command = " ".join(f'"{p}"' if " " in p else p for p in (python, Path(__file__).resolve().as_posix()))
        for event, matcher in HOOKS.items():
            entry = {"hooks": [{"type": "command", "command": command, "timeout": 10}]}
            hooks.setdefault(event, []).append({"matcher": matcher, **entry} if matcher else entry)
    if not hooks:
        del settings["hooks"]
    SETTINGS.parent.mkdir(exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Hooks {'added to' if install else 'removed from'} {SETTINGS}")


if __name__ == "__main__":
    if sys.argv[1:] in (["install"], ["uninstall"]):
        change_settings(sys.argv[1] == "install")
    else:
        try:
            record(json.load(sys.stdin))
        except Exception as e:  # never get in Claude's way
            print(f"claude_code_hook: {e}", file=sys.stderr)
