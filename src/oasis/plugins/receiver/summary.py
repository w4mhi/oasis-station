"""MONITOR at a glance (the kiosk's card 4, kiosk spec 4.2): what the dial does,
published on oasis-state every COLUMN_S as receiver.summary, and the signal every
LEVEL_S as receiver.level (both activity: gone with the receiver). Small on
purpose: a kiosk reads these, never the spectrum stream.

  hz, mode, open (the squelch now), sql_db, cols (MAIN's last COLUMNS x COLUMN_S:
  the dial's strongest dB over the noise in each, None where nothing was measured),
  calls (squelch openings held MIN_CALL_S in the last CALLS_S), last_call (epoch s,
  now while open), source ("pluto" | "rtl"), serial, rds (while it decodes: pty, rt,
  from_hz; else None: the kiosk card's RDS line, the maintainer 2026-10-25).
  receiver.level: db (the strongest dB over the noise since the last, None when
  nothing was measured), open.
"""
import threading
import time
from collections import deque

TOPIC = "receiver.summary"
LEVEL_TOPIC = "receiver.level"
LEVEL_S = 0.25            # the kiosk's SIGNAL, 4 a second (the maintainer, 2026-10-24)
COLUMN_S = 4
COLUMNS = 60              # 4 minutes: the kiosk's 60 columns
CALLS_S = 1800            # the foot's last 30 min
MIN_CALL_S = 1.0          # a squelch blip is not a call


class Summary:
    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._cols = deque(maxlen=COLUMNS)
        self._col = None                   # the open column's start, epoch s
        self._peak = None
        self._open_since = None
        self._calls = deque()              # when each call ended (or was counted)
        self._last_call = None
        self._level = None                 # the strongest since level() last read it
        self._open = False

    def feed(self, over_db, is_open):
        """One block: the dial's level over the noise and whether the squelch is open."""
        now = self.clock()
        col = int(now // COLUMN_S) * COLUMN_S
        with self._lock:
            if self._col is None:
                self._col = col
            while self._col < col:                    # close the column, and any the receiver skipped
                self._cols.append(None if self._peak is None else round(self._peak, 1))
                self._peak = None
                self._col += COLUMN_S
            if over_db is not None:
                self._peak = max(self._peak if self._peak is not None else 0.0, float(over_db))
                self._level = max(self._level if self._level is not None else 0.0, float(over_db))
            self._open = bool(is_open)
            if is_open:
                if self._open_since is None:
                    self._open_since = now
                if now - self._open_since >= MIN_CALL_S:
                    self._last_call = now
            elif self._open_since is not None:
                if now - self._open_since >= MIN_CALL_S:
                    self._calls.append(now)
                    self._last_call = now
                self._open_since = None

    def level(self):
        """receiver.level's data: the strongest level since the last read, and the squelch now."""
        with self._lock:
            db, self._level = self._level, None
            return {"db": None if db is None else round(db, 1), "open": self._open}

    def view(self, status):
        """The topic's data, from the engine's status (frequency, mode, squelch, source)."""
        now = self.clock()
        with self._lock:
            while self._calls and self._calls[0] <= now - CALLS_S:
                self._calls.popleft()
            calls = len(self._calls) + (1 if self._open_since is not None and now - self._open_since >= MIN_CALL_S else 0)
            return {"hz": status.get("tuned_hz"), "mode": status.get("mode"), "open": bool(status.get("squelch_open")),
                    "sql_db": status.get("squelch_db"), "cols": list(self._cols), "calls": calls,
                    "last_call": None if self._last_call is None else int(self._last_call),
                    "source": status.get("source"), "serial": status.get("serial"), "rds": rds_of(status.get("rds"))}


def rds_of(rds):
    """The few RDS fields the kiosk's card shows, while the receiver decodes; else None."""
    if not isinstance(rds, dict) or rds.get("state") != "decoding":
        return None
    return {"state": "decoding", **{k: rds.get(k) for k in ("pty", "rt", "from_hz")}}


def publish_forever(summary, engine, stopping, publisher=None, every=LEVEL_S):
    """The level every LEVEL_S, the summary every COLUMN_S; oasis-state down, try again
    later (never blocks the radio)."""
    if publisher is None:
        from oasis.state import client
        publisher = client.Publisher("oasis-receiver")
    per_summary = max(1, round(COLUMN_S / LEVEL_S))
    tick = 0
    while not stopping():
        if not publisher.connected and publisher.due():
            publisher.connect()
        if publisher.connected:
            publisher.send(LEVEL_TOPIC, summary.level())
            if tick % per_summary == 0:                      # the first once connected, then every COLUMN_S
                publisher.send(TOPIC, summary.view(engine.status()))
            tick += 1
        time.sleep(every)
