"""ANTENNA SWEEP on the Pluto: rtl_power's work, done here.

The band is covered in hops of 2.4 MS/s; each hop keeps only 0.05..0.45 of
the rate above the LO (never DC, never the filter's edge), so hops advance
by 0.4 of the rate. One reader runs the whole sweep; between hops only the LO
is written, and the samples of the first SETTLE_S after are dropped. Each hop
averages Hann-windowed spectra for its share of the dwell; the power is then
gathered into the asked bins. The levels are the radio's own scale, as
rtl_power's are: only differences between sweeps mean something.
"""
import math
import subprocess

GAIN_CHOICES = (0, 10, 20, 30, 40, 50, 60, 70)
DEFAULT_GAIN = 40
RATE = 2_400_000
KEEP = (0.05, 0.45)          # of the rate, above the LO
SETTLE_S = 0.25
MIN_HOP_S = 0.2
MAX_NFFT = 65536
MIN_HZ, MAX_HZ = 70_000_000, 6_000_000_000


def clamp_gain(gain):
    try:
        g = float(gain)
    except (TypeError, ValueError):
        return DEFAULT_GAIN
    return min(GAIN_CHOICES, key=lambda c: abs(c - g))


def hops(lo_hz, hi_hz, rate=RATE):
    """The LO of each hop, lowest first."""
    width = (KEEP[1] - KEEP[0]) * rate
    n = max(1, math.ceil((hi_hz - lo_hz) / width))
    return [int(lo_hz - KEEP[0] * rate + k * width) for k in range(n)]


def nfft_for(step_hz, rate=RATE):
    """The smallest power of two whose bins are no wider than the asked bin."""
    n = 256
    while rate / n > step_hz and n < MAX_NFFT:
        n *= 2
    return n


def gather(lo_hz, hi_hz, step_hz, pieces):
    """{"lo_hz", "step_hz", "bins"} from [(freqs, power)]: each output bin the mean
    power of what fell in it (a bin nothing fell in, between its neighbours)."""
    import numpy as np
    n = int((hi_hz - lo_hz) // step_hz)
    acc, cnt = np.zeros(n), np.zeros(n)
    for freqs, power in pieces:
        idx = ((np.asarray(freqs) - lo_hz) // step_hz).astype(int)
        ok = (idx >= 0) & (idx < n)
        np.add.at(acc, idx[ok], np.asarray(power)[ok])
        np.add.at(cnt, idx[ok], 1)
    filled = cnt > 0
    if not filled.any():
        return None
    mean = np.where(filled, acc / np.maximum(cnt, 1), 0.0)
    where = np.flatnonzero(filled)
    mean = np.interp(np.arange(n), where, mean[where])
    db = 10 * np.log10(np.maximum(mean, 1e-20))
    return {"lo_hz": int(lo_hz + step_hz // 2), "step_hz": step_hz, "bins": [round(float(v), 2) for v in db]}


def measure(source, popen, lo_hz, hi_hz, step_hz, dwell_s, alive, on_proc=None):
    """The sweep, or None when the radio gave nothing. alive() False stops it."""
    import numpy as np
    rate = RATE
    los = hops(lo_hz, hi_hz, rate)
    per = max(MIN_HOP_S, dwell_s / len(los))
    nfft = nfft_for(step_hz, rate)
    win = np.hanning(nfft).astype(np.float32)
    freqs = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / rate))
    keep = (freqs >= KEEP[0] * rate) & (freqs < KEEP[1] * rate)
    source.prepare(los[0], rate)
    proc = popen(source.argv(los[0], rate), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    if on_proc:
        on_proc(proc)
    bpi = source.bytes_per_iq
    pieces = []
    try:
        for i, lo in enumerate(los):
            if not alive():
                return None
            if i:
                source.retune(lo)
            drop = int(rate * SETTLE_S) * bpi
            while drop > 0:
                got = proc.stdout.read(min(drop, 1 << 20))
                if not got:
                    return None
                drop -= len(got)
            acc, m, want = np.zeros(nfft), 0, int(rate * per) * bpi
            tail = np.zeros(0, dtype=np.complex64)
            while want > 0 and alive():
                raw = proc.stdout.read(min(want, nfft * bpi * 16))
                if not raw:
                    return None
                want -= len(raw)
                x = np.concatenate([tail, source.to_complex(raw)])
                k = x.size // nfft
                if k:
                    blocks = x[: k * nfft].reshape(k, nfft) * win
                    acc += (np.abs(np.fft.fftshift(np.fft.fft(blocks, axis=1), axes=1)) ** 2).sum(axis=0)
                    m += k
                tail = x[k * nfft:]
            if m:
                pieces.append((lo + freqs[keep], (acc / m)[keep]))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass
    return gather(lo_hz, hi_hz, step_hz, pieces)
