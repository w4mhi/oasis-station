"""SAME (EAS) headers: the grammar, and the names in the country pack's table.

    ZCZC-ORG-EEE-PSSCCC[-PSSCCC...]+TTTT-JJJHHMM-LLLLLLLL-

PSSCCC: P a county subdivision (0 = all of it), SS the state, CCC the county
(000 = the whole state). TTTT is how long it is valid (HHMM), not a clock.
JJJHHMM is the day of the year and UTC time, with no year. Stdlib only: the
daemon, the traffic source and the web server all read it.
"""
import calendar
import datetime
import json
import re
import time
from functools import lru_cache

from oasis.common import features, paths

# The issue time is trusted within this of the station's clock; both Pis have
# booted weeks stale with every check green (2026-09).
CLOCK_TOLERANCE_S = 3 * 24 * 3600

_HEADER = re.compile(
    r"ZCZC-(?P<org>[A-Z]{3})-(?P<event>[A-Z]{3})(?P<areas>(?:-\d{6})+)"
    r"\+(?P<purge>\d{4})-(?P<issued>\d{7})-(?P<station>[^-]{1,8})-?")


def parse(line):
    """{org, event, areas, purge, issued, station, raw} from a line holding a
    header (multimon-ng's "EAS: " prefix or not), else None."""
    m = _HEADER.search(line or "")
    if not m:
        return None
    return {"org": m["org"], "event": m["event"], "areas": m["areas"].lstrip("-").split("-"),
            "purge": m["purge"], "issued": m["issued"], "station": m["station"], "raw": m[0]}


def header(event, areas, now, org="WXR", station="OASISTST", purge="0015"):
    """A header as a transmitter sends it, issued now: the test path's."""
    return f"ZCZC-{org}-{event}{''.join('-' + a for a in areas)}+{purge}-{time.strftime('%j%H%M', time.gmtime(now))}-{station}-"


def times(issued, purge, now):
    """(issued, expires, clock_suspect) in epoch seconds. The year is the one
    that puts the issue time nearest now (a day-001 header heard on 31
    December is next year's). Suspect: even the nearest is more than
    CLOCK_TOLERANCE_S away, so neither time can be trusted."""
    jjj, hh, mm = int(issued[:3]), int(issued[3:5]), int(issued[5:7])
    year = time.gmtime(now).tm_year
    best = None
    for y in (year - 1, year, year + 1):
        d = datetime.datetime(y, 1, 1) + datetime.timedelta(days=jjj - 1, hours=hh, minutes=mm)
        if d.year == y:
            t = calendar.timegm(d.timetuple())
            if best is None or abs(t - now) < abs(best - now):
                best = t
    if best is None:
        return None, None, True
    valid = int(purge[:2]) * 3600 + int(purge[2:]) * 60
    return best, best + valid, abs(best - now) > CLOCK_TOLERANCE_S


@lru_cache(maxsize=1)
def table():
    """The installed country pack's SAME table (manifest "same"), or {}."""
    installed = features.installed_now()
    for pid, m in sorted(features.manifests().items()):
        if pid in installed and m.get("same"):
            try:
                return json.loads((paths.config(pid, m["same"])).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
    return {}


def area(code, tbl=None):
    """One PSSCCC as {code, name, state, lat, lon}: named whenever the table
    knows it, placed only when it has a position (a whole state or a marine
    zone has none)."""
    tbl = table() if tbl is None else tbl
    key = code[1:] if len(code) == 6 else code
    a = (tbl.get("areas") or {}).get(key) or {}
    state = a.get("s") or (tbl.get("states") or {}).get(key[:2], "")
    name = a.get("n") or key
    if a.get("t"):
        name = f"{name} {a['t']}"
    return {"code": key, "name": name, "state": state, "lat": a.get("lat"), "lon": a.get("lon")}


def event_name(code, tbl=None):
    tbl = table() if tbl is None else tbl
    return (tbl.get("events") or {}).get(code, code)


def org_name(code, tbl=None):
    tbl = table() if tbl is None else tbl
    return (tbl.get("orgs") or {}).get(code, code)


def informational(code, tbl=None):
    """A test, demonstration or statement: logged, never an alarm."""
    tbl = table() if tbl is None else tbl
    return code in (tbl.get("informational") or ())


def matches(areas, watch):
    """Whether an alert's areas touch the watch list (SSCCC codes). An empty
    list watches everything; a whole-state code reaches every county in it."""
    if not watch:
        return True
    watch = {w[1:] if len(w) == 6 else w for w in watch}
    states = {w[:2] for w in watch}
    for a in areas:
        key = a[1:] if len(a) == 6 else a
        if key in watch or (key.endswith("000") and key[:2] in states):
            return True
    return False


def search(query, tbl=None, limit=50):
    """Counties for a watch-list picker: name-prefix matches first, then the
    rest; "king, wa" narrows by state, digits match a code."""
    tbl = table() if tbl is None else tbl
    q = str(query or "").strip().lower()[:48]
    name_q, _, state_q = (p.strip() for p in q.partition(","))
    lead, rest = [], []
    for key, a in (tbl.get("areas") or {}).items():
        if "s" not in a:
            continue                                  # a statewide or marine name: not a county
        state, name = a["s"].lower(), a["n"].lower()
        if state_q and state != state_q:
            continue
        row = {"code": key, "name": f"{a['n']} {a.get('t') or ''}".strip(), "state": a["s"]}
        if not name_q or name.startswith(name_q) or key.startswith(name_q):
            lead.append(row)
        elif name_q in name or (not state_q and state == name_q):
            rest.append(row)
    order = lambda r: (r["state"], r["name"])          # noqa: E731
    rows = sorted(lead, key=order) + sorted(rest, key=order)
    return rows if limit is None else rows[:limit]
