"""SIGINT's ACTIVITY, on the Pi: whoever transmits anywhere in the window, in the
memories or not. Fed every block from the engine's spectrum beside MONITOR, on
MONITOR's measure (levels.py: a channel-wide mean against the window's floor).

- A block's signals are the runs of the window that stand over the gate, each at
  its power centroid; a run is matched to a signal already followed within
  MATCH_HZ, else it starts a new one.
- A second counts for a signal as MONITOR's does: over the gate in at least half
  of that second's blocks. A transmission is a run of such seconds; a gap of
  GAP_S or more ends it.
- NEW: off the memories, first heard under NEW_S ago, and still on its first
  transmission; a second one ends it (a beacon is NEW once, never again). Never
  a steady carrier, nor a line the operator kept or ignored.
- STEADY: on air for most of the last STEADY_WINDOW_S (a carrier, a spur, a
  broadcast), so it never reads as someone talking.
- FAINT: never held HOLD_S in one transmission nor reached REAL_DB, noise most
  likely; listed apart, never NEW. A faint one within a channel of a real one is
  that station's wandering skirt and is not listed at all.
- KEPT and IGNORED are the operator's (SCAN's ring and ×): never forgotten, nor by
  CLEAR, listed even when not heard since the start; a signal near one is that one.
- The radio's own DC leak and the window's edges are never signals, nor a run
  wider than MAX_BW_HZ at 6 dB under its peak (a hump of interference, a burst
  across the window), nor a wide and weak one (WIDE_HZ, WEAK_DB); a strong
  station's skirts stay under it.
- Narrow channels only: a broadcast station (WFM) is 200 kHz of moving
  programme, which this measure splits into pieces; the daemon feeds none.
"""
import threading
import time
from collections import deque

import numpy as np

from oasis.plugins.radio import levels

SLOT_HZ = 12_500             # the measure's width: one narrow FM channel
SNAP_HZ = 1_250              # a centre lands on 6.25, 12.5 and 25 kHz plans alike
MATCH_HZ = 6_250             # a run within this of a followed signal is that signal (a weak one's centre wanders)
DC_GUARD_HZ = 30_000         # the LO leak's skirt: 38 dB 20 kHz off the LO on .46
MAX_BW_HZ = 35_000           # wider at 6 dB under its peak, on the measure: not a channel (a 12.5 kHz one reads ~19)
WIDE_HZ = 25_000             # wider than this and under WEAK_DB: a hump, never a station
WEAK_DB = 12.0
EDGE = 0.05                  # each edge's share of the window, on the filter's skirt
MIN_OVER_DB = 6.0            # over MONITOR's 3: a whole window's peaks of noise reach 4-7 dB (.46, 2026-10-18)
GAP_S = 3                    # a pause this long ends a transmission
KEEP_S = 3600                # a signal unheard this long is forgotten
NEVER_S = 10                 # a run that never held a second (a spike) is dropped this soon
MAX_SIGNALS = 200            # the oldest unheard go first
STEADY_WINDOW_S = 600
NEW_S = 300                  # TRAFFIC's HEARD NOW
HOLD_S = 2                   # a transmission this long, or REAL_DB once, is a station, not noise
REAL_DB = 10.0
STEADY_SHARE = 0.9


def runs(spectrum_db, center_hz, span_hz, gate_db):
    """[(hz, bw_hz, over_db)] of the window's runs over the gate in this block."""
    spec = np.asarray(spectrum_db, dtype=np.float64)
    n = spec.size
    k = levels.bins_for(SLOT_HZ, span_hz, n)
    p = np.power(10.0, spec / 10.0)
    mean = np.convolve(p, np.ones(k) / k, mode="same")      # each bin as a channel's centre
    floor = levels.floor_db(spec, k)
    over = 10.0 * np.log10(mean + 1e-30) - floor
    bin_hz = span_hz / n
    hz = center_hz - span_hz / 2 + np.arange(n) * bin_hz
    usable = (np.abs(hz - center_hz) > DC_GUARD_HZ)
    edge = int(n * EDGE)
    usable[:edge] = False
    usable[n - edge:] = False
    hot = usable & (over >= gate_db)
    out = []
    i = 0
    while i < n:
        if not hot[i]:
            i += 1
            continue
        j = i
        while j < n and hot[j]:
            j += 1
        top = float(over[i:j].max())
        body = np.count_nonzero(over[i:j] >= max(gate_db, top - 6.0))
        width = body * bin_hz                                        # on the measure: a channel plus SLOT_HZ's smoothing
        if width <= MAX_BW_HZ and not (width > WIDE_HZ and top < WEAK_DB):
            w = p[i:j]
            centre = float((hz[i:j] * w).sum() / w.sum())
            out.append((int(round(centre / SNAP_HZ) * SNAP_HZ), int(round(width)), top))
        i = j
    return out


class Activity:
    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._known = []                   # the memories' frequencies
        self._signals = {}                 # hz -> signal record (dict)
        self._sec = None
        self._acc = {}                     # hz -> [blocks over, strongest]; with _blocks this second
        self._blocks = 0
        self._chosen = {}                  # hz -> "kept" | "ignored": the operator's, from SCAN

    def clear(self):
        """Forget every signal but the kept and the ignored (SCAN's CLEAR): the window moved, or the list is old news."""
        with self._lock:
            self._signals = {k: s for k, s in self._signals.items() if self._choice(k)}
            self._acc.clear()
            self._blocks = 0

    def set_choices(self, kept, ignored):
        """The operator's lines: each followed from now on, at its own frequency, heard or not."""
        with self._lock:
            self._chosen = {**{int(h): "ignored" for h in ignored}, **{int(h): "kept" for h in kept}}
            sec = int(self.clock())
            for hz in self._chosen:
                if self._match(hz) is None:
                    self._signals[hz] = self._record(hz, 0, sec)

    def _choice(self, hz):
        best, gap = None, MATCH_HZ + 1
        for c, what in self._chosen.items():
            if abs(c - hz) < gap:
                best, gap = what, abs(c - hz)
        return best

    @staticmethod
    def _record(hz, bw, sec):
        return {"hz": hz, "bw_hz": bw, "first": sec, "last": None, "on_s": 0, "tx": 0, "held_s": 0, "_run": 0,
                "peak_db": 0.0, "last_db": 0.0, "_tx_end": None, "_on": deque()}

    def set_known(self, hzs):
        with self._lock:
            self._known = sorted(int(h) for h in hzs)

    def feed(self, spectrum_db, center_hz, span_hz, sql_db):
        gate = max(MIN_OVER_DB, float(sql_db or 0.0))
        found = runs(spectrum_db, center_hz, span_hz, gate)
        sec = int(self.clock())
        with self._lock:
            if self._sec is None:
                self._sec = sec
            if sec != self._sec:
                self._close(self._sec)
                self._sec = sec
            self._blocks += 1
            for hz, bw, db in found:
                key = self._match(hz)
                if key is None:
                    key = hz
                    self._signals[key] = self._record(hz, bw, sec)
                s = self._signals[key]
                s["bw_hz"] = max(s["bw_hz"], bw)
                a = self._acc.setdefault(key, [0, 0.0])
                a[0] += 1
                a[1] = max(a[1], db)

    def _match(self, hz):
        best, gap = None, MATCH_HZ + 1
        for key in self._signals:
            d = abs(key - hz)
            if d < gap:
                best, gap = key, d
        return best if gap <= MATCH_HZ else None

    def _close(self, sec):
        blocks, acc = self._blocks, self._acc
        self._blocks, self._acc = 0, {}
        for key, (over, strongest) in acc.items():
            if not blocks or over * 2 < blocks:
                continue
            s = self._signals.get(key)
            if s is None:
                continue
            if s["last"] is None or sec - s["last"] >= GAP_S:
                s["tx"] += 1
                s["_run"] = 0
            s["_run"] += 1
            s["held_s"] = max(s["held_s"], s["_run"])
            s["last"] = sec
            s["on_s"] += 1
            s["last_db"] = round(strongest, 1)
            s["peak_db"] = max(s["peak_db"], round(strongest, 1))
            s["_on"].append(sec)
        for key in [k for k, s in self._signals.items()
                    if not self._choice(k) and ((s["last"] is None and s["first"] <= sec - NEVER_S)
                                                or (s["last"] is not None and s["last"] <= sec - KEEP_S))]:
            del self._signals[key]
        for s in self._signals.values():
            on = s["_on"]
            while on and on[0] <= sec - STEADY_WINDOW_S:
                on.popleft()
        if len(self._signals) > MAX_SIGNALS:
            by_age = sorted((k for k in self._signals if not self._choice(k)),
                            key=lambda k: (self._signals[k]["last"] is not None,
                                           self._signals[k]["last"] or self._signals[k]["first"]))
            for key in by_age[:len(self._signals) - MAX_SIGNALS]:
                del self._signals[key]

    def list(self):
        """Every signal heard (a second at least) and every kept or ignored one: those first, then
        the stations newest first, then the faint. What /activity serves."""
        now = int(self.clock())
        with self._lock:
            out = []
            for s in self._signals.values():
                choice = self._choice(s["hz"])
                if s["last"] is None and not choice:
                    continue
                faint = self._faint(s)
                if faint and not choice and any(abs(o["hz"] - s["hz"]) < SLOT_HZ and not self._faint(o)
                                 for o in self._signals.values() if o is not s and o["last"] is not None):
                    continue
                seen = min(STEADY_WINDOW_S, max(1, now - s["first"]))
                known = any(abs(k - s["hz"]) <= MATCH_HZ for k in self._known)
                steady = seen >= 60 and len(s["_on"]) >= STEADY_SHARE * seen
                out.append({
                    "hz": s["hz"], "bw_hz": s["bw_hz"], "first": s["first"], "last": s["last"],
                    "ago_s": None if s["last"] is None else max(0, now - s["last"]),   # the browser's clock may not be the Pi's
                    "on_s": s["on_s"], "tx": s["tx"], "peak_db": s["peak_db"], "last_db": s["last_db"],
                    "known": known,
                    "new": not (known or faint or steady or choice) and s["tx"] == 1 and now - s["first"] < NEW_S,
                    "faint": faint,
                    "kept": choice == "kept", "ignored": choice == "ignored",
                    "on_air": s["last"] is not None and now - s["last"] < GAP_S,
                    "steady": steady,
                })
            out.sort(key=lambda r: (not (r["kept"] or r["ignored"]), r["faint"], -(r["last"] or 0)))   # the stream's first rows
            return out

    @staticmethod
    def _faint(s):
        return s["held_s"] < HOLD_S and s["peak_db"] < REAL_DB
