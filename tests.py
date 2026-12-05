"""python3 tests.py (no keyboard or Windows needed)"""
import json
import os
import tempfile
import unittest
from unittest import mock

import layers
import nova_kine_light as light
import via
from claude_code_hook import step

light.SOURCE_FOLDERS = [light.BUILT_IN]
code = light.load_source("claude-code")
desktop = light.load_source("claude-desktop")


def play(*events):
    s = {}
    for name, extra in events:
        s = step({"hook_event_name": name, **extra}, s)
    return s["state"]


BASH = {"tool_name": "Bash"}
PROMPT = {"notification_type": "permission_prompt"}


class Config(unittest.TestCase):
    def load(self, **t):
        return light.load_config(json.dumps({"triggers": [{"name": "x", "source": "file", "color": "red", **t}]}))[0][0]

    def test_defaults(self):
        t = self.load()
        self.assertEqual((t["hsv"], t["severity"], t["severity_waiting"], t["every"]), ((0, 255, 200), 1, 2, 0.5))

    def test_colors(self):
        for name, hex_code in (("blue", "#0000FF"), ("orange", "#FF5400"), ("green", "#00ff00")):
            self.assertEqual(self.load(color=name)["hsv"], self.load(color=hex_code)["hsv"])
        self.assertEqual(self.load(color="#FFFFFF")["hsv"], (0, 0, 200))

    def test_mistakes_are_explained(self):
        for bad in ({"color": "mauve"}, {"color": "#000000"}, {"color": "#FFF"}, {"enabled": "false"}, {"severity": 0}, {"severity": "high"},
                    {"source": "magic"}, {"source": "../x"}, {"source": "_claude"}, {"source": "url"}, {"every": 0}):
            with self.assertRaises(ValueError, msg=bad):
                self.load(**bad)

    def test_disabled_trigger_and_always_on(self):
        off = {"name": "x", "source": "file", "color": "red", "enabled": False}
        self.assertEqual(light.load_config(json.dumps({"triggers": [off]})), ([], None, 1.0))
        on = {"triggers": [], "always_on": {"color": "#FFFFFF"}}
        self.assertEqual(light.load_config(json.dumps(on))[1], (0, 0, 200))

    def test_example_config_loads(self):
        self.assertEqual(len(light.load_config((light.BUILT_IN.parent / "config.example.json").read_text())[0]), 1)

    def test_highest_severity(self):
        self.assertEqual(self.load(severity=5)["severity"], 5)

    def test_fade(self):
        self.assertEqual([round(light.fade(t), 2) for t in (0, 0.1, 0.2, 0.5, 0.6, 0.7, 0.9)], [0, 0.25, 1, 1, 0.25, 0, 0])

    def test_check_results(self):
        self.assertEqual(light.to_state(True, {"on_when": "success"}), "unread")
        self.assertEqual(light.to_state(True, {"on_when": "failure"}), "idle")
        self.assertEqual(light.to_state("waiting", {"on_when": "success"}), "waiting")
        with self.assertRaises(ValueError):
            light.to_state(None, {"on_when": "success"})


class Menu(unittest.TestCase):
    def lines(self, state="unread", source="file", **t):
        t = {"name": "x", "menu": True, "module": light.load_source(source), **t}
        return light.menu_lines(t, state)

    def test_name_and_link(self):
        self.assertEqual(self.lines(), [("x", None)])
        self.assertEqual(self.lines(link="https://example.com"), [("x", "https://example.com")])
        self.assertEqual(self.lines(source="url", url="http://a"), [("x", "http://a")])

    def test_hidden(self):
        self.assertEqual(self.lines(menu=False), [])
        self.assertEqual(self.lines("idle"), [])
        with self.assertRaises(ValueError):
            light.load_config('{"triggers": [{"name": "x", "source": "file", "color": "red", "menu": "no"}]}')

    def test_transmission(self):
        web = "http://a/transmission/web/"
        self.assertEqual(self.lines(source="transmission", finished=["ISO"], web=web), [("ISO (downloaded)", web)])
        many = self.lines(source="transmission", finished=["ISO"] * 12, web=web)
        self.assertEqual((len(many), many[-1]), (11, ("2 more downloaded", web)))

    def test_home_assistant(self):
        source = light.load_source("home-assistant")
        with mock.patch.object(source, "read_login", lambda: {"url": "http://ha/"}), \
                mock.patch.object(source, "read_entity", lambda e: {"entity_id": e, "state": "open", "attributes": {}}):
            t = {"entity": "cover.garage", "is": "open"}
            self.assertTrue(source.check(t))
            self.assertEqual(self.lines(source="home-assistant", **t),
                             [("cover.garage: open", "http://ha/history?entity_id=cover.garage")])


class Layers(unittest.TestCase):
    OPEN, DF3, DF1, DF0 = 24, 57, 58, 59

    def switches(self, *steps):
        keymap = [0] * layers.LAYERS * layers.KEYS
        keymap[self.OPEN] = keymap[layers.KEYS + self.OPEN] = 0x4373  # LT(3, F24)
        for key, layer in ((self.DF3, 3), (self.DF1, 1), (self.DF0, 0)):
            keymap[3 * layers.KEYS + key] = 0x5240 + layer
        tracker = layers.Tracker(keymap)
        found = [tracker.update(set(down), now) for now, down in steps]
        return [layer for layer in found if layer is not None]

    def test_reads_keys_from_a_real_reply(self):
        reply = list(bytes.fromhex("0203" + "00000000000001000004").ljust(32, b"\0"))
        self.assertEqual(layers.pressed_keys(reply), {self.OPEN, self.DF1})

    def test_switch(self):
        for key, layer in ((self.DF1, 1), (self.DF3, 3), (self.DF0, 0)):
            self.assertEqual(self.switches((0, [24]), (0.28, [24, key]), (0.4, [24]), (1, [])), [layer])

    def test_quick_press_counts_once_held_long_enough(self):
        self.assertEqual(self.switches((0, [24]), (0.1, [24, 58]), (0.25, [24, 58]), (0.3, [24])), [1])
        self.assertEqual(self.switches((0, [24]), (0.1, [24, 58]), (0.15, [58]), (0.5, [])), [])

    def test_layer_3_buttons_work_without_holding(self):
        pick_3 = (0, [24]), (0.3, [24, 57]), (0.5, [])
        self.assertEqual(self.switches(*pick_3, (1, [59]), (1.1, [])), [3, 0])
        self.assertEqual(self.switches(*pick_3, (1, [58]), (1.1, []), (2, [59]), (2.1, [])), [3, 1])

    def test_ordinary_keys(self):
        self.assertEqual(self.switches((0, [58]), (0.5, []), (1, [24]), (2, [])), [])

    def test_config(self):
        self.assertEqual(layers.parse_blinks({"layer_blinks": {"0": 1, "3": 3}}), {0: 1, 3: 3})
        self.assertEqual(layers.parse_blinks({}), {})
        for bad in ({"4": 1}, {"0": "1"}, [1, 2]):
            with self.assertRaises(ValueError):
                layers.parse_blinks({"layer_blinks": bad})


class Via(unittest.TestCase):
    def test_window_titles(self):
        for title in ("VIA", "VIA - Google Chrome", "VIA and 3 more pages - Personal - Microsoft Edge"):
            self.assertTrue(via.is_via(title), title)
        for title in ("", "VIAduct - Google Chrome", "Flights via Rome - Google Chrome"):
            self.assertFalse(via.is_via(title), title)


class ClaudeCodeHook(unittest.TestCase):
    def test_reply_then_prompt(self):
        self.assertEqual(play(("Stop", {})), "unread")
        self.assertEqual(play(("Stop", {}), ("UserPromptSubmit", {})), "idle")

    def test_permission(self):
        ask = [("PermissionRequest", BASH), ("Notification", PROMPT)]
        self.assertEqual(play(*ask), "waiting")
        self.assertEqual(play(*ask, ("PostToolUse", {"tool_name": "Read"})), "waiting")
        self.assertEqual(play(*ask, ("PostToolUse", {**BASH, "agent_id": "a"})), "waiting")
        self.assertEqual(play(*ask, ("PostToolUse", BASH)), "idle")
        self.assertEqual(play(*ask, ("Stop", {})), "unread")

    def test_question_tool(self):
        q = {"tool_name": "AskUserQuestion"}
        self.assertEqual(play(("PreToolUse", q)), "waiting")
        self.assertEqual(play(("PreToolUse", q), ("PostToolUse", q)), "idle")

    def test_reply_that_asks(self):
        box = ("PostToolUse", {"tool_name": "mcp__ccd_turn__wrap_up", "tool_input": {"ask": "Install it?"}})
        self.assertEqual(play(box, ("Stop", {"last_assistant_message": "Done."})), "waiting")
        self.assertEqual(play(("Stop", {"last_assistant_message": "Should I **commit it?**"})), "waiting")
        self.assertEqual(play(box, ("Stop", {}), ("PostToolUse", BASH)), "waiting")
        self.assertEqual(play(box, ("Stop", {}), ("UserPromptSubmit", {})), "idle")


class ClaudeSources(unittest.TestCase):
    def test_desktop_app_session_follows_its_notification(self):
        s = {"state": "unread", "host": "local_x"}
        toast = [("idle-local_x", "session-local_x", 1001)]
        self.assertEqual(code.session_state(1000, s, toast, 5000, 0), "unread")
        self.assertEqual(code.session_state(1000, s, [], 5000, 0), "idle")
        self.assertEqual(code.session_state(1000, s, [], 1003, 0), "unread")
        self.assertEqual(code.session_state(1000, s, toast, 5000, 1200), "idle")
        self.assertEqual(code.session_state(0, {"state": "unread", "host": ""}, [], 9e9, 0), "unread")

    def test_chat_notifications(self):
        t = [("hub-awaiting-1", "LEDs", 10), ("idle-local_x", "session-local_x", 10), ("cu-lock-cse_1", "x", 10)]
        self.assertEqual(list(desktop.chat_toasts(t, 0).values()), ["waiting"])
        self.assertEqual(desktop.chat_toasts(t, 11), {})
        self.assertEqual(list(desktop.chat_toasts([("phone-7", "LEDs", 10)], 0).values()), ["unread"])

    def test_chat_list(self):
        self.assertEqual(desktop.chat_status("LEDs", ["New", "LEDs Awaiting answer"]), "awaiting")
        self.assertEqual(desktop.chat_status("LEDs", ["New", "LEDs Running"]), "answered")
        self.assertEqual(desktop.chat_status("LEDs", ["New", "Other chat"]), None)
        self.assertEqual(desktop.chat_status("LEDs", ["LEDs on keyboard Awaiting answer"]), None)


class TrayIcon(unittest.TestCase):
    def test_follows_the_blink(self):
        led, looks = light.Led(), []
        led.dev = mock.Mock(**{"write.return_value": 33})
        led.set_blink = lambda blink: looks.append(light.icon_look(blink))
        with mock.patch.object(light, "via_open", return_value=False):
            led.pulse((14, 255, 200), 0.3)
        self.assertIn(((14, 255, 200), light.ICON_STEPS), looks)
        self.assertEqual(looks[-1], (None, 0))


class File(unittest.TestCase):
    def test_max_age(self):
        check = light.load_source("file").check
        with tempfile.NamedTemporaryFile() as f:
            self.assertTrue(check({"name": "x", "path": f.name}))
            os.utime(f.name, (0, 0))
            self.assertTrue(check({"name": "x", "path": f.name}))
            self.assertFalse(check({"name": "x", "path": f.name, "max_age": 15}))
        self.assertFalse(check({"name": "x", "path": f.name}))


class HomeAssistant(unittest.TestCase):
    def test_matches(self):
        m = light.load_source("home-assistant").matches
        self.assertTrue(m("on", {}))
        self.assertTrue(m("open", {"is": ["open", "opening"]}))
        self.assertFalse(m("off", {}))
        self.assertTrue(m("On Battery", {"is_not": ["Online"]}))
        self.assertFalse(m("normal", {"is_not": "normal"}))
        self.assertTrue(m("3.2", {"below": 5}))
        self.assertFalse(m("7", {"above": 2, "below": 5}))


if __name__ == "__main__":
    unittest.main()
