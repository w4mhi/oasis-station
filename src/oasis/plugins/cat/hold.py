"""The Winlink chain's hold on the radio, asked of oasis-cat on loopback:

    python3 -m oasis.plugins.cat.hold on|off SLOT

on (before Direwolf starts): FM-D, DATA MOD = USB; a failure stops the start,
so Direwolf never keys a radio that would send its microphone. off (after it
stops): what the radio was, put back. A radio with no CAT (an HT on a
DigiRig) has nothing to hold. Stdlib only."""
import json
import sqlite3
import sys
import urllib.error
import urllib.request

from oasis.common import db, paths
from oasis.plugins.cat import daemon, tnc


def ask(on, port=daemon.PORT, timeout=5):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/control", method="POST",
                                 data=json.dumps({"op": "winlink", "on": on}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    on = argv[:1] == ["on"]
    slot = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 0
    if no_cat(slot):
        return 0
    out = ask(on, daemon.port(slot))
    if not out.get("ok"):
        print(f"oasis-cat hold {'on' if on else 'off'}: {out.get('error')}", file=sys.stderr)
        return 1 if on else 0                           # off: Direwolf is gone anyway
    return 0


def no_cat(slot):
    try:
        conn = db.connect_readonly() if paths.state_db_path().exists() else None
        dev = tnc.radio_device(conn, slot) if conn is not None else None
    except (sqlite3.Error, OSError, ValueError):
        return False
    return dev is not None and tnc.cat_less(dev)


if __name__ == "__main__":
    sys.exit(main())
