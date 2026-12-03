"""Shared by the Claude sources: the Claude desktop app's notifications, sessions and window (Windows only).
None of this is an official interface, so a Claude update can break it."""
import ctypes
import html
import json
import logging
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

HOME = Path.home() / ".nova-kine-light"
STATE = HOME / "state"  # written by claude_code_hook.py
SEEN = HOME / "seen.json"
LOCAL = Path(os.environ.get("LOCALAPPDATA", "."))
TOAST_DB = LOCAL / "Microsoft/Windows/Notifications/wpndatabase.db"
RANK = {"idle": 0, "unread": 1, "waiting": 2}

log = logging.getLogger("nova_kine_light")


def worst(states):
    return max(states, key=RANK.get, default="idle")


# --- Notifications -----------------------------------------------------

def read_toasts():
    """Claude's notifications in the notification centre: [(tag, group, arrival unix time)].
    Includes ones Phone Link mirrors from the phone's Claude app (tag "phone-...", group = the chat's
    title): the desktop app doesn't notify when a chat finishes, but the phone does."""
    db = sqlite3.connect(f"file:{TOAST_DB.as_posix()}?mode=ro", uri=True, timeout=1)
    try:
        rows = db.execute(
            """select h.PrimaryId like 'Claude_%', n.Id, n.Tag, n."Group", n.ArrivalTime, n.Payload
               from Notification n
               join NotificationHandler h on h.RecordId = n.HandlerId
               where n.Type = 'toast' and (h.PrimaryId like 'Claude_%!Claude'
                     or h.PrimaryId like '%!YourPhoneNotifications_com.anthropic.claude')""").fetchall()
    finally:
        db.close()
    found = []
    for from_app, id_, tag, group, arrival, payload in rows:
        text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload or ""
        texts = [html.unescape(t) for t in re.findall(r"<text[^>]*>(.*?)</text>", text, re.S)]
        if not from_app:
            tag, group = f"phone-{id_}", texts[1] if len(texts) > 1 else ""
        elif (tag or "").startswith("hub-awaiting-"):
            group = texts[0] if texts else ""
        found.append((tag or "", group or "", arrival / 1e7 - 11644473600))
    return found


_toasts, _next_read = None, 0


def toasts():
    """read_toasts(), at most every 2 s. None if they can't be read."""
    global _toasts, _next_read
    if time.time() >= _next_read:
        _next_read = time.time() + 2
        try:
            _toasts = read_toasts()
        except sqlite3.Error as e:
            log.warning("can't read notifications: %s", e)
    return _toasts


# --- Replies you've already looked at ----------------------------------

try:
    _seen = json.loads(SEEN.read_text())
except (OSError, ValueError):
    _seen = []


def is_seen(name, when):
    return f"{name}@{when}" in _seen


def mark_seen(name, when):
    _seen.append(f"{name}@{when}")
    del _seen[:-200]
    SEEN.write_text(json.dumps(_seen))


# --- What's on screen --------------------------------------------------

def app_session(host):
    """The desktop app's own record of a Code tab session (read only)."""
    for f in (LOCAL / "Claude-Data").glob(f"*/claude-code-sessions/*/*/{host}.json"):
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {}


class Window:
    """Reads the window in front through Windows accessibility. Use each one in a single thread."""

    def __init__(self):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)

    def names(self, hwnd, control_type):
        found = self.uia.ElementFromHandle(hwnd).FindAll(self.U.TreeScope_Descendants, self.uia.CreatePropertyCondition(
            self.U.UIA_ControlTypePropertyId, control_type))
        return [found.GetElement(i).CurrentName or "" for i in range(found.Length)]

    def tab_selected(self, hwnd, name):
        U, uia = self.U, self.uia
        button = uia.ElementFromHandle(hwnd).FindFirst(U.TreeScope_Descendants, uia.CreateAndCondition(
            uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_RadioButtonControlTypeId),
            uia.CreatePropertyCondition(U.UIA_NamePropertyId, name)))
        pattern = button and button.GetCurrentPattern(U.UIA_SelectionItemPatternId)
        return bool(pattern and pattern.QueryInterface(U.IUIAutomationSelectionItemPattern).CurrentIsSelected)

    def links(self):
        """Names of the links in the front window. The Claude tab's chat list is made of these."""
        return self.names(ctypes.windll.user32.GetForegroundWindow(), self.U.UIA_HyperlinkControlTypeId)

    def looking_at(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return "", ""
        path, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
        kernel32.CloseHandle(process)
        exe = path.value.lower().rsplit("\\", 1)[-1]
        if exe == "windowsterminal.exe":
            return "terminal", ""
        if exe != "claude.exe":
            return "", ""
        titles = [n for n in self.names(hwnd, self.U.UIA_DocumentControlTypeId) if n]
        title = re.sub(r" - Claude( Code)?$", "", titles[0]) if titles else ""
        return "chats" if self.tab_selected(hwnd, "Claude") else "code", title


_threads = threading.local()


def _window():
    if not hasattr(_threads, "window"):
        _threads.window = Window()
    return _threads.window


def looking_at():
    """("chats", chat title), ("code", session title), ("terminal", "") or ("", "")."""
    try:
        return _window().looking_at()
    except Exception as e:  # usually the page changed while it was being read
        log.debug("window not readable: %s", e)
        return "", ""


def links():
    try:
        return _window().links()
    except Exception as e:
        log.debug("chat list not readable: %s", e)
        return []
