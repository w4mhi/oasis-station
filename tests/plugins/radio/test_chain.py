"""plugins/radio/chain.py -- the rate ladder and mode assembly.

skipUnless(numpy) for the same reason as the dsp tests: CI installs flask,
gunicorn and psutil only.
"""
import pytest  # noqa: E402

# The DSP runs on the system Python with Debian's python3-numpy; the project
# venv has none, so these run where numpy is (the Pi, a numpy venv) and skip here.
pytest.importorskip("numpy")

import unittest

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:                                   # pragma: no cover
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from oasis.plugins.radio import chain, dsp


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class LadderTests(unittest.TestCase):
    def test_front_end_divides_to_the_if(self):
        # The whole design rests on one IF rate. If this ever fails, some rate
        # was changed without the ladder being re-checked.
        self.assertEqual(chain.FRONT_END_RATE % chain.IF_RATE, 0)
        self.assertEqual(chain.FRONT_END_RATE // chain.IF_RATE, 5)

    def test_every_mode_divides_exactly(self):
        # An inexact division means a resampler, and there is deliberately none.
        for name, info in chain.MODES.items():
            with self.subTest(mode=name):
                self.assertEqual(chain.IF_RATE % info["channel_rate"], 0, name)
                self.assertIn(chain.IF_RATE // info["channel_rate"],
                              chain._STAGE_PLAN, name)
                self.assertEqual(info["channel_rate"] % info["audio_rate"], 0)

    def test_unknown_mode_says_what_it_knows(self):
        with self.assertRaises(KeyError) as cm:
            chain.mode_info("FT8")
        self.assertIn("FT8", str(cm.exception))

    def test_rejects_a_rate_that_does_not_reach_the_if(self):
        with self.assertRaises(ValueError):
            chain.Chain(sample_rate=1_000_000)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class BandpassTests(unittest.TestCase):
    def test_it_is_one_sided(self):
        # A real filter cannot tell +1 kHz from -1 kHz, which is the entire
        # difference between USB and LSB.
        taps = chain.bandpass(12_000, 300, 2_700, 121)
        resp = np.fft.fftshift(np.abs(np.fft.fft(taps, 2048)))
        freqs = np.fft.fftshift(np.fft.fftfreq(2048, 1 / 12_000))
        upper = resp[(freqs > 300) & (freqs < 2700)].max()
        lower = resp[(freqs < -300) & (freqs > -2700)].max()
        self.assertGreater(20 * np.log10(upper / (lower + 1e-12)), 40.0)

    def test_cw_passband_sits_on_the_beat_note(self):
        # CW is tuned CW_OFFSET_HZ low so the carrier lands as an audible tone;
        # the filter has to be where the tone is, not where the carrier was.
        info = chain.mode_info("CW")
        taps = chain._sideband_taps(info["channel_rate"], info["sideband"],
                                    info["bw"], info["offset_hz"])
        resp = np.fft.fftshift(np.abs(np.fft.fft(taps, 4096)))
        freqs = np.fft.fftshift(np.fft.fftfreq(4096, 1 / info["channel_rate"]))
        self.assertAlmostEqual(float(freqs[int(np.argmax(resp))]),
                               chain.CW_OFFSET_HZ, delta=60.0)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ChainTests(unittest.TestCase):
    @staticmethod
    def _tone(freq_hz, n, rate=chain.FRONT_END_RATE, dev=0.0):
        t = np.arange(n) / rate
        if dev:                       # an FM carrier with a 1 kHz modulation
            ph = 2 * np.pi * freq_hz * t + (dev / 1000.0) * np.sin(2 * np.pi * 1000 * t)
        else:
            ph = 2 * np.pi * freq_hz * t
        return np.exp(1j * ph).astype(np.complex64)

    def test_audio_rate_matches_the_mode(self):
        c = chain.Chain(mode="NFM")
        self.assertEqual(c.audio_rate, 48_000)
        c.set_mode("CW")
        self.assertEqual(c.audio_rate, 12_000)
        self.assertEqual(c.channel_rate, 12_000)

    def test_output_length_tracks_the_audio_rate(self):
        n = 1 << 16
        for mode, rate in (("NFM", 48_000), ("AM", 48_000), ("USB", 12_000)):
            with self.subTest(mode=mode):
                c = chain.Chain(mode=mode)
                audio, _ = c.process(self._tone(0.0, n))
                expected = n * rate / chain.FRONT_END_RATE
                self.assertAlmostEqual(audio.size, expected, delta=6)

    def test_wfm_demodulates_at_the_if_and_decimates_after(self):
        # The path that is shaped differently from every other mode.
        c = chain.Chain(mode="WFM")
        audio, ch = c.process(self._tone(0.0, 1 << 16, dev=50_000))
        self.assertAlmostEqual(audio.size, (1 << 16) * 48_000 / chain.FRONT_END_RATE,
                               delta=12)
        self.assertGreater(ch.size, audio.size)      # channel is at 240 kHz

    def test_the_chain_survives_a_block_boundary(self):
        # Every stateful piece at once: rotator phase, two decimator carries and
        # the discriminator's last sample. One long block == two short ones.
        #
        # MODULATED, not a bare carrier. A pure carrier shifted to exactly DC
        # demodulates to zero, and angle() of a numerically-zero sample flips
        # between +pi and -pi on nothing at all -- the first version of this
        # test failed on four samples of 1e-9 amplitude inside the filter's
        # ramp-up, which said nothing about continuity. With real modulation the
        # output is a real tone and a broken seam would show as a real step.
        # The leading samples are still skipped: they are the filters filling.
        n = 1 << 15
        x = self._tone(37_000.0, n, dev=3_000.0)
        one, _ = chain.Chain(mode="NFM", shift_hz=37_000.0).process(x)
        c = chain.Chain(mode="NFM", shift_hz=37_000.0)
        a, _ = c.process(x[:11_111])
        b, _ = c.process(x[11_111:])
        two = np.concatenate((a, b))
        self.assertEqual(one.size, two.size)
        self.assertGreater(float(np.abs(one[200:]).max()), 1e-3,
                           "the test signal must actually modulate something")
        np.testing.assert_allclose(one[200:], two[200:], atol=1e-4)

    def test_am_and_nfm_hear_their_channel_and_not_the_next_one(self):
        # Both heard the whole 48 kHz the decimator leaves: `bw` was only a label.
        n = 1 << 16
        for mode, next_hz in (("AM", 8_333.0), ("AM", 25_000.0), ("NFM", 12_500.0), ("NFM", 25_000.0)):
            with self.subTest(mode=mode, next_hz=next_hz):
                _, own = chain.Chain(mode=mode).process(self._tone(0.0, n))
                _, other = chain.Chain(mode=mode).process(self._tone(next_hz, n))
                self.assertLess(dsp.channel_power_db(other[500:]), dsp.channel_power_db(own[500:]) - 40)

    def test_the_channel_filter_keeps_what_the_station_sends(self):
        # AM's 3 kHz of voice either side; NFM's 5 kHz deviation with 3 kHz of audio (16 kHz, Carson).
        n = 1 << 16
        for mode, hz in (("AM", 3_000.0), ("NFM", 7_000.0)):
            with self.subTest(mode=mode):
                _, own = chain.Chain(mode=mode).process(self._tone(0.0, n))
                _, edge = chain.Chain(mode=mode).process(self._tone(hz, n))
                self.assertAlmostEqual(dsp.channel_power_db(edge[500:]), dsp.channel_power_db(own[500:]), delta=0.5)

    def test_am_carries_a_sixth_of_the_noise_it_did(self):
        rng = np.random.default_rng(8)
        n = 1 << 17
        x = (0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))).astype(np.complex64)
        _, whole = chain.Chain(mode="DMR").process(x)        # the 48 kHz channel, unfiltered
        _, am = chain.Chain(mode="AM").process(x)
        self.assertAlmostEqual(dsp.channel_power_db(whole) - dsp.channel_power_db(am[500:]), 7.8, delta=1.5)

    def test_dmr_and_wfm_are_not_filtered(self):
        # DSD-FME takes the discriminator as it is; WFM's channel is the IF itself.
        for mode in ("DMR", "WFM", "USB", "CW"):
            self.assertIsNone(chain.Chain(mode=mode).channel_filter, mode)

    def test_a_shift_brings_an_offset_carrier_to_the_centre(self):
        # Tuning within the window is a rotator shift and nothing else.
        n = 1 << 16
        c = chain.Chain(mode="NFM", shift_hz=100_000.0)
        _, ch = c.process(self._tone(100_000.0, n))
        from oasis.plugins.radio import dsp
        self.assertGreater(dsp.channel_power_db(ch), -3.0)
        c.set_shift(0.0)
        _, off = c.process(self._tone(100_000.0, n))
        # Past the filters' ring-down of the carrier that was on the dial.
        self.assertLess(dsp.channel_power_db(off[200:]), dsp.channel_power_db(ch) - 20)

    def test_cw_offset_is_folded_into_the_shift(self):
        c = chain.Chain(mode="NFM", shift_hz=1_000.0)
        self.assertAlmostEqual(c.rotator.shift_hz, 1_000.0)
        c.set_mode("CW")
        self.assertAlmostEqual(c.rotator.shift_hz, 1_000.0 - chain.CW_OFFSET_HZ)
        self.assertAlmostEqual(c.shift_hz, 1_000.0)   # the dial did not move

    def test_mode_change_keeps_the_rotator(self):
        # Rebuilding it would click every time a mode button was pressed.
        c = chain.Chain(mode="NFM")
        before = c.rotator
        c.set_mode("AM")
        self.assertIs(c.rotator, before)


def _fm_block(n=24000, dev=2500.0):
    """A 1 kHz tone on an FM carrier at the front-end rate."""
    t = np.arange(n) / float(chain.FRONT_END_RATE)
    ph = 2 * np.pi * dev * np.cumsum(np.sin(2 * np.pi * 1000 * t)) / chain.FRONT_END_RATE
    return (0.3 * np.exp(1j * ph)).astype(np.complex64)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class DeemphasisWiringTests(unittest.TestCase):
    """Which modes get the filter, and whether the switch survives the rebuilds."""

    def test_only_the_fm_modes_have_one(self):
        # AM and the SSB modes were never pre-emphasised, so applying the
        # inverse would just muffle them; DMR goes to DSD-FME unfiltered.
        for mode in chain.modes():
            c = chain.Chain(chain.FRONT_END_RATE, mode=mode)
            want_fm = mode in ("NFM", "WFM")
            self.assertEqual(c.deemphasis is not None, want_fm, mode)

    def test_narrowband_and_broadcast_get_different_constants(self):
        self.assertEqual(chain.Chain(mode="NFM").deemphasis.micros, 750.0)
        self.assertEqual(chain.Chain(mode="WFM").deemphasis.micros, 75.0)

    def test_it_is_built_at_the_audio_rate_not_the_if(self):
        """WFM demodulates at the 240 kHz IF and decimates its audio after, so a
        filter built on channel_rate would have the wrong coefficient by 5x --
        the same filter, five times too slow."""
        c = chain.Chain(mode="WFM")
        self.assertEqual(c.deemphasis.sample_rate, c.audio_rate)
        self.assertNotEqual(c.audio_rate, c.channel_rate)   # or it proves nothing

    def test_the_switch_actually_changes_the_audio(self):
        iq = _fm_block()
        on = chain.Chain(mode="NFM", deemphasis=True).process(iq)[0]
        off = chain.Chain(mode="NFM", deemphasis=False).process(iq)[0]
        self.assertEqual(on.shape, off.shape)
        self.assertGreater(float(np.max(np.abs(on - off))), 1e-3)

    def test_toggling_does_not_reset_the_filter(self):
        """A rebuild on every toggle would zero the carried state, so each press
        would start the recursion from silence and step audibly up."""
        c = chain.Chain(mode="NFM")
        c.process(_fm_block())
        y = c.deemphasis._last
        c.set_deemphasis(False)
        c.set_deemphasis(True)
        self.assertEqual(c.deemphasis._last, y)

    def test_a_mode_change_keeps_the_switch_off(self):
        c = chain.Chain(mode="NFM", deemphasis=False)
        c.set_mode("WFM")
        self.assertFalse(c.deemphasis_on)
        self.assertIsNotNone(c.deemphasis)     # rebuilt for the new rate

    def test_an_am_detour_does_not_turn_it_back_on(self):
        # set_mode() rebuilds the filter; the SWITCH is separate state and must
        # not ride along with it.
        c = chain.Chain(mode="NFM", deemphasis=False)
        c.set_mode("AM")
        c.set_mode("NFM")
        self.assertFalse(c.deemphasis_on)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class DemodGainStagingTests(unittest.TestCase):
    """Full legal deviation must land at the same place in every FM mode.

    It did not. An FM discriminator emits radians per sample and daemon.py maps
    1.0 rad to full scale, so what full scale MEANT depended on the channel
    rate: NFM's 5 kHz at 48 kHz is 0.654 and fine, WFM's 75 kHz at 240 kHz is
    1.963 and clips at half the legal deviation. Measured on a live 100.7:
    17.37% of samples pinned, in runs up to 42 samples.
    """

    def test_full_deviation_lands_on_the_target_in_every_fm_mode(self):
        for mode in ("NFM", "WFM"):
            c = chain.Chain(mode=mode)
            dev = chain.MODES[mode]["deviation_hz"]
            rad = 2 * np.pi * dev / c.channel_rate
            self.assertAlmostEqual(rad * c.demod_gain, chain.FM_PEAK_TARGET,
                                   places=6, msg=mode)

    def test_the_target_leaves_headroom(self):
        # A station at its legal peak must not reach the rail: noise and click
        # transients ride on top of the modulation.
        self.assertLess(chain.FM_PEAK_TARGET, 1.0)
        self.assertGreater(chain.FM_PEAK_TARGET, 0.5)   # or it is just quiet

    def test_the_modes_that_are_not_frequency_modulated_are_untouched(self):
        # AM and the SSB modes set their own level (dsp.AMDemod, dsp.SSBDemod);
        # scaling them against a deviation they do not have is meaningless.
        for mode in ("AM", "USB", "LSB", "CW"):
            self.assertEqual(chain.Chain(mode=mode).demod_gain, 1.0, mode)
            self.assertIsNone(chain.MODES[mode].get("deviation_hz"), mode)

    def test_a_weak_am_station_is_as_loud_as_a_strong_one(self):
        # End to end: -46 dBFS on the dial (.46, 2026-11-16) gave audio 56 dB under full scale.
        n = chain.FRONT_END_RATE // 2
        t = np.arange(n) / float(chain.FRONT_END_RATE)
        for carrier in (0.005, 0.5):
            with self.subTest(carrier=carrier):
                x = (carrier * (1.0 + 0.8 * np.sin(2 * np.pi * 1000 * t))).astype(np.complex64)
                audio, _ = chain.Chain(mode="AM").process(x)
                tail = audio[audio.size // 2:]
                self.assertAlmostEqual(float(np.abs(tail).max()), 0.8 * dsp.AM_PEAK, delta=0.05)

    def test_a_weak_sideband_station_is_as_loud_as_a_strong_one(self):
        # End to end, a tone where each mode hears it: 1 kHz up, 1 kHz down, and on the dial for CW.
        n = chain.FRONT_END_RATE // 2
        t = np.arange(n) / float(chain.FRONT_END_RATE)
        for mode, hz in (("USB", 1000.0), ("LSB", -1000.0), ("CW", 0.0)):
            for level in (0.005, 0.5):
                with self.subTest(mode=mode, level=level):
                    x = (level * np.exp(2j * np.pi * hz * t)).astype(np.complex64)
                    audio, _ = chain.Chain(mode=mode).process(x)
                    tail = audio[audio.size // 2:]
                    self.assertAlmostEqual(float(np.abs(tail).max()), dsp.SSB_PEAK, delta=0.05)

    def test_an_empty_am_channel_is_quieter_once_the_chain_knows_its_noise(self):
        rng = np.random.default_rng(6)
        n = chain.FRONT_END_RATE
        x = (0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))).astype(np.complex64)
        c = chain.Chain(mode="AM")
        bare, channel = c.process(x)
        c.noise = float(np.sqrt(np.mean(np.abs(channel) ** 2)))
        hiss, _ = c.process(x)
        drop = 20 * np.log10(float(bare[bare.size // 2:].std()) / float(hiss[hiss.size // 2:].std()))
        self.assertAlmostEqual(drop, 20 * np.log10(dsp.AM_KNEE), delta=1.0)

    def test_broadcast_is_scaled_down_and_narrowband_barely_moves(self):
        # The whole point: WFM was the broken one. NFM was already near the
        # target by accident, so it must not lurch.
        self.assertLess(chain.Chain(mode="WFM").demod_gain, 0.5)
        self.assertAlmostEqual(chain.Chain(mode="NFM").demod_gain, 1.0, delta=0.15)

    def test_a_full_deviation_station_no_longer_clips(self):
        """End to end, through the real chain, at the real clip point."""
        for mode, dev, rate in (("WFM", 75_000, chain.FRONT_END_RATE),
                                ("NFM", 5_000, chain.FRONT_END_RATE)):
            n = 48_000
            t = np.arange(n) / float(rate)
            # A single tone at full deviation is the worst case the mode allows.
            ph = 2 * np.pi * dev * np.cumsum(np.sin(2 * np.pi * 400 * t)) / rate
            iq = (0.5 * np.exp(1j * ph)).astype(np.complex64)
            c = chain.Chain(rate, mode=mode, deemphasis=False)
            audio = c.process(iq)[0][500:]           # past the cold start
            self.assertLess(float(np.abs(audio).max()), 1.0,
                            f"{mode} clips a station at its legal deviation")

    def test_the_gain_is_applied_to_the_audio_and_not_to_the_channel(self):
        # The S-meter and the squelch read the channel, and both are calibrated
        # in dBFS against the RF. Scaling that would move every threshold.
        iq = _fm_block()
        a1, ch1 = chain.Chain(mode="NFM").process(iq)
        c = chain.Chain(mode="NFM")
        c.demod_gain = 1.0
        a2, ch2 = c.process(iq)
        self.assertLess(float(np.max(np.abs(ch1 - ch2))), 1e-9, "the channel moved")
        self.assertGreater(float(np.max(np.abs(a1 - a2))), 1e-6, "the audio did not")


if __name__ == "__main__":
    unittest.main()
