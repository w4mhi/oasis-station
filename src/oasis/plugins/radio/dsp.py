"""The receiver's numpy DSP primitives. Pure: no I/O, threads or subprocess.

Every stage is a whole-array operation and every FIR a matmul (strided view
plus `@`, into BLAS); a per-sample Python loop would be orders slower. State is
the hard part: the rotator's phase, each FIR's history and the discriminator's
previous sample must carry across blocks, or the seam clicks at the block rate
(every 54.6 ms), which no single-block test can see.
"""
import numpy as np

# rtl_sdr writes unsigned 8-bit I/Q. 127.4 is the R820T's empirical centre;
# the wrong one is a DC offset the rotator parks mid-passband.
_U8_CENTRE = 127.4
_U8_SCALE = 128.0


def u8_lut():
    """The 256-entry table that turns raw bytes into floats in one gather."""
    return ((np.arange(256, dtype=np.float32) - _U8_CENTRE) / _U8_SCALE)


def to_complex(raw, lut):
    """Raw u8 I/Q bytes -> complex64 baseband samples.

    `raw` must hold an even number of bytes; the view would otherwise straddle a
    sample. Returns a NEW array (the gather allocates), so callers may keep it.
    """
    if raw.size % 2:
        raise ValueError("raw u8 buffer must hold whole I/Q pairs")
    return lut[raw].view(np.complex64)


def lowpass(ntaps, cutoff_norm, beta=8.0):
    """Windowed-sinc low-pass, unity DC gain, float32. No scipy needed.

    beta 8 gives ~60 dB stopband. cutoff_norm is a fraction of the SAMPLE RATE
    (not Nyquist), so decimating by D wants 0.5/D.
    """
    if ntaps < 2:
        raise ValueError("a filter needs at least 2 taps")
    n = np.arange(ntaps, dtype=np.float64) - (ntaps - 1) / 2.0
    h = np.sinc(2.0 * cutoff_norm * n) * np.kaiser(ntaps, beta)
    return (h / h.sum()).astype(np.float32)


class RealFIR:
    """Real FIR with history across blocks. The audio-side twin of Decimator.

    Not Decimator(taps, 1): its complex taps would double the arithmetic on
    real audio. The T-1 sample history is required, as in Decimator.
    """

    def __init__(self, taps):
        self.taps = np.asarray(taps, dtype=np.float32)
        self._tail = np.zeros(self.taps.size - 1, dtype=np.float32)

    def __call__(self, x):
        buf = np.concatenate((self._tail, np.asarray(x, dtype=np.float32)))
        t = self.taps.size
        if buf.size < t:
            self._tail = buf
            return np.zeros(0, dtype=np.float32)
        out = np.convolve(buf, self.taps, mode="valid")
        self._tail = buf[-(t - 1):] if t > 1 else buf[:0]
        return out.astype(np.float32)


class Rotator:
    """Shifts a channel to baseband, keeping phase continuous across blocks.

    A phase restarted per block buzzes at 18 Hz. `_phase` is wrapped into
    [0, 2pi) so float64 keeps its precision.
    """

    def __init__(self, shift_hz, sample_rate):
        self.sample_rate = float(sample_rate)
        self._phase = 0.0
        self._step = 0.0
        self._phasor = None
        self.set_shift(shift_hz)

    def set_shift(self, shift_hz):
        """Retune WITHIN the window. This is the cheap kind of tuning: no dongle
        is touched, so it takes effect on the next block with no mute."""
        self.shift_hz = float(shift_hz)
        self._step = -2.0 * np.pi * self.shift_hz / self.sample_rate
        self._phasor = None                    # rebuilt lazily for the new step

    def __call__(self, x):
        """Rotate one block. The step*k phasor is cached per (step, length):
        computing it every block cost more than the rest of the chain."""
        n = x.size
        if self._phasor is None or self._phasor.size != n:
            ramp = np.arange(n, dtype=np.float64)
            self._phasor = np.exp(1j * self._step * ramp).astype(np.complex64)
        out = x * self._phasor
        out *= np.complex64(np.exp(1j * self._phase))
        self._phase = float((self._phase + self._step * n) % (2.0 * np.pi))
        return out


class Decimator:
    """Polyphase FIR decimation as one matmul, with history across blocks.

    `_tail` carries the T-1 samples a length-T filter needs; without them the
    seam clicks. Complex64 taps make it a single BLAS call.
    """

    def __init__(self, taps, factor):
        if factor < 1:
            raise ValueError("decimation factor must be >= 1")
        self.factor = int(factor)
        self.taps = np.asarray(taps, dtype=np.complex64)
        self._tail = np.zeros(self.taps.size - 1, dtype=np.complex64)
        self._carry = 0            # inputs consumed into the next block's phase

    def __call__(self, x):
        buf = np.concatenate((self._tail, np.asarray(x, dtype=np.complex64)))
        t = self.taps.size
        if buf.size < t:
            self._tail = buf
            return np.zeros(0, dtype=np.complex64)
        windows = np.lib.stride_tricks.sliding_window_view(buf, t)
        # Slice, never fancy-index: a slice is a view, fancy indexing copies
        # the whole (nout, taps) matrix. Starting at _carry keeps the
        # decimation phase continuous across the seam.
        sel = windows[self._carry::self.factor]
        out = sel @ self.taps
        self._carry = self._carry + sel.shape[0] * self.factor - windows.shape[0]
        self._tail = buf[-(t - 1):] if t > 1 else buf[:0]
        return out


class FMDemod:
    """Quadrature FM discriminator, continuous across blocks.

    angle(x[n] * conj(x[n-1])); `_last` carries x[n-1] across the block seam.
    """

    def __init__(self):
        self._last = np.complex64(0)

    def __call__(self, x):
        x = np.asarray(x, dtype=np.complex64)
        if x.size == 0:
            return np.zeros(0, dtype=np.float32)
        prev = np.empty(x.size, dtype=np.complex64)
        prev[0] = self._last
        prev[1:] = x[:-1]
        self._last = x[-1]
        return np.angle(x * np.conj(prev)).astype(np.float32)


# De-emphasis time constants, not interchangeable. FM discriminator noise rises
# as f-squared; undoing the transmitter's pre-emphasis pushes that hiss down.
# 750 us is amateur/land-mobile NBFM; 75 us is Americas broadcast (Europe 50).
DEEMPHASIS_US = {"NFM": 750.0, "WFM": 75.0}

# Makeup gain restores unity at this frequency, or the RC takes ~13 dB out of
# speech. A fixed gain, not an AGC, which would pump up the hiss in dead air.
DEEMPHASIS_REF_HZ = 550.0


def deemphasis_makeup(micros, ref_hz=DEEMPHASIS_REF_HZ):
    """The linear gain that returns `ref_hz` to unity through an RC of `micros`.

    750 us needs +8.9 dB, 75 us +0.3 dB.
    """
    return float(np.sqrt(1.0 + (2.0 * np.pi * ref_hz * micros * 1e-6) ** 2))


class Deemphasis:
    """One-pole RC low-pass, continuous across blocks.

    y[n] = a*x[n] + (1-a)*y[n-1], the discrete RC after a hardware discriminator.
    `_last` carries y across blocks, or every block ticks.
    """

    def __init__(self, sample_rate, micros, makeup=None):
        self.sample_rate = float(sample_rate)
        self.micros = float(micros)
        self.makeup = (deemphasis_makeup(self.micros) if makeup is None
                       else float(makeup))
        tau = self.micros * 1e-6
        # a = 1 - exp(-1/(tau*fs)): ~0.0270 at 48 kHz and 750 us, corner ~212 Hz.
        self.a = float(1.0 - np.exp(-1.0 / (tau * self.sample_rate)))
        self._last = 0.0

    def __call__(self, x):
        x = np.asarray(x, dtype=np.float32)
        if x.size == 0:
            return x
        # No scipy on this station; a one-pole recursion is four lines.
        out = np.empty(x.size, dtype=np.float32)
        y = self._last
        a = self.a
        for i in range(x.size):
            y += a * (float(x[i]) - y)
            out[i] = y
        self._last = y
        # Makeup after the recursion, so the state stays on the input's scale.
        return out * np.float32(self.makeup)


# Squelch timing, starting values. It closes HYSTERESIS below where it opens,
# holds full gain for HOLD after the level drops, fades in over ATTACK and out
# over RELEASE (a cubic tail); a block is judged in FRAME pieces.
SQUELCH_HYSTERESIS_DB = 3.0
SQUELCH_HOLD_S = 0.080
SQUELCH_ATTACK_S = 0.008
SQUELCH_RELEASE_S = 0.125
SQUELCH_FRAME_S = 0.010


class Squelch:
    """RF-level gate with hysteresis, hold and faded edges, across blocks.

    Reads the channel, never the audio (see Engine.set_squelch). Judged every
    10 ms, not per block, so a mid-block key-up keeps its first syllable.
    Envelopes are closed-form per frame; hold and release are kept in seconds
    so a mode change mid-fade carries on.
    """

    def __init__(self):
        self._level_open = True      # starts open: the floor threshold is "off"
        self._hold_s = 0.0
        self._release_s = 0.0        # time left in a fade out; 0 = none running
        self._release_from = 0.0
        self._gain = 1.0

    @property
    def open(self):
        """True while anything is audible: level, hold, or the fade out."""
        return self._level_open or self._hold_s > 0.0 or self._gain > 1e-3

    def __call__(self, audio, rate, channel, threshold_db):
        audio = np.asarray(audio, dtype=np.float32)
        channel = np.asarray(channel)
        if audio.size == 0:
            return audio
        frames = int(round(audio.size / float(rate) / SQUELCH_FRAME_S))
        frames = max(1, min(frames, audio.size, max(channel.size, 1)))
        # array_split on both maps frames by time, so WFM's 240 kHz channel
        # can drive its 48 kHz audio.
        env = np.concatenate([
            self._frame(a.size, float(rate), channel_power_db(c), threshold_db)
            for a, c in zip(np.array_split(audio, frames),
                            np.array_split(channel, frames))])
        return audio * env

    def _frame(self, n, fs, level_db, threshold_db):
        if self._level_open:
            self._level_open = level_db >= threshold_db - SQUELCH_HYSTERESIS_DB
        else:
            self._level_open = level_db >= threshold_db
        if self._level_open:
            self._hold_s = SQUELCH_HOLD_S
            self._release_s = 0.0
            return self._attack(n, fs)
        parts = []
        held = min(n, int(np.ceil(self._hold_s * fs)))
        if held:
            # Open through the hold, so a fade in under way keeps rising.
            parts.append(self._attack(held, fs))
            # Ended by count, not subtraction: float residue would leave the
            # rest of the frame unemitted and shorten the block.
            self._hold_s = 0.0 if held < n else max(0.0, self._hold_s - held / fs)
        rest = n - held
        if rest and self._hold_s <= 0.0:
            if self._release_s <= 0.0 and self._gain > 0.0:
                self._release_s, self._release_from = SQUELCH_RELEASE_S, self._gain
            if self._release_s > 0.0:
                faded = min(rest, int(np.ceil(self._release_s * fs)))
                t = self._release_s - np.arange(1, faded + 1, dtype=np.float64) / fs
                curve = self._release_from * (np.clip(t, 0.0, None) / SQUELCH_RELEASE_S) ** 3
                parts.append(curve.astype(np.float32))
                self._release_s -= faded / fs
                if self._release_s <= 1e-9:
                    self._release_s, self._gain = 0.0, 0.0
                else:
                    self._gain = float(curve[-1])
                rest -= faded
            if rest:
                parts.append(np.zeros(rest, dtype=np.float32))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def _attack(self, n, fs):
        """Exponential approach to unity from wherever the gain is now."""
        k = np.arange(1, n + 1, dtype=np.float64)
        curve = 1.0 - (1.0 - self._gain) * np.exp(-k / (SQUELCH_ATTACK_S * fs))
        self._gain = float(curve[-1])
        return curve.astype(np.float32)


# A level is judged in LEVEL_FRAME_S frames. AM: 100 % modulation lands at
# AM_PEAK; the carrier is the envelope's mean over AM_CARRIER_S, jumping to a
# frame AM_JUMP times over it, or under it for AM_FALL_S (longer than a bass trough).
LEVEL_FRAME_S = 0.010
AM_PEAK = 0.707
AM_CARRIER_S = 0.3
AM_JUMP = 2.0
AM_FALL_S = 0.050
# SSB and CW: the envelope's peak lands at SSB_PEAK. The level goes up at once,
# down over SSB_DECAY_S, and at once after SSB_HANG_S under 1/SSB_FALL of it
# (a weaker station; a pause between words is shorter).
SSB_PEAK = 0.707
SSB_DECAY_S = 2.0
SSB_FALL = 2.0
SSB_HANG_S = 0.3
# The gain stops rising under this many times the channel's noise (AM: the
# carrier, SSB: the peak): an empty channel is hiss ~22 dB under full scale.
AM_KNEE = 4.0
SSB_KNEE = 6.3
_SILENT = 1e-9


class _Level:
    """A level followed frame by frame, its state crossing blocks.

    A step up to a frame `rise` times over it (and to the next ones while they
    still rise: a key-up inside a frame), a step down after `fall_s` spent
    `fall` times under it, slowly (`slow_s`) between. `read` reads a frame.
    """

    def __init__(self, rate, read, rise, fall, slow_s, fall_s):
        self.rate = float(rate)
        self._read, self._rise, self._fall, self._slow_s = read, rise, fall, slow_s
        self._fall_n = self.rate * fall_s
        self._value = 0.0
        self._low = 0                            # samples spent `fall` under the level
        self._rising = False                     # the last frame was a step up

    def __call__(self, env):
        frames = max(1, int(round(env.size / (self.rate * LEVEL_FRAME_S))))
        edges = np.linspace(0, env.size, frames + 1).astype(int)
        level = np.empty(env.size, dtype=np.float32)
        v, low, rising = self._value, self._low, self._rising
        for a, b in zip(edges[:-1], edges[1:]):
            now = float(self._read(env[a:b]))
            low = low + (b - a) if now * self._fall < v else 0
            if now > self._rise * v or low >= self._fall_n or (rising and now > v):
                rising = now > v
                v, low = now, 0
                level[a:b] = v                   # a step, not a ramp: no overshoot on key-up
            else:
                rising = False
                after = v + (1.0 - np.exp(-(b - a) / (self.rate * self._slow_s))) * (now - v)
                level[a:b] = np.linspace(v, after, b - a, endpoint=False)
                v = after
        self._value, self._low, self._rising = v, low, rising
        return level


class AMDemod:
    """Envelope over its own carrier, continuous across blocks.

    |x| alone is the RF level, not audio: dividing by the carrier leaves the
    modulation depth, whatever the signal's strength. `noise` is the channel's
    noise RMS (0: not known, and an empty channel is then hiss at full level).
    """

    def __init__(self, rate):
        self._carrier = _Level(rate, np.mean, AM_JUMP, AM_JUMP, AM_CARRIER_S, AM_FALL_S)

    def __call__(self, x, noise=0.0):
        env = np.abs(np.asarray(x, dtype=np.complex64)).astype(np.float32)
        if env.size == 0:
            return env
        carrier = self._carrier(env)
        heard = carrier > _SILENT
        out = np.zeros(env.size, dtype=np.float32)
        over = np.maximum(carrier[heard], np.float32(float(noise) * AM_KNEE))
        out[heard] = (env[heard] - carrier[heard]) / over * np.float32(AM_PEAK)
        return np.clip(out, -1.0, 1.0)


class SSBDemod:
    """Real part of a sideband-selected signal over its own peak, continuous across blocks.

    The real part alone is the RF level, as |x| was for AM. Never past
    SSB_PEAK: the level is never under its frame's peak. `noise` as in AMDemod.
    """

    def __init__(self, rate):
        self._level = _Level(rate, np.max, 1.0, SSB_FALL, SSB_DECAY_S, SSB_HANG_S)

    def __call__(self, x, noise=0.0):
        x = np.asarray(x, dtype=np.complex64)
        if x.size == 0:
            return np.zeros(0, dtype=np.float32)
        level = self._level(np.abs(x).astype(np.float32))
        over = np.maximum(level, np.float32(max(float(noise) * SSB_KNEE, _SILENT)))
        return np.ascontiguousarray(x.real / over * np.float32(SSB_PEAK), dtype=np.float32)


def spectrum(x, window, navg=4, floor_db=-120.0):
    """Averaged power spectrum in dBFS, DC in the middle.

    Averages up to `navg` segments; a block too short for one returns the floor.
    """
    n = window.size
    have = min(navg, x.size // n)
    if have < 1:
        return np.full(n, floor_db, dtype=np.float32)
    acc = np.zeros(n, dtype=np.float32)
    for k in range(have):
        seg = x[k * n:(k + 1) * n] * window
        acc += np.abs(np.fft.fftshift(np.fft.fft(seg))).astype(np.float32)
    mag = acc / (have * n)
    return np.maximum(20.0 * np.log10(mag + 1e-12), floor_db).astype(np.float32)


def channel_power_db(x):
    """RMS of a complex channel in dBFS: the S-meter's reading.

    Never S-units: the dongle has no calibrated gain reference.
    """
    x = np.asarray(x, dtype=np.complex64)
    if x.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean((x.real.astype(np.float64) ** 2)
                                + (x.imag.astype(np.float64) ** 2))))
    return 20.0 * np.log10(rms + 1e-12)
