"""On while a Home Assistant entity (or any in a list) is in a given state.

Needs .nova-kine-light/home-assistant.json with your address and a long-lived access token:
  { "url": "http://homeassistant.local:8123", "token": "..." }
"""
import json
import urllib.request
from pathlib import Path

EVERY = 5
REQUIRED = ("entity",)
LOGIN = Path.home() / ".nova-kine-light" / "home-assistant.json"


def matches(state, trigger):
    """is: a state or list of states (default "on"). is_not: lights up for anything else. above / below: for numbers."""
    if "above" in trigger or "below" in trigger:
        return trigger.get("below", float("inf")) > float(state) > trigger.get("above", float("-inf"))
    key = "is_not" if "is_not" in trigger else "is"
    wanted = trigger.get(key, "on")
    return (state in (wanted if isinstance(wanted, list) else [wanted])) == (key == "is")


def read_state(entity):
    login = json.loads(LOGIN.read_text(encoding="utf-8-sig"))
    request = urllib.request.Request(f"{login['url'].rstrip('/')}/api/states/{entity}",
                                     headers={"Authorization": f"Bearer {login['token'].strip()}"})
    with urllib.request.urlopen(request, timeout=10) as r:
        return json.load(r)["state"]


def check(trigger):
    entities = trigger["entity"] if isinstance(trigger["entity"], list) else [trigger["entity"]]
    states = [s for s in map(read_state, entities) if s not in ("unavailable", "unknown")]
    return any(matches(s, trigger) for s in states) if states else "idle"
