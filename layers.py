"""Blinks the keyboard's NumLock light when you switch layers.

The keyboard can't say which layer it's on, so this watches for its layer keys: hold a key that
opens a layer (LT), then press one that switches to a layer (DF). NumLock itself never changes.
"""
import ctypes
import logging
import threading
import time

from via import via_open

VID, PID, USAGE_PAGE = 0x36B0, 0x3124, 0xFF60
LAYERS, ROWS, COLS = 4, 5, 12
KEYS = ROWS * COLS
HOLD = 0.2  # seconds before the keyboard treats an LT key as held, not tapped
BLINK = 0.4  # seconds per blink, the first half off
SET_INDICATORS, NUM_LOCK = 0xB0008, 2

log = logging.getLogger("nova_kine_light")


def parse_blinks(config):
    """{"0": 1, "3": 3} -> {0: 1, 3: 3}, or raise ValueError saying what's wrong."""
    blinks = config.get("layer_blinks") or {}
    if not isinstance(blinks, dict) or not all(
            k in map(str, range(LAYERS)) and type(n) is int and 0 <= n <= 10 for k, n in blinks.items()):
        raise ValueError('layer_blinks must look like {"0": 1, "1": 2}: layers 0 to 3, up to 10 blinks each')
    return {int(k): n for k, n in blinks.items()}


def pressed_keys(report):
    """The keyboard's reply to "which keys are down" -> their positions (row * COLS + column)."""
    rows = [int.from_bytes(report[3 + 2 * r:5 + 2 * r], "big") for r in range(ROWS)]
    return {r * COLS + c for r in range(ROWS) for c in range(COLS) if rows[r] >> c & 1}


class Tracker:
    """Works out layer switches from which keys are down."""

    def __init__(self, keymap):
        self.keymap = keymap  # keycodes: layer * KEYS + position
        self.down = set()
        self.layer = None  # last layer switched to, None until the first switch
        self.held = None  # (position, layer it opens, when pressed)
        self.target = None  # layer picked, waiting until the LT key counts as held

    def switches_to(self, layer, key):
        """The layer this key switches to when pressed on the given layer, or None."""
        code = self.keymap[layer * KEYS + key]
        return code - 0x5240 if 0x5240 <= code < 0x5240 + LAYERS else None  # DF(layer)

    def update(self, down, now):
        """Return the layer just switched to, or None."""
        new, self.down = down - self.down, down
        if self.held and self.held[0] not in down:
            self.held = self.target = None
        for key in new:
            if self.layer is not None and (direct := self.switches_to(self.layer, key)) is not None:
                self.layer, self.target = direct, None  # the layer has its own DF keys, so nothing needs holding
                return direct
            if self.held:
                if (target := self.switches_to(self.held[1], key)) is not None:
                    self.target = target
            else:
                codes = [self.keymap[layer * KEYS + key] for layer in range(LAYERS)]
                opens = [c >> 8 & 15 for c in codes if 0x4000 <= c < 0x4000 + (LAYERS << 8)]  # LT(layer, key)
                if opens:
                    self.held = (key, opens[0], now)
        if self.target is None or now - self.held[2] < HOLD:
            return None
        self.layer, self.target = self.target, None
        return self.layer


class NumLockLight:
    """Sets the light through Windows' keyboard driver, on this keyboard only."""

    def __init__(self, paths):
        from ctypes import wintypes as w
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateFileW.restype = w.HANDLE
        self.k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        self.k.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.LPVOID]
        self.k.CloseHandle.argtypes = [w.HANDLE]
        handles = [self.k.CreateFileW(p.decode(), 0, 3, None, 3, 0, None) for p in paths]
        self.handles = [h for h in handles if h != w.HANDLE(-1).value]
        self.done = ctypes.byref(w.DWORD())

    def set(self, on):
        data = (ctypes.c_ushort * 2)(0, NUM_LOCK if on else 0)
        for h in self.handles:
            self.k.DeviceIoControl(h, SET_INDICATORS, data, 4, None, 0, self.done, None)

    def close(self):
        for h in self.handles:
            self.k.CloseHandle(h)


class Layers(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.blinks = {}  # layer -> number of blinks. Empty = don't watch

    def ask(self, dev, *data):
        dev.write(bytes([0, *data]).ljust(33, b"\0"))
        end = time.monotonic() + 1
        while time.monotonic() < end:
            reply = dev.read(32, 100)  # also sees replies meant for the status light
            if reply[:len(data)] == list(data):
                return reply
        raise OSError("no reply from the keyboard")

    def read_keymap(self, dev):
        size, data = LAYERS * KEYS * 2, b""
        while len(data) < size:
            n = min(28, size - len(data))
            data += bytes(self.ask(dev, 0x12, len(data) >> 8, len(data) & 255, n)[4:4 + n])
        return [int.from_bytes(data[i:i + 2], "big") for i in range(0, size, 2)]

    def run(self):
        while True:
            try:
                if self.blinks and not via_open():
                    self.watch()
            except (OSError, ValueError) as e:
                log.info("layers: %s", e)
            except Exception:
                log.exception("layers: stopped, trying again")
            time.sleep(2)

    def watch(self):
        import hid
        found = hid.enumerate(VID, PID)
        path = next((d["path"] for d in found if d["usage_page"] == USAGE_PAGE), None)
        if not path:
            return
        dev = hid.device()
        dev.open_path(path)
        light = NumLockLight([d["path"] for d in found if (d["usage_page"], d["usage"]) == (1, 6)])
        try:
            tracker = Tracker(self.read_keymap(dev))
            log.info("layers: watching")
            start, count, lit = 0, 0, False
            while self.blinks and not via_open():
                now = time.monotonic()
                layer = tracker.update(pressed_keys(self.ask(dev, 2, 3)), now)
                if layer is not None:
                    log.info("layers: switched to %d", layer)
                    if self.blinks.get(layer):
                        start, count, lit = now, self.blinks[layer], None  # None: turn it off first, even if it was on
                turn, part = divmod(now - start, BLINK)
                on = turn < count and part >= BLINK / 2
                if on != lit:
                    light.set(on)
                    lit = on
                time.sleep(0.02)
        finally:
            light.set(False)
            light.close()
            dev.close()
