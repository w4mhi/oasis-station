"""RDS (plugins/radio/rds.py) against a synthetic station: groups encoded with
their checkwords, differentially and biphase coded, on a 57 kHz subcarrier in a
240 kHz multiplex with a pilot, audio and noise; decoded back."""
import math

import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.radio import rds  # noqa: E402

OFFSET = {"A": 0x0FC, "B": 0x198, "C": 0x168, "C'": 0x350, "D": 0x1B4}


def checkword(info):
    reg = info << 10
    for b in range(25, 9, -1):
        if reg & (1 << b):
            reg ^= rds.POLY << (b - 10)
    return reg & 0x3FF


def block(info, name):
    return (info << 10) | (checkword(info) ^ OFFSET[name])


def group_bits(a, b, c, d, cprime=False):
    out = []
    for info, name in ((a, "A"), (b, "B"), (c, "C'" if cprime else "C"), (d, "D")):
        word = block(info, name)
        out += [(word >> (25 - i)) & 1 for i in range(26)]
    return out


PI = 0x3FB1                              # an RBDS code: K + three letters
PTY = 5


def ps_groups(name):
    name = name.ljust(8)
    return [(PI, (0 << 12) | (PTY << 5) | (1 << 3) | seg, 0xE0E0,
             (ord(name[2 * seg]) << 8) | ord(name[2 * seg + 1])) for seg in range(4)]


def rt_groups(text, ab=0):
    text = (text + "\r").ljust(64)[:64]
    out = []
    for seg in range(16):
        ch = text[seg * 4:seg * 4 + 4]
        out.append((PI, (2 << 12) | (PTY << 5) | (ab << 4) | seg, (ord(ch[0]) << 8) | ord(ch[1]),
                    (ord(ch[2]) << 8) | ord(ch[3])))
        if "\r" in ch:
            break
    return out


def rtplus_groups(artist_at, artist_len, title_at, title_len, running=True):
    app = (11 << 1) | 0                   # RT+ carried in group 11A
    announce = (PI, (3 << 12) | (PTY << 5) | app, 0, rds.RTPLUS_AID)
    raw = (4 << 29) | (artist_at << 23) | ((artist_len - 1) << 17) | (1 << 11) | (title_at << 5) | (title_len - 1)
    tag = (PI, (11 << 12) | (PTY << 5) | (int(running) << 3) | ((raw >> 32) & 7), (raw >> 16) & 0xFFFF, raw & 0xFFFF)
    return [announce, tag]


def ct_group(y, mo, d, hh, mm):
    # MJD from the standard's formula, inverted.
    k = 1 if mo in (1, 2) else 0
    mjd = 14956 + d + int((y - 1900 - k) * 365.25) + int((mo + 1 + k * 12) * 30.6001)
    b = (4 << 12) | (PTY << 5) | (mjd >> 15)
    c = ((mjd & 0x7FFF) << 1) | (hh >> 4)
    dd = ((hh & 0xF) << 12) | (mm << 6) | (1 << 5) | 14            # UTC-7 h
    return (PI, b, c, dd)


def multiplex(groups, snr_db=30.0, seconds=None, seed=1):
    """The groups as a 240 kHz multiplex: differential + biphase BPSK on 57 kHz, a pilot, audio, noise."""
    bits = []
    for g in groups:
        bits += group_bits(*g)
    diff, last = [], 0
    for b in bits:
        last ^= b
        diff.append(last)
    spb = rds.IN_RATE / rds.BIT_RATE
    n = int(len(diff) * spb)
    t = np.arange(n) / rds.IN_RATE
    pos = (np.arange(n) / spb)
    idx = np.minimum(pos.astype(int), len(diff) - 1)
    sym = np.where(np.array(diff)[idx] == 1, 1.0, -1.0)
    chip = np.where((pos % 1) < 0.5, 1.0, -1.0)                           # biphase: + then - for a 1
    bb = sym * chip
    # Shape it: the standard's cosine filter, roughly, by a short moving average.
    bb = np.convolve(bb, np.ones(40) / 40, mode="same")
    rng = np.random.default_rng(seed)
    audio = 0.4 * np.sin(2 * math.pi * 1000 * t) + 0.2 * np.sin(2 * math.pi * 7300 * t)
    pilot = 0.09 * np.sin(2 * math.pi * 19_000 * t)
    sub = 0.04 * bb * np.sin(2 * math.pi * 57_000 * t + 0.7)
    noise = rng.normal(0, 0.04 * 10 ** (-snr_db / 20), n)
    return (audio + pilot + sub + noise).astype(np.float32)


def decode(mpx, chunk=4096):
    dec = rds.Decoder()
    for i in range(0, mpx.size, chunk):
        dec.feed(mpx[i:i + chunk])
    return dec


def test_the_checkword_and_its_syndromes():
    for name in ("A", "B", "C", "C'", "D"):
        assert rds.syndrome(block(0x1234, name)) == rds.SYNDROME[name]
    assert rds.syndrome(block(0x1234, "A") ^ (1 << 7)) != rds.SYNDROME["A"]        # one bit wrong: not A


def test_a_station_name_and_radiotext_come_back():
    text = "Another Artist - Night Drive"
    groups = (ps_groups("KTEST FM") + rt_groups(text)) * 6 + [ct_group(2026, 10, 19, 21, 30)] + ps_groups("KTEST FM") * 2
    dec = decode(multiplex(groups))
    v = dec.view()
    assert v["state"] == "decoding"
    assert v["ps"] == "KTEST FM"
    assert v["rt"] == text
    assert v["pty"] == PTY and v["ms"] is True
    assert v["ct"] == {"utc": "2026-10-19T21:30Z", "offset_min": -420}
    assert v["quality"] > 80


def test_rt_plus_gives_the_artist_and_the_title():
    text = "Another Artist - Night Drive"
    groups = (ps_groups("KTEST FM") + rt_groups(text) + rtplus_groups(0, 14, 17, 11)) * 6
    v = decode(multiplex(groups)).view()
    assert v["artist"] == "Another Artist" and v["title"] == "Night Drive"


def test_the_pi_is_the_code_as_sent():
    v = decode(multiplex(ps_groups("KTEST FM") * 4)).view()
    assert v["pi"] == f"{PI:04X}" and "call" not in v and "name" not in v


def test_a_neighbour_200_khz_off_is_not_the_dial():
    # From the sweep on .46 (dB over the noise; the channel's dB, the louder neighbour's dB).
    assert rds.centred(False, 37.8, -40.0, -70.0)                # 92.5: its own
    assert not rds.centred(False, 8.9, -69.0, -40.0)             # 92.7: 92.5 beside it
    assert not rds.centred(False, 20.3, -50.0, -40.0)            # 102.7: 102.5 is 10 dB up
    assert not rds.centred(False, 0.0, -80.0, None)              # 87.9: nothing on the dial
    assert rds.centred(True, 4.0, -60.0, -58.0)                  # held: a dip, a neighbour within 3 dB
    assert not rds.centred(True, 2.0, -60.0, None)               # gone under 3 dB
    assert rds.centred(True, None, None, None)                   # no reading: as it was


def test_a_mixed_name_never_counts_and_the_separator_goes():
    # .46, 2026-10-19: a station scrolls through its name; pieces of two texts made "BeOK -".
    a, b = ps_groups("KTEST -"), ps_groups("BEST OF")
    mixed = [b[0], b[1], a[2], a[3]]                        # half of one, half of the other: sent once
    groups = a * 3 + mixed + a * 3
    v = decode(multiplex(groups)).view()
    assert v["ps"] == "KTEST"


def test_no_artist_between_songs_nor_from_an_older_text():
    # .46, 2026-10-19: an ad's RadioText got Kiss as its artist: tags of an older text, no item running.
    song, ad = "Another Artist - Night Drive", "Call 555 0100 for a quote today"
    groups = (ps_groups("KTEST FM") + rt_groups(song) + rtplus_groups(0, 14, 17, 11)) * 4
    groups += (ps_groups("KTEST FM") + rt_groups(ad, ab=1)) * 4                        # an ad: no RT+ at all
    v = decode(multiplex(groups)).view()
    assert v["rt"] == ad and v["artist"] is None and v["title"] is None
    groups = (ps_groups("KTEST FM") + rt_groups(song) + rtplus_groups(0, 14, 17, 11, running=False)) * 4
    v = decode(multiplex(groups)).view()
    assert v["rt"] == song and v["artist"] is None                                     # no item running


def test_a_mixed_radiotext_is_never_shown():
    a, b = rt_groups("Citywide Rock station"), rt_groups("Accident? Call the lawyer")
    groups = ps_groups("KTEST FM") + a * 3 + [b[0], b[1]] + a[2:] + a * 2              # b's start over a's end, once
    v = decode(multiplex(groups)).view()
    assert v["rt"] == "Citywide Rock station"


def test_noise_alone_decodes_nothing():
    rng = np.random.default_rng(3)
    dec = decode((0.3 * rng.normal(0, 1, rds.IN_RATE * 4)).astype(np.float32))
    assert dec.view()["state"] == "none"


def test_a_weak_station_reads_slower_never_wrong():
    text = "Another Artist - Night Drive"
    groups = (ps_groups("KTEST FM") + rt_groups(text)) * 6
    v = decode(multiplex(groups, snr_db=6.0, seed=7)).view()
    # Whatever came through is right: a failed block is dropped, never guessed.
    assert v["state"] == "none" or (v["ps"] in ("", "KTEST FM") and (not v["rt"] or text.startswith(v["rt"][:5])))
