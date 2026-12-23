"""services/receiver/common/dsp.py -- numeric tests.

SKIPPED WHERE numpy IS ABSENT, on purpose: CI installs flask, gunicorn and
psutil only, so a hard import here would turn a green build red on a machine
that was never going to have the receiver. The same pattern the satellites
tests use for skyfield.

WHAT THESE ARE REALLY FOR: three pieces of state that must survive a block
boundary -- the rotator's phase, the FIR's history, and the discriminator's
previous sample. Each failure is a click every 54.6 ms, which is inaudible in a
one-block test and obvious by ear on hardware. So every one of them is tested
as "one long block == two short ones".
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
    from oasis.plugins.radio import dsp


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ConversionTests(unittest.TestCase):
    def test_lut_centres_and_scales(self):
        lut = dsp.u8_lut()
        self.assertEqual(lut.shape, (256,))
        self.assertAlmostEqual(float(lut[127]), (127 - 127.4) / 128.0, places=6)
        self.assertLess(abs(float(lut[0])), 1.01)
        self.assertLess(abs(float(lut[255])), 1.01)

    def test_interleaved_pairs_become_complex(self):
        raw = np.array([255, 127, 0, 127], dtype=np.uint8)
        iq = dsp.to_complex(raw, dsp.u8_lut())
        self.assertEqual(iq.dtype, np.complex64)
        self.assertEqual(iq.size, 2)
        self.assertGreater(iq[0].real, 0)      # 255 is above centre
        self.assertLess(iq[1].real, 0)         # 0 is below it

    def test_odd_buffer_is_refused(self):
        # Half an I/Q pair would silently shift every sample after it.
        with self.assertRaises(ValueError):
            dsp.to_complex(np.zeros(3, dtype=np.uint8), dsp.u8_lut())


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class FilterTests(unittest.TestCase):
    def test_unity_dc_gain(self):
        # A decimator that changes the signal's level is a decimator that makes
        # the S-meter lie about how strong the station is.
        for ntaps in (21, 40, 81):
            h = dsp.lowpass(ntaps, 0.1)
            self.assertAlmostEqual(float(h.sum()), 1.0, places=5)

    def test_stopband_is_actually_stopped(self):
        # The whole point of the filter: what it discards must not fold back
        # into what it keeps.
        h = dsp.lowpass(40, 0.1)
        resp = np.abs(np.fft.rfft(h, 4096))
        freqs = np.fft.rfftfreq(4096)
        stop = resp[freqs >= 0.25]
        self.assertLess(20 * np.log10(stop.max() + 1e-12), -40.0)

    def test_too_few_taps_is_refused(self):
        with self.assertRaises(ValueError):
            dsp.lowpass(1, 0.1)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class RotatorTests(unittest.TestCase):
    def test_shifts_a_tone_to_dc(self):
        fs, f0, n = 48000.0, 6000.0, 4096
        t = np.arange(n)
        x = np.exp(2j * np.pi * f0 * t / fs).astype(np.complex64)
        y = dsp.Rotator(f0, fs)(x)
        # Everything should now be at DC: the mean carries all the energy.
        self.assertGreater(abs(complex(y.mean())), 0.99)

    def test_phase_survives_a_block_boundary(self):
        # THE CLICK-EVERY-BLOCK BUG. One long block and two short ones must give
        # the same samples; a rotator that restarts its phase would not.
        fs, n = 48000.0, 2048
        x = (np.random.default_rng(3).standard_normal(n)
             + 1j * np.random.default_rng(4).standard_normal(n)).astype(np.complex64)
        one = dsp.Rotator(3210.0, fs)(x)
        r = dsp.Rotator(3210.0, fs)
        two = np.concatenate((r(x[:700]), r(x[700:])))
        np.testing.assert_allclose(one, two, atol=1e-4)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class DecimatorTests(unittest.TestCase):
    def test_output_rate_matches_the_factor(self):
        d = dsp.Decimator(dsp.lowpass(40, 0.1), 5)
        out = d(np.ones(5000, dtype=np.complex64))
        self.assertAlmostEqual(out.size, 1000, delta=2)

    def test_history_survives_a_block_boundary(self):
        # Without the carried tail every block would start from zeros and the
        # seam would be a click at the block rate.
        taps = dsp.lowpass(33, 0.1)
        rng = np.random.default_rng(7)
        x = (rng.standard_normal(3000) + 1j * rng.standard_normal(3000)).astype(np.complex64)
        one = dsp.Decimator(taps, 5)(x)
        d = dsp.Decimator(taps, 5)
        two = np.concatenate((d(x[:1111]), d(x[1111:])))
        self.assertEqual(one.size, two.size)
        np.testing.assert_allclose(one, two, rtol=1e-4, atol=1e-5)

    def test_zero_factor_is_refused(self):
        with self.assertRaises(ValueError):
            dsp.Decimator(dsp.lowpass(9, 0.2), 0)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class DemodTests(unittest.TestCase):
    def test_fm_recovers_the_right_frequency(self):
        # A constant-frequency tone must demodulate to a CONSTANT, whose value
        # is the frequency. If it comes out wrong, so does every audio pitch.
        fs, f0, n = 48000.0, 1500.0, 4096
        x = np.exp(2j * np.pi * f0 * np.arange(n) / fs).astype(np.complex64)
        out = dsp.FMDemod()(x)
        expected = 2 * np.pi * f0 / fs
        np.testing.assert_allclose(out[1:], expected, rtol=1e-3)

    def test_fm_survives_a_block_boundary(self):
        fs, n = 48000.0, 2000
        x = np.exp(2j * np.pi * 900.0 * np.arange(n) / fs).astype(np.complex64)
        one = dsp.FMDemod()(x)
        f = dsp.FMDemod()
        two = np.concatenate((f(x[:733]), f(x[733:])))
        np.testing.assert_allclose(one[1:], two[1:], atol=1e-5)

    @staticmethod
    def _am(carrier, depth=0.5, tone=900.0, n=24000, fs=48000.0):
        t = np.arange(n) / fs
        return (carrier * (1.0 + depth * np.sin(2 * np.pi * tone * t))).astype(np.complex64)

    def test_am_level_is_the_modulation_not_the_signal(self):
        # Was |x|: a -46 dBFS station came out as -46 dBFS audio (inaudible on .46).
        for carrier in (0.005, 0.5):
            with self.subTest(carrier=carrier):
                out = dsp.AMDemod(48000)(self._am(carrier))[4800:]
                self.assertAlmostEqual(float(np.abs(out).max()), 0.5 * dsp.AM_PEAK, delta=0.02)
                self.assertAlmostEqual(float(out.mean()), 0.0, delta=0.01)

    def test_am_survives_a_block_boundary(self):
        # 40 Hz: one frame's mean is not the carrier, so a forgotten carrier shows.
        x = self._am(0.02, tone=40.0)
        one = dsp.AMDemod(48000)(x)
        d = dsp.AMDemod(48000)
        two = np.concatenate((d(x[:7333]), d(x[7333:])))
        np.testing.assert_allclose(one, two, atol=0.02)

    def test_am_silence_stays_silent(self):
        out = dsp.AMDemod(48000)(np.zeros(4800, dtype=np.complex64))
        np.testing.assert_array_equal(out, 0.0)

    def test_am_a_station_keying_up_is_not_a_bang(self):
        # The carrier average is slow; a station 50 dB over the noise must not
        # be divided by the noise's carrier for a third of a second.
        rng = np.random.default_rng(1)
        noise = (0.001 * (rng.standard_normal(24000) + 1j * rng.standard_normal(24000))).astype(np.complex64)
        d = dsp.AMDemod(48000)
        d(noise)
        out = d(self._am(0.3))
        self.assertLessEqual(float(np.abs(out).max()), 1.0)
        self.assertLess(float(np.abs(out[960:]).max()), 0.5 * dsp.AM_PEAK + 0.05)

    def test_am_a_station_keying_up_inside_a_frame_is_at_its_level_at_once(self):
        # The frame it starts in reads half a carrier; the next, under twice that, was only averaged in.
        x = np.concatenate((self._hiss(24240, 7), self._am(0.3)))
        out = dsp.AMDemod(48000)(x[:48000])[24240 + 960:]
        self.assertAlmostEqual(float(np.abs(out).max()), 0.5 * dsp.AM_PEAK, delta=0.02)
        self.assertAlmostEqual(float(out.mean()), 0.0, delta=0.01)

    def test_am_a_weak_station_after_a_strong_one_is_heard_at_once(self):
        # Tower, then aircraft: the slow average alone holds the tower's carrier for a second.
        # 20 ms blocks: the wait before the fall has to cross seams.
        d = dsp.AMDemod(48000)
        d(self._am(0.3))
        x = self._am(0.01)
        out = np.concatenate([d(x[i:i + 960]) for i in range(0, x.size, 960)])[4800:]
        self.assertAlmostEqual(float(np.abs(out).max()), 0.5 * dsp.AM_PEAK, delta=0.02)
        self.assertAlmostEqual(float(out.mean()), 0.0, delta=0.01)

    def test_am_noise_never_passes_full_scale(self):
        rng = np.random.default_rng(2)
        noise = (0.001 * (rng.standard_normal(24000) + 1j * rng.standard_normal(24000))).astype(np.complex64)
        out = dsp.AMDemod(48000)(noise)
        self.assertLessEqual(float(np.abs(out).max()), 1.0)

    def test_am_hiss_is_under_a_station_once_the_noise_is_known(self):
        # An empty channel came out at -10 dBFS on .46 (2026-11-16), louder than a voice.
        rng = np.random.default_rng(4)
        noise = (0.001 * (rng.standard_normal(48000) + 1j * rng.standard_normal(48000))).astype(np.complex64)
        rms = float(np.sqrt(np.mean(np.abs(noise) ** 2)))
        bare = dsp.AMDemod(48000)(noise)[4800:]
        hiss = dsp.AMDemod(48000)(noise, noise=rms)[4800:]
        self.assertAlmostEqual(20 * np.log10(float(bare.std())), -9.7, delta=1.0)
        self.assertAlmostEqual(20 * np.log10(float(hiss.std())), -9.7 - 20 * np.log10(dsp.AM_KNEE), delta=1.0)

    def test_am_over_the_knee_a_station_keeps_its_level_and_under_it_fades_with_its_strength(self):
        knee = dsp.AM_KNEE * 0.001
        for carrier, level in ((0.02, 1.0), (knee, 1.0), (knee / 2, 0.5)):
            with self.subTest(carrier=carrier):
                out = dsp.AMDemod(48000)(self._am(carrier), noise=0.001)[4800:]
                self.assertAlmostEqual(float(np.abs(out).max()), 0.5 * dsp.AM_PEAK * level, delta=0.02)

    @staticmethod
    def _ssb(level, tones=(1000.0,), n=12000, fs=12000.0):
        # A sideband as the filter leaves it: one complex tone per audio tone.
        t = np.arange(n) / fs
        return (level * sum(np.exp(2j * np.pi * f * t) for f in tones)).astype(np.complex64)

    @staticmethod
    def _hiss(n, seed, level=0.001):
        rng = np.random.default_rng(seed)
        return (level * (rng.standard_normal(n) + 1j * rng.standard_normal(n))).astype(np.complex64)

    def test_ssb_level_is_the_voice_not_the_signal(self):
        # Was the bare real part: a -46 dBFS station came out as -46 dBFS audio, as AM did.
        for level in (0.005, 0.5):
            with self.subTest(level=level):
                out = dsp.SSBDemod(12000)(self._ssb(level))[1200:]
                self.assertAlmostEqual(float(np.abs(out).max()), dsp.SSB_PEAK, delta=0.02)

    def test_ssb_is_never_over_its_peak(self):
        # A station keying up over noise, and a two-tone beat: no sample past SSB_PEAK, nothing clipped.
        d = dsp.SSBDemod(12000)
        d(self._hiss(6000, 1))
        for x in (self._ssb(0.3), self._ssb(0.1, tones=(700.0, 1900.0))):
            self.assertLessEqual(float(np.abs(d(x)).max()), dsp.SSB_PEAK + 1e-4)

    def test_ssb_survives_a_block_boundary(self):
        # A 40 Hz beat: a frame's peak is not the level, so a forgotten level shows.
        x = self._ssb(0.02, tones=(1000.0, 1040.0))
        one = dsp.SSBDemod(12000)(x)
        d = dsp.SSBDemod(12000)
        two = np.concatenate((d(x[:1833]), d(x[1833:])))
        np.testing.assert_allclose(one, two, atol=0.02)

    def test_ssb_silence_stays_silent(self):
        out = dsp.SSBDemod(12000)(np.zeros(1200, dtype=np.complex64))
        np.testing.assert_array_equal(out, 0.0)

    def test_ssb_a_pause_between_words_does_not_bring_the_noise_up(self):
        # 0.1 s of noise 50 dB down, inside the hang: it stays 50 dB down.
        d = dsp.SSBDemod(12000)
        d(self._ssb(0.3))
        gap = d(self._hiss(1200, 2))
        self.assertLess(float(np.abs(gap).max()), 0.02)

    def test_ssb_a_weak_station_after_a_strong_one_is_heard_after_the_hang(self):
        # 20 ms blocks: the hang has to cross seams.
        d = dsp.SSBDemod(12000)
        d(self._ssb(0.3))
        x = self._ssb(0.01)
        out = np.concatenate([d(x[i:i + 240]) for i in range(0, x.size, 240)])
        hang = int(12000 * dsp.SSB_HANG_S)
        self.assertLess(float(np.abs(out[:hang - 240]).max()), 0.1)
        self.assertAlmostEqual(float(np.abs(out[hang + 240:]).max()), dsp.SSB_PEAK, delta=0.02)

    def test_ssb_hiss_is_under_a_station_once_the_noise_is_known(self):
        noise = self._hiss(24000, 5)
        rms = float(np.sqrt(np.mean(np.abs(noise) ** 2)))
        bare = dsp.SSBDemod(12000)(noise)[1200:]
        hiss = dsp.SSBDemod(12000)(noise, noise=rms)[1200:]
        expected = 20 * np.log10(dsp.SSB_PEAK / np.sqrt(2.0) / dsp.SSB_KNEE)
        self.assertAlmostEqual(20 * np.log10(float(hiss.std())), expected, delta=1.0)
        self.assertGreater(float(bare.std()), 1.5 * float(hiss.std()))

    def test_ssb_returns_a_contiguous_float32_array(self):
        # np.real hands back a strided view and every consumer downstream would pay the stride.
        out = dsp.SSBDemod(12000)(self._ssb(0.1))
        self.assertTrue(out.flags["C_CONTIGUOUS"])
        self.assertEqual(out.dtype, np.float32)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class SpectrumTests(unittest.TestCase):
    def test_a_tone_lands_in_its_own_bin(self):
        n, k0 = 256, 20
        x = np.exp(2j * np.pi * k0 * np.arange(n) / n).astype(np.complex64)
        s = dsp.spectrum(x, np.hanning(n).astype(np.float32), navg=1)
        # fftshift puts DC in the middle, so bin k0 sits at n/2 + k0.
        self.assertEqual(int(np.argmax(s)), n // 2 + k0)

    def test_short_block_reports_the_floor_rather_than_zeros(self):
        # Padded zeros would read as a dead band, which is a lie about the air.
        s = dsp.spectrum(np.zeros(8, dtype=np.complex64),
                         np.hanning(64).astype(np.float32), navg=4)
        self.assertEqual(s.size, 64)
        self.assertTrue(np.all(s <= -119.0))

    def test_channel_power_is_dbfs(self):
        x = np.full(512, 0.5 + 0j, dtype=np.complex64)
        self.assertAlmostEqual(dsp.channel_power_db(x), -6.0206, places=3)
        self.assertLess(dsp.channel_power_db(np.zeros(0, dtype=np.complex64)), -100)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class DeemphasisTests(unittest.TestCase):
    """THE FOURTH PIECE OF CARRIED STATE, and the one that fails loudest.

    A recursive filter restarted every block steps from an invented y[n-1] to
    the real one. Measured on a 440 Hz tone split into ten blocks, dropping the
    carry moves samples by 0.41 full-scale -- not a tick like the FIR's, a
    thump, eighteen times a second.
    """

    def test_it_is_the_rc_curve_and_not_merely_a_low_pass(self):
        # A one-pole that is roughly right sounds roughly right and is wrong by
        # the dB that matter, so this pins the response against the closed form
        # rather than against "it went down".
        fs = 48000.0
        for f in (100, 300, 1000, 3000):
            d = dsp.Deemphasis(fs, 750.0, makeup=1.0)
            n = np.arange(int(fs))
            x = np.sin(2 * np.pi * f * n / fs).astype(np.float32)
            y = d(x)
            half = int(fs) // 2          # past the settling transient
            got = 20 * np.log10(np.std(y[half:]) / np.std(x[half:]))
            want = -10 * np.log10(1 + (2 * np.pi * f * 750e-6) ** 2)
            self.assertAlmostEqual(got, want, delta=0.15, msg=f"at {f} Hz")

    def test_one_long_block_equals_many_short_ones(self):
        fs = 48000.0
        n = np.arange(9600)
        x = np.sin(2 * np.pi * 440 * n / fs).astype(np.float32)
        whole = dsp.Deemphasis(fs, 750.0)(x)
        d = dsp.Deemphasis(fs, 750.0)
        blocked = np.concatenate([d(b) for b in np.array_split(x, 10)])
        self.assertLess(float(np.max(np.abs(whole - blocked))), 1e-6)

    def test_the_makeup_cannot_reach_the_filter_state(self):
        """Applied after the recursion, so it scales the output and nothing else.

        Written into the loop it would feed back, and the filter would stop
        being an RC network at all -- a 9 dB error compounding per sample.
        """
        fs = 48000.0
        x = np.sin(2 * np.pi * 300 * np.arange(4800) / fs).astype(np.float32)
        plain = dsp.Deemphasis(fs, 750.0, makeup=1.0)(x)
        scaled = dsp.Deemphasis(fs, 750.0, makeup=4.0)(x)
        self.assertLess(float(np.max(np.abs(scaled - 4.0 * plain))), 1e-5)

    def test_it_takes_the_hiss_out_and_leaves_the_voice(self):
        """The whole point, stated as a measurement.

        Broadband noise through the filter must lose far more above 3.5 kHz
        than a 1 kHz tone does -- that difference IS the improvement, and a
        filter that merely turned everything down would fail here while still
        passing the response test above.
        """
        fs = 48000.0
        rng = np.random.default_rng(11)
        noise = rng.normal(0, 0.2, 48000).astype(np.float32)
        tone = np.sin(2 * np.pi * 1000 * np.arange(48000) / fs).astype(np.float32)
        def band(sig, lo, hi):
            sp = np.abs(np.fft.rfft(sig * np.hanning(sig.size))) ** 2
            fr = np.fft.rfftfreq(sig.size, 1 / fs)
            return np.sqrt(sp[(fr >= lo) & (fr < hi)].mean())
        hiss_drop = 20 * np.log10(
            band(dsp.Deemphasis(fs, 750.0)(noise), 3500, 8000)
            / band(noise, 3500, 8000))
        tone_drop = 20 * np.log10(
            band(dsp.Deemphasis(fs, 750.0)(tone), 950, 1050)
            / band(tone, 950, 1050))
        self.assertLess(hiss_drop, tone_drop - 8.0,
                        "de-emphasis must cost the hiss band far more than the voice")

    def test_broadcast_needs_almost_no_makeup_and_narrowband_needs_plenty(self):
        # One rule, two answers, and the second one falls out rather than being
        # asserted: 75 us barely touches the 550 Hz reference.
        nfm = 20 * np.log10(dsp.deemphasis_makeup(dsp.DEEMPHASIS_US["NFM"]))
        wfm = 20 * np.log10(dsp.deemphasis_makeup(dsp.DEEMPHASIS_US["WFM"]))
        self.assertAlmostEqual(nfm, 8.87, delta=0.1)
        self.assertAlmostEqual(wfm, 0.28, delta=0.1)

    def test_it_never_raises_the_peak_the_way_full_restoration_would(self):
        """The makeup is deliberately BELOW unity in the speech band.

        Restoring 300-2700 Hz exactly costs 13.7 dB, and on the 2026-09-14 net
        take that clipped 1.08% of samples. The chosen reference keeps the gain
        under that, and this asserts the ordering rather than the sample count
        so it holds on any recording.
        """
        self.assertLess(dsp.deemphasis_makeup(750.0),
                        1.0 / (1.0 / np.sqrt(1 + (2 * np.pi * 1000 * 750e-6) ** 2)))


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class SquelchTests(unittest.TestCase):
    """The gate between the channel and the speaker.

    Every test feeds AUDIO OF ONES, so what comes out IS the gain envelope and
    each assertion reads a gain directly. The channel is a constant-amplitude
    complex signal, so its level in dBFS is exactly the number it was built
    from.
    """

    FS = 48000
    THR = -40.0

    def chan(self, dbfs, n):
        return np.full(n, 10 ** (dbfs / 20.0), dtype=np.complex64)

    def ones(self, n):
        return np.ones(n, dtype=np.float32)

    def run_levels(self, sq, levels_ms):
        """[(dbfs, ms), ...] as one continuous stream, in 10 ms blocks."""
        out = []
        for dbfs, ms in levels_ms:
            n = self.FS * ms // 1000
            for a in range(0, n, 480):
                m = min(480, n - a)
                out.append(sq(self.ones(m), self.FS, self.chan(dbfs, m), self.THR))
        return np.concatenate(out)

    def test_muted_not_dropped(self):
        sq = dsp.Squelch()
        y = sq(self.ones(2621), self.FS, self.chan(-90, 2621), self.THR)
        self.assertEqual(y.size, 2621)

    def test_hysteresis_holds_an_open_gate_open(self):
        # 1.5 dB under the threshold: inside the 3 dB band. An open gate must
        # stay open there -- the chatter this exists to stop is a signal
        # fading around the threshold and slicing the audio into pieces.
        sq = dsp.Squelch()
        y = self.run_levels(sq, [(-30, 100), (self.THR - 1.5, 500)])
        self.assertTrue(sq.open)
        self.assertGreater(float(y[-480:].min()), 0.99)

    def test_hysteresis_keeps_a_closed_gate_closed(self):
        sq = dsp.Squelch()
        y = self.run_levels(sq, [(-90, 400), (self.THR - 1.5, 500)])
        self.assertFalse(sq.open)
        self.assertEqual(float(np.abs(y[-self.FS // 2:]).max()), 0.0)

    def test_it_opens_at_the_threshold_not_above_it(self):
        # A hundredth of a dB over, because exactly -40 dBFS computes as
        # -40.0000002 through float32 and the line is not the thing under test.
        sq = dsp.Squelch()
        self.run_levels(sq, [(-90, 400), (self.THR + 0.01, 100)])
        self.assertTrue(sq.open)

    def test_hold_keeps_full_gain_after_the_signal_drops(self):
        sq = dsp.Squelch()
        y = self.run_levels(sq, [(-30, 200), (-90, 400)])
        drop = self.FS * 200 // 1000
        hold = int(self.FS * dsp.SQUELCH_HOLD_S)
        self.assertGreater(float(y[drop:drop + hold].min()), 0.99)

    def test_release_is_a_fade_and_ends_in_silence(self):
        """No step anywhere in the close, and true zero once it is over.

        The largest sample-to-sample change a 125 ms cubic can make is its
        slope at the start, 3/(0.125 * 48000) = 0.0005 per sample. A hard gate
        makes a change of 1.0, which is the click.
        """
        sq = dsp.Squelch()
        y = self.run_levels(sq, [(-30, 200), (-90, 600)])
        self.assertLess(float(np.max(np.abs(np.diff(y)))), 0.001)
        start = self.FS * 200 // 1000 + int(self.FS * dsp.SQUELCH_HOLD_S)
        tail = start + int(self.FS * dsp.SQUELCH_RELEASE_S) + 1
        self.assertTrue(np.all(np.diff(y[start:tail]) <= 1e-7), "release must only fall")
        self.assertEqual(float(np.abs(y[tail:]).max()), 0.0)
        self.assertFalse(sq.open)

    def test_attack_ramps_instead_of_stepping(self):
        sq = dsp.Squelch()
        y = self.run_levels(sq, [(-90, 400), (-30, 200)])
        onset = self.FS * 400 // 1000
        rise = y[onset:]
        # 8 ms time constant: the first sample is a small fraction of full
        # gain, and five time constants later it is there.
        self.assertLess(float(rise[0]), 0.01)
        self.assertGreater(float(rise[int(self.FS * 5 * dsp.SQUELCH_ATTACK_S)]), 0.99)

    def test_a_return_during_the_release_fades_back_up_without_a_click(self):
        sq = dsp.Squelch()
        y = self.run_levels(sq, [(-30, 200), (-90, 140), (-30, 200)])
        self.assertLess(float(np.max(np.abs(np.diff(y)))), 0.02)
        self.assertGreater(float(y[-480:].min()), 0.99)

    def test_it_opens_inside_a_block_not_at_its_edge(self):
        """THE POINT OF THE FRAMES. One level per 54.6 ms block averaged a
        station that keyed up mid-block into the noise before it, so the gate
        stayed shut until the next block and the first syllable was gone."""
        sq = dsp.Squelch()
        sq(self.ones(12000), self.FS, self.chan(-90, 12000), self.THR)  # past hold + fade
        n, onset = 2621, 1440                                          # keys up at 30 ms
        c = np.concatenate([self.chan(-90, onset), self.chan(-30, n - onset)])
        y = sq(self.ones(n), self.FS, c, self.THR)
        self.assertEqual(float(np.abs(y[:onset - 480]).max()), 0.0)
        self.assertGreater(float(y[-1]), 0.9)

    def test_one_long_block_equals_many_short_ones(self):
        # Level changes on a 10 ms boundary, so both splits see the same frames.
        c = np.concatenate([self.chan(-30, 9600), self.chan(-90, 19200)])
        whole = dsp.Squelch()(self.ones(c.size), self.FS, c, self.THR)
        sq = dsp.Squelch()
        blocked = np.concatenate([sq(self.ones(2400), self.FS, part, self.THR)
                                  for part in np.array_split(c, 12)])
        self.assertLess(float(np.max(np.abs(whole - blocked))), 1e-6)

    def test_a_channel_at_a_different_rate_maps_by_time(self):
        # WFM: the channel is the 240 kHz IF and the audio is 48 kHz. The
        # decision must land at the same MOMENT, not the same sample index.
        sq = dsp.Squelch()
        sq(self.ones(4800), self.FS, self.chan(-90, 24000), self.THR)
        c = np.concatenate([self.chan(-30, 12000), self.chan(-30, 12000)])
        y = sq(self.ones(4800), self.FS, c, self.THR)
        self.assertGreater(float(y[-1]), 0.99)


if __name__ == "__main__":
    unittest.main()
