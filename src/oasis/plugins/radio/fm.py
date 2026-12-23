"""A Pluto's IQ as rtl_fm's output: FM audio, 48 kHz s16, for a decoder that
reads rtl_fm (direwolf). Shared by the APRS FEED and BENCH's TUNE.

The channel sits a quarter of the IQ rate above the LO (the Pluto leaks its LO
at DC): tuning(freq) gives the LO and the rate to prepare the radio with.
"""

RATE = 48000
DECIM = 48                  # 2,304,000 IQ samples/s: the AD9361's floor is 2,083,333
SCALE = 16384.0             # rtl_fm's scale: full deviation is about half of int16


def tuning(freq_hz, rate=RATE, decim=DECIM):
    """(LO, IQ rate) that put freq_hz a quarter of the rate above the LO."""
    iq = rate * decim
    return int(freq_hz) - iq // 4, iq


class Demodulated:
    """read(n) gives n bytes of s16 audio, demodulated from the radio's IQ stream."""

    def __init__(self, stream, source, rate=RATE, decim=DECIM, block_s=0.05):
        from oasis.plugins.radio import dsp
        iq = rate * decim
        self.stream, self.source = stream, source
        self.block = int(iq * block_s) * source.bytes_per_iq
        self.rot = dsp.Rotator(iq // 4, iq)
        self.dec = dsp.Decimator(dsp.lowpass(16 * decim, 0.5 / decim), decim)
        self.fm = dsp.FMDemod()
        self.pending = b""

    def read(self, n):
        import numpy as np
        while len(self.pending) < n:
            raw = self.stream.read(self.block)
            if not raw:
                break
            audio = self.fm(self.dec(self.rot(self.source.to_complex(raw))))
            self.pending += np.clip(audio * (SCALE / np.pi), -32768, 32767).astype("<i2").tobytes()
        out, self.pending = self.pending[:n], self.pending[n:]
        return out
