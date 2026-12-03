"""On while a finished torrent is still in Transmission's list."""
import json
import logging
import urllib.error
import urllib.request

REQUIRED = ("urls",)  # tried in order, e.g. ["http://192.0.2.10:9091/transmission/rpc"]

log = logging.getLogger("nova_kine_light")
session = ""
BODY = json.dumps({"method": "torrent-get", "arguments": {"fields": ["id", "percentDone", "status"]}}).encode()


def torrents(url):
    global session
    for _ in range(2):  # Transmission rejects the first request and hands out a session ID
        request = urllib.request.Request(url, BODY, {"X-Transmission-Session-Id": session,
                                                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=8) as r:
                return json.load(r)["arguments"]["torrents"]
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise
            session = e.headers["X-Transmission-Session-Id"]
    raise OSError("Transmission kept rejecting the session ID")


def check(trigger):
    for url in trigger["urls"]:
        try:
            return any(t["percentDone"] == 1 for t in torrents(url))
        except (OSError, ValueError) as e:
            log.warning("Transmission at %s: %s", url, e)
    return False
