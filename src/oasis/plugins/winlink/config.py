"""Pat's config, generated from data/ each time Pat starts (pat.service's
ExecStartPre, as the operator): the station's callsign and grid, the Winlink
password, Pat's port, the telnet alias and, while Winlink is connected to a
radio port, the kernel AX.25 port it dials on (the ax25 plugin's chain).
Pat's own other keys are kept; ours win. Also seeds Pat's Standard Forms from
the pinned copy once. Stdlib only.

    python3 -m oasis.plugins.winlink.config      # what the unit runs
    python3 -m oasis.plugins.winlink.config --print   # DIAG: what it would write, nothing written
"""
import json
import os
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path

from oasis.common import db, devices, hardware, jsonfile, paths, station
from oasis.plugins.winlink import settings

PORT = 8082                 # the gate's (gate.py): the only door to Pat
PAT_PORT = 8102             # Pat itself, loopback only
SHARE = Path("/usr/share/oasis/winlink")         # install.py's: Pat's web files and forms, root-owned
# CONNECT takes this alias, never a URL: the LAN cannot make Pat dial anywhere.
TELNET = "telnet://{call}:CMSTelnet@cms.winlink.org:8772/wl2k"


def config_path(home=None):
    return Path(home or Path.home()) / ".config" / "pat" / "config.json"


def forms_dir(home=None):
    return Path(home or Path.home()) / ".local" / "share" / "pat" / "Standard_Forms"


def station_values(conn=None):
    """(callsign, grid) from state.db, or the template's defaults."""
    values = station.defaults()
    try:
        if conn is None and paths.state_db_path().exists():
            conn = db.connect_readonly()
        if conn is not None:
            values = db.station_settings(conn)
    except (sqlite3.Error, OSError, ValueError):
        pass
    return str(values.get("callsign") or "").strip().upper(), str(values.get("grid") or "").strip()


RIGCTLD_BASE = 4532                 # the cat plugin's rigctld for slot 0 (loopback only); slot n: 4532 + n


def rigctld(slot=0):
    return f"127.0.0.1:{RIGCTLD_BASE + slot}"


RIGCTLD = rigctld(0)
OURS = {rigctld(n) for n in range(hardware.SLOTS)} | {f"127.0.0.1:{(k.get('chain') or {}).get('rig')}"
                                                         for k in hardware.kinds().values() if (k.get("chain") or {}).get("rig")}


def radio(conn=None):
    """(kernel AX.25 port, the radio's kind when it is a CAT radio Pat can retune,
    its CAT slot) of the radio port Winlink is connected to, or (None, None, 0)."""
    port = radio_port(conn)
    if port is None:
        return None, None, 0
    row = conn.execute("SELECT d.kind, d.id FROM assignment_service s JOIN device d ON d.id = s.device_id"
                       " WHERE s.service = 'winlink'").fetchone() if conn is not None else None
    kind = row[0] if row else None
    # A CAT radio: its own kind (the IC-705), or a DigiRig with a radio chosen
    # (with none, an HT on audio cables, the operator tunes it).
    if not (kind and (hardware.kinds().get(kind, {}).get("chain") or {}).get("plugin") == "cat"
            and _has_cat(devices.device(conn, row[1]))):
        return port, kind if shared_rig(kind) else None, 0
    return port, kind, devices.slot_of(conn, row[1]) or 0


def shared_rig(kind):
    """The address of the rigctld the kind's own chain brings, or None: the
    RT-950's link, which lends Winlink the radio APRS has."""
    port = (hardware.kinds().get(kind, {}).get("chain") or {}).get("rig")
    return f"127.0.0.1:{port}" if port else None


def _has_cat(dev):
    """A port feeding the cat service, ready (a DigiRig's needs a radio chosen); a
    DigiRig Lite has none: Pat is given no rig to retune."""
    port = next((p for p, svcs, _ in hardware.routes(dev["kind"]) if "cat" in svcs), None)
    return port is not None and hardware.port_ready(dev["kind"], port, dev["params"])


def radio_port(conn=None):
    """The kernel AX.25 port of the radio port Winlink is connected to ("drw0"),
    or None: not connected to a radio, or a kind with no chain."""
    try:
        if conn is None and paths.state_db_path().exists():
            conn = db.connect_readonly()
        if conn is None:
            return None
        row = conn.execute("SELECT d.kind, s.port, d.id FROM assignment_service s JOIN device d ON d.id = s.device_id"
                           " WHERE s.service = 'winlink'").fetchone()
        slot = (devices.slot_of(conn, row[2]) or 0) if row else 0
    except (sqlite3.Error, OSError, ValueError):
        return None
    chain = hardware.chain(row[0], row[1], slot) if row else None
    return chain["ax25_port"] if chain else None


def build(existing, callsign, grid, password, ax25_port=None, rig=None, slot=0):
    """Pat's config: `existing` with ours on top. An empty password leaves
    Pat's alone (never clears a working one by accident). rig: a CAT radio's
    kind; Pat retunes it through rigctld for a connect with ?freq=."""
    out = dict(existing) if isinstance(existing, dict) else {}
    out["mycall"] = callsign
    out["locator"] = grid
    out["http_addr"] = f"127.0.0.1:{PAT_PORT}"
    if password:
        out["secure_login_password"] = password
    aliases = dict(out.get("connect_aliases") or {})
    aliases["telnet"] = TELNET.format(call=callsign)
    out["connect_aliases"] = aliases
    if ax25_port:                   # the kernel's stack: both DRAWS ports work on it (AGWPE only on port 0)
        out["ax25"] = dict(out.get("ax25") or {}, engine="linux")
        out["ax25_linux"] = dict(out.get("ax25_linux") or {}, port=ax25_port)
    # Ours (a rigctld of the cat plugin's) only for the radio Winlink is on now:
    # Pat asks every listed rig at its start. The operator's own are left alone.
    listed = out.get("hamlib_rigs") or {}
    ours = {name for name, r in listed.items() if isinstance(r, dict) and r.get("address") in OURS}
    rigs = {name: r for name, r in listed.items() if name == rig or name not in ours}
    ax25 = dict(out.get("ax25") or {})
    if rig:
        rigs[rig] = {"address": shared_rig(rig) or rigctld(slot), "network": "tcp"}
        ax25["rig"] = rig
    elif ax25.get("rig") in ours:
        ax25["rig"] = ""                                    # ours, and Winlink left the radio
    if rigs:
        out["hamlib_rigs"] = rigs
    else:
        out.pop("hamlib_rigs", None)
    if ax25:
        out["ax25"] = ax25
    return out


def compose(home=None, conn=None):
    """(path, doc): the config write() would put down."""
    path = config_path(home)
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        existing = {}
    callsign, grid = station_values(conn)
    if conn is None and paths.state_db_path().exists():
        try:
            conn = db.connect_readonly()
        except (sqlite3.Error, OSError, ValueError):
            conn = None
    try:
        port, rig, slot = radio(conn)
    except (sqlite3.Error, OSError, ValueError):
        port, rig, slot = None, None, 0
    return path, build(existing, callsign, grid, settings.load()["password"], port, rig, slot)


def write(home=None, conn=None):
    path, doc = compose(home, conn)
    jsonfile.write_json(str(path), doc)                    # 0600: it holds the password
    return doc


def seed_forms(home=None, share=SHARE):
    """Pat's Standard Forms, from the pinned zip, once (a version stamp)."""
    zips = sorted(share.glob("Standard_Forms_*.zip"))
    if not zips:
        return None
    src = zips[-1]
    dest = forms_dir(home)
    stamp = dest / ".oasis-version"
    if stamp.is_file() and stamp.read_text().strip() == src.name:
        return src.name
    tmp = dest.with_name(dest.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(src) as z:
        z.extractall(tmp)
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)
    stamp.write_text(src.name + "\n")
    return src.name


def main(argv=None, home=None, conn=None):
    if "--print" in (sys.argv[1:] if argv is None else argv):
        path, doc = compose(home, conn)                    # write_json's text, so DIAG compares like with like
        print(json.dumps({"files": {str(path): json.dumps(doc, indent=2) + "\n"}}))
        return 0
    write(home, conn)
    try:
        seed_forms(home)
    except (OSError, zipfile.BadZipFile) as exc:
        print(f"winlink: forms not seeded: {exc}", file=sys.stderr)     # Pat runs without them
    return 0


if __name__ == "__main__":
    sys.exit(main())
