"""How far the APRS tones stand over the hiss, per block of rtl_fm's audio.

On FM our audio level says nothing (no signal is noise as loud as a signal); a
carrier quiets the hiss instead. The mean power density of the tone band
(1200 / 2200 Hz) over a band above any AFSK energy: about 0 dB with no signal.
"""
import numpy as np

RATE = 48000
TONES = (1000, 2400)
HISS = (5000, 9000)
MIN_SAMPLES = 256


class Snr:
    def __init__(self, rate=RATE):
        self.rate = rate
        self._masks = {}

    def _bands(self, n):
        if n not in self._masks:
            f = np.fft.rfftfreq(n, 1 / self.rate)
            self._masks[n] = (np.hanning(n), (f >= TONES[0]) & (f < TONES[1]), (f >= HISS[0]) & (f < HISS[1]))
        return self._masks[n]

    def __call__(self, pcm):
        """dB, one decimal, or None for a block too short or silent to read."""
        x = np.frombuffer(pcm[:len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float64)
        if x.size < MIN_SAMPLES:
            return None
        w, tones, hiss = self._bands(x.size)
        p = np.abs(np.fft.rfft(x * w)) ** 2
        t, h = p[tones].mean(), p[hiss].mean()
        if t <= 0 or h <= 0:
            return None
        return round(float(10 * np.log10(t / h)), 1)
