"""The alerts an operator places on the traffic map, the hazards marked
cleared (old oasis's Insert Alerts and hazard dismissal, decided 2026-10-07:
station-wide, so every screen agrees; markers only, nothing transmitted), and
the callsigns the operator tracks (decided 2026-10-12, station-wide too).

Stored in data/traffic/alerts.json, written by oasis-web (the operator's) and
replaced whole, never edited in place:

  {"alerts": [{"id", "type", "lat", "lon", "note", "placed_at"}],
   "cleared": {"<station key>": <its heard_at when cleared>},
   "tracked": ["N0CALL-9", "N0CALL-*"],
   "announce": false,
   "excluded": ["N0CALL-7"]}

A tracked entry is a callsign, or a pattern with * (a team's every SSID): it
may name a station not heard yet. excluded (2026-10-13): callsigns a pattern
covers that are not tracked all the same (a team member back at the EOC);
only what a pattern still covers is kept. announce (decided 2026-10-13, station-wide,
one switch for the whole list): the voice says the tracked stations' news
(web/speak.js; each screen may still mute that kind).

A hazard is cleared for the report it was cleared on: a newer report from the
station brings it back (old oasis's rule). Every screen hears a change on the
traffic bus: after writing, oasis-web calls traffic.alerts.reload, and the
Source below (in oasis-traffic-sources, which stays connected, so what it
publishes stays retained) publishes each alert as traffic.alerts.<id>, the
cleared hazards as traffic.alerts.cleared and the tracked callsigns as
traffic.alerts.tracked.
"""
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from oasis.common import paths

NOTE_MAX = 50
MAX_ALERTS = 200
PREFIX = "traffic.alerts."
CLEARED = PREFIX + "cleared"
TRACKED = PREFIX + "tracked"
MAX_TRACKED = 50
# A callsign or an aircraft's address, a dash and SSID, * for any run; at least two real characters.
PATTERN = re.compile(r"^(?=(?:.*[A-Z0-9]){2})[A-Z0-9*-]{2,12}$")
RELOAD = "traffic.alerts.reload"
_lock = threading.Lock()


def path():
    return paths.data_dir() / "traffic" / "alerts.json"


def types():
    """The types an operator can place (configuration/traffic/alert-types.json)."""
    try:
        return json.loads(paths.config("traffic", "alert-types.json").read_text(encoding="utf-8"))["types"]
    except (OSError, ValueError, KeyError):
        return []


def load(where=None):
    try:
        doc = json.loads(Path(where or path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    alerts = [a for a in doc.get("alerts") or [] if isinstance(a, dict) and a.get("id")]
    cleared = {k: v for k, v in (doc.get("cleared") or {}).items() if isinstance(k, str) and isinstance(v, (int, float))}
    tracked = [p for p in doc.get("tracked") or [] if isinstance(p, str) and PATTERN.match(p)]
    excluded = [c for c in doc.get("excluded") or [] if isinstance(c, str) and covered(c, tracked)]
    return {"alerts": alerts, "cleared": cleared, "tracked": tracked, "announce": doc.get("announce") is True,
            "excluded": excluded}


def _save(doc, where=None):
    target = Path(where or path())
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, target)


class Refused(ValueError):
    """Its message is the error code: error.<code> is the text."""


def _change(fn, where=None):
    with _lock:
        doc = load(where)
        out = fn(doc)
        _save(doc, where)
    return out


def place(kind, lat, lon, note="", where=None, clock=time.time):
    if kind not in {t["id"] for t in types()}:
        raise Refused("traffic.alert_type")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise Refused("traffic.alert_position")
    alert = {"id": secrets.token_hex(4), "type": kind, "lat": round(float(lat), 6), "lon": round(float(lon), 6),
             "note": str(note or "")[:NOTE_MAX], "placed_at": round(clock(), 1)}

    def add(doc):
        if len(doc["alerts"]) >= MAX_ALERTS:
            raise Refused("traffic.alert_full")
        doc["alerts"].append(alert)
        return alert
    return _change(add, where)


def note(aid, text, where=None):
    def edit(doc):
        hit = next((a for a in doc["alerts"] if a["id"] == aid), None)
        if hit is None:
            raise Refused("traffic.alert_not_found")
        hit["note"] = str(text or "")[:NOTE_MAX]
        return hit
    return _change(edit, where)


def remove(aid, where=None):
    def drop(doc):
        n = len(doc["alerts"])
        doc["alerts"] = [a for a in doc["alerts"] if a["id"] != aid]
        if len(doc["alerts"]) == n:
            raise Refused("traffic.alert_not_found")
    _change(drop, where)


def clear(key, heard_at, where=None):
    """A hazard marked cleared, for the report heard at heard_at."""
    if not isinstance(key, str) or not key or len(key) > 120 or not isinstance(heard_at, (int, float)):
        raise Refused("traffic.alert_bad_hazard")
    _change(lambda doc: doc["cleared"].__setitem__(key, heard_at), where)


def restore(where=None):
    """Every cleared hazard back."""
    _change(lambda doc: doc["cleared"].clear(), where)


def tracks(call, pattern):
    """Whether a pattern tracks a callsign (list-model.js tracks())."""
    if "*" not in pattern:
        return call == pattern
    return re.fullmatch(".*".join(re.escape(x) for x in pattern.split("*")), call) is not None


def covered(call, patterns):
    """A callsign some wildcard pattern tracks."""
    return "*" not in call and any("*" in p and tracks(call, p) for p in patterns)


def track(pattern, where=None):
    """A callsign or pattern added to the tracked ones (upper case); the list as it is now.
    A callsign that was excluded from a pattern is tracked by that pattern again."""
    p = str(pattern or "").strip().upper()
    if not PATTERN.match(p):
        raise Refused("traffic.track_pattern")

    def add(doc):
        if p in doc["excluded"]:
            doc["excluded"].remove(p)
            return list(doc["tracked"])
        if p not in doc["tracked"]:
            if len(doc["tracked"]) >= MAX_TRACKED:
                raise Refused("traffic.track_full")
            doc["tracked"].append(p)
        return list(doc["tracked"])
    return _change(add, where)


def untrack(pattern, where=None):
    p = str(pattern or "").strip().upper()

    def drop(doc):
        if p in doc["tracked"]:
            doc["tracked"] = [x for x in doc["tracked"] if x != p]
            doc["excluded"] = [c for c in doc["excluded"] if covered(c, doc["tracked"])]
        if covered(p, doc["tracked"]) and p not in doc["excluded"]:      # one callsign out of a pattern
            if len(doc["excluded"]) >= MAX_TRACKED:
                raise Refused("traffic.track_full")
            doc["excluded"].append(p)
        return list(doc["tracked"])
    return _change(drop, where)


def set_announce(on, where=None):
    """Whether the tracked stations are announced; what it is now."""
    if not isinstance(on, bool):
        raise Refused("traffic.track_announce")

    def put(doc):
        doc["announce"] = on
        return on
    return _change(put, where)


class Source:
    """The alerts on the traffic bus: each one retained, gone when removed; the
    cleared hazards as one value, the tracked callsigns as another. Re-read when oasis-web says it wrote."""
    calls = (RELOAD,)

    def __init__(self, publish, start=True, where=None):
        self.publish, self.where = publish, where
        self.sent = set()           # alert ids published
        self.lock = threading.Lock()
        if start:
            self.republish()

    def _send(self):
        doc = load(self.where)
        with self.lock:
            now = {a["id"] for a in doc["alerts"]}
            for a in doc["alerts"]:
                self.publish(PREFIX + a["id"], {**a, "kind": a["type"], "type": "alert_placed", "heard_at": a["placed_at"]})
            for aid in (self.sent - now):
                self.publish(PREFIX + aid, {"gone": True})
            self.sent = now
            self.publish(CLEARED, {"type": "alert_cleared", "cleared": doc["cleared"]})
            self.publish(TRACKED, {"type": "tracked", "patterns": doc["tracked"], "announce": doc["announce"],
                                   "excluded": doc["excluded"]})

    def republish(self):
        self._send()

    def handle(self, call, args, source):
        self._send()
        return {"ok": True}
