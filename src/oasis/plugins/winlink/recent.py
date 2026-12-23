"""The stations Pat last called over AX.25, from Pat's own event log
(~/.local/state/pat/eventlog.json, one JSON object a line): what RADIO offers
under HELD BY WINLINK, so a check is called while the operator watches the radio.

    {"what": "connect", "network": "AX.25", "operation": "connect ax25:///N0CALL-10",
     "remote_addr": "N0CALL-10", "freq": {"hz": 144920000}, "success": true, ...}

Only a station from this list is ever called (never a URL from the browser).
Pure but for reading the file."""
import json
import re
from pathlib import Path

CALL = re.compile(r"^[A-Z0-9]{1,7}(-\d{1,2})?$")
MAX = 5
TAIL_BYTES = 256 * 1024             # the log grows forever: the end of it is enough


def log_path(home=None):
    return Path(home or Path.home()) / ".local" / "state" / "pat" / "eventlog.json"


def parse(lines, limit=MAX):
    """[{call, hz, ok, at}] newest first, one per station and frequency."""
    out, seen = [], set()
    for line in reversed(list(lines)):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("what") != "connect" or e.get("network") != "AX.25":
            continue
        call = str(e.get("remote_addr") or "").upper()
        hz = (e.get("freq") or {}).get("hz") if isinstance(e.get("freq"), dict) else None
        hz = hz if isinstance(hz, int) and hz > 0 else None
        if not CALL.match(call) or (call, hz) in seen:
            continue
        seen.add((call, hz))
        out.append({"call": call, "hz": hz, "ok": bool(e.get("success")), "at": e.get("log_time")})
        if len(out) >= limit:
            break
    return out


def read(home=None):
    try:
        with open(log_path(home), "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - TAIL_BYTES))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return parse(text.splitlines())


def url(station):
    """Pat's connect URL for a station from the list: its frequency in kHz, so Pat retunes."""
    base = f"ax25:///{station['call']}"
    return f"{base}?freq={station['hz'] // 1000}" if station.get("hz") else base
