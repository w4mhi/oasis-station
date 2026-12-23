"""A placed alert broadcast as an APRS object through GrayWolf (old oasis's
warning broadcast; decided 2026-10-07: the operator chooses it on the
alert, and GrayWolf keeps beaconing it, after a reboot too).

GrayWolf holds the object as a beacon and re-sends it every INTERVAL_S;
removing the alert or choosing LOCAL deletes the beacon and sends the
killed-object frame KILL_REPEAT times, so other stations' maps drop it.

  data/aprs/graywolf.json    the GrayWolf login (0600), APRS Setup's
  data/aprs/broadcasts.json  {alert id: {path, name, beacon, sent}}: what the
                             operator asked for and what GrayWolf holds

OASIS touches only the beacons it created (their ids are recorded here),
never one it finds by a name or a callsign: the operator's own beacons in
GrayWolf are out of its reach. reconcile() brings GrayWolf to what is
recorded; the alerts themselves are the traffic plugin's (alerts.py).
"""
import threading
import time

from oasis.common import jsonfile, paths
from oasis.plugins.aprs.graywolf_api import Client, GraywolfError
from oasis.plugins.traffic import alerts

PATHS = ("is_only", "rf", "both")     # GrayWolf's send_path: APRS-IS, RF, both
INTERVAL_S = 1800
KILL_REPEAT = 3
FALLBACK_SYMBOL = "\\!"
MAX_LOGIN = 64
_lock = threading.Lock()


def _dir():
    return paths.data_dir() / "aprs"


# -- the login ----------------------------------------------------------------

def login():
    doc = jsonfile.read_json(str(_dir() / "graywolf.json"), default={})
    doc = doc if isinstance(doc, dict) else {}
    return {"username": str(doc.get("username") or ""), "password": str(doc.get("password") or "")}


def save_login(username, password):
    """Store the GrayWolf login; an empty password keeps the stored one."""
    for v in (username, password):
        if not isinstance(v, str) or len(v) > MAX_LOGIN or any(c in v for c in "\r\n\0"):
            raise ValueError("login")
    keep = login()
    jsonfile.write_json(str(_dir() / "graywolf.json"),
                        {"username": username, "password": password or keep["password"]})   # 0600


def client(cls=Client):
    who = login()
    return cls(who["username"], who["password"]) if who["username"] and who["password"] else None


def status(cls=Client):
    """unconfigured, unreachable, rejected or ok: the first thing to fix first."""
    c = client(cls)
    if c is None:
        return "unconfigured"
    if not c.reachable():
        return "unreachable"
    return "ok" if c.accepted() else "rejected"


# -- the APRS object ------------------------------------------------------------

def lat_text(lat):
    deg, hemi = int(abs(lat)), "N" if lat >= 0 else "S"
    return f"{deg:02d}{(abs(lat) - deg) * 60:05.2f}{hemi}"


def lon_text(lon):
    deg, hemi = int(abs(lon)), "E" if lon >= 0 else "W"
    return f"{deg:03d}{(abs(lon) - deg) * 60:05.2f}{hemi}"


def object_name(abbr, taken):
    """The smallest free tactical name, at most 9 characters: FIRE01, FIRE02..."""
    for n in range(1, 1000):
        digits = f"{n:02d}"
        name = abbr[:9 - len(digits)] + digits
        if name not in taken:
            return name
    return (abbr[:5] + "ZZZZ")[:9]


def symbol_of(kind):
    sym = next((t.get("symbol") for t in alerts.types() if t["id"] == kind), None)
    return sym if isinstance(sym, str) and len(sym) == 2 else FALLBACK_SYMBOL


def object_beacon(alert, name, path):
    sym = symbol_of(alert["type"])
    return {"type": "object", "object_name": name, "latitude": float(alert["lat"]), "longitude": float(alert["lon"]),
            "symbol_table": sym[0], "symbol": sym[1], "comment": str(alert.get("note") or ""),
            "send_path": path, "interval": INTERVAL_S, "enabled": True}


def kill_frame(name, lat, lon, sym, when=None):
    """The killed-object info field: receivers drop the object by its name."""
    ts = time.strftime("%d%H%Mz", time.gmtime(when))
    return f";{name[:9].ljust(9)}_{ts}{lat_text(lat)}{sym[0]}{lon_text(lon)}{sym[1]}"


# -- what is recorded -----------------------------------------------------------

def load():
    doc = jsonfile.read_json(str(_dir() / "broadcasts.json"), default={})
    return {k: v for k, v in (doc if isinstance(doc, dict) else {}).items() if isinstance(v, dict)}


def _save(doc):
    jsonfile.write_json(str(_dir() / "broadcasts.json"), doc)


def choose(aid, path):
    """The operator's choice for one alert: a path, or '' for local only."""
    if path not in ("",) + PATHS:
        raise ValueError("path")
    if path and not any(a["id"] == aid for a in alerts.load()["alerts"]):
        raise LookupError(aid)
    with _lock:
        doc = load()
        entry = doc.setdefault(aid, {})
        entry["path"] = path
        _save(doc)


def view(doc=None):
    """{alert id: {path, name, on_air}} for the map."""
    doc = load() if doc is None else doc
    return {aid: {"path": b.get("path") or "", "name": b.get("name") or "",
                  "on_air": bool(b.get("beacon")) and (b.get("sent") or {}).get("path") == b.get("path")}
            for aid, b in doc.items()}


# -- GrayWolf brought to what is recorded --------------------------------------

def _kill(c, b, alert):
    """Delete the beacon, then send the kill frame. True when GrayWolf no longer
    holds it. A delete GrayWolf refused keeps the id (the next pass tries
    again) and sends no kill frame: the object would be beaconed again."""
    sent = b.get("sent") or {}
    if b.get("beacon"):
        try:
            c.delete(b["beacon"])
        except GraywolfError:
            return False
    if b.get("name") and sent:
        frame = {"type": "custom", "send_path": sent.get("path") or "both", "enabled": True,
                 "custom_info": kill_frame(b["name"], sent["lat"], sent["lon"], sent.get("symbol") or FALLBACK_SYMBOL)}
        kid = None
        try:
            kid = c.create(frame)
            for _ in range(KILL_REPEAT):
                c.send_now(kid)
        except GraywolfError:
            pass                    # the object times out on receivers' maps; it is no longer beaconed
        finally:
            # The kill frame's own beacon is enabled: never left behind. Refused, its
            # id is kept and deleted by a later pass (_sweep).
            if kid is not None:
                try:
                    c.delete(kid)
                except GraywolfError:
                    b.setdefault("leftover", []).append(kid)
    return True


def _sweep(c, b, held):
    """Delete the kill frames' beacons a refused delete left behind."""
    keep = []
    for kid in b.get("leftover") or []:
        if kid not in held:
            continue
        try:
            c.delete(kid)
        except GraywolfError:
            keep.append(kid)
    if keep:
        b["leftover"] = keep
    else:
        b.pop("leftover", None)


def reconcile(c=None):
    """Bring GrayWolf to what is recorded; returns view(). GrayWolf down or the
    login refused: nothing changes, the next pass tries again."""
    c = client() if c is None else c
    if c is None:
        return view()
    with _lock:
        doc = load()
        live = {a["id"]: a for a in alerts.load()["alerts"]}
        try:
            held = {str(b.get("id")) for b in c.beacons()}
        except GraywolfError:
            return view(doc)
        taken = {b.get("name") for b in doc.values() if b.get("name")}
        for aid, b in list(doc.items()):
            alert = live.get(aid)
            _sweep(c, b, held)
            if b.get("beacon") and b["beacon"] not in held:
                b["beacon"] = None                          # deleted in GrayWolf's own UI: made again below
            if alert is None or not b.get("path"):
                if (b.get("beacon") or b.get("sent")) and not _kill(c, b, alert):
                    continue
                b["beacon"], b["sent"] = None, None
                if alert is None and not b.get("leftover"):
                    del doc[aid]                            # forgotten once nothing of it is left in GrayWolf
                continue
            sym = symbol_of(alert["type"])
            want = {"path": b["path"], "note": alert.get("note") or "", "lat": alert["lat"], "lon": alert["lon"], "symbol": sym}
            if not b.get("name"):
                abbr = next((t.get("abbr") for t in alerts.types() if t["id"] == alert["type"]), "ALERT")
                b["name"] = object_name(abbr, taken)
                taken.add(b["name"])
            try:
                if b.get("beacon") and (b.get("sent") or {}).get("path") != b["path"]:
                    if not _kill(c, b, alert):              # a new path: off the old one first, or not at all
                        continue
                    b["beacon"] = None
                if not b.get("beacon"):
                    b["beacon"] = c.create(object_beacon(alert, b["name"], b["path"]))
                elif b.get("sent") != want:
                    c.update(b["beacon"], object_beacon(alert, b["name"], b["path"]))
                b["sent"] = want
            except GraywolfError:
                continue
        _save(doc)
        return view(doc)
