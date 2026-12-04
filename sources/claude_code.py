"""Claude Code sessions: unread when a reply finishes, waiting when Claude needs an answer or approval.
Needs the hooks from claude_code_hook.py. Looking at a finished reply clears it."""
import json
import time

import _claude

EVERY = 0.5
TOAST_GRACE = 10  # seconds for a reply's notification to show up

sessions = {}
flagged = []  # [(state, title, host)]


def read_sessions():
    found = {}
    for f in _claude.STATE.glob("code-*.json"):
        try:
            mtime = f.stat().st_mtime
            if time.time() - mtime > 3 * 86400:
                f.unlink()
                continue
            found[f] = (mtime, json.loads(f.read_text()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):  # half-written: keep the last good read
            if f in sessions:
                found[f] = sessions[f]
    return found


def session_state(mtime, s, toasts, now, viewed):
    """mtime: when the state file was written. toasts is None if they can't be read.
    viewed: when the session was last opened in the desktop app."""
    if s["state"] != "unread" or not s.get("host"):
        return s["state"]
    if viewed > mtime:
        return "idle"
    if toasts is not None and now - mtime > TOAST_GRACE:
        # Desktop app: unread lasts as long as the reply's notification does.
        tag = f"idle-{s['host']}"
        if not any(t == tag and at >= mtime - 5 for t, _, at in toasts):
            return "idle"
    return "unread"


def check(trigger):
    global sessions, flagged
    sessions = read_sessions()
    found = []
    for f, (mtime, s) in sessions.items():
        if s["state"] == "idle" or (s["state"] == "unread" and _claude.is_seen(f.name, mtime)):
            continue
        host = s.get("host", "")
        app = _claude.app_session(host) if host else {}
        state = session_state(mtime, s, _claude.toasts(), time.time(), app.get("lastFocusedAt", 0) / 1000)
        if state == "unread":
            where, title = _claude.looking_at()
            if (where == "terminal" and not host) or (where == "code" and title and title == app.get("title")):
                _claude.mark_seen(f.name, mtime)
                state = "idle"
        if state != "idle":
            folder = s.get("cwd", "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            found.append((state, app.get("title") or folder or "Claude Code session", host))
    flagged = sorted(found, key=lambda x: (-_claude.RANK[x[0]], x[1]))
    return _claude.worst([x[0] for x in flagged])


def menu(trigger):
    """Tray lines. Clicking a desktop app session opens it."""
    return [(f"{title[:60]} ({state})", f"claude://claude.ai/epitaxy/{host}" if host else None)
            for state, title, host in flagged]


def clear():
    for f in _claude.STATE.glob("code-*.json"):
        f.unlink(missing_ok=True)
