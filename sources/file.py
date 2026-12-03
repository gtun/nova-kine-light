"""On while a file exists. Any script can create or delete it.
With max_age (seconds), the file only counts if it was written that recently, so a program that
crashes can't leave the light on. It has to rewrite the file more often than that."""
import os
import time
from pathlib import Path

EVERY = 0.5


def check(trigger):
    default = Path.home() / ".nova-kine-light" / "triggers" / trigger["name"]
    try:
        age = time.time() - Path(os.path.expandvars(trigger.get("path") or default)).stat().st_mtime
    except FileNotFoundError:
        return False
    return age <= trigger.get("max_age", float("inf"))
