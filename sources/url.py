"""On while a web address loads without an error."""
import urllib.request

REQUIRED = ("url",)


def check(trigger):
    try:
        with urllib.request.urlopen(trigger["url"], timeout=10):
            return True
    except OSError:
        return False


def menu(trigger):
    return [(trigger["name"], trigger["url"])]
