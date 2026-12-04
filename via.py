"""Tells whether VIA is open, so the light can leave the keyboard alone.

Every program connected to the keyboard gets all its replies, and VIA fails if it sees one meant for us.
"""
import ctypes
import re
import time

CHECK_EVERY = 0.2  # seconds
_last = (0, False)  # when checked, result


def is_via(title):
    """The VIA app, or a browser window showing the VIA tab."""
    return bool(re.match(r"VIA($| - | and \d+ more )", title))


def via_open():
    global _last
    if time.monotonic() - _last[0] >= CHECK_EVERY:
        _last = (time.monotonic(), any(map(is_via, window_titles())))
    return _last[1]


def window_titles():
    from ctypes import wintypes as w
    user32, titles = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def add(window, _):
        if user32.IsWindowVisible(w.HWND(window)):
            text = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(w.HWND(window), text, 256)
            titles.append(text.value)
        return True

    user32.EnumWindows(add, 0)
    return titles
