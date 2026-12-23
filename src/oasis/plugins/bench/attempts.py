"""What direwolf tried to decode: each DCD from on to off, decoded or not, and why.

direwolf says nothing about a frame whose checksum failed; the why is read here
from the evidence: how long DCD held, and the tones over the hiss (snr.py) of
each block over the frame. Pure: the runner feeds lines with the time they were
read, and the pump's blocks as (level, snr).
"""
import collections
import statistics

KEEP = 30
NOISE_MS = 120       # the shortest AX.25 frame at 1200 baud is longer: shorter is noise that looked like flags
CLIP = 99            # our level 0-100; 100 is full scale, the tones flattened
MARGINAL = 2         # a frame this few of direwolf's 9 decoders got barely made it
LOW_SNR = 6.0        # dB; starting values from .46's 144.390 (2026-10-15): no signal ~0, every frame ~9
CLEAN = 12.0
CHANGE = 6.0         # dB between the frame's first and last third: it faded, or something jumped in


class Attempts:
    def __init__(self, blocks):
        self._blocks = blocks          # (t0, t1) -> [(level, snr)] of the blocks written then
        self._n = 0
        self.reset()

    def reset(self):
        self._open = None
        self._done = collections.deque(maxlen=KEEP)
        self._summary = collections.Counter()

    @property
    def open_id(self):
        return self._open["id"] if self._open else None

    def feed(self, t, ev):
        """Folds one parsed line in; returns the attempt it closed, else None."""
        kind = type(ev).__name__
        if kind == "Dcd":
            if ev.on and self._open is None:
                self._n += 1
                self._open = {"id": self._n, "at": t, "packets": 0, "src": None, "path": None,
                              "dw": None, "tones": None, "decoders": None, "of": None}
            elif not ev.on and self._open is not None:
                return self._close(t)
        elif self._open is not None and kind == "Level":
            self._open.update(dw=ev.level, tones=[ev.lo, ev.hi], decoders=ev.decoders, of=ev.of)
        elif self._open is not None and kind == "Packet":
            self._open["packets"] += 1
            if self._open["src"] is None:
                self._open.update(src=ev.src, path=ev.path)
        return None

    def _close(self, t):
        a, self._open = self._open, None
        ms = round((t - a["at"]) * 1000)
        blocks = self._blocks(a["at"], t)
        snrs = [s for _, s in blocks if s is not None]
        why, vars_ = _why(ms, [lv for lv, _ in blocks], snrs, a)
        entry = {**a, "ms": ms, "result": "decoded" if a["packets"] else "failed", "why": why, "vars": vars_,
                 "level": max((lv for lv, _ in blocks), default=None),
                 "snr": round(statistics.median(snrs), 1) if snrs else None}
        self._done.appendleft(entry)
        self._summary[why] += 1
        return dict(entry)

    def list(self):
        return [dict(e) for e in self._done]

    def summary(self):
        return dict(self._summary)


def _why(ms, levels, snrs, a):
    """(text key, its values). Keys spelled out for test_texts."""
    if a["packets"]:
        if a["decoders"] is not None and a["decoders"] <= MARGINAL:
            return "bench.why.marginal", {"n": a["decoders"], "of": a["of"]}
        return "bench.why.decoded", {"n": a["decoders"], "of": a["of"]}
    if ms < NOISE_MS:
        return "bench.why.noise", {"ms": ms}
    if levels and max(levels) >= CLIP:
        return "bench.why.clipped", {"level": max(levels)}
    if not snrs:
        return "bench.why.unread", {}
    # The edge blocks hold the quiet before and after the frame: left out of the change.
    inner = snrs[1:-1] if len(snrs) >= 5 else snrs
    if len(inner) >= 3:
        n = len(inner) // 3
        start, end = statistics.mean(inner[:n]), statistics.mean(inner[-n:])
        if start - end >= CHANGE:
            return "bench.why.faded", {"start": round(start), "end": round(end)}
        if end - start >= CHANGE:
            return "bench.why.jumped", {"start": round(start), "end": round(end)}
    snr = round(statistics.median(snrs), 1)
    if snr < LOW_SNR:
        return "bench.why.low_snr", {"snr": snr}
    if snr < CLEAN:
        return "bench.why.noisy", {"snr": snr}
    return "bench.why.clean_failed", {"snr": snr}
