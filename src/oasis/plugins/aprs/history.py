"""CORE's APRS Position row: GrayWolf's persistent position log, the history
database it writes when the log is on in its own admin page (TRAFFIC's APRS
comes from it). Manifest "core_rows"; status.py asks it on every sample.

  NOT INSTALLED   the aprs plugin is not (status.py says it)
  OFF             GrayWolf stopped by the operator: no colour
  STOPPED         GrayWolf not running though wanted
  NO DATABASE     GrayWolf running, no log to read (off in GrayWolf, or unreadable)
  POS DB OFF      the log's file is there, but GrayWolf says the log is off
                  (asked with APRS Setup's login, at most every CHECK_S)
  ACTIVE          GrayWolf running and its log readable

No freshness check: a quiet channel writes nothing, and that is not a fault.
GrayWolf not answering, or no login stored, says nothing: ACTIVE stands. The
row names its service, so the masthead's GrayWolf card is amber with it."""
import os
import subprocess
import time
from functools import lru_cache

from oasis.common import db, devices, paths, status
from oasis.plugins.aprs.traffic import DB

SERVICE = "aprs"
UNIT = "graywolf"
CHECK_S = 60                        # the sampler runs every 5 s: GrayWolf is asked once a minute
_asked = {"at": None, "enabled": None}


@lru_cache(maxsize=1)
def _version():
    try:
        r = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "graywolf"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def _wanted():
    """Whether the operator wants APRS running (no row: yes)."""
    try:
        if not paths.state_db_path().exists():
            return True
        conn = db.connect_readonly()
        try:
            return devices.intents(conn).get(SERVICE, True)
        finally:
            conn.close()
    except Exception:                   # a busy or missing database must not take the card down
        return True


def _ask():
    """GrayWolf's own word on its position log: True, False, or None (no login, no answer)."""
    from oasis.plugins.aprs import broadcast
    from oasis.plugins.aprs.graywolf_api import GraywolfError
    c = broadcast.client()
    if c is None:
        return None
    try:
        return c.position_log()
    except GraywolfError:
        return None


def log_enabled(ask=_ask, now=time.monotonic):
    """_ask, kept CHECK_S."""
    if _asked["at"] is None or now() - _asked["at"] >= CHECK_S:
        _asked.update(at=now(), enabled=ask())
    return _asked["enabled"]


def core_row(unit_state=status.unit_state, wanted=_wanted, path=DB, version=_version, enabled=log_enabled):
    row = {"engine": "GRAYWOLF", "service": SERVICE}
    unit = unit_state(UNIT)
    if unit != "ACTIVE":
        return {"state": "STOPPED" if wanted() else "OFF", **row}
    if not (os.path.isfile(path) and os.access(path, os.R_OK)):
        return {"state": "NO DATABASE", **row}
    if enabled() is False:
        return {"state": "POS DB OFF", **row}
    return {"state": "ACTIVE", **row, "version": version()}
