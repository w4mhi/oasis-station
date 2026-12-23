"""Winlink's own settings, data/winlink/settings.json (0600): the Winlink
password. The callsign and grid are the station's. oasis-web writes it; Pat's
config is generated from it each time Pat starts (config.py). Stdlib only."""
from oasis.common import jsonfile, paths

MAX_PASSWORD = 64


def path():
    return paths.data_dir() / "winlink" / "settings.json"


def load():
    doc = jsonfile.read_json(str(path()), default={})
    pw = doc.get("password") if isinstance(doc, dict) else None
    return {"password": pw if isinstance(pw, str) else ""}


def save_password(password):
    """Store the password; raise ValueError if it cannot be one. Empty clears it."""
    if not isinstance(password, str) or len(password) > MAX_PASSWORD or any(c in password for c in "\r\n\0"):
        raise ValueError("password")
    jsonfile.write_json(str(path()), {"password": password})          # 0600: jsonfile's default


def missing():
    """What Setup still asks for (manifest "ready"): Pat cannot log in to the CMS without the password."""
    return [] if load()["password"] else ["winlink.ready.password"]
