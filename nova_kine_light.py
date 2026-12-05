"""Nova Kine status light: blinks the keyboard's connection LED when something needs you.

Triggers are set in ~/.nova-kine-light/config.json. What a trigger can watch is defined by the
files in sources/. See README.md.

  nova_kine_light.py                          run with the tray icon
  nova_kine_light.py --test code=waiting      show a trigger's blink for 8 s, then exit
"""
import colorsys
import ctypes
import functools
import importlib.util
import json
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from layers import Layers, parse_blinks
from via import via_open

HOME = Path.home() / ".nova-kine-light"
CONFIG = HOME / "config.json"
BUILT_IN = Path(__file__).resolve().parent / "sources"
SOURCE_FOLDERS = [HOME / "sources", BUILT_IN]  # yours first, so you can replace a built-in one
sys.path.append(str(BUILT_IN))  # so sources can share helper files like _claude.py

VID, PID, USAGE_PAGE = 0x36B0, 0x3124, 0xFF60
COLORS = {"red": 0, "orange": 14, "yellow": 43, "green": 85, "cyan": 128, "blue": 170, "purple": 191, "pink": 225}
MAX_SEVERITY = 5
STATES = ("idle", "unread", "waiting")

log = logging.getLogger("nova_kine_light")


# --- Config ------------------------------------------------------------

_modules = {}


def load_source(name):
    """Import sources/<name>.py ("my-source" -> my_source.py), again if the file has changed."""
    if isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][\w-]*", name):
        for folder in SOURCE_FOLDERS:
            path = folder / f"{name.replace('-', '_')}.py"
            if path.exists():
                mtime = path.stat().st_mtime
                if _modules.get(path, (None,))[0] != mtime:
                    spec = importlib.util.spec_from_file_location(f"source_{path.stem}", path)
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    _modules[path] = (mtime, module)
                return _modules[path][1]
    names = {p.stem.replace("_", "-") for f in SOURCE_FOLDERS for p in f.glob("[!_]*.py")}
    raise ValueError(f"no source called {name!r}. Available: {', '.join(sorted(names))}")


def parse_color(color):
    """"#RRGGBB", a colour name or a hue (0-255) -> the keyboard's (hue, saturation, brightness), or None."""
    if isinstance(color, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", color):
        r, g, b = bytes.fromhex(color.lstrip("#"))
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        return (round(h * 255), round(s * 255), round(v * 200)) if v else None
    hue = color if type(color) is int and 0 <= color <= 255 else COLORS.get(color)
    return None if hue is None else (hue, 255, 200)


def load_config(text):
    """Return (enabled triggers in blink order, always-on colour or None, seconds per turn),
    or raise ValueError saying what's wrong."""
    config = json.loads(text)
    triggers, names = [], set()
    for t in config["triggers"]:
        name = t.get("name")
        if not name or name in names:
            raise ValueError(f"every trigger needs its own name (problem: {name!r})")
        names.add(name)
        try:
            module = load_source(t.get("source"))
        except ValueError:
            raise
        except Exception as e:
            raise ValueError(f"{name}: source {t.get('source')!r} has an error: {e}") from e
        t = {"severity": 1, "severity_waiting": 2, "on_when": "success", "enabled": True, "menu": True,
             "every": getattr(module, "EVERY", 30), **t, "module": module}
        for key in ("severity", "severity_waiting"):
            if type(t[key]) is not int or not 1 <= t[key] <= MAX_SEVERITY:
                raise ValueError(f"{name}: {key} must be a whole number from 1 to {MAX_SEVERITY}")
        if t["on_when"] not in ("success", "failure"):
            raise ValueError(f"{name}: on_when must be success or failure")
        for key in getattr(module, "REQUIRED", ()):
            if not t.get(key):
                raise ValueError(f'{name}: needs "{key}"')
        if type(t["every"]) not in (int, float) or t["every"] < 0.5:
            raise ValueError(f"{name}: every must be at least 0.5 seconds")
        for key in ("enabled", "menu"):
            if type(t[key]) is not bool:
                raise ValueError(f"{name}: {key} must be true or false, without quotes")
        t["hsv"] = parse_color(t.get("color"))
        if not t["hsv"]:
            raise ValueError(f'{name}: color must be hex like "#FF5400" (not black) or one of {", ".join(COLORS)}')
        triggers.append(t)

    steady = {"enabled": True, **(config.get("always_on") or {"enabled": False})}
    if type(steady["enabled"]) is not bool:
        raise ValueError("always_on: enabled must be true or false, without quotes")
    always_on = parse_color(steady.get("color")) if steady["enabled"] else None
    if steady["enabled"] and not always_on:
        raise ValueError('always_on: color must be hex like "#FF5400" (not black)')
    blink_ms = config.get("blink_ms", 1000)
    if type(blink_ms) not in (int, float) or not 200 <= blink_ms <= 10000:
        raise ValueError("blink_ms must be a number from 200 to 10000")
    return [t for t in triggers if t["enabled"]], always_on, blink_ms / 1000


def to_state(result, trigger):
    """Sources return a state, or True/False, which on_when can flip."""
    if isinstance(result, bool):
        return "unread" if result == (trigger["on_when"] == "success") else "idle"
    if result not in STATES:
        raise ValueError(f"check() must return True, False or one of {', '.join(STATES)}, not {result!r}")
    return result


def menu_lines(trigger, state):
    """Tray menu lines for a trigger: [(text, link or None)]. Sources can name what's active; otherwise it's the trigger's name."""
    if state == "idle" or not trigger["menu"]:
        return []
    module = trigger["module"]
    lines = module.menu(trigger) if hasattr(module, "menu") else []
    return [(text, trigger.get("link") or link) for text, link in lines or [(trigger["name"], None)]]


# --- LED ---------------------------------------------------------------

def fade(t):
    """Brightness (0-1) at point t (0-1) in a blink: fade in, hold, fade out, rest. Squared because eyes aren't linear."""
    ramp = min(t / 0.2, (0.7 - t) / 0.2, 1)  # 20% in, 30% held, 20% out, 30% off
    return max(ramp, 0) ** 2


class Led(threading.Thread):
    """Runs the pattern. Never sends the VIA save command (09 02), so replugging restores the keyboard's own lighting."""

    def __init__(self):
        super().__init__(daemon=True)
        self.triggers = []
        self.turn = 1.0  # seconds each active trigger gets, split into as many blinks as its severity
        self.states = {}
        self.always_on = None  # steady colour while no trigger is active
        self.preview = None  # colour being tested, shown instead of everything else
        self.resting = False  # True once the LED shows the steady colour (or off)
        self.changed = threading.Event()
        self.blink = None  # the blink as it looks right now, for the tray icon: (colour, brightness), or None
        self.blink_changed = threading.Event()
        self.stopping = False
        self.dev = None

    def configure(self, triggers, always_on, turn):
        self.always_on, self.turn = always_on, turn
        self.states = {t["name"]: self.states.get(t["name"], "idle") for t in triggers}
        self.triggers = triggers
        self.resting = False
        self.changed.set()

    def set(self, name, state):
        if self.states.get(name, state) != state:
            log.info("%s: %s -> %s", name, self.states[name], state)
            self.states[name] = state
            self.changed.set()

    def test(self, hsv):
        """Show this colour until called with None."""
        self.preview = hsv
        self.changed.set()

    def send(self, *data):
        if self.dev.write(bytes([0, *data]).ljust(33, b"\0")) < 0:
            raise OSError("keyboard write failed")

    def show(self, hsv):
        hue, saturation, brightness = hsv
        self.send(7, 2, 4, hue, saturation)
        self.send(7, 2, 1, brightness)

    def connect(self):
        import hid
        for d in hid.enumerate(VID, PID):
            if d["usage_page"] == USAGE_PAGE:
                self.dev = hid.device()
                self.dev.open_path(d["path"])
                self.dev.set_nonblocking(1)
                self.send(7, 2, 2, 5)  # effect = solid
                self.resting = False
                log.info("keyboard connected")
                return True
        return False

    def set_blink(self, blink):
        self.blink = blink
        self.blink_changed.set()

    def pulse(self, hsv, seconds):
        """One blink that fades in and out instead of switching hard on and off."""
        if via_open():
            return
        hue, saturation, brightness = hsv
        self.send(7, 2, 4, hue, saturation)
        start, last = time.perf_counter(), None
        while (t := (time.perf_counter() - start) / seconds) < 1 and not via_open():
            level = round(brightness * fade(t))
            if level != last:
                self.send(7, 2, 1, level)
                self.set_blink((hsv, level) if level else None)
                last = level
            time.sleep(0.012)
        if last:
            self.send(7, 2, 1, 0)
            self.set_blink(None)

    def run(self):
        while not self.stopping:
            try:
                if via_open():
                    if self.dev:
                        log.info("VIA is open, pausing")
                        self.dev.close()
                        self.dev = None
                    time.sleep(0.5)
                    continue
                if not self.dev and not self.connect():
                    time.sleep(2)
                    continue
                while self.dev.read(32):  # drain replies; raises if unplugged
                    pass
                self.changed.clear()
                if preview := self.preview:
                    self.resting = False
                    self.show(preview)
                    self.changed.wait(2)
                    continue
                active = [(t, self.states.get(t["name"], "idle")) for t in self.triggers]
                active = [(t, state) for t, state in active if state != "idle"]
                for t, state in active:
                    if self.stopping or self.preview:
                        break
                    severity = t["severity_waiting" if state == "waiting" else "severity"]
                    for _ in range(severity):
                        self.pulse(t["hsv"], self.turn / severity)
                if active:
                    self.resting = False
                else:
                    if not self.resting:
                        self.resting = True
                        self.show(self.always_on or (0, 0, 0))
                    self.changed.wait(2)
            except (OSError, ValueError) as e:
                log.info("keyboard disconnected: %s", e)
                self.set_blink(None)
                if self.dev:
                    self.dev.close()
                self.dev = None
                time.sleep(2)
        if self.dev:
            self.send(7, 2, 1, 0)
            self.dev.close()

    def stop(self):
        self.stopping = True
        self.changed.set()
        self.join(5)


# --- Triggers ----------------------------------------------------------

class Watcher(threading.Thread):
    """Loads the config, again whenever it's saved, and runs each trigger's check in its own thread."""

    def __init__(self, led, layers):
        super().__init__(daemon=True)
        self.led, self.layers = led, layers
        self.triggers, self.config_time = [], None
        self.notify = lambda message: None
        self.on_change = lambda: None
        self.shown, self.lock = None, threading.Lock()

    def run(self):
        while True:
            try:
                self.reload()
            except Exception:
                log.exception("can't read the config")
            time.sleep(1)

    def reload(self):
        mtime = CONFIG.stat().st_mtime
        if mtime == self.config_time:
            return
        self.config_time = mtime
        try:
            text = CONFIG.read_text(encoding="utf-8-sig")
            triggers, always_on, turn = load_config(text)
            blinks = parse_blinks(json.loads(text))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            log.error("config not loaded: %s", e)
            self.notify(f"Config not loaded, keeping the old one. {e}")
            return
        self.triggers = triggers
        self.led.configure(triggers, always_on, turn)
        self.layers.blinks = blinks
        log.info("config loaded: %s", ", ".join(t["name"] for t in triggers))
        for t in triggers:
            threading.Thread(target=self.watch, args=(t, triggers), daemon=True).start()
        self.refresh()

    def watch(self, t, triggers):
        """Ends when a new config replaces this one."""
        last_error = None
        while self.triggers is triggers:
            try:
                state, error = to_state(t["module"].check(t), t), None
                lines = menu_lines(t, state)
            except Exception as e:  # no light if a source fails, but say why in the log
                state, error, lines = "idle", repr(e), []
                if error != last_error:
                    log.exception("%s: check failed", t["name"])
            last_error = error
            if self.triggers is triggers:
                self.led.set(t["name"], state)
                t["lines"] = lines
                self.refresh()
            time.sleep(t["every"])

    def menu(self):
        """Tray lines for everything that's blinking: [(text, link or None)]."""
        return [line for t in self.triggers for line in t.get("lines", [])]

    def clear(self):
        for t in self.triggers:
            if hasattr(t["module"], "clear"):
                t["module"].clear()

    def refresh(self):
        with self.lock:
            shown = self.menu()
            if shown != self.shown:
                self.shown = shown
                self.on_change()


# --- App ---------------------------------------------------------------

def test_color(led):
    """Open the colour window and show what it picks until it's closed."""
    if led.preview:
        return
    led.test((0, 0, 0))
    try:
        window = subprocess.Popen([sys.executable, Path(__file__).with_name("color_test.py")],
                                  stdout=subprocess.PIPE, text=True)
        for line in window.stdout:
            led.test(parse_color(line.strip()) or (0, 0, 0))  # black is off
    finally:
        led.test(None)


ICON_STEPS = 8  # brightness steps in the tray icon's fade


def icon_look(blink):
    """What the tray icon shows for Led.blink: (colour, step), or (None, 0) between blinks."""
    if not blink:
        return None, 0
    hsv, level = blink
    step = round((level / hsv[2]) ** 0.5 * ICON_STEPS)  # undoes fade()'s squaring, which screens don't need
    return (hsv, step) if step else (None, 0)


@functools.cache
def draw_icon(hsv, step):
    """A circle with grey diagonal lines, which the colour fades in over."""
    from PIL import Image, ImageChops, ImageDraw

    size, box = (256, 256), (16, 16, 240, 240)  # drawn large and shrunk, for smooth edges
    circle, lines = Image.new("L", size), Image.new("L", size)
    ImageDraw.Draw(circle).ellipse(box, fill=255)
    draw = ImageDraw.Draw(lines)
    for x in range(-192, 256, 64):
        draw.line((x, 256, x + 256, 0), fill=255, width=20)
    lines = ImageChops.multiply(lines, circle)
    ImageDraw.Draw(lines).ellipse(box, outline=255, width=20)

    img = Image.new("RGBA", size, (128, 128, 128, 0))  # this grey shows on dark and light taskbars
    img.putalpha(lines)
    if hsv:
        hue, saturation, brightness = hsv
        rgb = colorsys.hsv_to_rgb(hue / 255, saturation / 255, brightness / 200)
        color = Image.new("RGBA", size, tuple(round(c * 255) for c in rgb) + (0,))
        color.putalpha(circle.point(lambda a: a * step // ICON_STEPS))
        img = Image.alpha_composite(img, color)
    return img.resize((64, 64), Image.LANCZOS)


def run_tray(led, watcher):
    import pystray

    class Icon(pystray.Icon):
        """Loads each image once. pystray would write a temporary file for every step of every blink."""
        handles = {}

        def _release_icon(self):
            self._icon_handle = None

        def _assert_icon_handle(self):
            image = id(self.icon)  # draw_icon keeps its images, so ids stay unique
            if image not in self.handles:
                self._icon_handle = None
                super()._assert_icon_handle()
                self.handles[image] = self._icon_handle
            self._icon_handle = self.handles[image]

    def open_link(link):
        return lambda: webbrowser.open(link)

    def menu():
        for text, link in watcher.menu() or [("Nothing to show", None)]:
            yield pystray.MenuItem(text.replace("&", "&&"), open_link(link) if link else None, enabled=bool(link))
        yield pystray.Menu.SEPARATOR
        yield pystray.MenuItem("Clear lights", lambda: watcher.clear())
        yield pystray.MenuItem("Test a color", lambda: threading.Thread(target=test_color, args=(led,), daemon=True).start())
        yield pystray.MenuItem("Edit config", lambda: os.startfile(CONFIG))
        yield pystray.MenuItem("Open log", lambda: os.startfile(HOME / "light.log"))
        yield pystray.MenuItem("Quit", lambda i: i.stop())

    icon = Icon("nova_kine_light", draw_icon(None, 0), "Nova Kine light", pystray.Menu(menu))

    def refresh():
        texts = ", ".join(text for text, _ in watcher.menu())
        icon.title = f"Nova Kine light: {texts}"[:120] if texts else "Nova Kine light"
        icon.update_menu()

    def mirror():
        """Blink the icon along with the keyboard."""
        while True:
            led.blink_changed.wait()
            led.blink_changed.clear()
            img = draw_icon(*icon_look(led.blink))
            if img is not icon.icon:
                try:
                    icon.icon = img
                except OSError:  # Explorer is restarting
                    pass
            time.sleep(0.03)

    threading.Thread(target=mirror, daemon=True).start()
    watcher.on_change = refresh
    watcher.notify = lambda message: icon.notify(message[:250], "Nova Kine light")
    icon.run()


def main():
    HOME.mkdir(exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(HOME / "light.log", maxBytes=500_000, backupCount=1,
                                                     encoding="utf-8")]
    if sys.stdout:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=handlers)
    logging.getLogger("comtypes").setLevel(logging.WARNING)

    led = Led()
    if sys.argv[1:2] == ["--test"]:
        led.configure(*load_config(CONFIG.read_text(encoding="utf-8-sig")))
        for arg in sys.argv[2:]:
            led.set(*arg.split("="))
        led.start()
        time.sleep(8)
        led.stop()
        return

    ctypes.windll.kernel32.CreateMutexW(None, False, "NovaKineLight")
    if ctypes.windll.kernel32.GetLastError() == 183:
        log.info("already running")
        return
    layers = Layers()
    watcher = Watcher(led, layers)
    led.start()
    layers.start()
    watcher.start()
    try:
        run_tray(led, watcher)
    finally:
        led.stop()


if __name__ == "__main__":
    main()
