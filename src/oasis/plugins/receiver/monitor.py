"""RADIO's MONITOR, on the Pi: every memory inside the window, its level over
the noise now, and its last HISTORY_S a second at a time. Fed every block from
the engine's spectrum (engine.on_spectrum); the daemon streams it (/monitor).
One measure for every screen: the panel draws, it never measures.

A second counts for a channel when it stood over the squelch for at least half
of that second's blocks (a 50 ms spike is not someone talking), at the
strongest level it reached; the browser groups seconds into its slots (3, 6 or
9 s) and lights a slot holding at least one. Never below MIN_OVER_DB: with the
squelch open (0 %) the noise would light every channel.
"""
import threading
import time
from collections import deque

from oasis.plugins.radio import levels

HISTORY_S = 180            # 20 lamps of 9 s, the longest slot
MIN_OVER_DB = 3.0          # one frame of noise wanders a dB or two over the floor


def channels_from(banks):
    """[(hz, bw_hz)] of every memory in both banks, each frequency once."""
    out, seen = [], set()
    for bank in ("stored", "presets"):
        for m in (banks or {}).get(bank) or []:
            hz = int(m.get("f") or 0)
            if hz and hz not in seen:
                seen.add(hz)
                out.append((hz, levels.BANDWIDTH.get(str(m.get("mode") or "NFM"), levels.BANDWIDTH["NFM"])))
    return out


class Monitor:
    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._channels = []
        self._now = {}                     # hz -> dB over the noise, the latest block
        self._acc = {}                     # hz -> [blocks, blocks over the squelch, strongest]
        self._sec = None
        self._history = deque()            # (sec, {hz: dB}) of the seconds closed

    def set_channels(self, channels):
        with self._lock:
            self._channels = list(channels)

    def feed(self, spectrum_db, center_hz, span_hz, sql_db, fm=()):
        """One block. sql_db: the squelch in dB over the noise."""
        gate = max(MIN_OVER_DB, float(sql_db or 0.0))
        sec = int(self.clock())
        floors, now = {}, {}
        with self._lock:
            if self._sec is None:
                self._sec = sec
            if sec != self._sec:
                self._close()
                self._sec = sec
            measured = {}

            def measure(hz, bw, key):
                if (hz, bw) not in measured:
                    ch = levels.channel_db(spectrum_db, center_hz, span_hz, hz, bw)
                    if ch is None:
                        return
                    if bw not in floors:
                        bins = levels.bins_for(bw, span_hz, len(spectrum_db))
                        floors[bw] = levels.floor_db(spectrum_db, bins)
                    measured[hz, bw] = levels.over(ch, floors[bw])
                db = measured[hz, bw]
                now[key] = db
                a = self._acc.setdefault(key, [0, 0, 0.0])
                a[0] += 1
                if db >= gate:
                    a[1] += 1
                    a[2] = max(a[2], db)
            for hz, bw in self._channels:
                measure(hz, bw, hz)
            # EOC can have both FM modes on one frequency. Keep MONITOR's keys intact.
            for hz, mode in fm:
                measure(hz, levels.BANDWIDTH[mode], f"{hz}{mode}")
            self._now = now

    def _close(self):
        on = {hz: round(a[2], 1) for hz, a in self._acc.items() if a[0] and a[1] * 2 >= a[0]}
        self._history.append((self._sec, on))
        self._acc = {}
        while self._history and self._history[0][0] <= self._sec - HISTORY_S:
            self._history.popleft()

    def levels(self, fm=False):
        """{hz: dB over the noise} now, the channels inside the window."""
        with self._lock:
            return {hz: round(db, 1) for hz, db in self._now.items() if isinstance(hz, str) == fm}

    def seconds(self, since=None, fm=False):
        """[[sec, {hz: dB}]] of the seconds closed after `since` (all of them with None)."""
        with self._lock:
            return [[s, {k: v for k, v in on.items() if isinstance(k, str) == fm}]
                    for s, on in self._history if since is None or s > since]
