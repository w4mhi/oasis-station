"""run-portable: OASIS on any computer, straight from its stick.

    run-portable.sh (Linux), run-portable.command (macOS), run-portable.bat (Windows)

The launcher unpacks the stick's Python for this system into a temporary folder,
runs this, and removes the folder when it ends: nothing is left on the computer.
This serves the base with no services (common/portable.py) on 127.0.0.1:8083,
never the network, and opens the browser. What the operator makes here (net
logs, saved forms) is kept on the stick, in portable/; their own files are read
from the stick's user/. Ctrl+C, or closing the window, stops it.
"""
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]          # the release: src/, bundle/, user/
SITE = ROOT / "bundle" / "portable" / "site"         # Flask and waitress, unpacked by the builder
for path in (SITE, ROOT / "src"):
    if path.is_dir() and str(path) not in sys.path:
        sys.path.insert(0, str(path))

HOST = "127.0.0.1"
PORT = 8083
DATA = ROOT / "portable"
USER = ROOT / "user"


def environment(data=DATA, user=USER):
    """The variables the server reads: portable mode, its data, the stick's files."""
    from oasis.common import paths, portable
    env = {portable.ENV: "1", paths.DATA_DIR_ENV: str(data)}
    if Path(user).is_dir():
        env[portable.USER_DIR_ENV] = str(user)
    return env


def prepare(data=DATA):
    """state.db on the stick (made the first time, migrated after), the station's
    defaults, and this computer's ledger: the base and the station's country pack."""
    from oasis import __version__
    from oasis.common import db, features
    Path(data).mkdir(parents=True, exist_ok=True)
    conn = db.connect(Path(data) / "state.db")
    try:
        db.seed_station_defaults(conn)
        db.record_installed(conn, "base", __version__)
        country = str(db.station_settings(conn).get("country") or "").lower()
        if features.manifests().get(country, {}).get("kind") == "country":
            db.record_installed(conn, country, __version__)
            return [country]
        return []
    finally:
        conn.close()


def port_free(host=HOST, port=PORT):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


def main():
    os.environ.update(environment())
    if not port_free():
        print(f"Port {PORT} is in use on this computer (another OASIS?). Close it and run again.")
        return 1
    packs = prepare()
    from waitress import serve

    from oasis.server.app import create_app
    url = f"http://{HOST}:{PORT}/"
    print(f"\n  OASIS portable: {url}"
          f"\n  tools, the handbook, the net logger{', the ' + packs[0].upper() + ' pack' if packs else ''}; no services"
          f"\n  your logs and forms are kept on the stick ({DATA})"
          "\n  Ctrl+C or close this window to stop.\n", flush=True)
    threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    try:
        serve(create_app(), host=HOST, port=PORT, threads=8, ident="OASIS")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
