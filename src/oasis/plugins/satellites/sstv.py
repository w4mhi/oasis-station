"""SSTV pictures from demodulated audio, live or from a recording.

The audio's tone, as a frequency track: mixed down by 1900 Hz, low-passed,
the phase step between samples (at WORK_HZ). A picture starts with its VIS
code (the mode); then each line by the mode's timing, every line's sync
found near where the fitted clock puts it, so a transmitter whose clock is a
little off still draws straight (slant). 1500 Hz is black, 2300 white.

Decoder.feed() takes the audio as it comes and returns the pictures it
finished; decode() is the same over a whole recording. png() writes one with
zlib alone (no PIL on the station).
"""
import struct
import zlib

import numpy as np

WORK_HZ = 12000
LEADER_HZ, SYNC_HZ, BLACK_HZ, WHITE_HZ = 1900.0, 1200.0, 1500.0, 2300.0
SYNC_BELOW_HZ = 1350.0                  # a sample this low is sync
VIS_MS = 300.0                          # start bit, 8 bits, stop bit: 30 ms each
LOST_UNITS = 12                         # this many syncs missed in a row: the signal is gone


def _pd(name, vis, width, height, t):
    """The PD family: per two lines, sync 20 ms, porch 2.08, Y(even) R-Y B-Y Y(odd)."""
    at = 22.08
    return {"name": name, "vis": vis, "width": width, "height": height, "rows": 2, "first_sync": 0.0,
            "sync": 20.0, "period": at + 4 * t, "colour": "ycc",
            "scans": [(0, "y", at, t), (None, "cr", at + t, t), (None, "cb", at + 2 * t, t), (1, "y", at + 3 * t, t)]}


MODES = {m["vis"]: m for m in (
    _pd("PD90", 99, 320, 256, 170.240),
    _pd("PD120", 95, 640, 496, 121.600),
    _pd("PD160", 98, 512, 400, 195.584),
    _pd("PD180", 96, 640, 496, 183.040),
    _pd("PD240", 97, 640, 496, 244.480),
    # Robot 36: one line each, its luma then one chroma, R-Y on even lines, B-Y on odd.
    {"name": "Robot36", "vis": 8, "width": 320, "height": 240, "rows": 1, "first_sync": 0.0, "sync": 9.0,
     "period": 150.0, "colour": "robot", "chroma_width": 160, "scans": [(0, "y", 12.0, 88.0), (None, "c", 106.0, 44.0)]},
    {"name": "Martin1", "vis": 44, "width": 320, "height": 256, "rows": 1, "first_sync": 0.0, "sync": 4.862,
     "period": 446.446, "colour": "rgb",
     "scans": [(0, "g", 5.434, 146.432), (0, "b", 152.438, 146.432), (0, "r", 299.442, 146.432)]},
    # Scottie 1: the sync sits before red, so green and blue come before it.
    {"name": "Scottie1", "vis": 60, "width": 320, "height": 256, "rows": 1, "first_sync": 9.0 + 279.48, "sync": 9.0,
     "period": 428.22, "colour": "rgb",
     "scans": [(0, "g", -277.98, 138.24), (0, "b", -138.24, 138.24), (0, "r", 10.5, 138.24)]},
)}


class Tone:
    """The audio's frequency, sample by sample, at WORK_HZ; streaming."""

    def __init__(self, rate):
        self.rate = int(rate)
        self.step = self.rate // WORK_HZ if self.rate % WORK_HZ == 0 else 1
        self.out_rate = self.rate / self.step
        n = int(self.rate / 400) | 1                       # ~1.3 kHz of transition
        k = np.arange(n) - (n - 1) / 2
        cut = 1100.0 / self.rate
        taps = 2 * cut * np.sinc(2 * cut * k) * np.hamming(n)
        self.taps = (taps / taps.sum()).astype(np.complex64)
        self.hist = np.zeros(n - 1, np.complex64)
        self.n = 0                                         # input samples so far
        self.phase = 0                                     # where the next kept sample falls
        self.last = None

    def feed(self, audio):
        x = np.asarray(audio, np.float32)
        if not x.size:
            return np.zeros(0, np.float32)
        t = (self.n + np.arange(x.size)) / self.rate
        self.n += x.size
        z = x * np.exp(-2j * np.pi * LEADER_HZ * t).astype(np.complex64)
        full = np.concatenate([self.hist, z])
        self.hist = full[-(self.taps.size - 1):]
        y = np.convolve(full, self.taps, mode="valid")
        y = y[self.phase::self.step]
        self.phase = (self.phase - x.size) % self.step
        if self.last is not None:
            y = np.concatenate([[self.last], y])
        if y.size < 2:
            self.last = y[-1] if y.size else self.last
            return np.zeros(0, np.float32)
        self.last = y[-1]
        d = np.angle(y[1:] * np.conj(y[:-1]))
        return (LEADER_HZ + d * self.out_rate / (2 * np.pi)).astype(np.float32)


def _level(f):
    return np.clip((f - BLACK_HZ) * (255.0 / (WHITE_HZ - BLACK_HZ)), 0, 255)


def _rgb(y, cr, cb):
    cr, cb = cr - 128.0, cb - 128.0
    rgb = np.stack([y + 1.402 * cr, y - 0.344136 * cb - 0.714136 * cr, y + 1.772 * cb], axis=-1)
    return np.clip(rgb, 0, 255).astype(np.uint8)


class Decoder:
    """Pictures from audio as it comes: feed() returns the finished ones,
    each {mode, vis, image (H x W x 3 uint8), lines, complete}."""

    def __init__(self, rate):
        self.tone = Tone(rate)
        self.ms = self.tone.out_rate / 1000.0          # samples per millisecond
        self.f = np.zeros(0, np.float32)               # the tone since `base`
        self.base = 0                                  # the absolute index of f[0]
        self.scan = 0                                  # where the VIS hunt resumes (absolute)
        self.pic = None

    # what the page shows of a picture under way
    @property
    def mode(self):
        return self.pic and self.pic["mode"]["name"]

    @property
    def vis(self):
        return self.pic and self.pic["mode"]["vis"]

    @property
    def lines(self):
        return self.pic["lines"] if self.pic else 0

    @property
    def height(self):
        return self.pic["mode"]["height"] if self.pic else 0

    @property
    def image(self):
        return self.pic["image"] if self.pic else None

    def feed(self, audio):
        self.f = np.concatenate([self.f, self.tone.feed(audio)])
        done = []
        while True:
            # The hunt runs on while a picture is drawn: a new VIS ends the one under way.
            vis = self._hunt()
            if self.pic is not None:
                got = self._lines(None if vis is None else vis[1])
                if got is not None:
                    done.append(got)
                elif vis is None:
                    break
            if vis is not None:
                self._open(vis[0], vis[2])
            elif self.pic is None:
                break
        self._trim()
        return done

    def finish(self):
        """The picture under way, as far as it got (a recording's end)."""
        if self.pic and self.pic["lines"]:
            return [self._close(False)]
        self.pic = None
        return []

    # ── the VIS code ─────────────────────────────────────────────────────
    def _mean(self, cs, a, b):
        return (cs[b] - cs[a]) / max(1, b - a)

    def _hunt(self):
        """The next VIS from where the hunt got to: (mode, its first sample, the picture's), or None."""
        ms, f = self.ms, self.f
        lead, span = int(250 * ms), int((VIS_MS + 5) * ms)
        start = max(self.scan - self.base, lead)
        end = f.size - span
        if end <= start:
            self.scan = self.base + max(start, end)
            return None
        cs = np.concatenate([[0.0], np.cumsum(f, dtype=np.float64)])
        step = max(1, int(ms))
        for i in range(start, end, step):
            if abs(self._mean(cs, i + int(3 * ms), i + int(27 * ms)) - SYNC_HZ) > 70:
                continue
            if abs(self._mean(cs, i - lead, i - int(20 * ms)) - LEADER_HZ) > 70:
                continue
            j = self._edge(i)
            bits = []
            for b in range(8):
                v = self._mean(cs, j + int((30 * (b + 1) + 4) * ms), j + int((30 * (b + 2) - 4) * ms))
                if not 1020 <= v <= 1380:
                    break
                bits.append(1 if v < 1200 else 0)
            if len(bits) < 8 or sum(bits) % 2:
                continue
            if abs(self._mean(cs, j + int(274 * ms), j + int(296 * ms)) - SYNC_HZ) > 90:
                continue
            code = sum(bit << n for n, bit in enumerate(bits[:7]))
            mode = MODES.get(code)
            if mode is None:
                continue
            self.scan = self.base + j + int(VIS_MS * ms)
            return mode, self.base + j, self.scan
        self.scan = self.base + end
        return None

    def _edge(self, i):
        """The start bit's first sample: where the leader drops (the scan may fire a few ms early)."""
        a = max(0, i - int(3 * self.ms))
        seg = self.f[a:i + int(12 * self.ms)]
        low = np.nonzero(seg < (LEADER_HZ + SYNC_HZ) / 2)[0]
        return a + int(low[0]) if low.size else i

    # ── the lines ────────────────────────────────────────────────────────
    def _open(self, mode, at):
        ms = self.ms
        self.pic = {"mode": mode, "at": at, "unit": 0, "lines": 0, "missed": 0, "found": [],
                    "a": at + mode["first_sync"] * ms, "b": mode["period"] * ms,
                    "image": np.zeros((mode["height"], mode["width"], 3), np.uint8),
                    "chroma": None}

    def _predict(self, k):
        p = self.pic
        return p["a"] + p["b"] * k

    def _sync(self, k):
        """The sync of unit k (absolute index), or None when it is not there."""
        p, ms = self.pic, self.ms
        guess = self._predict(k)
        win = int(min(0.04 * p["mode"]["period"], 12.0) * ms) + int(2 * ms)
        n = max(1, int(p["mode"]["sync"] * ms))
        a, b = int(guess) - win - self.base, int(guess) + win + n - self.base
        if a < 0 or b > self.f.size:
            return None if b <= self.f.size else False
        low = (self.f[a:b] < SYNC_BELOW_HZ).astype(np.float32)
        score = np.convolve(low, np.ones(n, np.float32), mode="valid") / n
        top = float(score.max())
        if top < 0.6:
            return None
        # By its trailing edge, the porch after it: a sync that runs on from the VIS stop bit is still placed right.
        best = int(np.nonzero(score >= top - 0.05)[0][-1])
        return self.base + a + best

    def _fit(self):
        p = self.pic
        pts = p["found"][-40:]
        if len(pts) >= 4:
            k = np.array([q[0] for q in pts], np.float64)
            s = np.array([q[1] for q in pts], np.float64)
            b, a = np.polyfit(k, s, 1)
            if abs(b / (p["mode"]["period"] * self.ms) - 1) < 0.01:      # a clock within 1 %
                p["a"], p["b"] = a, b
        elif pts:
            k, s = pts[-1]
            p["a"] = s - p["b"] * k

    def _lines(self, limit=None):
        """Every unit whose audio is here (and ends before limit, where a new VIS
        begins); a finished picture, or None for more audio."""
        p, ms = self.pic, self.ms
        mode = p["mode"]
        units = mode["height"] // mode["rows"]
        while p["unit"] < units:
            k = p["unit"]
            end = max(off + dur for _, _, off, dur in mode["scans"])
            if limit is not None and self._predict(k) + end * ms > limit:
                return self._close(False)
            need = int(self._predict(k) + (end + 2) * ms + int(14 * ms))
            if need > self.base + self.f.size:
                return None
            s = self._sync(k)
            if s is False:
                return None
            if s is None:
                p["missed"] += 1
                s = int(round(self._predict(k)))
                if p["missed"] >= LOST_UNITS:
                    return self._close(False)
            else:
                p["missed"] = 0
                p["found"].append((k, s))
                self._fit()
            self._draw(k, s)
            p["unit"] += 1
        return self._close(True)

    def _scan(self, s, off, dur, width):
        ms = self.ms
        edges = (s - self.base) + (off + dur * np.arange(width + 1) / width) * ms
        lo = np.clip(np.floor(edges[:-1]).astype(np.int64), 0, self.f.size - 1)
        hi = np.clip(np.maximum(np.floor(edges[1:]).astype(np.int64), lo + 1), 1, self.f.size)
        cs = np.concatenate([[0.0], np.cumsum(self.f, dtype=np.float64)])
        return _level((cs[hi] - cs[lo]) / (hi - lo))

    def _draw(self, k, s):
        p = self.pic
        mode = p["mode"]
        w = mode["width"]
        got = {}
        for row, ch, off, dur in mode["scans"]:
            cw = mode.get("chroma_width", w) if ch == "c" else w
            got[(row, ch)] = np.repeat(self._scan(s, off, dur, cw), w // cw)
        img = p["image"]
        if mode["colour"] == "ycc":
            cr, cb = got[(None, "cr")], got[(None, "cb")]
            for row in range(mode["rows"]):
                img[k * 2 + row] = _rgb(got[(row, "y")], cr, cb)
            p["lines"] = (k + 1) * 2
        elif mode["colour"] == "robot":
            y, c = got[(0, "y")], got[(None, "c")]
            if k % 2 == 0:
                p["chroma"] = (y, c)
                img[k] = _rgb(y, c, np.full(w, 128.0))      # until its B-Y comes
            else:
                y0, cr = p["chroma"] or (y, np.full(w, 128.0))
                img[k - 1] = _rgb(y0, cr, c)
                img[k] = _rgb(y, cr, c)
            p["lines"] = k + 1
        else:
            img[k] = np.stack([got[(0, "r")], got[(0, "g")], got[(0, "b")]], axis=-1).astype(np.uint8)
            p["lines"] = k + 1

    def _close(self, complete):
        p = self.pic
        mode = p["mode"]
        out = {"mode": mode["name"], "vis": mode["vis"], "image": p["image"], "lines": p["lines"], "complete": complete}
        self.scan = max(self.scan, int(self._predict(p["unit"])))
        self.pic = None
        return out

    def _trim(self):
        """Keep the tone only from what may still be needed."""
        keep_from = self.scan - int(260 * self.ms)
        if self.pic is not None:
            first = min(off for _, _, off, _ in self.pic["mode"]["scans"])
            keep_from = min(keep_from, int(self._predict(self.pic["unit"]) + min(0.0, first) * self.ms) - int(30 * self.ms))
        cut = keep_from - self.base
        if cut > 0:
            self.f = self.f[cut:]
            self.base += cut


def decode(audio, rate, chunk=4800):
    """Every picture in a recording."""
    d = Decoder(rate)
    out = []
    a = np.asarray(audio, np.float32)
    for i in range(0, a.size, chunk):
        out += d.feed(a[i:i + chunk])
    return out + d.finish()


def png(image):
    """An RGB picture (H x W x 3 uint8) as PNG bytes."""
    h, w, _ = image.shape
    raw = b"".join(b"\x00" + image[y].tobytes() for y in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
