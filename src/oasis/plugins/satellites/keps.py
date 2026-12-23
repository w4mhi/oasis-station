"""Orbits from a Winlink reply (KEPS: CelesTrak's amateur group, 3-line TLE),
into the roster: a satellite's elements replaced only by newer ones, nothing
added or removed. Declared in the manifest's "winlink_inquiry"; WINLINK's
APPLY calls it with the reply's body. Stdlib only."""
import time

from oasis.common import paths
from oasis.plugins.satellites import roster as R


def path():
    return paths.data_dir() / "satellites" / "roster.json"


def apply(body, now=None):
    """{"updated", "missing", "offered"}; raises ValueError when the reply carries no elements."""
    offered = R.parse_tles(body)
    if not offered:
        raise ValueError("no elements")
    doc = R.load(path())
    if not doc:
        raise ValueError("no roster")
    updated = missing = 0
    for sat in doc["satellites"]:
        new = offered.get(sat["norad"])
        if not new:
            missing += 1
            continue
        if not sat.get("l1") or R.epoch(new[1]) > R.epoch(sat["l1"]):
            sat["l1"], sat["l2"] = new[1], new[2]
            updated += 1
    if updated:
        doc["tles_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        doc["tles_from"] = "winlink"
        R.save(doc, path())
    return {"updated": updated, "missing": missing, "offered": len(offered)}
