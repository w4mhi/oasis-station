"""Ferrite's link protocol: the wire, and a message found behind the junk the
cable carries while the radio transmits."""
import random
import struct

import pytest

from oasis.plugins.ax25 import ferrite as f


def junk(rng, n):
    """What the port carried while the radio transmitted (2026-12-23): mostly 0xff, no 0x00."""
    return bytes(0xFF if rng.random() < 0.6 else rng.randrange(1, 256) for _ in range(n))


def heard(frame, offset=0, part=f.PART):
    return bytes([f.FRAME_EVENT]) + struct.pack("<HH", len(frame), offset) + frame[offset:offset + part]


def test_the_checksum_is_ccitt_false():
    assert f.crc(b"123456789") == 0x29B1


@pytest.mark.parametrize("n", [0, 1, 200, 240])
def test_a_message_comes_back(n):
    for data in (bytes(n), bytes([0xFF]) * n, bytes(i % 256 for i in range(n))):
        wire = f.message(0x51, 9, data)
        assert wire.count(b"\0") == 1 and wire.endswith(b"\0") and len(wire) <= f.WIRE_MAX
        assert f.Decoder().feed(wire) == [(0x51, 9, data)]


def test_messages_in_pieces_and_a_damaged_one():
    wire = f.message(0x90, 1, b"one") + f.message(0x90, 2, b"two")
    d = f.Decoder()
    assert [m for b in wire for m in d.feed(bytes([b]))] == [(0x90, 1, b"one"), (0x90, 2, b"two")]
    bad = bytearray(f.message(0x90, 3, b"three"))
    bad[4] ^= 0x10
    assert d.feed(bytes(bad)) == [] and d.lost == 1
    assert d.feed(f.message(0x90, 4, b"four")) == [(0x90, 4, b"four")]


def test_an_awaited_answer_and_a_heard_frame_are_found_behind_junk():
    rng = random.Random(1)
    d = f.Decoder(lambda kind, seq: (kind, seq) == (0xBB, 7))
    frame = bytes(range(1, 60))
    for n in (1, 2, 15, 166, 250, 6256):
        assert d.feed(junk(rng, n) + f.message(0xBB, 7, b"\0")) == [(0xBB, 7, b"\0")]
        assert d.feed(junk(rng, n) + f.message(f.EVENT, 3, heard(frame))) == [(f.EVENT, 3, heard(frame))]
    assert d.recovered == 12 and d.lost == 0


def test_behind_junk_nothing_unawaited_passes():
    d = f.Decoder(lambda kind, seq: (kind, seq) == (0xBB, 7))
    assert d.feed(b"\xff\xfd" + f.message(0xBB, 8, b"\0")) == []
    assert d.feed(b"\xff\xfd" + f.message(f.EVENT, 1, b"\x06state")) == []
    assert d.lost == 2


def test_junk_alone_makes_no_message():
    rng = random.Random(2)
    d = f.Decoder(lambda kind, seq: kind == 0xBB)
    assert [m for _ in range(3000) for m in d.feed(junk(rng, rng.randrange(1, 300)) + b"\0")] == []


def test_a_frame_in_two_parts():
    frame = bytes(i % 251 for i in range(f.FRAME_MAX))
    h = f.Heard()
    assert h.feed(heard(frame)) is None
    assert h.feed(heard(frame, f.PART)) == frame
    assert h.feed(heard(frame, f.PART)) is None                      # its first part lost: no frame
    assert h.feed(heard(frame[:40])) == frame[:40]
    parts = f.frame_parts(frame)
    assert [struct.unpack("<HH", p[:4]) for p in parts] == [(328, 0), (328, 200)] and b"".join(p[4:] for p in parts) == frame


def test_no_hello_oasis_sends_holds_a_kiss_mark():
    seqs = f.hello_seqs()
    assert len(seqs) > 200
    assert all(f.MARK not in f.message(f.HELLO, s, f.hello_payload()) for s in seqs)


def test_hello_says_the_version_and_dry_tx():
    assert f.hello(b"\x01\xf0\x01\x060.9.18\x01") == {"protocol": 1, "version": "0.9.18", "dry": False}
    assert f.hello(b"\x01\xf0\x01\x060.9.18\x83")["dry"] is True
    assert f.hello(b"\x01\xf0") is None and f.hello(b"\x01\xf0\x01\x200.9") is None


def test_the_frequency_changes_and_nothing_else():
    record = struct.pack("<H", 0) + bytes(range(136))
    assert f.tuned(record, 144_920_000) == struct.pack("<H", 28984) + record[2:]
    for hz in (144_392_500, 443_000_000, 50_000_000, 301_000_000):
        assert f.units(hz) is None
        with pytest.raises(ValueError):
            f.tuned(record, hz)


def test_state_reads_the_slots():
    slot = lambda flags, hz, dbm: struct.pack("<BHHIBBh", flags, 0, 0, hz // 10, 0, 0, dbm) + bytes(16)
    radio = bytes([1, 2, 2 | 8, 73]) + bytes(12)
    s = f.state(radio + slot(128, 147_080_000, f.NO_LEVEL) + slot(1, 444_525_000, f.NO_LEVEL) + slot(16 | 4, 144_390_000, -63))
    assert (s["dry"], s["low"], s["tx"], s["kiss"], s["battery"]) == (True, True, False, False, 73)
    assert not s["slots"]["A"]["on"] and s["slots"]["B"]["hz"] == 444_525_000
    c = s["slots"]["C"]
    assert (c["hz"], c["held"], c["open"], c["dbm"]) == (144_390_000, True, True, -63)
    assert f.state(b"\x01") is None
