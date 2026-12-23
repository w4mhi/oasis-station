"""A channel's level over the noise, from the engine's spectrum (dBFS, DC in
the middle, `dsp.spectrum`). RADIO's squelch and MONITOR read these numbers,
so the dial and every channel watched are judged the same way.

- A channel is its mean power across its width, never its highest bin: on pure
  noise the highest of a dozen bins stands 3-6 dB up, and every empty channel
  looked busy (the memory lamps, 2026-10-17).
- The floor is the 30th percentile of the means of channel-wide blocks across
  the window: most of a window is empty, so a station never becomes the floor,
  and an empty channel is compared with blocks of its own width (it reads 0).
"""
import numpy as np

# RADIO's bandwidths (the panel's BANDWIDTH table), Hz.
BANDWIDTH = {"WFM": 180_000, "NFM": 12_500, "DMR": 12_500, "AM": 8_000, "USB": 2_700, "LSB": 2_700, "CW": 500}
FLOOR_PERCENTILE = 30


def bins_for(bw_hz, span_hz, n):
    """How many of the spectrum's n bins a channel of bw_hz covers (at least 1)."""
    return max(1, int(round(bw_hz / (span_hz / n))))


def _powers(spectrum_db):
    return np.power(10.0, np.asarray(spectrum_db, dtype=np.float64) / 10.0)


def floor_db(spectrum_db, block_bins):
    """The noise one channel-wide block holds: the FLOOR_PERCENTILE of the
    window's blocks' mean powers, in dB."""
    p = _powers(spectrum_db)
    k = max(1, int(block_bins))
    m = p.size // k
    if m < 1:
        return float(10.0 * np.log10(p.mean() + 1e-30))
    means = p[:m * k].reshape(m, k).mean(axis=1)
    return float(10.0 * np.log10(np.percentile(means, FLOOR_PERCENTILE) + 1e-30))


def channel_db(spectrum_db, center_hz, span_hz, hz, bw_hz):
    """A channel's mean power across its width, dB; None outside the window."""
    n = len(spectrum_db)
    t = (hz - (center_hz - span_hz / 2)) / span_hz
    if not 0.0 <= t <= 1.0:
        return None
    k = bins_for(bw_hz, span_hz, n)
    c = int(round(t * (n - 1)))
    lo, hi = max(0, c - k // 2), min(n, c - k // 2 + k)
    if hi <= lo:
        return None
    return float(10.0 * np.log10(_powers(spectrum_db[lo:hi]).mean() + 1e-30))


def over(level_db, noise_db):
    """dB over the noise, never below 0; None when the level is unknown."""
    return None if level_db is None else max(0.0, float(level_db) - float(noise_db))
