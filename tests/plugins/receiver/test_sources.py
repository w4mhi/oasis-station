"""services/receiver/common/sources.py -- the two radios, and what differs.

NO RADIO OF EITHER KIND. The Pluto's only impure part is its attribute writes,
and those go through an injected runner, so every fact this module asserts is
checkable on a laptop with no hardware attached.
"""
import pytest  # noqa: E402

# The DSP runs on the system Python with Debian's python3-numpy; the project
# venv has none, so these run where numpy is (the Pi, a numpy venv) and skip here.
pytest.importorskip("numpy")

import time
import unittest

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:                                   # pragma: no cover
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from oasis.plugins.radio import sources as S


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
# ── a radio that can be asked what it holds ─────────────────────────────────
# The injected runner used to be `calls.append`, which returns None. That was
# enough while prepare() was fire-and-forget; it is not enough now that every
# write is READ BACK, because a runner that cannot answer looks exactly like a
# radio that refused -- and the whole point of the change is telling those two
# apart. This keeps a dict of what was written and replays it, so a test gets
# the argv log AND a radio that behaves like one.
#
# THE QUANTISATION IS REAL, not decoration: the AD9361 lands 1 Hz low on a
# 2.4 MHz request. Baking it in here is what proves the tolerance in
# _attr_matches is doing its job rather than being asserted about in the
# abstract.
class _FakeRadio(object):
    # WHAT THE RADIO HOLDS WHEN IT WILL NOT TAKE A NEW VALUE: its factory
    # defaults, which is what a Pluto that has just been power-cycled answers
    # with. The first version of this fake returned NOTHING for a refused
    # attribute, which models an ABSENT radio -- and the two are the whole
    # distinction the retry logic turns on, so the fake was quietly testing the
    # wrong failure. .46 answered 30720000 every single time.
    POWER_ON = {"sampling_frequency": "30720000", "rf_bandwidth": "18000000", "xo_correction": "40000000"}

    def __init__(self, log, refuse=(), unit_suffix=(), held=None):
        self.log = log
        self.held = dict(self.POWER_ON if held is None else held)
        self.refuse = set(refuse)        # attrs that silently will not take
        self.unit_suffix = set(unit_suffix)   # attrs that read back "N dB"

    def __call__(self, argv):
        self.log.append(argv)
        attr, value = argv[-2], argv[-1]
        # A read has no value: the last token is the attribute name itself.
        if attr in ("voltage0", "voltage1", "altvoltage0", "ad9361-phy"):     # a channel's, or the device's (xo_correction)
            key = value
            held = self.held.get(key)
            if held is None:
                return ""
            if key in self.unit_suffix:
                return "%s dB\n" % held
            return "%s\n" % held
        if attr in self.refuse:
            return ""
        if attr == "sampling_frequency" and str(value) == "2400000":
            self.held[attr] = "2399999"          # what the radio really lands on
        else:
            self.held[attr] = str(value)
        return ""


class TheRtlSourceIsWhatTheEngineAlwaysWas(unittest.TestCase):

    def test_the_command_line_is_unchanged(self):
        argv = S.RtlSource("00000031").argv(145_500_000, 1_200_000)
        self.assertEqual(argv[0], "rtl_sdr")
        self.assertIn("-d", argv)
        self.assertEqual(argv[argv.index("-d") + 1], "00000031")
        self.assertEqual(argv[argv.index("-f") + 1], "145500000")
        self.assertEqual(argv[argv.index("-s") + 1], "1200000")
        self.assertEqual(argv[-1], "-")

    def test_auto_gain_omits_the_flag(self):
        # The trap common/sdr_rx.py measured: `-g auto` parses as 0 dB.
        self.assertNotIn("-g", S.RtlSource("s", gain="auto").argv(1, 1_200_000))

    def test_two_bytes_an_iq_pair(self):
        self.assertEqual(S.RtlSource().bytes_per_iq, 2)

    def test_u8_round_trip_is_centred_on_zero(self):
        # 127/128 straddle the u8 centre, so a buffer of them is ~zero.
        raw = np.full(8, 128, dtype=np.uint8)
        iq = S.RtlSource().to_complex(raw)
        self.assertEqual(iq.size, 4)
        self.assertLess(abs(complex(iq.mean())), 0.02)

    def test_it_takes_an_array_as_well_as_bytes(self):
        src = S.RtlSource()
        a = src.to_complex(np.full(8, 200, dtype=np.uint8))
        b = src.to_complex(np.full(8, 200, dtype=np.uint8).tobytes())
        np.testing.assert_allclose(a, b)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ThePlutoSourceIsAddressedNotEnumerated(unittest.TestCase):

    def test_the_default_uri_is_the_mdns_name(self):
        self.assertEqual(S.PlutoSource().uri, "ip:pluto.local")

    def test_frequency_and_rate_are_not_on_the_command_line(self):
        # They are attribute writes; a reader spawned with them would be a
        # different radio's idea of how tuning works.
        argv = S.PlutoSource().argv(162_550_000, 2_400_000)
        self.assertNotIn("162550000", argv)
        self.assertNotIn("-f", argv)
        self.assertIn("cf-ad9361-lpc", argv)
        self.assertEqual(argv[argv.index("-u") + 1], "ip:pluto.local")

    def test_only_the_first_rx_pair_is_read(self):
        argv = S.PlutoSource().argv(1, 2_400_000)
        self.assertIn("voltage0", argv)
        self.assertIn("voltage1", argv)
        self.assertNotIn("voltage2", argv)      # RX2 shares the one RX_LO
        self.assertNotIn("voltage3", argv)

    def test_four_bytes_an_iq_pair(self):
        self.assertEqual(S.PlutoSource().bytes_per_iq, 4)

    def test_prepare_writes_rate_then_bandwidth_then_lo(self):
        calls = []
        src = S.PlutoSource(run=_FakeRadio(calls))
        src.prepare(162_550_000, 2_400_000)
        self.assertEqual(src.config_errors, [], "a healthy radio must report nothing")
        joined = [" ".join(c) for c in calls]
        self.assertTrue(any("sampling_frequency 2400000" in j for j in joined), joined)
        # THE ANALOG FILTER MATCHES THE DIGITAL WINDOW. It was 0.8 * rate, which
        # left a station tuned more than 960 kHz off centre sitting on a filter
        # skirt the engine had no idea was there.
        self.assertTrue(any("rf_bandwidth 2400000" in j for j in joined), joined)
        self.assertTrue(any("frequency 162550000" in j for j in joined), joined)
        # order: the LO is settled against the filter it will use
        self.assertLess(next(i for i, j in enumerate(joined) if "sampling_frequency" in j),
                        next(i for i, j in enumerate(joined) if "frequency 162550000" in j))

    def test_auto_gain_asks_for_slow_attack(self):
        calls = []
        S.PlutoSource(gain="auto", run=_FakeRadio(calls)).prepare(1, 2_400_000)
        self.assertTrue(any("slow_attack" in " ".join(c) for c in calls))

    def test_oasis_auto_runs_the_radio_manual_at_its_own_gain(self):
        calls = []
        src = S.PlutoSource(gain="auto", run=_FakeRadio(calls))
        src.auto_db = 40
        src.prepare(1, 2_400_000)
        joined = [" ".join(c) for c in calls]
        self.assertFalse(any("slow_attack" in j for j in joined), joined)
        self.assertTrue(any("gain_control_mode manual" in j for j in joined), joined)
        self.assertTrue(any("hardwaregain 40" in j for j in joined), joined)
        calls.clear()
        self.assertTrue(src.set_gain_live(37))                          # a step while the reader runs
        self.assertTrue(any("hardwaregain 37" in " ".join(c) for c in calls), calls)
        self.assertEqual(src.auto_db, 37)

    def test_a_number_asks_for_manual_gain(self):
        calls = []
        S.PlutoSource(gain=40, run=_FakeRadio(calls)).prepare(1, 2_400_000)
        joined = [" ".join(c) for c in calls]
        self.assertTrue(any("gain_control_mode manual" in j for j in joined), joined)
        self.assertTrue(any("hardwaregain 40" in j for j in joined), joined)

    def test_twelve_bits_full_scale_is_2048_not_32768(self):
        # The 24 dB mistake. 2047 is full scale and must read as ~1.0.
        raw = np.array([2047, 0, -2048, 0], dtype="<i2")
        iq = S.PlutoSource().to_complex(raw)
        self.assertAlmostEqual(float(iq[0].real), 0.99951, places=4)
        self.assertAlmostEqual(float(iq[1].real), -1.0, places=4)

    def test_an_odd_tail_is_dropped_not_crashed(self):
        iq = S.PlutoSource().to_complex(np.array([1, 2, 3], dtype="<i2"))
        self.assertEqual(iq.size, 1)

    def test_the_rate_it_really_runs_at_is_one_hertz_low(self):
        # Documented, not hidden: Chain is told 2_400_000 because 2_399_999 does
        # not divide by the 240 kHz IF.
        self.assertEqual(S.PlutoSource().device_rate(2_400_000), 2_399_999)

    def test_the_engines_rtl_rate_is_not_reachable_here(self):
        self.assertNotIn(1_200_000, S.PlutoSource().rates)
        self.assertEqual(S.PlutoSource().default_rate, 2_400_000)

    def test_its_rate_divides_into_the_shared_if(self):
        from oasis.plugins.radio import chain as C
        for hz in S.PlutoSource().rates:
            self.assertEqual(hz % C.IF_RATE, 0, hz)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TheCrystalIsCorrectedFirst(unittest.TestCase):

    def test_the_ppm_becomes_xo_correction_before_the_rate(self):
        calls = []
        radio = _FakeRadio(calls)
        S.PlutoSource(ppm=12, run=radio).prepare(145_825_000, 2_400_000)
        writes = [" ".join(a) for a in calls if a[-1] not in ("xo_correction", "sampling_frequency", "rf_bandwidth",
                                                             "gain_control_mode", "hardwaregain", "frequency", "frequency_available")]
        self.assertTrue(writes[0].endswith("-d ad9361-phy xo_correction 40000480"), writes)
        self.assertEqual(radio.held["xo_correction"], "40000480")
        self.assertEqual(S.pluto_xo(-25), 39999000)
        self.assertEqual(S.source_for("pluto", ppm=7).ppm, 7)

    def test_a_crystal_that_would_not_take_is_reported(self):
        radio = _FakeRadio([], refuse={"xo_correction"})
        src = S.PlutoSource(ppm=5, run=radio)
        src.prepare(145_825_000, 2_400_000)
        self.assertEqual([e["attr"] for e in src.config_errors], ["xo_correction"])


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TheRadioSaysHowFarItTunes(unittest.TestCase):
    """2026-10-19 on .46: tuned to 46.875 MHz on firmware that stops at 70, and the
    remembered station brought it back at every start."""

    CTX = ("hw_model: Analog Devices PlutoSDR Rev.C (Z7010-AD9361)\nfw_version: v0.32-1-g7bdc-dirty\n"
           "ad9361-phy,model: ad9361\n")

    def _radio(self, available):
        def run(argv):
            if argv[-1] == "frequency_available":
                return available
            return self.CTX if argv[-1] == "-C" else ""
        return run

    def test_the_firmwares_range_replaces_the_assumed_one(self):
        src = S.PlutoSource(run=self._radio("[70000000 1 6000000000]\n"))
        self.assertTrue(src.probe())
        self.assertEqual((src.min_hz, src.max_hz), (70_000_000, 6_000_000_000))
        self.assertEqual(src.radio, {"fw": "v0.32-1-g7bdc-dirty", "model": "ad9361",
                                     "hw": "Analog Devices PlutoSDR Rev.C (Z7010-AD9361)",
                                     "range_hz": [70_000_000, 6_000_000_000]})

    def test_a_stock_ad9363_has_no_2m(self):
        src = S.PlutoSource(run=self._radio("[325000000 1 3800000000]\n"))
        src.probe()
        self.assertEqual((src.min_hz, src.max_hz), (325_000_000, 3_800_000_000))

    def test_an_unread_range_leaves_the_assumed_one(self):
        for said in (None, "", "nonsense", "[0 1 0]"):
            src = S.PlutoSource(run=self._radio(said))
            self.assertFalse(src.probe(), said)
            self.assertEqual((src.min_hz, src.max_hz, src.radio), (70_000_000, 6_000_000_000, None))

    def test_prepare_asks_once_and_the_engine_publishes_it(self):
        from oasis.plugins.radio import engine as E
        calls = []
        radio = self._radio("[70000000 1 6000000000]\n")
        src = S.PlutoSource(run=lambda a: calls.append(a) or radio(a))
        src.prepare(147_080_000, 2_400_000)
        src.prepare(147_080_000, 2_400_000)
        self.assertEqual(sum(a[-1] == "frequency_available" for a in calls), 1)
        st = E.Engine(source=src, center_hz=147_080_000, spawn=lambda a: None).status()
        self.assertEqual(st["range_hz"], [70_000_000, 6_000_000_000])
        self.assertEqual(st["radio"]["fw"], "v0.32-1-g7bdc-dirty")

    def test_the_dongle_has_nothing_to_ask(self):
        src = S.RtlSource()
        self.assertFalse(src.probe())
        self.assertIsNone(src.radio)


class TheReceivePortIsAChoiceOfAntenna(unittest.TestCase):

    def test_rx2_reads_its_own_iq_and_sets_its_own_gain(self):
        calls = []
        radio = _FakeRadio(calls, held=dict(_FakeRadio.POWER_ON, rf_port_select="A_BALANCED"))
        src = S.source_for("pluto", gain="45", ppm=0, rx="2")
        src._run = radio
        self.assertEqual(src.argv(144_000_000, 2_400_000)[-2:], ["voltage2", "voltage3"])
        src.prepare(144_000_000, 2_400_000)
        gains = [a for a in calls if "hardwaregain" in a and a[-1] == "45"]
        self.assertTrue(gains and gains[0][-3] == "voltage1", gains)
        self.assertEqual(src.config_errors, [])
        self.assertEqual(S.PlutoSource().argv(144_000_000, 2_400_000)[-2:], ["voltage0", "voltage1"])

    def test_rx2_on_a_one_receiver_pluto_is_said(self):
        src = S.PlutoSource(rx=2, run=_FakeRadio([]))
        src.prepare(144_000_000, 2_400_000)
        self.assertIn("rx2", [e["attr"] for e in src.config_errors])


class ChoosingOne(unittest.TestCase):

    def test_empty_and_rtl_both_mean_the_dongle(self):
        for spec in (None, "", "rtl", "rtl-sdr"):
            self.assertIsInstance(S.source_for(spec, serial="31"), S.RtlSource)

    def test_pluto_takes_the_default_uri(self):
        self.assertEqual(S.source_for("pluto").uri, "ip:pluto.local")

    def test_pluto_with_a_uri(self):
        self.assertEqual(S.source_for("pluto:ip:192.168.3.2").uri, "ip:192.168.3.2")

    def test_a_typo_is_refused_not_silently_rtl(self):
        # A misspelling that fell back to the dongle would look like a Pluto
        # that does not work.
        with self.assertRaises(ValueError):
            S.source_for("plutoo")



@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ThroughTheRealEngine(unittest.TestCase):
    """The engine driving a Pluto, with a fake process and no radio.

    This is the test the whole abstraction exists for: the three RTL facts the
    engine used to state as constants -- the command line, the bytes per block,
    and the u8 conversion -- all come from the source now, and getting any one
    of them wrong here is silent. A half-length block read does not raise; it
    just drifts.
    """

    def _engine(self):
        from oasis.plugins.radio import engine as E

        class Proc:
            def __init__(self, data):
                self.stdout = _Stream(data)
                self.stderr = _Stream(b"")
                self.returncode = None
            def poll(self): return None
            def kill(self): self.returncode = -9
            def wait(self, timeout=None): return -9

        class _Stream:
            def __init__(self, data): self._d, self._p = data, 0
            def read(self, n):
                out = self._d[self._p:self._p + n]; self._p += len(out); return out
            def readline(self): return b""
            def close(self): pass

        self._Proc, self._Stream = Proc, _Stream
        return E

    def test_a_pluto_block_is_four_bytes_a_pair_and_converts_as_s12(self):
        E = self._engine()
        src = S.PlutoSource(run=lambda argv: None)
        eng = E.Engine(source=src, center_hz=162_550_000, spawn=lambda a: None)
        self.assertEqual(eng.sample_rate, 2_400_000)          # the source's default
        self.assertEqual(eng.chain.sample_rate, 2_400_000)
        # 2.4 MHz divides by 10 into the shared 240 kHz IF -- the whole point
        from oasis.plugins.radio import chain as C
        self.assertEqual(eng.sample_rate // C.IF_RATE, 10)
        # one block of int16 pairs, mid-scale, must survive _process
        raw = np.zeros(E.BLOCK_SAMPLES * 2, dtype="<i2").tobytes()
        self.assertEqual(len(raw), E.BLOCK_SAMPLES * src.bytes_per_iq)
        eng._process(raw, 0.0)
        self.assertEqual(eng.spectrum_seq, 1)

    def test_the_rtl_default_is_untouched(self):
        E = self._engine()
        eng = E.Engine(serial="00000031", spawn=lambda a: None)
        self.assertEqual(eng.sample_rate, 1_200_000)
        self.assertEqual(eng.argv()[0], "rtl_sdr")
        self.assertEqual(eng.status()["source"], "rtl")

    def test_a_pluto_refuses_the_rtls_rate_and_the_rtl_refuses_the_plutos(self):
        E = self._engine()
        pluto = E.Engine(source=S.PlutoSource(run=lambda a: None), spawn=lambda a: None)
        with self.assertRaises(ValueError):
            pluto.set_sample_rate(1_200_000)
        rtl = E.Engine(serial="s", spawn=lambda a: None)
        with self.assertRaises(ValueError):
            rtl.set_sample_rate(2_400_000)

    def test_prepare_runs_before_every_spawn(self):
        E = self._engine()
        order = []
        # A RADIO THAT ANSWERS, because prepare() reads every write back now.
        # `order.append` alone returns None, which reads as a radio refusing --
        # correct behaviour, three retries deep, and six seconds of backoff in
        # a test that is only about ORDERING.
        _radio = _FakeRadio([])
        src = S.PlutoSource(run=lambda argv: (order.append("attr"), _radio(argv))[1])
        eng = E.Engine(source=src, spawn=lambda argv: order.append("spawn") or self._Proc(b""))
        eng.start()
        for _ in range(200):
            if "spawn" in order:
                break
            time.sleep(0.01)
        eng.stop()
        self.assertIn("spawn", order, order)
        self.assertEqual(order[0], "attr", order[:4])

    def test_the_pluto_reaches_6m_only_when_its_firmware_says_so(self):
        E = self._engine()
        unasked = E.Engine(source=S.PlutoSource(run=lambda a: None),
                           center_hz=145_000_000, spawn=lambda a: None)
        with self.assertRaises(ValueError):
            unasked.tune(50_100_000)               # 6 m, under the 70 MHz assumed until asked
        src = S.PlutoSource(run=lambda a: "[46875001 1 6000000000]\n" if a[-1] == "frequency_available" else "")
        self.assertTrue(src.probe())
        pluto = E.Engine(source=src, center_hz=145_000_000, spawn=lambda a: None)
        pluto.tune(50_100_000)
        rtl = E.Engine(serial="s", center_hz=145_000_000, spawn=lambda a: None)
        with self.assertRaises(ValueError):
            rtl.tune(2_000_000_000)                # past the R820T's 1.766 GHz


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TheChannelMustNotSitOnTheLocalOscillator(unittest.TestCase):
    """The 144.390 bug: a direct-conversion radio leaks its LO into DC.

    Measured on .46 -- tuned to 144.390 with the front end centred on it, the DC
    bin read 26 dB over the median noise floor and 2 m came out as garbage. With
    the stand-off the channel sits AT the median and the leak, still +17 dB, is
    600 kHz away from it.
    """

    def test_the_dongle_still_centres_on_the_dial(self):
        from oasis.plugins.radio import engine as E
        eng = E.Engine(serial="42", center_hz=146_000_000, spawn=lambda a: None)
        eng.tune(144_390_000)
        self.assertEqual(eng.tuned_hz - eng.center_hz, 0)

    def test_the_pluto_stands_off_a_quarter_of_the_window(self):
        from oasis.plugins.radio import engine as E
        eng = E.Engine(source=S.PlutoSource(run=lambda a: None),
                       center_hz=146_000_000, spawn=lambda a: None)
        eng.tune(144_390_000)
        # NOT exactly the guard: 144.390 is already inside the window this engine
        # came up with, so tune() rotates rather than recentring. What must be
        # true is only ever that the channel is not ON the oscillator.
        self.assertNotEqual(eng.tuned_hz - eng.center_hz, 0)
        self.assertTrue(eng.in_window(144_390_000))
        self.assertAlmostEqual(eng.chain.shift_hz, eng.tuned_hz - eng.center_hz, places=0)

    def test_the_guard_applies_at_START_UP_and_not_only_on_a_retune(self):
        # The first fix guarded tune() alone, so a daemon told --freq 144.390M
        # came up centred exactly on it and the very first thing the operator
        # heard was the fault it was meant to cure. Caught on the radio, not here.
        from oasis.plugins.radio import engine as E
        eng = E.Engine(source=S.PlutoSource(run=lambda a: None),
                       center_hz=144_390_000, spawn=lambda a: None)
        self.assertEqual(eng.tuned_hz - eng.center_hz, 600_000)
        rtl = E.Engine(serial="42", center_hz=144_390_000, spawn=lambda a: None)
        self.assertEqual(rtl.tuned_hz - rtl.center_hz, 0)

    def test_the_stand_off_flips_up_at_the_bottom_of_the_band(self):
        from oasis.plugins.radio import engine as E
        src = S.PlutoSource(run=lambda a: None)
        eng = E.Engine(source=src, center_hz=100_000_000, spawn=lambda a: None)
        eng.tune(src.min_hz + 100_000)
        # THE CENTRE is what the radio is asked for, so the centre is what has to
        # be in range. The window may hang off the bottom over spectrum this
        # tuner was never going to deliver.
        self.assertGreaterEqual(eng.center_hz, src.min_hz)
        self.assertNotEqual(eng.tuned_hz - eng.center_hz, 0)

    def test_the_guard_is_a_quarter_of_whatever_the_rate_is(self):
        self.assertEqual(S.PlutoSource().dc_guard_hz(2_400_000), 600_000)
        self.assertEqual(S.RtlSource().dc_guard_hz(1_200_000), 0)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TheRetuneLandsAheadOfTheTravel(unittest.TestCase):
    """A retune must leave the span in FRONT of the operator, not behind.

    The guard says how FAR from the LO the channel must sit. It has never said
    which SIDE, and _recentre() always chose above -- so on a Pluto, whose guard
    is a quarter of the span, every retune dropped the dial at 75% across the
    window. Tuning up that is 600 kHz before the next retune, then another
    600 kHz, then another, while 1.8 MHz of freshly tuned spectrum sat behind
    the cursor unused. Reported from .46 on FM broadcast, where 600 kHz is six
    steps of the 100 kHz dial and most of a walk between stations.

    25% in from the leading edge is as near that edge as the guard permits: the
    window is centred on the LO, so the channel can never be closer to the rim
    than the stand-off itself.
    """

    SPAN = 2_400_000

    def _pluto(self, center_hz):
        from oasis.plugins.radio import engine as E
        return E.Engine(source=S.PlutoSource(run=lambda a: None),
                        center_hz=center_hz, spawn=lambda a: None)

    def _fraction_across(self, eng):
        lo, hi = eng.window
        return (eng.tuned_hz - lo) / (hi - lo)

    def test_tuning_up_off_the_edge_lands_a_quarter_in_from_the_LEFT(self):
        eng = self._pluto(106_500_000)
        target = eng.window[1] + 100_000          # just past the top edge
        self.assertTrue(eng.tune(target), "this must be a real retune")
        self.assertAlmostEqual(self._fraction_across(eng), 0.25, places=3)

    def test_and_therefore_leaves_the_span_ahead_of_the_dial(self):
        eng = self._pluto(106_500_000)
        eng.tune(eng.window[1] + 100_000)
        lo, hi = eng.window
        self.assertAlmostEqual(hi - eng.tuned_hz, 1_800_000, delta=1)
        self.assertAlmostEqual(eng.tuned_hz - lo, 600_000, delta=1)

    def test_tuning_down_off_the_edge_is_the_mirror(self):
        eng = self._pluto(106_500_000)
        self.assertTrue(eng.tune(eng.window[0] - 100_000))
        self.assertAlmostEqual(self._fraction_across(eng), 0.75, places=3)
        lo, _hi = eng.window
        self.assertAlmostEqual(eng.tuned_hz - lo, 1_800_000, delta=1)

    def test_the_channel_is_still_never_on_the_oscillator(self):
        """The whole reason the stand-off exists, in both directions."""
        eng = self._pluto(106_500_000)
        for target in (eng.window[1] + 100_000, 90_000_000, 300_000_000):
            eng.tune(target)
            self.assertAlmostEqual(abs(eng.tuned_hz - eng.center_hz),
                                   self.SPAN // 4, delta=1, msg=str(target))

    def test_the_dongle_is_untouched_by_any_of_this(self):
        """guard 0 means centred, both directions, as it always was."""
        from oasis.plugins.radio import engine as E
        eng = E.Engine(serial="42", center_hz=146_000_000, spawn=lambda a: None)
        eng.tune(eng.window[1] + 100_000)
        self.assertEqual(eng.tuned_hz - eng.center_hz, 0)
        eng.tune(eng.window[0] - 100_000)
        self.assertEqual(eng.tuned_hz - eng.center_hz, 0)

    def test_start_up_keeps_the_side_it_always_had(self):
        """No travel, no direction to lead — and an existing station's dial must
        not move because this rule was added."""
        eng = self._pluto(144_390_000)
        self.assertEqual(eng.tuned_hz - eng.center_hz, 600_000)

    def test_the_bottom_of_the_band_still_flips_to_a_reachable_LO(self):
        """The fallback is now 'the other side', whichever side we chose."""
        from oasis.plugins.radio import engine as E
        src = S.PlutoSource(run=lambda a: None)
        eng = E.Engine(source=src, center_hz=100_000_000, spawn=lambda a: None)
        eng.tune(src.min_hz + 100_000)
        self.assertGreaterEqual(eng.center_hz, src.min_hz)
        self.assertNotEqual(eng.tuned_hz - eng.center_hz, 0)


if __name__ == "__main__":
    unittest.main()


class AConfigurationThatWouldNotStick(unittest.TestCase):
    """The power-cut failure, and the reason any of this exists.

    2026-09-21: the Pluto lost power, came back at its factory defaults
    (30.72 MS/s, 18 MHz) and the daemon's writes lost the race with its boot.
    prepare() discarded every return code, so the station believed it had set
    2.4 MHz. A MISCONFIGURED RADIO KEEPS DELIVERING -- samples flowed, the
    watchdog saw no stall, status read running:true / stalled:false /
    last_error:null, and the operator found it by ear: hiss on a broadcast
    station, channel power 42 dB below its own reading an hour earlier.

    The ordering left a fingerprint that identified it: rate and bandwidth
    (written first) were at defaults and the LO (written last) was correct --
    the radio woke up part-way through prepare(). Both halves are under test
    here: the race is retried out, and what will not stick is REPORTED.
    """

    def setUp(self):
        """NO REAL SLEEPING IN A UNIT SUITE. The retry ladder is the point of
        several of these, and paying it in wall-clock put six seconds into a
        file that otherwise runs in seventeen milliseconds. The BEHAVIOUR under
        test is how many times it tries, never how long it waits."""
        self._backoff = S.PLUTO_ATTR_BACKOFF_S
        S.PLUTO_ATTR_BACKOFF_S = 0.0

    def tearDown(self):
        S.PLUTO_ATTR_BACKOFF_S = self._backoff

    def test_a_radio_that_is_awake_reports_nothing(self):
        src = S.PlutoSource(run=_FakeRadio([]))
        src.prepare(101_900_000, 2_400_000)
        self.assertEqual(src.config_errors, [])

    def test_the_quantised_rate_is_not_mistaken_for_a_failure(self):
        """Ask for 2 400 000, get 2 399 999. Exact equality would accuse a
        perfectly configured radio on every single write."""
        radio = _FakeRadio([])
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        self.assertEqual(radio.held["sampling_frequency"], "2399999")
        self.assertEqual(src.config_errors, [])

    def test_a_setting_that_will_not_stick_is_reported(self):
        radio = _FakeRadio([], refuse={"sampling_frequency"})
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        attrs = [e["attr"] for e in src.config_errors]
        self.assertEqual(attrs, ["sampling_frequency"])
        self.assertEqual(src.config_errors[0]["want"], "2400000")

    def test_the_report_survives_into_the_engine_status(self):
        """THE CONTRACT. A failure the engine does not publish is a failure the
        card cannot draw, which is the state this station was in."""
        from oasis.plugins.radio import engine as E
        src = S.PlutoSource(run=_FakeRadio([], refuse={"rf_bandwidth"}))
        src.prepare(101_900_000, 2_400_000)
        eng = E.Engine(source=src, spawn=lambda argv: None)
        st = eng.status()
        self.assertIn("config_errors", st, "the engine must publish it at all")
        self.assertEqual([e["attr"] for e in st["config_errors"]], ["rf_bandwidth"])

    def test_a_healthy_engine_publishes_an_empty_list_not_none(self):
        """Empty is "checked, nothing wrong". None would read as "not checked",
        and the two must not collapse -- the same rule the presence tri-state
        is built on."""
        from oasis.plugins.radio import engine as E
        st = E.Engine(source=S.PlutoSource(run=_FakeRadio([])),
                      spawn=lambda argv: None).status()
        self.assertEqual(st["config_errors"], [])

    def test_a_later_prepare_clears_an_earlier_complaint(self):
        """A chain restarting onto a radio that has come good must stop
        accusing it. The card would otherwise carry the warning until the
        daemon was restarted by hand."""
        radio = _FakeRadio([], refuse={"sampling_frequency"})
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        self.assertTrue(src.config_errors)
        radio.refuse.clear()                      # the radio finished booting
        src.prepare(101_900_000, 2_400_000)
        self.assertEqual(src.config_errors, [])

    def test_a_gain_read_back_with_its_unit_is_not_a_failure(self):
        """hardwaregain reads back as "40.000000 dB". Comparing the whole
        string raises on the float and would have reported a FALSE failure on
        every manual-gain write -- the card accusing a radio that had done
        exactly what it was told."""
        src = S.PlutoSource(gain=40, run=_FakeRadio([], unit_suffix={"hardwaregain"}))
        src.prepare(101_900_000, 2_400_000)
        self.assertEqual(src.config_errors, [])

    def test_a_dead_radio_costs_the_ladder_ONCE_not_once_per_setting(self):
        """A Pluto that is genuinely gone must not hold the chain open.

        COUNTED, NOT TIMED. Four settings each paying the full ladder was six
        seconds per chain restart -- but asserting on wall-clock makes a test
        that fails on a loaded Pi and passes on a fast Mac, which is worse than
        no test. The invocations are the fact; the seconds are a consequence.

        A dead radio: the FIRST setting spends its three tries (a write and a
        read each) plus ONE MORE READ -- _note_attr_failure asks what the radio
        actually holds, which is what turns the report from "would not stick"
        into "wanted 2400000, holds 30720000". So 3*2+1 = 7 for the first (the
        crystal, since 2.165), and 1*2+1 = 3 for each of the four after it,
        which get one try apiece because the radio has already proven it is
        not answering, and probe()'s one read of the range first: 20 in all.
        Unbounded it would be 5*7 = 35.
        """
        calls = []

        def deaf(argv):
            calls.append(argv)
            return None                            # answers nothing, ever

        src = S.PlutoSource(run=deaf)
        src.prepare(101_900_000, 2_400_000)
        self.assertEqual(len(calls), 20,
                         "prepare() paid the retry ladder more than once")
        # and it still says so, for every setting
        self.assertEqual(len(src.config_errors), 5)

    def test_the_first_setting_really_does_get_the_full_ladder(self):
        """The bound above must not have turned the retry off altogether --
        that would give back the race this was all built to close."""
        calls = []
        src = S.PlutoSource(run=lambda argv: calls.append(argv))
        src._attr("-c", "-i", S.PLUTO_PHY, "voltage0", "sampling_frequency", "2400000")
        # tries * (write + read), + the one read that records what it holds.
        self.assertEqual(len(calls), S.PLUTO_ATTR_TRIES * 2 + 1)

    def test_a_radio_that_wakes_up_mid_ladder_is_caught(self):
        """THE ACTUAL FAILURE, replayed: the Pluto answers on the third try.
        Before the retry, this was a permanent misconfiguration."""
        radio = _FakeRadio([], refuse={"sampling_frequency"})
        n = [0]

        def waking(argv):
            n[0] += 1
            if n[0] > 3:                           # the radio finishes booting
                radio.refuse.clear()
            return radio(argv)

        src = S.PlutoSource(run=waking)
        src.prepare(101_900_000, 2_400_000)
        self.assertEqual(src.config_errors, [],
                         "a radio that came up mid-prepare was still called broken")


class InsistingOnTheConfiguration(unittest.TestCase):
    """The engine asking again when the radio refused.

    THE GAP THIS CLOSES. The chain restarts when it STALLS, and a misconfigured
    radio never stalls -- it streams happily at the wrong rate. prepare()
    therefore never ran a second time, and the Pluto that came back from a
    power cut at 30.72 MS/s stayed deaf until a human restarted the service.
    """

    def setUp(self):
        from oasis.plugins.radio import engine as E
        self.E = E
        self._t, self._b = E.CONFIG_RETRY_TRIES, E.CONFIG_RETRY_BACKOFF_S
        E.CONFIG_RETRY_BACKOFF_S = 0.0          # no real sleeping in a suite
        self._pb = S.PLUTO_ATTR_BACKOFF_S
        S.PLUTO_ATTR_BACKOFF_S = 0.0            # nor in prepare()

    def tearDown(self):
        self.E.CONFIG_RETRY_TRIES = self._t
        self.E.CONFIG_RETRY_BACKOFF_S = self._b
        S.PLUTO_ATTR_BACKOFF_S = self._pb

    def _eng(self, src):
        return self.E.Engine(source=src, spawn=lambda argv: None)

    def test_a_radio_that_takes_its_settings_is_not_asked_twice(self):
        radio = _FakeRadio([])
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        before = len(radio.log)
        self._eng(src)._insist_on_config()
        self.assertEqual(len(radio.log), before, "a healthy radio was re-prepared")

    def test_a_radio_that_comes_good_stops_the_ladder_early(self):
        radio = _FakeRadio([], refuse={"sampling_frequency"})
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        self.assertTrue(src.config_errors)
        radio.refuse.clear()                    # it finished booting
        self._eng(src)._insist_on_config()
        self.assertEqual(src.config_errors, [], "it gave up before the radio came good")

    def test_a_radio_that_never_takes_them_is_asked_a_BOUNDED_number_of_times(self):
        """'Keep trying until it takes' is the shape that restarted
        oasis-receiver 1575 times in one evening."""
        radio = _FakeRadio([], refuse={"sampling_frequency"})
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        calls = []
        src.prepare = lambda *a, **k: calls.append(a)   # count, do not re-run
        self._eng(src)._insist_on_config()
        self.assertEqual(len(calls), self.E.CONFIG_RETRY_TRIES)

    def test_a_radio_that_is_not_answering_at_all_is_not_waited_for(self):
        """Otherwise this ladder is added to every respawn of an unplugged
        radio -- the per-attribute cost mistake, one level up."""
        src = S.PlutoSource(run=lambda argv: None)      # answers nothing
        src.prepare(101_900_000, 2_400_000)
        self.assertTrue(src._radio_quiet)
        calls = []
        src.prepare = lambda *a, **k: calls.append(a)
        self._eng(src)._insist_on_config()
        self.assertEqual(calls, [], "waited on a radio that is not there")

    def test_it_gives_up_and_lets_the_stream_start_anyway(self):
        """A deaf radio the operator can SEE beats no radio at all, and
        config_errors is still standing for the card to draw."""
        radio = _FakeRadio([], refuse={"sampling_frequency"})
        src = S.PlutoSource(run=radio)
        src.prepare(101_900_000, 2_400_000)
        self._eng(src)._insist_on_config()
        self.assertTrue(src.config_errors, "it cleared the complaint without fixing it")


class WhyASettingWouldNotStick(unittest.TestCase):
    """The report says WHY, not just THAT.

    Built the first time without this, and it cost a whole round trip: the
    station could say sampling_frequency would not take and could not say
    whether that was a boot race, a busy buffer or a rate the part does not
    have -- three very different next moves.
    """

    def test_the_exit_code_and_complaint_are_carried(self):
        src = S.PlutoSource(run=lambda argv: None)
        src.last_rc, src.last_err = 1, "ERROR: Device or resource busy"
        src._note_attr_failure(("-c", "-i", "ad9361-phy", "voltage0",
                                "sampling_frequency", "2400000"), "2400000")
        e = src.config_errors[0]
        self.assertEqual(e["attr"], "sampling_frequency")
        self.assertEqual(e["rc"], 1)
        self.assertIn("busy", e["why"])

    def test_the_writes_complaint_is_taken_not_the_reads(self):
        """_read() runs the tool again and overwrites last_rc/last_err with a
        fact about a DIFFERENT command. Taking it after would report the read's
        verdict as the write's reason."""
        src = S.PlutoSource(run=lambda argv: None)
        src.last_rc, src.last_err = 1, "the write's complaint"

        real_read = src._read

        def read_then_clobber(*a):
            src.last_rc, src.last_err = 0, "the read's complaint"
            return real_read(*a)

        src._read = read_then_clobber
        src._note_attr_failure(("-c", "-i", "p", "voltage0", "attr", "v"), "v")
        self.assertEqual(src.config_errors[0]["why"], "the write's complaint")

    def test_a_long_complaint_is_trimmed(self):
        src = S.PlutoSource(run=lambda argv: None)
        src.last_rc, src.last_err = 1, "x" * 900
        src._note_attr_failure(("-c", "-i", "p", "voltage0", "attr", "v"), "v")
        self.assertLessEqual(len(src.config_errors[0]["why"]), 200)


class TheRadioThatCameBackTooLate(unittest.TestCase):
    """EHOSTUNREACH during the ladder, reachable a moment later.

    THE MEASURED FAILURE, 2026-09-21. The write failed three times with
    "Unable to create IIO context ip:pluto.local: No route to host (113)" --
    the Pluto's link-local USB-ethernet interface had not come up yet -- and by
    the time the failure was recorded the read answered 30720000 perfectly
    well. The ladder had already concluded the radio was absent, so the engine
    skipped the re-prepare that was supposed to fix exactly this.
    """

    def setUp(self):
        self._pb = S.PLUTO_ATTR_BACKOFF_S
        S.PLUTO_ATTR_BACKOFF_S = 0.0

    def tearDown(self):
        S.PLUTO_ATTR_BACKOFF_S = self._pb

    def _late(self):
        """Unreachable for the ladder, awake by the time it is asked again."""
        radio = _FakeRadio([])
        n = [0]

        def run(argv):
            if argv[-1] == "frequency_available":
                return None                 # probe()'s read, before the ladder: not counted
            n[0] += 1
            if n[0] <= S.PLUTO_ATTR_TRIES * 2:
                return None                 # no route to host
            return radio(argv)
        return run

    def test_a_radio_that_answers_the_failure_read_is_not_called_quiet(self):
        src = S.PlutoSource(run=self._late())
        src._attr("-c", "-i", S.PLUTO_PHY, "voltage0", "sampling_frequency", "2400000")
        self.assertFalse(src._radio_quiet,
                         "the radio answered and was still written off as absent")

    def test_and_the_engine_therefore_does_re_prepare_it(self):
        """The whole point: with the flag wrong, _insist_on_config() returned
        immediately and the radio stayed misconfigured for ever."""
        from oasis.plugins.radio import engine as E
        tries, back = E.CONFIG_RETRY_TRIES, E.CONFIG_RETRY_BACKOFF_S
        E.CONFIG_RETRY_BACKOFF_S = 0.0
        try:
            src = S.PlutoSource(run=self._late())
            src.prepare(101_900_000, 2_400_000)
            self.assertTrue(src.config_errors)
            calls = []
            src.prepare = lambda *a, **k: calls.append(a)
            E.Engine(source=src, spawn=lambda argv: None)._insist_on_config()
            self.assertTrue(calls, "the engine gave up on a radio that was answering")
        finally:
            E.CONFIG_RETRY_TRIES, E.CONFIG_RETRY_BACKOFF_S = tries, back

    def test_a_radio_that_is_genuinely_gone_is_still_called_quiet(self):
        """The flag must still do its original job -- otherwise an unplugged
        radio pays the full ladder on every attribute again."""
        src = S.PlutoSource(run=lambda argv: None)
        src._attr("-c", "-i", S.PLUTO_PHY, "voltage0", "sampling_frequency", "2400000")
        self.assertTrue(src._radio_quiet)
