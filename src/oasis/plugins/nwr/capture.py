"""The weather watch's DSP. One IQ capture holds all seven NWR channels (they
span 150 kHz; the RTL captures ~1 MHz), so the channel powers come from the
same samples the decoder hears: no rtl_power sweep, no deaf gap, no retune.
Following a channel moves the rotator, never the tuner.

The tuner sits a quarter of the rate below the band so no channel is on DC
(a direct-conversion radio leaks its LO there: 26 dB on .46's Pluto).

Audio: 22,050 Hz (multimon-ng's EAS rate), s16 scaled as rtl_fm scales it
(+/-pi -> +/-16384), which the decoder was measured against.
"""
import statistics

import numpy as np

from oasis.plugins.radio import dsp

# The NWS's channel numbers, which are not in frequency order (162.550 is WX1).
CHANNELS = (("WX2", 162_400_000), ("WX4", 162_425_000), ("WX5", 162_450_000), ("WX3", 162_475_000),
            ("WX6", 162_500_000), ("WX7", 162_525_000), ("WX1", 162_550_000))
BAND_CENTRE_HZ = 162_475_000
AUDIO_HZ = 22_050
RATES = {"rtl": AUDIO_HZ * 46, "pluto": AUDIO_HZ * 96}      # 1,014,300 and 2,116,800
HALF_WIDTH_HZ = 8_000            # an NBFM channel's power is integrated, not read at its centre bin
FFT_N = 8192
MEASURE_S = 1.0
# Weak: the followed channel stands less than this above the median of the
# other six. Old oasis measured a live transmitter at 15 dB at fixed gain and
# an empty band within 0.2 dB (scan.py, .46 and pi5draws).
WEAK_DB = 1.0
FULL_SCALE_DB = 50.0             # the meter's full scale: ten LEDs of 5 dB (20 dB is the best seen)
# Auto follows the strongest at start and stays while it is there; it moves
# only when another channel has stood SWITCH_DB above it for SWITCH_S, so two
# live transmitters never trade places mid-message.
SWITCH_DB = 6.0
SWITCH_S = 30.0


def name(hz):
    return next((n for n, h in CHANNELS if h == hz), None)


def channel_powers(iq, rate, lo_hz):
    """{channel hz: dB} from one block of complex IQ, each channel's power
    integrated over +/-HALF_WIDTH_HZ (an FM carrier moves between bins)."""
    x = np.asarray(iq)[:FFT_N]
    if x.size < FFT_N:
        return {}
    spec = np.abs(np.fft.fftshift(np.fft.fft(x * np.hanning(FFT_N)))) ** 2
    offsets = (np.arange(FFT_N) - FFT_N // 2) * (rate / FFT_N)
    return {hz: float(10 * np.log10(spec[np.abs(offsets - (hz - lo_hz)) <= HALF_WIDTH_HZ].sum() + 1e-30))
            for _, hz in CHANNELS}


def margin(powers, hz):
    """dB the channel stands above the median of the others, or None."""
    others = [p for h, p in powers.items() if h != hz]
    if hz not in powers or not others:
        return None
    return round(powers[hz] - statistics.median(others), 1)


class Follow:
    """Which channel to demodulate: the pin, or auto (see SWITCH_DB)."""

    def __init__(self, pin=None):
        self.pin, self.hz, self.since = pin, pin, None

    def set_pin(self, pin):
        self.pin, self.since = pin, None
        if pin:
            self.hz = pin

    def update(self, powers, now):
        if self.pin or not powers:
            return self.hz
        best = max(powers, key=powers.get)
        if self.hz is None:
            self.hz = best
        elif best != self.hz and powers[best] - powers[self.hz] >= SWITCH_DB:
            self.since = self.since if self.since is not None else now
            if now - self.since >= SWITCH_S:
                self.hz, self.since = best, None
        else:
            self.since = None
        return self.hz


class Chain:
    """One channel's FM audio from the band's IQ: a listener's, when the channel is
    not the one the decoder follows (that one's audio is reused, at no cost)."""

    def __init__(self, hz, rate, lo):
        decim = rate // AUDIO_HZ
        self.rot = dsp.Rotator(hz - lo, rate)
        self.dec = dsp.Decimator(dsp.lowpass(16 * decim, 0.5 / decim), decim)
        self.fm = dsp.FMDemod()

    def __call__(self, iq):
        return pcm(self.fm(self.dec(self.rot(iq))))


def pcm(audio):
    """FM audio (+/-pi) as s16le, scaled as rtl_fm scales it (+/-16384)."""
    return np.clip(audio * (16384.0 / np.pi), -32768, 32767).astype("<i2").tobytes()


class Watch:
    """IQ in, PCM out; the channel powers measured once a MEASURE_S."""

    def __init__(self, radio, pin=None):
        self.rate = RATES[radio]
        decim = self.rate // AUDIO_HZ
        self.lo = BAND_CENTRE_HZ - self.rate // 4
        self.rot = dsp.Rotator(0.0, self.rate)
        self.dec = dsp.Decimator(dsp.lowpass(16 * decim, 0.5 / decim), decim)
        self.fm = dsp.FMDemod()
        self.follow = Follow(pin)
        self.powers, self.acc, self.blocks, self.measured = {}, None, 0, None
        if pin:
            self.rot.set_shift(pin - self.lo)

    @property
    def channel(self):
        return self.follow.hz

    @property
    def margin(self):
        return margin(self.powers, self.channel) if self.channel else None

    def _measure(self, iq, now):
        p = channel_powers(iq, self.rate, self.lo)
        if not p:
            return
        self.acc = p if self.acc is None else {h: self.acc[h] + v for h, v in p.items()}
        self.blocks += 1
        if self.measured is None:
            self.measured = now
        if now - self.measured >= MEASURE_S:
            self.powers = {h: round(v / self.blocks, 1) for h, v in self.acc.items()}
            self.acc, self.blocks, self.measured = None, 0, now
            was = self.channel
            if self.follow.update(self.powers, now) != was:
                self.rot.set_shift(self.channel - self.lo)

    def set_pin(self, pin):
        self.follow.set_pin(pin)
        if self.channel:
            self.rot.set_shift(self.channel - self.lo)

    def process(self, iq, now):
        """PCM bytes for multimon-ng; none until a channel is chosen."""
        self._measure(iq, now)
        if self.channel is None:
            return b""
        return pcm(self.fm(self.dec(self.rot(iq))))
