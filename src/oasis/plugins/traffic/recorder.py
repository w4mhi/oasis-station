"""The traffic recorder: what was heard, kept for RETAIN_H, so TRAFFIC is a
record of the air, not a live view that forgets (decided 2026-10-02: one row
per station, updated as it is heard, kept when it goes out of range; click it
for every record from detection to disappearance).

Run in oasis-traffic-sources, which hands it every station as a source
publishes it (record()): the bus stores nothing, and a slow disk never slows
it. Its own file, data/traffic.db: the air's content apart from the station's
control (state.db).

Every row carries `records`, how many records its station has: stamped as it
is published, so TRAFFIC's count moves with the station and is the number a
click shows. Counted from traffic.db at start and again after each prune.

  heard   one row per station (traffic.<source>.<id> without "traffic."):
          first and last heard, and its latest row as TRAFFIC draws it
  track   a record whenever something meaningful changed: moved MOVE_M,
          altitude, speed or course changed, heard another way (via: the
          same beacon from the internet, then on the air), or KEEP_S passed;
          never a copy of an unchanged repeat

Written in batches (every FLUSH_S, or after FLUSH_N changes) in one
transaction: a busy sky is a few writes a minute, never one per message,
which matters on a Pi's SD card. Pruned every PRUNE_S to RETAIN_H.
"""
import json
import math
import sqlite3
import threading
import time
from pathlib import Path

from oasis.common import paths

RETAIN_H = 72
FLUSH_S = 30
FLUSH_N = 500
PRUNE_S = 3600
MOVE_M = 50
KEEP_S = 60
ALT_FT = 100
SPEED_KT = 5
COURSE_DEG = 5
DB_NAME = "traffic.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS heard (
    id          TEXT PRIMARY KEY,
    source      TEXT NOT NULL,
    call        TEXT,
    type        TEXT,
    first_heard REAL NOT NULL,
    last_heard  REAL NOT NULL,
    data        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS heard_last ON heard (last_heard);
CREATE TABLE IF NOT EXISTS track (
    id       TEXT NOT NULL,
    t        REAL NOT NULL,
    lat      REAL,
    lon      REAL,
    alt_ft   REAL,
    speed_kt REAL,
    course   REAL,
    data     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS track_id_t ON track (id, t);
CREATE INDEX IF NOT EXISTS track_t ON track (t);
"""


# Topics that are not stations heard: the operator's placed alerts and cleared hazards.
NOT_HEARD = ("traffic.alerts.",)


def db_path():
    return paths.data_dir() / DB_NAME


def connect(path=None):
    conn = sqlite3.connect(str(path or db_path()), timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def connect_readonly(path=None):
    """For oasis-web: None when nothing was ever recorded."""
    path = Path(path or db_path())
    if not path.exists():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)


def _metres(a, b):
    if None in (a.get("lat"), a.get("lon"), b.get("lat"), b.get("lon")):
        return 0.0
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    dla, dlo = la2 - la1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def _differs(a, b, key, by):
    x, y = a.get(key), b.get(key)
    if x is None or y is None:
        return (x is None) != (y is None)
    return abs(x - y) >= by


def meaningful(last, row, now):
    """Whether row is a new record after last (the station's previous record)."""
    if last is None:
        return True
    if now - last["_t"] >= KEEP_S:
        return True
    if row.get("via") != last.get("via"):
        return True                     # the list shows the new way: the records must too
    if _metres(last, row) >= MOVE_M:
        return True
    return (_differs(last, row, "alt_ft", ALT_FT) or _differs(last, row, "speed_kt", SPEED_KT)
            or _differs(last, row, "course", COURSE_DEG))


class Recorder:
    """Takes the bus's events, writes them in batches."""

    def __init__(self, path=None, clock=time.time, start=True):
        self.path = path
        self.clock = clock
        self.lock = threading.Lock()
        self.heard = {}                 # id -> (row, first heard in this batch, last heard) waiting to be written
        self.track = []                 # records waiting to be written
        self.last = {}                  # id -> the last record kept (for meaningful())
        self.counts = {}                # id -> its records, written and waiting
        self.next_prune = 0
        if start:
            self._recount()
            threading.Thread(target=self._run, daemon=True, name="traffic-recorder").start()

    def record(self, topic, data):
        """Keep a station as it is published; returns the row to publish, with
        its record count."""
        if not topic.startswith("traffic.") or not isinstance(data, dict) or data.get("gone"):
            return data                 # gone is not forgotten: the row stays, its last heard says when
        if topic.startswith(NOT_HEARD):
            return data                 # an operator's alert is not a station heard (alerts.py)
        sid = topic[len("traffic."):]
        now = data.get("heard_at") or self.clock()
        with self.lock:
            first = self.heard[sid][1] if sid in self.heard else now
            if meaningful(self.last.get(sid), data, now):
                self.last[sid] = dict(data, _t=now)
                self.track.append((sid, now, data))
                self.counts[sid] = self.counts.get(sid, 0) + 1
            data = dict(data, records=self.counts.get(sid, 0))
            self.heard[sid] = (data, first, now)
            due = len(self.heard) + len(self.track) >= FLUSH_N
        if due:
            self.flush()
        return data

    def _recount(self, conn=None):
        """The counts again: traffic.db's, plus the records waiting to be
        written, set under the lock so none kept meanwhile is lost."""
        own = conn is None
        try:
            conn = conn or connect(self.path)
            rows = dict(conn.execute("SELECT id, COUNT(*) FROM track GROUP BY id"))
        except sqlite3.Error:
            return                      # kept as they are; the next prune counts again
        finally:
            if own and conn is not None:
                conn.close()
        with self.lock:
            for sid, _, _ in self.track:
                rows[sid] = rows.get(sid, 0) + 1
            self.counts = rows

    def flush(self):
        with self.lock:
            heard, track = self.heard, self.track
            self.heard, self.track = {}, []
        if not heard and not track:
            return
        try:
            self._write(heard, track)
        except sqlite3.Error:
            with self.lock:                 # kept for the next try, newer values first
                self.heard = {**heard, **{k: (v[0], heard[k][1] if k in heard else v[1], v[2])
                                           for k, v in self.heard.items()}}
                self.track = track + self.track
            raise

    def _write(self, heard, track):
        conn = connect(self.path)
        try:
            with conn:
                for sid, (row, first, at) in heard.items():
                    conn.execute(
                        "INSERT INTO heard (id, source, call, type, first_heard, last_heard, data) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET call = excluded.call, "
                        "type = excluded.type, last_heard = excluded.last_heard, data = excluded.data",
                        (sid, row.get("source") or sid.split(".")[0], row.get("call"), row.get("type"), first, at,
                         json.dumps(row)))
                conn.executemany(
                    "INSERT INTO track (id, t, lat, lon, alt_ft, speed_kt, course, data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [(sid, t, r.get("lat"), r.get("lon"), r.get("alt_ft"), r.get("speed_kt"), r.get("course"),
                      json.dumps(r)) for sid, t, r in track])
            now = self.clock()
            if now >= self.next_prune:
                self.prune(conn, now)
                self.next_prune = now + PRUNE_S
        finally:
            conn.close()

    def prune(self, conn, now):
        edge = now - RETAIN_H * 3600
        with conn:
            conn.execute("DELETE FROM heard WHERE last_heard < ?", (edge,))
            conn.execute("DELETE FROM track WHERE t < ?", (edge,))
        with self.lock:
            self.last = {k: v for k, v in self.last.items() if v["_t"] >= edge}
        self._recount(conn)

    def _run(self):
        while True:
            time.sleep(FLUSH_S)
            try:
                self.flush()
            except Exception as exc:              # a failed write is retried next time, never fatal
                print(f"oasis-traffic-sources: recorder: {exc!r}", flush=True)


def heard_since(conn, since, kind=None):
    """[row + first_heard, last_heard] for every station heard since `since`
    (of one type: WEATHER asks for "alert")."""
    out = []
    sql = "SELECT id, first_heard, last_heard, data FROM heard WHERE last_heard >= ?"
    args = [since]
    if kind:
        sql, args = sql + " AND type = ?", args + [kind]
    for sid, first, last, data in conn.execute(sql + " ORDER BY last_heard DESC", args):
        row = json.loads(data)
        row.update(key=sid, first_heard=first, last_heard=last)
        out.append(row)
    return out


def records(conn, sid, limit=5000):
    """Newest records of one station, oldest first."""
    return [dict(json.loads(data), t=t) for t, data in conn.execute(
        "SELECT t, data FROM track WHERE id = ? ORDER BY t DESC, rowid DESC LIMIT ?", (sid, limit))][::-1]
