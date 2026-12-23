"""Where SCRIBE cuts a transmission into pieces for Whistle (a net's report runs
2-3 min; Whistle hears 30 s at most; the operator reads each piece within 10 s).

MONITOR's squelch bounds a transmission. From SOFT_S on, a piece ends at the first
pause (the last PAUSE_S quieter than a quarter of the piece's speech); nobody
pausing, it ends at HARD_S and the next piece hears the last OVERLAP_S again (the
words wholly in it are dropped from that piece: they were the last one's). Every
piece is written into the same line.

A repeater's courtesy tone also ends a line, its squelch still open: stations that
key before the repeater drops make one transmission of many overs. The tone is any
short pure one between steady carrier; the next line opens once anything else has
gone on CALM_S, so the repeater's own tail burst opens none.

Pure: audio in (0.1 s blocks of float32 at the receiver's rate), actions out.
"""
from dataclasses import dataclass

import numpy as np

HANG_S, PREROLL_S, MIN_S = 0.6, 0.4, 0.5
SOFT_S, HARD_S, PAUSE_S, OVERLAP_S = 7.0, 10.0, 0.3, 1.0
BLOCK_S = 0.1
PURE, TONE_PURE, TONE_EDGE, TONE_HZ, TONE_MAX = 0.4, 0.6, 0.3, (700, 3000), 4
GAP_S, STEADY, CALM_S, KEEP_S = 0.5, 0.2, 1.0, 0.3


@dataclass
class Piece:
    pcm: np.ndarray             # float32 at the receiver's rate
    rate: int
    tx: int                     # the transmission, numbered from 1 since the daemon started
    part: int                   # its piece, from 1
    total_s: float              # the transmission's length so far, overlaps counted once
    more: bool                  # it goes on
    cut: bool                   # cut with no pause (HARD_S)
    skip_s: float               # the start heard again after a hard cut


def level(block):
    return float(np.sqrt(np.mean(block * block))) if len(block) else 0.0


def pure(block, rate):
    """(purity, pitch): how much of 200-3500 Hz lies within 20 Hz of its strongest
    pitch (1.0: one tone), and that pitch."""
    if len(block) < rate // 50:
        return 0.0, 0.0
    s = np.abs(np.fft.rfft(block * np.hanning(len(block)))) ** 2
    f = np.fft.rfftfreq(len(block), 1 / rate)
    band = (f >= 200) & (f <= 3500)
    total = float(s[band].sum())
    if total <= 0:
        return 0.0, 0.0
    peak = float(f[band][int(np.argmax(s[band]))])
    return float(s[band & (np.abs(f - peak) <= 20)].sum()) / total, peak


def toned(heard):
    """heard: the over's last blocks as (level, purity, pitch). A courtesy tone just
    ended: steady carrier GAP_S, at most TONE_MAX tone blocks (one TONE_PURE, its
    pitch in TONE_HZ: a vowel after a pause is pure too, but lower), carrier again.
    Returns (the carrier's level, the blocks from the carrier's start), or None."""
    gap_n = int(round(GAP_S / BLOCK_S))
    if len(heard) < gap_n + 2:
        return None
    gap = float(np.median([lv for lv, _, _ in heard[-gap_n - TONE_MAX - 1:]]))
    carrier = lambda b: abs(b[0] - gap) <= STEADY * gap and b[1] < PURE   # noqa: E731
    if not carrier(heard[-1]):
        return None
    k = len(heard) - 2
    while k >= 0 and not carrier(heard[k]) and len(heard) - 2 - k < TONE_MAX:
        k -= 1
    zone = heard[k + 1:-1]
    if not zone or not any(p >= TONE_PURE and TONE_HZ[0] <= hz <= TONE_HZ[1] for _, p, hz in zone) \
            or min(p for _, p, _ in zone) < TONE_EDGE:
        return None
    q = k
    while q >= 0 and carrier(heard[q]):
        q -= 1
    if k - q < gap_n:
        return None
    return gap, len(heard) - 1 - q


def paused(levels):
    """The last PAUSE_S quieter than a quarter of the piece's speech (its loud half)."""
    n = int(round(PAUSE_S / BLOCK_S))
    if len(levels) < 3 * n:
        return False
    loud = float(np.median(sorted(levels)[len(levels) // 2:]))
    return loud > 0 and max(levels[-n:]) < 0.25 * loud


class Cutter:
    """feed() one block with the squelch's word on it: ("open", tx) when a
    transmission starts, then its pieces; a closed squelch ends it once it has
    been shut HANG_S (the receiver's own hang, so a breath never splits a line),
    and so does a repeater's courtesy tone (toned)."""

    def __init__(self, rate):
        self.rate = rate
        self.pre = np.zeros(0, np.float32)
        self.buf = None
        self.tx = 0
        self.part = 0
        self.done_s = 0.0
        self.skip_s = 0.0
        self.levels = []
        self.heard = []             # the over's last blocks (level, purity, pitch, length), across its pieces
        self.waiting = None         # after a tone: {gap, pending}, the squelch still open

    def _piece(self, more, cut):
        self.part += 1
        self.done_s += len(self.buf) / self.rate - self.skip_s
        return Piece(self.buf, self.rate, self.tx, self.part, round(self.done_s, 1), more, cut, self.skip_s)

    def _open(self, audio, levels):
        self.tx += 1
        self.part, self.done_s, self.skip_s = 0, 0.0, 0.0
        self.buf, self.levels, self.heard = audio, list(levels), []
        return ("open", self.tx)

    def end(self):
        """Listening stopped (STOP, DMR, the receiver gone): the transmission being
        heard ends here, its last piece what is left (maybe nothing), or None."""
        self.waiting = None
        if self.buf is None:
            return None
        piece = self._piece(False, False)
        self.buf = None
        return piece

    def _wait(self, block, is_open, lv):
        """After a tone: the next over opens once anything but the steady carrier
        has gone on CALM_S (a quiet station is barely louder than the hiss)."""
        w = self.waiting
        if not is_open:
            self.waiting = None
            return []
        if w["pending"] is None and abs(lv - w["gap"]) > STEADY * w["gap"]:
            w["pending"] = []
        if w["pending"] is None:
            self.pre = np.concatenate([self.pre, block])[-int(PREROLL_S * self.rate):]
            return []
        w["pending"].append(block)
        if len(w["pending"]) * BLOCK_S < CALM_S:
            return []
        self.waiting = None
        return [self._open(np.concatenate([self.pre, *w["pending"]]), [level(b) for b in w["pending"]])]

    def feed(self, block, is_open, closed_s=0.0):
        """closed_s: how long the squelch has been shut (0 while open)."""
        out = []
        lv = level(block)
        if self.waiting is not None:
            return self._wait(block, is_open, lv)
        if self.buf is not None and not is_open and closed_s >= HANG_S:
            out.append(("piece", self._piece(False, False)))
            self.buf = None
        if is_open or (self.buf is not None and closed_s < HANG_S):
            if self.buf is None:
                out.append(self._open(self.pre.copy(), []))
            self.buf = np.concatenate([self.buf, block])
            self.levels.append(lv)
            self.heard = (self.heard + [(lv, *pure(block, self.rate), len(block))])[-int(10 / BLOCK_S):]
            tone = is_open and toned([h[:3] for h in self.heard])
            secs = len(self.buf) / self.rate
            if tone:
                gap, n = tone
                drop = sum(h[3] for h in self.heard[-n:]) - int(KEEP_S * self.rate)
                self.buf = self.buf[:max(0, len(self.buf) - drop)]          # the carrier and the tone said nothing
                out.append(("piece", self._piece(False, False)))
                self.buf, self.pre = None, block.copy()
                self.waiting = {"gap": gap, "pending": None}
            elif secs >= SOFT_S and paused(self.levels):
                out.append(("piece", self._piece(True, False)))
                self.buf, self.skip_s, self.levels = np.zeros(0, np.float32), 0.0, []
            elif secs >= HARD_S:
                out.append(("piece", self._piece(True, True)))
                keep = int(OVERLAP_S * self.rate)
                self.buf, self.skip_s = self.buf[-keep:].copy(), OVERLAP_S
                self.levels = self.levels[-int(round(OVERLAP_S / BLOCK_S)):]
        else:
            self.pre = np.concatenate([self.pre, block])[-int(PREROLL_S * self.rate):]
        return out


def marked(words, skip_s=0.0, unsure=0.6):
    """Whistle's words as SCRIBE's text: ~word~ where it was unsure; after a hard
    cut, the words wholly in the overlap left out (the last piece had them)."""
    kept = [w for w in words if not skip_s or w.get("end", 0) > skip_s * 0.6]
    out = []
    for w in kept:
        word = str(w.get("word", "")).strip()
        if word:
            out.append(f"~{word}~" if (w.get("probability") or 0) < unsure else word)
    return " ".join(out)
