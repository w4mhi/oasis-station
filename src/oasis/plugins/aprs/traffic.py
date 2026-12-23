"""GrayWolf positions via history WAL notifications and message changes via SSE."""
from oasis.common import features
from oasis.plugins.aprs import broadcast
from oasis.plugins.aprs.graywolf_api import GraywolfError
import ctypes
import ctypes.util
import json
import os
import re
import select
import sqlite3
import struct
import threading
import time
from datetime import datetime

DB = "/var/lib/graywolf/graywolf-history.db"
EXPIRE_S = 3600
SETTLE_S = 1.0                  # a burst of WAL writes is one read
RETRY_S = 30
SOURCE = "aprs"
FT_PER_M = 3.28084

IN_MODIFY, IN_CLOSE_WRITE, IN_MOVED_TO, IN_CREATE = 0x2, 0x8, 0x80, 0x100

STATIONS = "SELECT key, last_heard FROM stations"
LATEST = """
SELECT p.id, s.callsign, s.is_object, s.symbol, s.comment, p.timestamp, p.lat, p.lon,
       CASE WHEN p.has_alt THEN p.alt END, p.speed, p.course, p.has_course, p.comment, p.via, p.path
FROM positions p JOIN stations s ON s.key = p.station_key
WHERE p.station_key = ? ORDER BY p.timestamp DESC LIMIT 1
"""
# GrayWolf's decoded weather (one row per station, its latest); an older GrayWolf has no table.
WEATHER = """
SELECT CASE WHEN has_temp THEN temp END, CASE WHEN has_wind_speed THEN wind_speed END,
       CASE WHEN has_wind_dir THEN wind_dir END, CASE WHEN has_wind_gust THEN wind_gust END,
       CASE WHEN has_humidity THEN humidity END, CASE WHEN has_pressure THEN pressure END,
       CASE WHEN has_rain_1h THEN rain_1h END, CASE WHEN has_rain_24h THEN rain_24h END
FROM weather WHERE station_key = ?
"""
WX_FIELDS = ("temp_f", "wind_mph", "wind_dir", "gust_mph", "humidity", "pressure_hpa", "rain_1h_in", "rain_24h_in")


def weather(conn, key):
    """The station's weather in GrayWolf's units (°F, mph, %, hPa, in), or None."""
    try:
        got = conn.execute(WEATHER, (key,)).fetchone()
    except sqlite3.Error:
        return None
    return dict(zip(WX_FIELDS, got)) if got and any(v is not None for v in got) else None


def epoch(value):
    """GrayWolf's timestamp, as epoch seconds: a number, or ISO text."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def text(raw):
    """Replace malformed bytes so one packet cannot stall the feed."""
    return raw.decode("utf-8", "replace")


def hops(raw):
    """GrayWolf's path (a JSON list, "N0DIG-2*" a digipeater that relayed the
    packet), as a list of text, [] heard with none; None when it says nothing
    readable (then the map draws no path rather than a wrong one)."""
    try:
        path = json.loads(raw) if raw else None
    except ValueError:
        return None
    return [str(h) for h in path][:8] if isinstance(path, list) else None


def topic(call):
    return f"traffic.{SOURCE}.{re.sub(r'[^a-z0-9-]', '_', call.lower())}"


def row(r):
    """TRAFFIC's row from one positions row joined to its station."""
    (_id, call, is_object, symbol, s_comment, ts, lat, lon, alt, speed, course, has_course, p_comment, via, path) = r
    if isinstance(symbol, (bytes, bytearray)):
        symbol = symbol.decode("latin-1")
    return {
        "id": call, "source": SOURCE, "via": via if via in ("rf", "is") else "rf", "call": call,
        "type": "object" if is_object else "station", "heard_at": epoch(ts),
        "alt_ft": round(alt * FT_PER_M) if alt else None, "speed_kt": speed if speed else None,
        "course": course if has_course else None, "lat": lat, "lon": lon,
        "comment": p_comment or s_comment or None, "symbol": symbol or None, "path": hops(path),
    }


class Reader:
    """What GrayWolf heard since the last look: the stations whose last_heard
    changed, each one's latest position, published only when that position is
    new (its row or its time). The first look returns every station."""

    def __init__(self):
        self.seen = {}                  # station key -> its last_heard, as GrayWolf wrote it
        self.sent = {}                  # station key -> (position id, its time)

    def read(self, conn):
        rows, seen = [], {}
        for key, last_heard in conn.execute(STATIONS).fetchall():
            seen[key] = last_heard
            if key in self.seen and self.seen[key] == last_heard:
                continue
            r = conn.execute(LATEST, (key,)).fetchone()
            if r is None or self.sent.get(key) == (r[0], r[5]):
                continue                # heard, but no new position (a status, telemetry)
            self.sent[key] = (r[0], r[5])
            rows.append({**row(r), "wx": weather(conn, key)})
        self.seen = seen                # a station GrayWolf dropped is forgotten here too
        self.sent = {k: v for k, v in self.sent.items() if k in seen}
        return rows


class Watch:
    """inotify on a directory, through libc (no dependency). None off Linux."""

    def __init__(self, directory):
        self.fd = None
        try:
            libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
            fd = libc.inotify_init1(os.O_NONBLOCK)
            if fd < 0 or libc.inotify_add_watch(fd, directory.encode(), IN_MODIFY | IN_CLOSE_WRITE
                                                | IN_MOVED_TO | IN_CREATE) < 0:
                return
            self.fd = fd
        except (OSError, AttributeError):
            self.fd = None

    def wait(self, timeout):
        """The names that changed within timeout ([] on a timeout)."""
        if self.fd is None:
            time.sleep(timeout)
            return ["*"]                            # no inotify: look anyway (development machines)
        if not select.select([self.fd], [], [], timeout)[0]:
            return []
        names, data = [], os.read(self.fd, 65536)
        while len(data) >= 16:
            _wd, _mask, _cookie, length = struct.unpack("iIII", data[:16])
            names.append(data[16:16 + length].rstrip(b"\0").decode(errors="replace"))
            data = data[16 + length:]
        return names


class Source:
    """The source the host starts."""

    def __init__(self, publish, db=DB, start=True, clock=time.time):
        self.publish, self.db, self.clock = publish, db, clock
        self.heard = {}                 # call -> (topic, row)
        self.lock = threading.Lock()
        self.message_online = None
        if start:
            threading.Thread(target=self._run, daemon=True, name="aprs-graywolf").start()

            threading.Thread(target=self._messages, daemon=True, name="aprs-messages").start()

    def restate(self):
        if self.message_online is not None:
            self.publish("aprs.messages", {"online": self.message_online})

    def _messages(self):
        while True:
            try:
                if "eoc.aprs" in features.installed_now():
                    api = broadcast.client()
                    if api:
                        for changed in api.message_events():
                            if "eoc.aprs" not in features.installed_now():
                                break
                            if changed:
                                self.message_online = True
                                self.restate()
            except (GraywolfError, OSError, sqlite3.Error):
                pass
            if self.message_online is not False:
                self.message_online = False
                self.restate()
            time.sleep(RETRY_S)

    def republish(self):
        with self.lock:
            current = list(self.heard.values())
        for t, r in current:
            self.publish(t, r)

    def take(self, rows):
        for r in rows:
            if r["heard_at"] is None:
                continue
            t = topic(r["call"])
            with self.lock:
                self.heard[r["call"]] = (t, r)
            self.publish(t, r)

    def expire(self):
        now = self.clock()
        with self.lock:
            gone = [(c, t) for c, (t, r) in self.heard.items() if now - r["heard_at"] > EXPIRE_S]
            for c, _ in gone:
                del self.heard[c]
        for _, t in gone:
            self.publish(t, {"gone": True})

    def _open(self):
        conn = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=5)
        conn.text_factory = text
        return conn

    def _run(self):
        watch = Watch(os.path.dirname(self.db))
        name = os.path.basename(self.db)
        while True:
            try:
                conn = self._open()
                reader = Reader()
                self.take([r for r in reader.read(conn) if r["heard_at"] and self.clock() - r["heard_at"] <= EXPIRE_S])
                while True:
                    changed = watch.wait(60)
                    if any(n in ("*", name, f"{name}-wal") for n in changed):
                        time.sleep(SETTLE_S)
                        self.take(reader.read(conn))
                    self.expire()
            except sqlite3.Error as exc:            # GrayWolf not installed, not started, or mid-rewrite
                print(f"oasis-traffic-sources: aprs: {exc}", flush=True)
            time.sleep(RETRY_S)
