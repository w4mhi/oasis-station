"""The rate ladder and per-mode signal path. Pure like dsp.py: no I/O.

    front end (1.2 or 0.96 Msps) -> 240 kHz IF   everything downstream sees this
        -> /5  -> 48 kHz                      NFM, AM
        -> /20 -> 12 kHz                      USB, LSB, CW
    WFM demodulates AT the IF and decimates its audio: 180 kHz of deviation
    will not fit a 48 kHz channel filter.
"""
import numpy as np

from oasis.plugins.radio import dsp

FRONT_END_RATE = 1_200_000
IF_RATE = 240_000

# The operator's spans, widest (the default) first. A rate must be a multiple
# of IF_RATE and divide the RTL's 28.8 MHz reference exactly. A wider one needs
# more STAGE1_TAPS; 240 kHz would need stage 1 skipped.
FRONT_END_RATES = (1_200_000, 960_000)


def is_front_end_rate(hz):
    """True for a rate the operator is allowed to select."""
    try:
        return int(hz) in FRONT_END_RATES
    except (TypeError, ValueError):
        return False
STAGE1_TAPS = 40
STAGE_TAPS = 40
CHANNEL_TAPS = 97          # 60 dB down 0.9 kHz past the edge at 48 kHz

# CW is tuned this far LOW so the carrier beats as an audible tone.
CW_OFFSET_HZ = 700

# Where full FM deviation lands, as a fraction of full scale (-3 dBFS headroom).
# Known gap: the de-emphasis makeup comes after, so NFM under ~400 Hz still
# clips at legal deviation.
FM_PEAK_TARGET = 0.707

# mode -> channel rate, occupied bandwidth, demodulator, and audio rate.
# `sideband` is +1 upper, -1 lower, 0 none. `deviation_hz` is the nominal peak
# deviation the FM modes are scaled against (75 kHz broadcast, 5 kHz amateur).
# `channel_hz` is the filter before the demodulator (NFM: 5 kHz deviation and
# 3 kHz of audio); without one a mode hears the whole channel rate.
MODES = {
    "WFM": {"deviation_hz": 75_000, "channel_rate": 240_000, "audio_rate": 48_000, "bw": 180_000,
            "demod": "fm", "sideband": 0, "offset_hz": 0, "audio_decim": 5},
    "NFM": {"deviation_hz": 5_000, "channel_rate": 48_000, "audio_rate": 48_000, "bw": 12_500,
            "channel_hz": 16_000, "demod": "fm", "sideband": 0, "offset_hz": 0, "audio_decim": 1},
    # DMR: NFM's channel, its discriminator unfiltered for DSD-FME (oasis-dmr); no de-emphasis.
    "DMR": {"deviation_hz": 5_000, "channel_rate": 48_000, "audio_rate": 48_000, "bw": 12_500,
            "demod": "fm", "sideband": 0, "offset_hz": 0, "audio_decim": 1},
    "AM":  {"channel_rate": 48_000, "audio_rate": 48_000, "bw": 8_000,
            "channel_hz": 8_000, "demod": "am", "sideband": 0, "offset_hz": 0, "audio_decim": 1},
    "USB": {"channel_rate": 12_000, "audio_rate": 12_000, "bw": 2_700,
            "demod": "ssb", "sideband": 1, "offset_hz": 0, "audio_decim": 1},
    "LSB": {"channel_rate": 12_000, "audio_rate": 12_000, "bw": 2_700,
            "demod": "ssb", "sideband": -1, "offset_hz": 0, "audio_decim": 1},
    "CW":  {"channel_rate": 12_000, "audio_rate": 12_000, "bw": 500,
            "demod": "ssb", "sideband": 1, "offset_hz": -CW_OFFSET_HZ,
            "audio_decim": 1},
}

# Hardcoded: only 1, 5 and 20 occur. 20 goes as 5 then 4 because a single /20
# filter at 240 kHz costs more taps than the two stages together.
_STAGE_PLAN = {1: (), 5: (5,), 20: (5, 4)}


def modes():
    """The mode names, in the order the card shows them."""
    return list(MODES.keys())


def mode_info(mode):
    """The row for `mode`, or KeyError naming what was asked for."""
    key = str(mode).upper()
    if key not in MODES:
        raise KeyError(f"unknown mode {mode!r}; known: {', '.join(MODES)}")
    return MODES[key]


def bandpass(rate, low_hz, high_hz, ntaps):
    """A complex band-pass: a real low-pass lifted to the passband's centre.

    One-sided, so it selects a sideband; the real part afterwards is then the
    whole SSB demodulator.
    """
    centre = (low_hz + high_hz) / 2.0
    half = abs(high_hz - low_hz) / 2.0
    proto = dsp.lowpass(ntaps, half / rate)
    n = np.arange(ntaps) - (ntaps - 1) / 2.0
    return (proto * np.exp(2j * np.pi * centre * n / rate)).astype(np.complex64)


def _sideband_taps(rate, sideband, bw, offset_hz):
    """Taps for the sideband filter, or None when the mode has no sideband.

    The tap count follows the fractional bandwidth (CW's 500 Hz needs far more
    than SSB's 2.7 kHz), rounded odd and capped.
    """
    if not sideband:
        return None
    # CW is tuned low, so its tone sits at +CW_OFFSET_HZ; the passband follows.
    centre = -offset_hz if offset_hz else bw / 2.0
    low, high = centre - bw / 2.0, centre + bw / 2.0
    if sideband < 0:
        low, high = -high, -low
    ntaps = int(min(401, max(41, 6.0 * rate / max(bw, 1))))
    return bandpass(rate, low, high, ntaps | 1)


class Chain:
    """One tuned channel: rotate, decimate, filter, demodulate.

    set_mode() rebuilds filters and demodulator but never the rotator: losing
    its phase would click on every mode change.
    """

    def __init__(self, sample_rate=FRONT_END_RATE, mode="NFM", shift_hz=0.0,
                 deemphasis=True):
        self.sample_rate = int(sample_rate)
        self.noise = 0.0            # the channel's noise RMS, the engine's reading (0: not known): AM's and SSB's knee
        self.mpx = None             # WFM: the demodulator's output at the IF, the multiplex RDS rides on
        # On by default, as in a hardware FM receiver; switchable so the raw
        # discriminator output stays reachable for diagnostics.
        self.deemphasis_on = bool(deemphasis)
        if self.sample_rate % IF_RATE:
            raise ValueError(
                f"{self.sample_rate} does not divide to the {IF_RATE} Hz IF")
        self._shift_hz = float(shift_hz)
        self.rotator = dsp.Rotator(0.0, self.sample_rate)
        d1 = self.sample_rate // IF_RATE
        self.stage1 = dsp.Decimator(dsp.lowpass(STAGE1_TAPS, 0.5 / d1), d1)
        self.set_mode(mode)

    # ── configuration ────────────────────────────────────────────────────
    @property
    def mode(self):
        return self._mode

    @property
    def audio_rate(self):
        return MODES[self._mode]["audio_rate"]

    @property
    def channel_rate(self):
        return MODES[self._mode]["channel_rate"]

    @property
    def bandwidth(self):
        return MODES[self._mode]["bw"]

    def set_mode(self, mode):
        info = mode_info(mode)
        self._mode = str(mode).upper()
        total = IF_RATE // info["channel_rate"]
        if total not in _STAGE_PLAN:
            raise ValueError(f"no decimation plan for /{total}")
        self.stages = [dsp.Decimator(dsp.lowpass(STAGE_TAPS, 0.5 / f), f)
                       for f in _STAGE_PLAN[total]]
        taps = _sideband_taps(info["channel_rate"], info["sideband"],
                              info["bw"], info["offset_hz"])
        self.sideband = dsp.Decimator(taps, 1) if taps is not None else None
        width = info.get("channel_hz")
        self.channel_filter = (dsp.Decimator(dsp.lowpass(CHANNEL_TAPS, 0.5 * width / info["channel_rate"]), 1)
                               if width else None)
        self._demod = (dsp.FMDemod() if info["demod"] == "fm"
                       else dsp.AMDemod(info["channel_rate"]) if info["demod"] == "am"
                       else dsp.SSBDemod(info["channel_rate"]))
        self._demod_kind = info["demod"]
        af = info["audio_decim"]
        self.audio_stage = (dsp.Decimator(dsp.lowpass(STAGE_TAPS, 0.5 / af), af)
                            if af > 1 else None)
        # Gain staging at the demodulator, so the filters downstream get input
        # on a known scale. De-emphasis runs at the audio rate (after WFM's
        # audio decimator) and only for FM; on AM or SSB it would just muffle.
        dev = info.get("deviation_hz")
        self.demod_gain = (FM_PEAK_TARGET / (2.0 * np.pi * dev / info["channel_rate"])
                           if dev else 1.0)
        us = dsp.DEEMPHASIS_US.get(self._mode)
        self.deemphasis = (dsp.Deemphasis(info["audio_rate"], us)
                           if us else None)
        # Re-apply the shift: CW's offset is part of it, and it changes with mode.
        self.set_shift(self._shift_hz)

    def set_deemphasis(self, on):
        """Turn de-emphasis on or off. Takes effect on the next block.

        Bypassed, never rebuilt: a reset state would step audibly on re-enable.
        """
        self.deemphasis_on = bool(on)

    def set_shift(self, hz):
        """Tune WITHIN the window. Cheap: no dongle is touched and no filter is
        rebuilt, so it takes effect on the next block with no mute."""
        self._shift_hz = float(hz)
        self.rotator.set_shift(self._shift_hz + MODES[self._mode]["offset_hz"])

    @property
    def shift_hz(self):
        return self._shift_hz

    # ── the signal path ──────────────────────────────────────────────────
    def process(self, iq):
        """One block of complex64 baseband -> (audio float32, channel complex64).

        The channel is returned because the S-meter and squelch read RF: an
        empty channel demodulates to full-scale noise.
        """
        base = self.rotator(iq)
        x = self.stage1(base)
        for st in self.stages:
            x = st(x)
        if self.channel_filter is not None:
            x = self.channel_filter(x)
        if self._demod_kind == "fm":
            audio = self._demod(x) * np.float32(self.demod_gain)
        elif self._demod_kind == "am":
            audio = self._demod(x, self.noise)
        else:
            x = self.sideband(x) if self.sideband is not None else x
            audio = self._demod(x, self.noise)
        if self.audio_stage is not None:
            self.mpx = audio                    # WFM: the 240 kHz multiplex, before it becomes audio (RDS)
            # WFM only: the audio is decimated, through the complex decimator
            # (one tested carry beats a real twin that can drift apart).
            audio = self.audio_stage(
                audio.astype(np.complex64)).real.astype(np.float32)
        if self.deemphasis is not None and self.deemphasis_on:
            audio = self.deemphasis(audio)
        return audio, x
