"""On while a file exists. Any script can create or delete it."""
import os
from pathlib import Path

EVERY = 0.5


def check(trigger):
    default = Path.home() / ".nova-kine-light" / "triggers" / trigger["name"]
    return Path(os.path.expandvars(trigger.get("path") or default)).exists()
