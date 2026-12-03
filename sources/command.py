"""On while a command succeeds (exit code 0)."""
import subprocess

REQUIRED = ("command",)


def check(trigger):
    return subprocess.run(trigger["command"], shell=True, timeout=60, stdin=subprocess.DEVNULL, capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
