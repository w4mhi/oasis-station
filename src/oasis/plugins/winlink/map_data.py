"""What WINLINK draws on the traffic map (manifest "map_layers"), as GeoJSON:
the RMS gateways from Pat's own list (rmslist.json, the DATA card's), and the
users of the last NEARBY reply the operator applied (data/winlink/nearby.json),
only those reported within NEARBY_HOURS. Stdlib only."""
import json
import re
from datetime import datetime, timedelta, timezone

from oasis.common import jsonfile, paths
from oasis.plugins.winlink import data

NEARBY_HOURS = 24
_cache = {"mtime": None, "doc": None}


# ── the RMS gateways ──────────────────────────────────────────────────────────
def _channel(ch):
    hz = ch.get("Frequency")
    return {"mhz": round(hz / 1e6, 4) if isinstance(hz, (int, float)) and hz > 0 else None,
            "mode": str(ch.get("SupportedModes") or ""), "hours": str(ch.get("OperatingHours") or "")}


def gateways_of(doc):
    feats = []
    for g in (doc or {}).get("Gateways") or []:
        lat, lon = g.get("Latitude"), g.get("Longitude")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or (lat == 0 and lon == 0):
            continue
        chans = [_channel(c) for c in g.get("GatewayChannels") or []]
        mhz = [c["mhz"] for c in chans if c["mhz"]]
        grid = next((c.get("Gridsquare") for c in g.get("GatewayChannels") or [] if c.get("Gridsquare")), "")
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                      "properties": {"call": str(g.get("Callsign") or ""), "grid": grid,
                                     "vhf": any(m >= 30 for m in mhz), "hf": any(m < 30 for m in mhz),
                                     "hours_since": g.get("HoursSinceStatus"),
                                     "channels": json.dumps(chans)}})
    return {"type": "FeatureCollection", "features": feats}


def gateways():
    """The gateways as GeoJSON, read again only when Pat writes a new list; None with no list."""
    path = data.rmslist_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if _cache["mtime"] != mtime:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        _cache.update(mtime=mtime, doc=gateways_of(doc))
    return _cache["doc"]


# ── NEARBY ────────────────────────────────────────────────────────────────────
# "N0CALL   21.6 @ 332   42-01.80N 072-56.83W  2026/10/20 03:14  comment"
ROW = re.compile(r"^(\S+)\s+([\d.]+)\s+@\s+(\d+)\s+(\d+)-([\d.]+)([NS])\s+(\d+)-([\d.]+)([EW])\s+"
                 r"(\d{4}/\d\d/\d\d \d\d:\d\d)[ \t]*(.*)$")
ASKER = re.compile(r"List of users nearby\s+(\S+)", re.I)


def _deg(d, m, hemi):
    v = int(d) + float(m) / 60
    return -v if hemi in "SW" else v


def parse(body):
    """{"asker", "stations": [{call, lat, lon, reported, dist_nm, bearing, comment}]}; the asker left out."""
    text = str(body or "")
    found = ASKER.search(text)
    asker = found.group(1).upper() if found else None
    stations = []
    for line in text.splitlines():
        m = ROW.match(line.strip())
        if not m or m.group(1).upper() == asker:
            continue
        at = datetime.strptime(m.group(10), "%Y/%m/%d %H:%M").replace(tzinfo=timezone.utc)
        # A blank comment comes quoted-printable ("=20").
        comment = m.group(11).replace("=20", " ").strip()
        stations.append({"call": m.group(1).upper(), "lat": round(_deg(*m.group(4, 5, 6)), 5),
                         "lon": round(_deg(*m.group(7, 8, 9)), 5), "reported": at.isoformat(),
                         "dist_nm": float(m.group(2)), "bearing": int(m.group(3)), "comment": comment})
    return {"asker": asker, "stations": stations}


def nearby_path():
    return paths.data_dir() / "winlink" / "nearby.json"


def save_nearby(doc, received):
    jsonfile.write_json(str(nearby_path()), {**doc, "received": received})


def nearby(now):
    """The applied reply's users reported within NEARBY_HOURS, as GeoJSON with "older" (left
    out) and "received"; None when none was applied."""
    doc = jsonfile.read_json(str(nearby_path()))
    if not isinstance(doc, dict) or "stations" not in doc:
        return None
    since = now - timedelta(hours=NEARBY_HOURS)
    feats, older = [], 0
    for s in doc.get("stations") or []:
        try:
            recent = datetime.fromisoformat(s["reported"]) >= since
        except (KeyError, TypeError, ValueError):
            continue
        if not recent:
            older += 1
            continue
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                      "properties": {k: s[k] for k in ("call", "reported", "dist_nm", "bearing", "comment")}})
    return {"type": "FeatureCollection", "features": feats, "older": older, "hours": NEARBY_HOURS,
            "received": doc.get("received")}
