"""Icom CI-V, the little oasis-cat speaks itself: frames, the filter, the
data mode and the scope's frames. Pure, so tests hold it.

Several controllers share one radio: rigctld asks as E0, oasis-cat as E1, and
the radio addresses each answer to whoever asked (measured on .46's IC-705,
2026-10-16), so the port-sharer routes answers by address, never by guess."""

PREAMBLE = b"\xfe\xfe"
END = 0xFD
RIGCTLD = 0xE0
OASIS = 0xE1
OK, NG = 0xFB, 0xFA

# The radio's mode codes (CI-V 0x04 / 0x06).
MODES = {0x00: "LSB", 0x01: "USB", 0x02: "AM", 0x03: "CW", 0x04: "RTTY", 0x05: "FM", 0x06: "WFM",
         0x07: "CW-R", 0x08: "RTTY-R", 0x17: "DV"}
CODES = {v: k for k, v in MODES.items()}


def frame(radio, src, *body):
    return PREAMBLE + bytes([radio, src, *body, END])


def split(buf):
    """(frames, rest): every whole frame in buf (FE FE .. FD, without the
    preamble and the end), and what is left for the next read."""
    frames = []
    while True:
        start = buf.find(PREAMBLE)
        if start < 0:
            return frames, b"" if not buf.endswith(b"\xfe") else b"\xfe"
        end = buf.find(bytes([END]), start + 2)
        if end < 0:
            return frames, buf[start:]
        body = buf[start + 2:end]
        if body.startswith(b"\xfe"):            # a doubled preamble: one byte of it is noise
            body = body.lstrip(b"\xfe")
        if len(body) >= 2:
            frames.append(body)
        buf = buf[end + 1:]


def to(body):
    """The address a frame is for (its first byte)."""
    return body[0]


def is_freq_set(body):
    """A frame that sets the frequency: 0x05 with its value, or 0x25 (a VFO's)
    with its value; their reads carry none."""
    return len(body) >= 3 and ((body[2] == 0x05 and len(body) > 3) or (body[2] == 0x25 and len(body) > 4))


def is_ptt(body):
    """A PTT set (1C 00 xx) or read (1C 00)."""
    return len(body) >= 4 and body[2] == 0x1C and body[3] == 0x00


def is_scope(body):
    """A scope wave frame (cmd 0x27, sub 0x00): oasis-cat's, never rigctld's."""
    return len(body) >= 4 and body[2] == 0x27 and body[3] == 0x00


# -- the filter and the data mode --------------------------------------------------
def read_mode(radio):
    return frame(radio, OASIS, 0x04)


def parse_mode(body):
    """(mode, filter 1..3) from a 0x04 answer, else None."""
    if len(body) >= 5 and body[2] == 0x04:
        return MODES.get(body[3]), body[4]
    return None


def set_filter(radio, mode, n):
    """Mode and filter at once (0x06): a filter is chosen with its mode, and a mode is
    given with its filter, or the radio falls back to a default one."""
    return frame(radio, OASIS, 0x06, CODES[mode], n)


def read_data(radio):
    return frame(radio, OASIS, 0x1A, 0x06)


def parse_data(body):
    """True when the radio is in a data mode (0x1A 0x06 answer), else False / None.
    The IC-705 adds the data filter; the IC-7000 answers the on/off byte alone."""
    if len(body) >= 5 and body[2] == 0x1A and body[3] == 0x06:
        return body[4] != 0
    return None


def read_width(radio):
    """The current filter's width (0x1A 0x03); FM refuses (fixed widths)."""
    return frame(radio, OASIS, 0x1A, 0x03)


def width_hz(mode, index):
    """The width a 0x1A 0x03 index stands for (Icom's tables): SSB, CW, RTTY
    50 Hz steps to 500, then 100 Hz steps; AM 200 Hz steps."""
    if mode == "AM":
        return 200 * (index + 1)
    return 50 * (index + 1) if index <= 9 else 600 + 100 * (index - 10)


def parse_width(body, mode):
    if len(body) >= 5 and body[2] == 0x1A and body[3] == 0x03:
        return width_hz(mode, bcd(body[4:5]))
    return None


def bcd(b):
    """Little-endian packed BCD, as CI-V sends numbers."""
    n, mul = 0, 1
    for byte in b:
        n += ((byte & 0x0F) + 10 * (byte >> 4)) * mul
        mul *= 100
    return n


# -- the squelch's state, the duplex, the TSQL tone -------------------------------------
def read_squelch(radio):
    return frame(radio, OASIS, 0x15, 0x01)


def parse_squelch(body):
    """True when the squelch is open (0x15 0x01 answer)."""
    if len(body) >= 5 and body[2] == 0x15 and body[3] == 0x01:
        return body[4] != 0
    return None


DUPLEX = {"S": 0x10, "-": 0x11, "+": 0x12}
DUPLEX_OF = {v: k for k, v in DUPLEX.items()}


def read_duplex(radio):
    return frame(radio, OASIS, 0x0F)


def set_duplex(radio, shift):
    return frame(radio, OASIS, 0x0F, DUPLEX[shift])


def parse_duplex(body):
    if len(body) >= 4 and body[2] == 0x0F:
        return DUPLEX_OF.get(body[3])
    return None


def read_tsql(radio):
    return frame(radio, OASIS, 0x1B, 0x01)


def set_tsql(radio, dhz):
    """The TSQL tone in tenths of a hertz (885 is 88.5 Hz), as 0x1B 0x01 00 HH TT (big-endian BCD)."""
    return frame(radio, OASIS, 0x1B, 0x01, 0x00, (dhz // 100) // 10 << 4 | (dhz // 100) % 10, (dhz % 100) // 10 << 4 | dhz % 10)


def parse_tsql(body):
    """The TSQL tone in tenths of a hertz from 0x1B 0x01 00 08 85 (88.5 Hz)."""
    if len(body) >= 7 and body[2] == 0x1B and body[3] == 0x01:
        hi, lo = body[5], body[6]
        return ((hi >> 4) * 10 + (hi & 0x0F)) * 100 + (lo >> 4) * 10 + (lo & 0x0F)
    return None


def set_data(radio, on, n):
    """The data mode (0x1A 0x06 01 fil, or 00 00)."""
    return frame(radio, OASIS, 0x1A, 0x06, 0x01 if on else 0x00, n if on else 0x00)


# -- the supply (0x15 0x15) -----------------------------------------------------------------
# The Vd meter, 0..255, on the IC-705's own scale (Icom's CI-V reference: 0 V,
# 5 V at 75, 16 V at 241). Hamlib reads it on the IC-7300's (10 V at 13, 16 V at
# 241): raw 191 was 14.68 V there, 12.69 V here, against the radio's 12.7-13.3 V
# on an external supply (.46).
VD_SCALE = ((0, 0.0), (75, 5.0), (241, 16.0))


def read_vd(radio):
    return frame(radio, OASIS, 0x15, 0x15)


def parse_vd(body):
    """The raw Vd meter (0..255) from a 0x15 0x15 answer, else None."""
    if len(body) >= 6 and body[2] == 0x15 and body[3] == 0x15:
        return bcd(bytes([body[5], body[4]]))
    return None


def vd_volts(raw, scale=VD_SCALE):
    """The raw meter on the scale, straight between its points (past the last, its slope)."""
    if raw is None:
        return None
    for (r0, v0), (r1, v1) in zip(scale, scale[1:]):
        if raw <= r1 or (r1, v1) == scale[-1]:
            return round(v0 + (raw - r0) * (v1 - v0) / (r1 - r0), 2)
    return None


# -- the menu (0x1A 0x05) -------------------------------------------------------------------
def menu_address(addr):
    """A menu item's number as the radio's manual writes it ("0119") as its two bytes."""
    if not (isinstance(addr, str) and len(addr) == 4 and addr.isdigit()):
        raise ValueError(f"menu item {addr!r}")
    return int(addr[:2], 16), int(addr[2:], 16)


def read_menu(radio, addr):
    return frame(radio, OASIS, 0x1A, 0x05, *menu_address(addr))


# The items OASIS may write, each found by changing it on the radio and reading
# which item moved (.46): 0119 DATA MOD (00 MIC, 01 USB, 02 MIC,USB); the
# levels, 0..255 (the menu's 0..100 %) as four BCD digits: 0110 USB AF Output
# Level (what Direwolf hears), 0116 USB MOD Level (what it sends). The menu's
# order is no guide: the neighbours guessed from it were wrong.
WRITABLE = {"0119": {b"\x00", b"\x01", b"\x02"}}
LEVEL_ITEMS = {"0110", "0116"}
AF_LEVEL, MOD_LEVEL = "0110", "0116"


def level_bytes(n):
    """0..255 as the radio writes it (0128 -> 01 28)."""
    if not (isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= 255):
        raise ValueError(f"level {n!r}")
    d = f"{n:04d}"
    return bytes([int(d[:2], 16), int(d[2:], 16)])


def parse_level(value):
    """A level item's bytes (01 28) as its number (128), else None."""
    digits = value.hex() if value else ""
    return int(digits) if len(digits) == 4 and digits.isdigit() else None


def set_menu(radio, addr, value):
    ok = value in WRITABLE.get(addr, ()) or (addr in LEVEL_ITEMS and parse_level(value) is not None
                                              and parse_level(value) <= 255)
    if not ok:
        raise ValueError(f"menu item {addr} = {value.hex()} is not OASIS's to write")
    return frame(radio, OASIS, 0x1A, 0x05, *menu_address(addr), *value)


def parse_menu(body, addr):
    """The item's value bytes from a 0x1A 0x05 answer for that item, else None."""
    hi, lo = menu_address(addr)
    if len(body) >= 7 and body[2:6] == bytes([0x1A, 0x05, hi, lo]):
        return bytes(body[6:])
    return None


# -- the scope (0x27) ----------------------------------------------------------------------
# A line is several frames: division 1 the header (mode, frequency, span, out of
# range), then the points (0..160 each). The IC-705 over USB: 11 divisions, 475
# points (the debug log on .46, 2026-10-16: a 22-byte header, nine of 50 points, one of 25).
SPANS = (5_000, 10_000, 20_000, 50_000, 100_000, 200_000, 500_000, 1_000_000)


def to_bcd(n, size):
    """n as little-endian packed BCD in size bytes (CI-V's numbers)."""
    out = []
    for _ in range(size):
        n, low = divmod(n, 10)
        n, high = divmod(n, 10)
        out.append(high << 4 | low)
    return bytes(out)


def scope_output(radio, on):
    """The scope's data out over CI-V (0x27 0x11), not its picture on the radio."""
    return frame(radio, OASIS, 0x27, 0x11, 0x01 if on else 0x00)


def set_span(radio, span_hz):
    """The centre mode's span: the radio takes half of it (0x27 0x15, main scope)."""
    return frame(radio, OASIS, 0x27, 0x15, 0x00, *to_bcd(span_hz // 2, 5))


class Line:
    """Collects a scope line's frames: feed() returns the line when its last frame comes."""

    def __init__(self):
        self.head, self.points, self.expect = None, [], 1

    def feed(self, body):
        if len(body) < 7:
            return None
        div, last = bcd(body[5:6]), bcd(body[6:7])
        if div == 1:
            if len(body) < 18:
                self.head = None
                return None
            fixed = body[7] == 0x01
            hz, other = bcd(body[8:13]), bcd(body[13:18])
            self.head = {"mode": "fixed" if fixed else "center",
                         "center_hz": (hz + other) // 2 if fixed else hz,
                         "span_hz": other - hz if fixed else other * 2,
                         "out_of_range": len(body) > 18 and body[18] == 0x01}
            self.points, self.expect = list(body[19:]), 2
            return None
        if self.head is None or div != self.expect:     # a frame lost: wait for the next line
            self.head = None
            return None
        self.points.extend(body[7:])
        self.expect += 1
        if div == last:
            line, self.head = dict(self.head, bins=self.points), None
            return line
        return None
