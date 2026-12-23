"""RDS (RBDS in North America) from a WFM channel's multiplex: the 57 kHz
subcarrier of the FM demodulator's output at the 240 kHz IF, decoded to the
programme type and the RadioText (MONITOR's line), and the rest for a
tooltip. Pure numpy and stdlib; the receiver feeds it.

  multiplex 240 kHz -> overlap-save FFT filter, 57 kHz to 0, decimated /20 -> 12 kHz
    -> carrier phase from the squared BPSK (a slow offset tracked block by block)
    -> biphase matched filter, the bit clock (1187.5 Hz) chosen by energy
    -> differential decoding -> 26-bit blocks by their checkwords -> groups

Blocks failing their checkword are dropped, never corrected: a weak station
reads slower, never wrong.
"""
import math
import time

import numpy as np

IN_RATE = 240_000
DECIM = 20
RATE = IN_RATE // DECIM                 # 12 kHz
N = 8000                                # FFT size: 30 Hz bins, 57 kHz is bin 1900
TAPS = 1001
STEP = N - (TAPS - 1)                   # 7000 new samples a block
KEEP_FROM = (TAPS - 1) // DECIM         # the first 50 output samples are the overlap's
HALF = 200                              # bins kept either side of 57 kHz (+-6 kHz)
SUB_BIN = 57_000 * N // IN_RATE         # 1900
BIT_RATE = 1187.5
SPB = RATE / BIT_RATE                   # 10.105 samples a bit
PHASES = 24                             # bit-clock candidates tried each block

# The checkword (IEC 62106): g(x) = x^10 + x^8 + x^7 + x^5 + x^4 + x^3 + 1. A block is
# its 16 bits and their checkword XOR its offset word: the remainder of a good block by
# g(x) is its offset word (computed here as a remainder, not the standard's H matrix).
POLY = 0x5B9
SYNDROME = {"A": 0x0FC, "B": 0x198, "C": 0x168, "C'": 0x350, "D": 0x1B4}
BY_SYNDROME = {v: k for k, v in SYNDROME.items()}
ORDER = ["A", "B", "C", "D"]
RTPLUS_AID = 0x4BD7
SILENT_S = 10.0                         # no good group this long: not decoding


def _taps():
    """A low-pass prototype, 3.1 kHz, Blackman: RDS is +-2.4 kHz, stereo's L-R ends 4 kHz away."""
    n = np.arange(TAPS) - (TAPS - 1) / 2
    fc = 3_100 / IN_RATE
    h = 2 * fc * np.sinc(2 * fc * n) * np.blackman(TAPS)
    return (h / h.sum()).astype(np.float64)


def _response():
    """The filter's response on the bins kept, shifted so 57 kHz is the middle."""
    h = np.zeros(N)
    h[:TAPS] = _taps()
    H = np.fft.fft(h)
    m = np.arange(-HALF, HALF)
    return H[m % N]


def _syndrome_table():
    """The syndrome each of the 26 bit positions adds (bit 25 first)."""
    rows = []
    for i in range(26):
        reg = 1 << (25 - i)
        for b in range(25, 9, -1):
            if reg & (1 << b):
                reg ^= POLY << (b - 10)
        rows.append(reg & 0x3FF)
    return rows


ROWS = _syndrome_table()


def syndrome(word):
    s = 0
    for i in range(26):
        if word & (1 << (25 - i)):
            s ^= ROWS[i]
    return s


# -- the signal: multiplex to bits ---------------------------------------------------

class Demod:
    """Multiplex blocks in, bits out (0/1, differentially decoded)."""

    def __init__(self):
        self.H = _response()
        self.tail = np.zeros(TAPS - 1)
        self.pending = np.zeros(0)
        self.blocks = 0
        self.theta = 0.0                # the carrier's phase (2x, unwrapped) at the last block
        self.base = np.zeros(0)         # derotated baseband not yet cut into bits
        self.t = None                   # the next bit's start in self.base (float samples)
        self.last = 0

    def feed(self, mpx):
        self.pending = np.concatenate([self.pending, np.asarray(mpx, dtype=np.float64)])
        bits = []
        while self.pending.size >= STEP:
            block = np.concatenate([self.tail, self.pending[:STEP]])
            self.tail = block[-(TAPS - 1):]
            self.pending = self.pending[STEP:]
            bits += self._bits(self._baseband(block))
        return bits

    def _baseband(self, block):
        X = np.fft.rfft(block)
        Z = X[SUB_BIN - HALF:SUB_BIN + HALF] * self.H
        z = np.fft.ifft(np.fft.ifftshift(Z)) * (2 * HALF / N)
        z = z[KEEP_FROM:]
        # 7000 samples is 1662.5 cycles of 57 kHz: every other block starts half a cycle on.
        if self.blocks % 2:
            z = -z
        self.blocks += 1
        # BPSK squared carries no data: its angle is twice the carrier's. Tracked block by
        # block, unwrapped, and eased across the block, so a slow offset (the station's
        # tolerance, the SDR's clock) is followed.
        a = float(np.angle(np.sum(z * z)))
        before = self.theta
        self.theta += (a - self.theta + math.pi) % (2 * math.pi) - math.pi
        ramp = before + (self.theta - before) * (np.arange(z.size) + 0.5) / z.size
        return np.real(z * np.exp(-0.5j * ramp))

    def _bits(self, r):
        self.base = np.concatenate([self.base, r])
        half = int(round(SPB / 2))
        kernel = np.concatenate([np.ones(half), -np.ones(half)])
        mf = np.convolve(self.base, kernel[::-1], mode="valid")       # mf[i]: a bit starting at i
        n = mf.size
        if n < 3 * SPB:
            return []
        idx = np.arange(n)
        # The bit clock: the phase whose samples carry the most energy; followed gently once found.
        k = np.arange(int((n - 1) / SPB))
        scores = [float(np.mean(np.abs(np.interp(p / PHASES * SPB + k * SPB, idx, mf)))) for p in range(PHASES)]
        best = int(np.argmax(scores)) / PHASES
        if self.t is None:
            self.t = best * SPB
        else:
            d = (best - (self.t % SPB) / SPB + 0.5) % 1 - 0.5
            self.t += 0.3 * d * SPB
            if self.t < 0:
                self.t += SPB
        pos = np.arange(self.t, n - 1, SPB)
        if pos.size == 0:
            return []
        bits = (np.interp(pos, idx, mf) > 0).astype(np.int8)
        out = []
        for b in bits:                                                  # differential decoding
            out.append(int(b) ^ self.last)
            self.last = int(b)
        t = float(pos[-1] + SPB)
        cut = min(int(t), self.base.size)
        self.base = self.base[cut:]
        self.t = t - cut
        return out


# -- bits to groups -------------------------------------------------------------------

class Blocks:
    """Bits in, groups out: [(A, B, C, D, c_prime)] of 16-bit words, None where a block failed."""

    def __init__(self):
        self.reg = 0
        self.count = 0
        self.synced = False
        self.expect = 0             # index in ORDER of the next block
        self.bit_in_block = 0
        self.group = [None] * 4
        self.cprime = False
        self.bad = []               # the last blocks: True bad
        self.pending_sync = {}      # bit count -> block name found there (before sync)

    def feed(self, bits):
        groups = []
        for b in bits:
            self.reg = ((self.reg << 1) | b) & 0x3FFFFFF
            self.count += 1
            if not self.synced:
                self._seek()
                continue
            self.bit_in_block += 1
            if self.bit_in_block < 26:
                continue
            self.bit_in_block = 0
            name = ORDER[self.expect]
            s = syndrome(self.reg)
            ok = s == SYNDROME[name] or (name == "C" and s == SYNDROME["C'"])
            if name == "C":
                self.cprime = ok and s == SYNDROME["C'"]
            self.group[self.expect] = (self.reg >> 10) & 0xFFFF if ok else None
            self.bad = (self.bad + [not ok])[-50:]
            self.expect = (self.expect + 1) % 4
            if self.expect == 0:
                groups.append((*self.group, self.cprime))
                self.group = [None] * 4
            if len(self.bad) >= 50 and sum(self.bad) > 35:
                self.synced, self.bad, self.pending_sync = False, [], {}
        return groups

    def _seek(self):
        """Sync: two blocks 26 bits apart, in order."""
        name = BY_SYNDROME.get(syndrome(self.reg))
        if name is None:
            return
        idx = ORDER.index("C" if name == "C'" else name)
        before = self.pending_sync.get(self.count - 26)
        if before is not None and (before + 1) % 4 == idx:
            self.synced = True
            self.expect = (idx + 1) % 4
            self.bit_in_block = 0
            self.group = [None] * 4
            self.group[idx] = (self.reg >> 10) & 0xFFFF
            self.bad = []
            return
        self.pending_sync[self.count] = idx
        if len(self.pending_sync) > 64:
            for k in sorted(self.pending_sync)[:-32]:
                del self.pending_sync[k]


# -- groups to what the station says --------------------------------------------------

def _char(c):
    """RDS's basic character set: ASCII where it is ASCII, a few Latin letters, else nothing."""
    if 0x20 <= c <= 0x7E:
        return chr(c)
    return {0x80: "á", 0x81: "à", 0x82: "é", 0x83: "è", 0x84: "í", 0x85: "ì", 0x86: "ó", 0x87: "ò", 0x88: "ú",
            0x89: "ù", 0x8A: "Ñ", 0x8B: "Ç", 0x8C: "Ş", 0x8D: "ß", 0x8F: "Ĳ", 0x90: "â", 0x91: "ä", 0x92: "ê",
            0x93: "ë", 0x94: "î", 0x95: "ï", 0x96: "ô", 0x97: "ö", 0x98: "û", 0x99: "ü", 0x9A: "ñ", 0x9B: "ç",
            0x9C: "ş", 0x9D: "ğ", 0xA3: "Ğ", 0xC5: "Ă", 0xD5: "ă", 0xD7: "Ţ", 0xDF: "ţ"}.get(c, "")


class Station:
    """What one station has said: built group by group."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self):
        self.pi = None
        self.ps_buf = [""] * 8
        self.ps_seen = [False] * 4
        self.ps = ""
        self.ps_last = None          # the last whole name, waiting for its repeat
        self.rt_buf = [""] * 64
        self.rt_ab = None
        self.rt_have = set()         # the segments of the text being received
        self.rt_last = None          # the last whole text, waiting for its repeat
        self.rt = ""                 # the text shown: whole, and received twice
        self.ptyn_buf = [""] * 8
        self.ptyn = ""
        self.pty = None
        self.tp = self.ta = self.ms = self.stereo = None
        self.ct = None
        self.af = set()
        self.ecc = None
        self.rtplus_group = None
        self.rtplus_tags = []        # [(kind, start, length)] for the text shown, while an item runs
        self.rtplus_running = False
        self.good = 0
        self.groups = 0
        self.heard_at = None
        self.seq = 0

    def take(self, group):
        a, b, c, d, cprime = group
        self.groups += 1
        if a is not None:
            if self.pi is not None and a != self.pi:
                self.reset()                    # another station: start again
                self.groups = 1
            self.pi = a
        if b is None:
            return
        self.good += 1
        self.heard_at = self.clock()
        before = self.view_key()
        gtype, version = b >> 12, (b >> 11) & 1
        self.tp, self.pty = bool((b >> 10) & 1), (b >> 5) & 0x1F
        if gtype == 0:
            self._ps(b, c, d, version)
        elif gtype == 2:
            self._rt(b, c, d, version)
        elif gtype == 4 and version == 0 and c is not None and d is not None:
            self._ct(b, c, d)
        elif gtype == 10 and version == 0 and c is not None and d is not None:
            seg = b & 1
            for i, ch in enumerate((c >> 8, c & 0xFF, d >> 8, d & 0xFF)):
                self.ptyn_buf[seg * 4 + i] = _char(ch)
            self.ptyn = "".join(self.ptyn_buf).strip()
        elif gtype == 1 and version == 0 and c is not None and (c >> 12) & 7 == 0:
            self.ecc = c & 0xFF
        elif gtype == 3 and version == 0 and d == RTPLUS_AID:
            self.rtplus_group = b & 0x1F
        if self.rtplus_group is not None and ((gtype << 1) | version) == self.rtplus_group:
            self._rtplus(b, c, d)
        if self.view_key() != before:
            self.seq += 1

    def _ps(self, b, c, d, version):
        self.ta, self.ms = bool((b >> 4) & 1), bool((b >> 3) & 1)
        seg = b & 3
        if seg == 3:
            self.stereo = bool((b >> 2) & 1)
        if version == 0 and c is not None:
            for f in (c >> 8, c & 0xFF):
                if 1 <= f <= 204:
                    self.af.add(round(87.5 + f * 0.1, 1))
        if d is None:
            return
        self.ps_buf[seg * 2], self.ps_buf[seg * 2 + 1] = _char(d >> 8), _char(d & 0xFF)
        if seg == 0:
            self.ps_seen = [False] * 4          # a cycle starts: its pieces, not the last one's
        self.ps_seen[seg] = True
        if seg == 3 and all(self.ps_seen):
            # Whole twice in a row, or two scrolled texts mix into one never sent; the
            # separator after a name ("KXXX -") goes.
            name = "".join(self.ps_buf).strip().rstrip(" -|:·").strip()
            self.ps_seen = [False] * 4
            if name and name == self.ps_last:
                self.ps = name
            self.ps_last = name

    def _rt(self, b, c, d, version):
        ab = (b >> 4) & 1
        if self.rt_ab is not None and ab != self.rt_ab:
            self.rt_buf = [""] * 64             # the A/B flag: a new text
            self.rt_have = set()
        self.rt_ab = ab
        seg = b & 0xF
        if version == 0:
            words = [(c, seg * 4), (d, seg * 4 + 2)]
        else:
            words = [(d, seg * 2)]
        if any(w is None for w, _ in words):
            return                              # half a segment: wait for it whole
        end = None
        for w, at in words:
            for i, ch in enumerate((w >> 8, w & 0xFF)):
                if ch == 0x0D:                  # the end of a shorter text
                    for j in range(at + i, 64):
                        self.rt_buf[j] = ""
                    end = seg
                    break
                if at + i < 64:
                    self.rt_buf[at + i] = _char(ch)
            if end is not None:
                break
        if seg == 0:
            self.rt_have = set()                # a cycle starts: its pieces, not the last one's
        self.rt_have.add(seg)
        last = end if end is not None else (15 if version == 0 else 31)
        # Shown once whole twice in a row: a station that changes its text without the A/B
        # flag mixed two into one it never sent ("Rock'? Call the lawyer", .46).
        if end is not None or seg == last:
            if all(i in self.rt_have for i in range(last + 1)):
                text = "".join(self.rt_buf).strip()
                if text and text == self.rt_last and text != self.rt:
                    self.rt = text
                    self.rtplus_tags = []           # tags name characters of the text they came with
                self.rt_last = text
            self.rt_have = set()

    def _ct(self, b, c, d):
        mjd = ((b & 3) << 15) | (c >> 1)
        hour = ((c & 1) << 4) | (d >> 12)
        minute = (d >> 6) & 0x3F
        offset = (d & 0x1F) * 30 * (-1 if (d >> 5) & 1 else 1)
        if mjd < 40000 or hour > 23 or minute > 59:
            return
        y = int((mjd - 15078.2) / 365.25)
        m = int((mjd - 14956.1 - int(y * 365.25)) / 30.6001)
        day = mjd - 14956 - int(y * 365.25) - int(m * 30.6001)
        k = 1 if m in (14, 15) else 0
        self.ct = {"utc": f"{1900 + y + k:04d}-{m - 1 - k * 12:02d}-{day:02d}T{hour:02d}:{minute:02d}Z",
                   "offset_min": offset}

    def _rtplus(self, b, c, d):
        if c is None or d is None:
            return
        # Item running: off between songs (an ad, a jingle), and then there is no artist.
        self.rtplus_running = bool((b >> 3) & 1)
        # 35 bits: two tags, each its content type, start and length less one (the second's 5 bits).
        raw = ((b & 0x7) << 32) | (c << 16) | d
        self.rtplus_tags = [((raw >> 29) & 0x3F, (raw >> 23) & 0x3F, (raw >> 17) & 0x3F),
                            ((raw >> 11) & 0x3F, (raw >> 5) & 0x3F, raw & 0x1F)]

    def rtplus(self):
        """{artist, title, album} of the text shown, while an item runs; else {}."""
        if not (self.rtplus_running and self.rt):
            return {}
        names, out = {1: "title", 4: "artist", 2: "album"}, {}
        for kind, start, length in self.rtplus_tags:
            if kind in names and start + length < len(self.rt):
                out[names[kind]] = self.rt[start:start + length + 1].strip()
        return out

    def view_key(self):
        return (self.pi, self.ps, self.rt, self.ptyn, self.pty, self.ta, self.tp, self.ms, self.stereo,
                tuple(sorted(self.af)), self.ecc, tuple(sorted(self.rtplus().items())),
                self.ct and self.ct["utc"])

class Decoder:
    """The whole chain, fed the WFM multiplex; view() is what the panel draws."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.demod = Demod()
        self.blocks = Blocks()
        self.station = Station(clock)
        self.started = clock()

    def reset(self):
        self.__init__(self.clock)

    def feed(self, mpx):
        for g in self.blocks.feed(self.demod.feed(mpx)):
            self.station.take(g)

    def view(self):
        s = self.station
        live = s.heard_at is not None and self.clock() - s.heard_at < SILENT_S and (s.ps or s.rt or s.pi)
        if not live:
            return {"state": "none", "seq": s.seq}
        quality = round(100.0 * s.good / s.groups) if s.groups else 0
        plus = s.rtplus()
        return {"state": "decoding", "seq": s.seq, "ps": s.ps,
                "pi": None if s.pi is None else f"{s.pi:04X}",
                "rt": s.rt, "artist": plus.get("artist"), "title": plus.get("title"),
                "album": plus.get("album"), "pty": s.pty, "ptyn": s.ptyn, "ta": s.ta, "tp": s.tp,
                "ms": s.ms, "stereo": s.stereo, "af": sorted(s.af)[:12], "ecc": s.ecc, "ct": s.ct,
                "quality": quality}


# A neighbour's RDS decodes 200 kHz off (the band sweep, .46, 2026-10-20: 92.7 read 92.5's text):
# a station is the dial's only when its channel stands over the noise and over both neighbours.
ON_DB, OFF_DB, NEIGHBOUR_HZ = 6.0, 3.0, 200_000


def centred(was, over_db, channel_db, neighbour_db):
    """Whether the decoded station is the one on the dial; held between the two thresholds."""
    if over_db is None or channel_db is None:
        return was
    beaten = neighbour_db is not None and channel_db < neighbour_db - (OFF_DB if was else 0.0)
    return not beaten and over_db >= (OFF_DB if was else ON_DB)
