"""CALIBRATE: how far an SDR hears a known signal from where it is, in ppm.

Tuned with no correction, the reference a quarter of the IQ rate above the LO
(clear of the DC spike), brought to zero, decimated to about 96 kHz and
averaged into 32768-point spectra (about 3 Hz a bin). The channel is the
strongest window of its width within SEARCH_PPM of the reference; its power
centroid over the floor is the offset. A crystal ppm fast hears it low, so
the correction is minus the error (librtlsdr's sign). analyse() is pure;
capture() owns the radio's process. numpy is imported where it is used: the
bench daemon runs it only for a calibration or a Pluto.
"""

TARGET_RATE = 96000
NFFT = 32768
SEARCH_PPM = 100            # stock dongles and the Pluto stay well inside; a TCXO in 2
MIN_SNR_DB = 6.0
SHOW_POINTS = 400           # the spectrum the page draws round the reference
SECONDS = (10, 20, 30)
BW_RANGE = (300, 25000)


def decimation(rate):
    return max(1, int(round(rate / TARGET_RATE)))


def analyse(power, df, freq_hz, bw_hz):
    """{offset_hz, error_ppm, suggested_ppm, snr_db, spectrum} from an averaged,
    zero-centred power spectrum (fftshifted, bin k at (k - n/2) * df), or None
    when no channel stands MIN_SNR_DB over the floor."""
    import numpy as np
    p = np.asarray(power, dtype=float)
    n = p.size
    half = n // 2
    span = min(int(freq_hz * SEARCH_PPM / 1e6 / df) + int(bw_hz / df), half - 1)
    k = max(1, int(round(bw_hz / df)))
    lo, hi = half - span, half + span + 1
    seg = p[lo:hi]
    if seg.size <= k:
        return None
    sums = np.convolve(seg, np.ones(k), mode="valid")          # each window's power
    start = int(np.argmax(sums))
    win = seg[start:start + k]
    rest = np.concatenate([seg[:start], seg[start + k:]])
    floor = float(np.median(rest)) if rest.size else float(np.median(seg))
    if floor <= 0:
        return None
    snr = 10 * np.log10(float(win.sum()) / (floor * k))
    if snr < MIN_SNR_DB:
        return {"snr_db": round(float(snr), 1)}
    over = np.clip(win - floor, 0, None)
    freqs = (np.arange(lo + start, lo + start + k) - half) * df
    offset = float((over * freqs).sum() / over.sum())
    error = offset / freq_hz * 1e6
    step = max(1, (hi - lo) // SHOW_POINTS)
    shown = p[lo:hi][: (hi - lo) // step * step].reshape(-1, step).mean(axis=1)
    return {"offset_hz": round(offset, 1), "error_ppm": round(error, 2), "suggested_ppm": int(round(-error)),
            "snr_db": round(float(snr), 1),
            "spectrum": {"lo_hz": int(round(freq_hz + (lo - half) * df + step * df / 2)), "step_hz": round(step * df, 3),
                         "bins": [round(float(v), 2) for v in 10 * np.log10(np.maximum(shown, 1e-20))]}}


class Spectrum:
    """Averages |FFT|² of zero-centred blocks (Hann), carrying the remainder."""

    def __init__(self, n=NFFT):
        import numpy as np
        self.n, self.np = n, np
        self.win = np.hanning(n).astype(np.float32)
        self.acc = np.zeros(n)
        self.count = 0
        self.tail = np.zeros(0, dtype=np.complex64)

    def add(self, x):
        np = self.np
        x = np.concatenate([self.tail, x])
        m = x.size // self.n
        if m:
            blocks = x[: m * self.n].reshape(m, self.n) * self.win
            self.acc += (np.abs(np.fft.fftshift(np.fft.fft(blocks, axis=1), axes=1)) ** 2).sum(axis=0)
            self.count += m
        self.tail = x[m * self.n:]

    def mean(self):
        return self.acc / max(1, self.count)


def capture(source, popen, freq_hz, seconds, alive, on_proc=None):
    """(power, df) heard round freq_hz over `seconds`, or None when the radio gave
    nothing. alive() False stops early; on_proc(proc) hands the process over so
    a STOP can end it."""
    import subprocess

    from oasis.plugins.radio import dsp
    rate = source.default_rate
    guard = rate // 4
    source.prepare(freq_hz - guard, rate)
    proc = popen(source.argv(freq_hz - guard, rate), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                 start_new_session=True)
    if on_proc:
        on_proc(proc)
    decim = decimation(rate)
    rot = dsp.Rotator(guard, rate)
    dec = dsp.Decimator(dsp.lowpass(16 * decim, 0.45 / decim), decim)
    spec = Spectrum()
    block = int(rate * 0.1) * source.bytes_per_iq
    want = int(rate * seconds) * source.bytes_per_iq
    skip = int(rate * 0.2) * source.bytes_per_iq          # the tuner settling
    got = 0
    try:
        while got < want + skip and alive():
            raw = proc.stdout.read(block)
            if not raw:
                break
            got += len(raw)
            if got <= skip:
                continue
            spec.add(dec(rot(source.to_complex(raw))))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:                   # killed by STOP already, or stuck: kill
            try:
                proc.kill()
            except OSError:
                pass
    if not spec.count:
        return None
    return spec.mean(), rate / decim / NFFT
