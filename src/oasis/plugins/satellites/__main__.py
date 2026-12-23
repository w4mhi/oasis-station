"""oasis-satpredict: the station's satellite predictor, HTTP on :8091 (GET
only), read by the satellites page straight from the browser like RADIO's
:8090. The one propagator: layer 2's Doppler and the pass alerts will ask it.

    python3 -m oasis.plugins.satellites          # what the unit runs

  GET /status                 the roster's age and count, the station, the floor
  GET /roster                 the satellites (no elements)
  GET /passes?hours=24        {norad: [pass]} the next passes, every satellite
  GET /positions?seconds=180&step=10
                              {t0, step, sats: {norad: [[lat, lon, alt, az, el, range]]}}
  GET /track/<norad>          one orbit back and one ahead
  GET /sky/<norad>?aos=&los=  the pass on the sky plot

The roster, settings and horizon mask files are reread when they change
(REFRESH, a new floor, a mask built); the station's position from state.db, at most every minute. A day of
passes is kept by a thread, extended every 10 minutes by the 10 minutes it lacks (a whole day only
for new settings), and served from there: a request never waits on a refresh (it took 15 s on .46,
2026-10-25), only on a day for other settings or none yet.
"""
import json
import os
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from oasis.common import db, paths
from oasis.plugins.satellites import horizon, predict, roster, settings

PORT = 8091
BIND = "0.0.0.0"
PASSES_EVERY_S = 600
STATION_EVERY_S = 60
MAX_HOURS = 24               # no page asks more (the maintainer, 2026-10-25: was 48, twice the work)
MARGIN_S = 15 * 60          # computed past MAX_HOURS: a day stays whole until the next refresh
MAX_SECONDS = 300          # positions: at most 5 minutes ahead,
MIN_STEP = 5               # every 5 s or more: 61 points a satellite at most (the page asks 19)


class Sky:
    """The roster, the settings and the station, each reread when it changes,
    and the latest day of passes."""

    def __init__(self, data_dir=None, clock=time.time):
        self.dir = os.fspath(data_dir or paths.data_dir())
        self.clock = clock
        self.lock = threading.Lock()
        self.computing = threading.Lock()     # one day of passes at a time
        self._station_lock = threading.Lock()  # a second asker waits for the read, never sees it half done
        self._roster_mtime = None
        self.doc, self.sats = None, {}
        self._station_at, self._station = 0.0, None
        self.passes, self.passes_key, self.passes_at = {}, None, 0.0
        self.cursors = {}                     # norad -> where its search stopped (predict.extend)
        self._horizon_mtime, self._horizon = None, None

    @property
    def roster_path(self):
        return os.path.join(self.dir, "satellites", "roster.json")

    def roster(self):
        try:
            mtime = os.stat(self.roster_path).st_mtime
        except OSError:
            mtime = None
        with self.lock:
            if mtime != self._roster_mtime:
                self._roster_mtime = mtime
                self.doc = roster.load(self.roster_path) if mtime else None
                self.sats = {}
                for s in (self.doc or {}).get("satellites", []):
                    try:
                        self.sats[s["norad"]] = (s, predict.satrec(s))
                    except (KeyError, ValueError):
                        continue
            return self.doc, self.sats

    def settings(self):
        return settings.load(os.path.join(self.dir, "satellites", settings.FILE))

    def station(self):
        with self._station_lock:
            return self._read_station()

    def _read_station(self):
        now = self.clock()
        if now - self._station_at >= STATION_EVERY_S:
            self._station_at = now
            try:
                conn = db.connect_readonly(os.path.join(self.dir, "state.db"))
                try:
                    values = db.station_settings(conn)
                finally:
                    conn.close()
                lat, lon = float(values["latitude"]), float(values["longitude"])
                self._station = {"lat": lat, "lon": lon, "site": predict.site(lat, lon)}
            except (sqlite3.Error, OSError, KeyError, TypeError, ValueError):
                self._station = None            # no database yet, no position: nothing to predict from
        return self._station

    def horizon(self):
        """The horizon mask for where the station is, reread when it changes;
        None without one, when it was built for another position, or when the
        operator turned it off (MASK on the satellites page)."""
        if not self.settings()["use_mask"]:
            return None
        path = os.path.join(self.dir, "satellites", horizon.FILE)
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            mtime = None
        if mtime != self._horizon_mtime:
            self._horizon_mtime = mtime
            self._horizon = horizon.load(path) if mtime else None
        st = self.station()
        return self._horizon if self._horizon and st and not horizon.moved(self._horizon, st["lat"], st["lon"]) else None

    def day(self, force=False, refresh=False):
        """The passes for the next MAX_HOURS. Computed whole when the roster,
        the floor, the horizon mask or the station changed, whoever asks; when
        PASSES_EVERY_S old, only with refresh (the keeper thread), and then
        only the time it lacks: each search goes on from where it stopped and
        finds what a whole day computed now would (predict.extend). A request
        is served the day it has. One computation at a time: a second caller
        waits for it rather than doing it again."""
        doc, sats = self.roster()
        st, min_el = self.station(), self.settings()["min_elev"]
        if not doc or not st:
            return None
        mask = self.horizon()
        floor = (lambda az: horizon.floor(mask, az, min_el)) if mask else None
        key = (self._roster_mtime, min_el, st["lat"], st["lon"], self._horizon_mtime if mask else None)

        def current():
            return not force and key == self.passes_key and not (refresh and self.clock() - self.passes_at >= PASSES_EVERY_S)
        if current():
            return self.passes
        with self.computing:
            if current():                     # done meanwhile by whoever held the lock
                return self.passes
            now = self.clock()
            end = now + MAX_HOURS * 3600 + MARGIN_S
            same = not force and key == self.passes_key
            out, at = {}, {}
            for norad, (_, sat) in sats.items():
                go_on = same and norad in self.cursors
                found, at[norad] = predict.extend(sat, st["site"], self.cursors[norad] if go_on else predict.cursor(now),
                                                  end, min_el, floor=floor)
                out[norad] = [p for p in (self.passes.get(norad, []) if go_on else []) + found if p["los"] > now]
            with self.lock:
                self.passes, self.passes_key, self.passes_at, self.cursors = out, key, now, at
            return out


class Handler(BaseHTTPRequestHandler):
    server_version = "OASIS-satpredict/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        """Quiet: the page asks every few minutes."""

    def _origin(self):
        """The request's Origin when it is this very host (another port of it), else None."""
        origin = self.headers.get("Origin")
        if not origin:
            return None
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        try:
            other = urlparse(origin).hostname
        except ValueError:
            return None
        return origin if other and host and other == host else None

    def _json(self, obj, code=200):
        body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        origin = self._origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _fail(self, code, status=400):
        self._json({"ok": False, "code": code}, status)

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        sky = self.server.sky
        try:
            if url.path == "/status":
                return self._json(status(sky))
            doc, sats = sky.roster()
            if not doc:
                return self._fail("satellites.no_roster", 503)
            if url.path == "/roster":
                return self._json({"ok": True, "satellites": [public(s) for s, _ in sats.values()]})
            st = sky.station()
            if not st:
                return self._fail("satellites.no_station", 503)
            if url.path == "/passes":
                hours = min(MAX_HOURS, max(1, int(q.get("hours", 24))))
                now = sky.clock()
                end = now + hours * 3600
                day = sky.day() or {}
                return self._json({"ok": True, "min_elev": sky.settings()["min_elev"], "computed_at": sky.passes_at,
                                   "passes": {n: [p for p in ps if p["aos"] < end and p["los"] > now] for n, ps in day.items()}})
            if url.path == "/positions":
                seconds, step = position_window(q.get("seconds", 180), q.get("step", 10))
                t0 = int(sky.clock())
                out = {}
                for norad, (_, sat) in sats.items():
                    points = [predict.state(sat, st["site"], t0 + k) for k in range(0, seconds + 1, step)]
                    if all(points):
                        out[norad] = points
                return self._json({"ok": True, "t0": t0, "step": step, "sats": out})
            m = re.fullmatch(r"/(track|sky)/(\d{1,6})", url.path)
            if m and int(m.group(2)) in sats:
                sat = sats[int(m.group(2))][1]
                if m.group(1) == "track":
                    return self._json({"ok": True, **predict.track(sat, sky.clock())})
                aos, los = int(q["aos"]), int(q["los"])
                if not 0 < los - aos <= 6 * 3600:
                    return self._fail("bad_request")
                return self._json({"ok": True, "path": predict.sky(sat, st["site"], aos, los)})
            return self._fail("not_found", 404)
        except (KeyError, ValueError):
            return self._fail("bad_request")


def position_window(seconds, step):
    """(seconds, step) a /positions request may have: the work bounded whatever
    is asked (the audit, 2026-10-08: 601 points a satellite, several at once,
    held the predictor up)."""
    return min(MAX_SECONDS, max(0, int(seconds))), min(60, max(MIN_STEP, int(step)))


def public(entry):
    """A roster entry as the page reads it: everything but the elements, and
    their epoch."""
    out = {k: v for k, v in entry.items() if k not in ("l1", "l2")}
    out["epoch"] = roster.epoch(entry["l1"])
    return out


def status(sky):
    doc, sats = sky.roster()
    st = sky.station()
    newest = roster.newest_epoch(doc) if doc else None
    return {"ok": True, "present": bool(doc), "built_at": (doc or {}).get("built_at"), "count": len(sats),
            "tle_age_days": None if newest is None else round((sky.clock() - newest) / 86400.0, 2),
            "station": None if not st else {"lat": st["lat"], "lon": st["lon"]},
            "min_elev": sky.settings()["min_elev"], "horizon": sky.horizon() is not None}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, sky, addr=(BIND, PORT)):
        super().__init__(addr, Handler)
        self.sky = sky


def _keep_fresh(sky, stop):
    while not stop.wait(5.0):
        try:
            sky.day(refresh=True)
        except Exception as exc:          # a bad roster entry must not end the predictor
            print(f"oasis-satpredict: passes: {exc}", file=sys.stderr, flush=True)
            stop.wait(PASSES_EVERY_S)


def main():
    sky = Sky()
    stop = threading.Event()
    threading.Thread(target=_keep_fresh, args=(sky, stop), name="passes", daemon=True).start()
    srv = Server(sky)
    print(f"oasis-satpredict: listening on {BIND}:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
