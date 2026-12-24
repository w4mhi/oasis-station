"""Winlink on a radio APRS has the rest of the time (an RT-950 in Hybrid mode,
the ax25 plugin's rig.py): what a CONNECT needs before Pat gets it. Pat then
borrows the radio by itself: it sets the frequency before the connect and puts
the old one back after."""
import urllib.parse

from oasis.common import db
from oasis.plugins.ax25 import ferrite, rig
from oasis.plugins.winlink import config

HOLD_S = 6                      # rig.py answers within 5


def where():
    """How Winlink has such a radio now: "hybrid", "kiss" (tuned by hand),
    "absent" (no cable, or just back), or None on any other radio."""
    try:
        conn = db.connect_readonly()
        try:
            _port, kind, _ = config.radio(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - no database to read: Pat's own ways, as without this
        return None
    if not (kind and config.shared_rig(kind)):
        return None
    mode = (rig.state() or {}).get("mode")
    return "hybrid" if mode == "hybrid" else "absent" if mode in (None, "asking") else "kiss"


def lent():
    return where() == "hybrid"


def untuned(path):
    """A CONNECT's path without its frequency: Pat gives up when it cannot set one."""
    parts = urllib.parse.urlsplit(path)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)

    def bare(url):
        u = urllib.parse.urlsplit(url)
        kept = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if k != "freq"]
        # Not urlunsplit: it drops the empty host of ax25:///N0CALL-10.
        return url.split("?", 1)[0] + (f"?{urllib.parse.urlencode(kept)}" if kept else "")
    return parts.path + "?" + urllib.parse.urlencode([(k, bare(v) if k == "url" else v) for k, v in query])


def hybrid():
    return (rig.state() or {}).get("mode") == "hybrid"


def ready(path, hz, at=where, ask=rig.ask):
    """None when Pat may have this CONNECT, else the refusal's text key. APRS
    sends nothing more, and what it was sending has ended."""
    url = (urllib.parse.parse_qs(urllib.parse.urlparse(path).query).get("url") or [""])[0]
    on = at() if url.startswith("ax25") else None
    if on == "absent":
        return "error.winlink.no_cable"                   # nothing would go out, and Pat would say nobody answered
    if on != "hybrid":
        return None
    if hz is None:
        return "error.winlink.needs_frequency"            # it would call on the APRS channel
    if ferrite.units(hz) is None:
        return "error.winlink.out_of_reach"
    return None if ask("\\oasis_hold", timeout=HOLD_S) == "RPRT 0" else "error.winlink.radio_busy"
