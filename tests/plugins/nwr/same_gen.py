"""A SAME burst built from the spec, and a decoder for it: the decode path
tested without a transmitter (ported from old oasis's tests/same_gen.py).

AFSK at 520.833 baud (1562.5/3): mark 2083.33 Hz (four cycles a bit), space
1562.5 Hz (three); eight bits a byte, least significant first, no start or
stop bits; sixteen 0xAB bytes of preamble, then the header.
"""
import numpy as np

BAUD = 1562.5 / 3.0
MARK_HZ, SPACE_HZ = BAUD * 4.0, BAUD * 3.0
PREAMBLE = b"\xab" * 16


def bits_of(data):
    return [(byte >> i) & 1 for byte in data for i in range(8)]


def afsk(header, rate, lead_s=1.2):
    bits = bits_of(PREAMBLE + header.encode("ascii"))
    spb = rate / BAUD
    n = int(round(len(bits) * spb))
    which = np.minimum((np.arange(n) / spb).astype(np.int64), len(bits) - 1)
    freq = np.where(np.asarray(bits)[which] == 1, MARK_HZ, SPACE_HZ)
    tone = np.sin(2 * np.pi * np.cumsum(freq) / rate)
    return np.concatenate([np.zeros(int(rate * lead_s)), tone, np.zeros(int(rate * 0.3))])


def fm(audio, rate, offset_hz, deviation_hz=4000.0, amplitude=0.4):
    """Complex IQ of `audio` FM-modulated onto a carrier offset_hz from the tuner."""
    phase = 2 * np.pi * (offset_hz * np.arange(audio.size) / rate + deviation_hz * np.cumsum(audio) / rate)
    return amplitude * np.exp(1j * phase)


def decode(pcm, rate):
    """The bytes carried by s16 AFSK audio: mark/space energy per bit, every
    bit phase and byte alignment tried. Returns the longest run found."""
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
    spb = rate / BAUD
    win = int(spb)
    t = np.arange(win) / rate
    energy = []
    for f in (MARK_HZ, SPACE_HZ):
        k = np.exp(-2j * np.pi * f * t)
        energy.append(np.abs(np.convolve(x, k, mode="valid")))
    d = energy[0] - energy[1]
    best = b""
    for phase in range(0, win, 3):
        idx = (phase + np.arange(int((d.size - phase) / spb)) * spb).astype(int)
        bits = (d[idx] > 0).astype(int)
        for align in range(8):
            b = bits[align:]
            out = bytes(int(sum(b[i + j] << j for j in range(8))) for i in range(0, b.size - 7, 8))
            if b"ZCZC" in out and len(out) > len(best):
                best = out
    return best
