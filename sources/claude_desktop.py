"""EXPERIMENTAL: regular chats in the Claude desktop app. Unread when a reply finishes, waiting when Claude asks something.

The app has no official way to report this, so it's pieced together from Windows notifications and the app's window.
Finished replies only show up if your phone's Claude notifications are mirrored by Phone Link."""
import json
import logging
import time

import _claude

EVERY = 0.5
QUESTION = "Claude has a question"  # the phone's title for a question; it doesn't name the chat
CLEARED = _claude.HOME / "cleared.json"

log = logging.getLogger("nova_kine_light")
sticky = set()  # questions whose notification is gone but may be unanswered
asking = {}  # {question: time the chat list first stopped showing it, or 0 while it shows it}
logged = set()

try:
    cleared_at = json.loads(CLEARED.read_text())
except (OSError, ValueError):
    cleared_at = 0


def chat_toasts(toasts, since):
    """{(tag, chat title, arrival): state}. Claude Code notifications are left out."""
    return {(t, g, at): "waiting" if t.startswith("hub-awaiting-") or g == QUESTION else "unread"
            for t, g, at in toasts
            if at > since and not g.startswith("session-local_") and not t.startswith("cu-lock-")}


def chat_status(title, links):
    """What the app's chat list says about a question: "awaiting", "answered" or None (can't tell).
    A row is named "<title>", "<title> Running" or "<title> Awaiting answer"."""
    if title == QUESTION:  # chat unknown: answered once no chat is waiting
        return "awaiting" if any(" Awaiting " in n for n in links) else "answered" if links else None
    rows = [n[len(title):].strip() for n in links if n == title or n.startswith(title + " ")]
    if any(r.startswith("Awaiting") for r in rows):
        return "awaiting"
    return "answered" if any(r in ("", "Running") for r in rows) else None


def check_answers(questions, replies):
    """Mark questions as seen once they've been answered."""
    global asking
    questions = {k for k in questions if not _claude.is_seen(k[0], k[2])}
    asking = {k: v for k, v in asking.items() if k in questions}
    for tag, title, at in questions:
        # The chat has replied again. Phone questions don't name their chat, so any later reply counts.
        if any(a > at and title in (QUESTION, chat) for chat, a in replies):
            _claude.mark_seen(tag, at)
    if not questions or _claude.looking_at()[0] != "chats":
        return
    links = _claude.links()
    for k in questions:
        status = chat_status(k[1], links)
        if status == "awaiting":
            asking[k] = 0
        elif status == "answered":
            # The app can be a moment behind after coming to the front, so wait 3 s
            # unless the list has already shown this question.
            first = asking.setdefault(k, time.time())
            if (first == 0 or time.time() - first > 3) and not _claude.is_seen(k[0], k[2]):
                _claude.mark_seen(k[0], k[2])


def check(trigger):
    global sticky
    chats = chat_toasts(_claude.toasts() or [], cleared_at)
    for k in chats.keys() - logged:
        log.info("chat notification %s: %s (%s)", k[0], k[1], chats[k])
        logged.add(k)
    replies = [(title, at) for (tag, title, at), s in chats.items() if s == "unread" and tag.startswith("phone-")]
    check_answers({k for k, s in chats.items() if s == "waiting"} | sticky, replies)
    sticky = {k for k in sticky if not _claude.is_seen(k[0], k[2])}
    chats = {k: s for k, s in chats.items() if not _claude.is_seen(k[0], k[2])}
    if "unread" in chats.values():
        where, open_chat = _claude.looking_at()
        for k in [k for k, s in chats.items() if s == "unread"]:
            if where == "chats" and (open_chat == k[1] or not k[0].startswith("phone-")):
                _claude.mark_seen(k[0], k[2])
                del chats[k]
    if trigger.get("waiting_clears_with_notification"):
        sticky = set()
    else:
        sticky |= {k for k, s in chats.items() if s == "waiting"}
    return _claude.worst([*chats.values(), *("waiting" for _ in sticky)])


def clear():
    global cleared_at, sticky
    cleared_at, sticky = time.time(), set()
    CLEARED.write_text(json.dumps(cleared_at))
