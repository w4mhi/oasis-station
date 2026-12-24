"""Ferrite's link protocol, the part OASIS uses: ask the radio what it is and
does, set its packet frequency, and pass AX.25 frames (its Hybrid mode, Ferrite
0.9.17 and later). Written from the protocol's published description
(ferritefw.dev); none of Ferrite's code is used. Pure: no port, no clock.

On the wire: COBS(type, seq, payload, CRC-16 low byte first), then 0x00. An
answer's type is the request's | 0x80, and its payload starts with a status.
"""
import struct

HELLO, READ, WRITE, STATE, FRAME, SUBSCRIBE, EVENT = 0x01, 0x10, 0x11, 0x34, 0x3B, 0x50, 0x51
ANSWER = 0x80
OK, BAD_FRAME, BAD_ARGUMENT, BUSY = 0, 1, 3, 7
APRS_RECORD = 5
FRAMES = 128                    # SUBSCRIBE's mask: the frames the radio hears (Hybrid mode)
FRAME_EVENT = 9
FRAME_MIN, FRAME_MAX = 15, 328
PART = 200                      # bytes of a frame or a record in one message
WIRE_MAX = 260                  # the longest message on the wire, with room
MARK = 0xC0                     # KISS's frame mark: a radio in KISS mode must never see one from here


def crc(data):
    """CRC-16/CCITT-FALSE."""
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return c


def cobs(data):
    out, block = bytearray(), bytearray()
    for b in data:
        if b:
            block.append(b)
            if len(block) == 254:
                out += b"\xff" + block
                block.clear()
        else:
            out.append(len(block) + 1)
            out += block
            block.clear()
    out.append(len(block) + 1)
    return bytes(out + block)


def uncobs(data):
    """The bytes, or None when the blocks do not end exactly at the end."""
    out, i = bytearray(), 0
    while i < len(data):
        n = data[i]
        if n == 0 or i + n > len(data):
            return None
        out += data[i + 1:i + n]
        i += n
        if n < 255 and i < len(data):
            out.append(0)
    return bytes(out)


def message(kind, seq, payload=b""):
    body = bytes([kind, seq]) + payload
    return cobs(body + struct.pack("<H", crc(body))) + b"\0"


def opened(wire):
    """(type, seq, payload) of one message without its 0x00, or None."""
    body = uncobs(wire)
    if body is None or len(body) < 4 or crc(body[:-2]) != struct.unpack("<H", body[-2:])[0]:
        return None
    return body[0], body[1], body[2:-2]


def frame_part(payload):
    """(total, offset, bytes) of a heard frame's event, or None for another."""
    if len(payload) < 6 or payload[0] != FRAME_EVENT:
        return None
    total, offset = struct.unpack("<HH", payload[1:5])
    if not FRAME_MIN <= total <= FRAME_MAX or offset + len(payload) - 5 > total:
        return None
    return total, offset, payload[5:]


class Decoder:
    """The radio's bytes in, its messages out. While it transmits the cable
    carries junk, and the radio marks only a message's end: the junk sticks to
    the next message, which is looked for behind it. A CRC of 16 bits would let
    one junk run in some 260 through, so there it must also be awaited: the
    answer expects() names, or a heard frame's event."""

    def __init__(self, expects=lambda kind, seq: False):
        self.expects, self.buf = expects, b""
        self.recovered = self.lost = 0

    def feed(self, data):
        *whole, rest = (self.buf + data).split(b"\0")
        self.buf = rest[-WIRE_MAX:]                     # a message is no longer: only the end can hold one
        out = []
        for wire in filter(None, whole):
            found = opened(wire) or self._behind(wire[-WIRE_MAX:])
            if found:
                out.append(found)
            else:
                self.lost += 1
        return out

    def _behind(self, wire):
        for start in range(1, len(wire) - 4):
            found = opened(wire[start:])
            if found and (self.expects(found[0], found[1]) or found[0] == EVENT and frame_part(found[2])):
                self.recovered += 1
                return found
        return None


class Heard:
    """Frames put together from their events' parts."""

    def __init__(self):
        self.part = b""

    def feed(self, payload):
        """The whole frame when this event completes one, else None."""
        got = frame_part(payload)
        if got is None:
            return None
        total, offset, data = got
        if offset and offset != len(self.part):
            self.part = b""
            return None
        self.part = (self.part if offset else b"") + data
        if len(self.part) < total:
            return None
        frame, self.part = self.part, b""
        return frame


def frame_parts(frame):
    """A frame's FRAME payloads, in order."""
    return [struct.pack("<HH", len(frame), i) + frame[i:i + PART] for i in range(0, len(frame), PART)]


def hello_payload(name=b"OASIS"):
    return b"\x01" + bytes(8) + name


def hello_seqs(payload=None):
    """The sequence numbers whose HELLO holds no KISS mark: in KISS mode the
    radio sees no frame in it, so nothing can go on the air."""
    payload = hello_payload() if payload is None else payload
    return [s for s in range(256) if MARK not in message(HELLO, s, payload)]


def hello(payload):
    """{"protocol", "version", "dry"} of HELLO's answer (after its status), or None."""
    if len(payload) < 5 or len(payload) < 5 + payload[3]:
        return None
    n = payload[3]
    return {"protocol": payload[0], "version": payload[4:4 + n].decode("ascii", "replace"),
            "dry": payload[4 + n] & 0x7F == 3}


def units(hz):
    """The APRS record's frequency word (5 kHz steps), or None when the radio
    cannot take it."""
    if hz % 5000 or not (64_000_000 <= hz <= 300_000_000 or 430_000_000 <= hz <= 440_000_000):
        return None
    return hz // 5000


def tuned(record, hz):
    """The APRS record with its frequency changed and nothing else."""
    word = units(hz)
    if word is None:
        raise ValueError(f"{hz} Hz is not one the radio's packet frequency takes")
    return struct.pack("<H", word) + record[2:]


NO_LEVEL = -32768
SLOTS = "ABC"


def state(payload):
    """STATE's answer (after its status): the radio and its three slots, or None."""
    if len(payload) < 16 + 3 * 29:
        return None
    flags, percent = payload[2], payload[3]
    slots = {}
    for i, name in enumerate(SLOTS):
        raw = payload[16 + 29 * i:16 + 29 * (i + 1)]
        f, _channel, _zone, freq, _mode, power, level = struct.unpack("<BHHIBBh", raw[:13])
        slots[name] = {"on": not f & 128, "hz": freq * 10, "open": bool(f & 4), "tx": bool(f & 8), "held": bool(f & 16),
                       "power": power, "dbm": None if level == NO_LEVEL else level}
    return {"tx": bool(flags & 1), "dry": bool(flags & 2), "low": bool(flags & 8), "kiss": bool(flags & 32),
            "battery": percent, "slots": slots}
