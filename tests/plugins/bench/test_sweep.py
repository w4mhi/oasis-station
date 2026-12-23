"""SWEEP's arithmetic. Each rule is something an obvious implementation gets wrong;
the stories are in CHANGELOG 2.73.0."""
import json
import unittest
from pathlib import Path

import pytest

from oasis.plugins.bench import sweep as S

FIXTURES = Path(__file__).parent / "fixtures"


def flat(n=100, level=-40.0, **spikes):
    bins = [level] * n
    for i, v in spikes.items():
        bins[int(i)] = v
    return {"lo_hz": 144000000, "step_hz": 1000, "bins": bins}


class TheCommand(unittest.TestCase):
    def argv(self, *a, **k):
        return S.command(*a, device_args=lambda s: ["-d", "0"], **k)

    def test_it_is_a_single_bounded_pass(self):
        argv = self.argv(144000000, 148000000, 5000, 20, "00000041", 32.8)
        self.assertIn("-1", argv)
        self.assertEqual(argv[argv.index("-i") + 1], "20")

    def test_the_range_is_one_token(self):
        argv = self.argv(143700000, 144900000, 2000, 20, "00000041", 32.8)
        self.assertEqual(argv[argv.index("-f") + 1], "143700000:144900000:2000")

    def test_the_command_carries_the_gain(self):
        argv = self.argv(144000000, 148000000, 5000, 20, "00000041", 22.9)
        self.assertEqual(argv[argv.index("-g") + 1], "22.9")


def test_the_command_pins_the_dongle_by_index_never_by_serial():
    argv = S.command(144_000_000, 148_000_000, 5000, 20, "00000031", 32.8,
                     device_args=lambda s: ["-d", "2"] if s == "00000031" else None)
    assert argv[:3] == ["rtl_power", "-d", "2"] and "00000031" not in argv
    assert argv[argv.index("-g") + 1] == "32.8" and argv[-2:] == ["-1", "-"]


def test_a_dongle_not_plugged_or_no_serial_is_refused():
    with pytest.raises(ValueError, match="bench.not_plugged"):
        S.command(144_000_000, 148_000_000, 5000, 20, "00000099", 32.8, device_args=lambda s: None)
    with pytest.raises(ValueError, match="bench.no_serial"):
        S.command(144_000_000, 148_000_000, 5000, 20, "", 32.8, device_args=lambda s: ["-d", "0"])


def test_gain_is_never_auto():
    assert S.clamp_gain("auto") == S.DEFAULT_GAIN_DB and S.clamp_gain(34.0) == 32.8


class GainIsARungNotANumber(unittest.TestCase):
    def test_a_value_off_the_table_snaps_to_the_nearest_rung(self):
        self.assertEqual(S.clamp_gain(21), 22.9)
        self.assertEqual(S.clamp_gain(99), 49.6)

    def test_a_string_is_accepted_because_a_form_sends_strings(self):
        self.assertEqual(S.clamp_gain("22.9"), 22.9)

    def test_nonsense_falls_back_to_the_default_never_to_zero(self):
        for bad in ("auto", None, "", "x"):
            self.assertEqual(S.clamp_gain(bad), S.DEFAULT_GAIN_DB, repr(bad))

    def test_zero_is_a_real_choice_and_survives(self):
        self.assertEqual(S.clamp_gain(0), 0.0)


class TheRequestIsRefusedNotTruncated(unittest.TestCase):
    def test_a_sane_request_passes(self):
        ok, got = S.clamp_request(143700000, 144900000, 2000, 20)
        self.assertTrue(ok)
        self.assertEqual(got["step_hz"], 2000)

    def test_too_many_bins_is_refused_with_the_number(self):
        ok, why = S.clamp_request(144000000, 148000000, 100, 20)
        self.assertFalse(ok)
        self.assertEqual(why["key"], "bench.sweep.too_many_bins")
        self.assertEqual(why["vars"], {"bins": 40000, "max": S.MAX_BINS})

    def test_a_range_narrower_than_four_bins_is_refused(self):
        ok, why = S.clamp_request(144000000, 144001000, 5000, 20)
        self.assertFalse(ok)
        self.assertEqual(why["key"], "bench.sweep.too_narrow")

    def test_an_hour_long_dwell_is_refused(self):
        ok, why = S.clamp_request(144000000, 148000000, 5000, 3600)
        self.assertEqual((ok, why["key"]), (False, "bench.sweep.bad_dwell"))

    def test_rubbish_is_refused_rather_than_raising(self):
        ok, why = S.clamp_request("x", None, 5000, 20)
        self.assertEqual((ok, why["key"]), (False, "bench.sweep.not_numbers"))
        ok, why = S.clamp_request(float("inf"), 148000000, 5000, 20)       # JSON 1e400
        self.assertEqual((ok, why["key"]), (False, "bench.sweep.not_numbers"))

    def test_out_of_range_and_a_fine_bin_are_refused(self):
        self.assertEqual(S.clamp_request(500000, 148000000, 5000, 20)[1]["key"], "bench.sweep.out_of_range")
        self.assertEqual(S.clamp_request(144000000, 144040000, 50, 20)[1]["key"], "bench.sweep.bin_too_fine")


class ReadingTheCsv(unittest.TestCase):
    ROW = "2026-09-23, 15:48:00, 144000000, 144004000, 1000.00, 20, -30.0, -28.0, -31.0, -29.0"

    def test_one_row_becomes_bins(self):
        got = S.parse_csv(self.ROW)
        self.assertEqual(got["lo_hz"], 144000000)
        self.assertEqual(got["step_hz"], 1000)
        self.assertEqual(got["bins"], [-30.0, -28.0, -31.0, -29.0])

    def test_several_hops_are_stitched_in_frequency_order(self):
        low = "2026-09-23, 15:48:00, 144000000, 144002000, 1000.00, 20, -30.0, -28.0"
        high = "2026-09-23, 15:48:00, 144002000, 144004000, 1000.00, 20, -20.0, -21.0"
        self.assertEqual(S.parse_csv(high + "\n" + low)["bins"], [-30.0, -28.0, -20.0, -21.0])

    def test_a_repeated_hop_edge_is_not_doubled(self):
        a = "2026-09-23, 15:48:00, 144000000, 144002000, 1000.00, 20, -30.0, -28.0"
        b = "2026-09-23, 15:48:00, 144001000, 144003000, 1000.00, 20, -28.0, -25.0"
        self.assertEqual(len(S.parse_csv(a + "\n" + b)["bins"]), 3)

    def test_rubbish_is_None_not_an_exception(self):
        self.assertIsNone(S.parse_csv("not a sweep"))
        self.assertIsNone(S.parse_csv(""))


class TheFloor(unittest.TestCase):
    def test_it_is_the_quiet_quartile_not_the_minimum(self):
        self.assertGreater(S.floor_db([-99.0] + [-30.0] * 99), -50)

    def test_a_loud_band_does_not_drag_it_up(self):
        self.assertLess(S.floor_db([-40.0] * 50 + [-10.0] * 50), -35)


class PeaksAndLevels(unittest.TestCase):
    def sweep(self):
        bins = [-40.0] * 200
        bins[50], bins[51], bins[150] = -10.0, -12.0, -20.0   # a carrier, its skirt, a weaker one
        return {"lo_hz": 144000000, "step_hz": 1000, "bins": bins}

    def test_one_carrier_is_reported_once(self):
        got = S.peaks(self.sweep(), span_hz=20000, top=5)
        self.assertEqual(got[0]["hz"], 144050000)
        self.assertNotIn(144051000, [p["hz"] for p in got])

    def test_a_peak_is_stated_over_the_floor(self):
        self.assertEqual(S.peaks(self.sweep())[0]["over_floor"], 30.0)

    def test_a_named_frequency_is_read_as_a_window(self):
        self.assertGreater(S.channel_power(self.sweep(), 144048000, 15000),
                           S.channel_power(self.sweep(), 144100000, 15000))

    def test_outside_the_sweep_is_None(self):
        self.assertIsNone(S.channel_power(self.sweep(), 999000000, 15000))

    def test_channel_power_sums_in_linear_power(self):
        s = {"lo_hz": 100000000, "step_hz": 1000, "bins": [-30.0, -30.0]}
        self.assertAlmostEqual(S.channel_power(s, 100000500, 2000), -27.0, places=1)


class SignalToNoiseIsMeasuredLocally(unittest.TestCase):
    def wide(self, channel_db=-20.0):
        bins = [-37.0 if 25000000 + 100000 * i < 88000000 else -20.0 for i in range(2250)]
        bins[int(round((144390000 - 25000000) / 100000))] = channel_db
        return {"lo_hz": 25000000, "step_hz": 100000, "bins": bins}

    def test_a_channel_at_its_own_noise_reads_zero(self):
        self.assertAlmostEqual(S.channel_snr(self.wide(), 144390000), 0.0, places=1)

    def test_a_real_signal_still_stands_up(self):
        self.assertAlmostEqual(S.channel_snr(self.wide(-8.0), 144390000), 12.0, places=1)

    def test_the_hop_seam_no_longer_inflates_a_narrow_sweep(self):
        bins = [-26.0] * 1000
        for k in range(1000):
            if 145900000 <= 144000000 + 4000 * k <= 146100000:
                bins[k] = -30.0
        for k in range(96, 100):
            bins[k] = -14.0
        sweep = {"lo_hz": 144000000, "step_hz": 4000, "bins": bins}
        self.assertAlmostEqual(S.channel_snr(sweep, 144390000), 12.0, places=1)

    def test_a_channel_cannot_become_its_own_floor(self):
        bins = [-40.0] * 200
        for k in range(50, 151):
            bins[k] = -5.0
        sweep = {"lo_hz": 1089000000, "step_hz": 10000, "bins": bins}
        self.assertGreater(S.channel_snr(sweep, 1090000000, 1000000), 20.0)

    def test_a_mark_at_the_edge_is_a_number_not_a_crash(self):
        self.assertIsNotNone(S.channel_snr(self.wide(), 25000000))
        self.assertIsNotNone(S.channel_snr(self.wide(), 249900000))

    def test_outside_the_sweep_is_still_None(self):
        self.assertIsNone(S.channel_snr(self.wide(), 999000000))


class PeaksAndChangesUseTheLocalFloor(unittest.TestCase):
    def tilted(self, **spikes):
        bins = [-37.0] * 200 + [-20.0] * 200
        for i, v in spikes.items():
            bins[int(i)] = v
        return {"lo_hz": 25000000, "step_hz": 100000, "bins": bins}

    def test_a_peak_stands_above_its_own_neighbourhood(self):
        got = S.peaks(self.tilted(**{"300": -10.0}), top=5)
        self.assertEqual(got[0]["hz"], 55000000)
        self.assertEqual(got[0]["over_floor"], 10.0)

    def test_flat_noise_in_a_loud_band_is_not_a_peak(self):
        # Only the interior is asserted: a band edge reading as a peak is a known gap.
        got = S.peaks(self.tilted(**{"300": -10.0}), top=5)
        spike, edge = 55000000, 45000000
        reach = S.CHANNEL_FLOOR_MIN_BINS // 2 * 100000
        for pk in got:
            self.assertTrue(pk["hz"] == spike or abs(pk["hz"] - edge) <= reach, pk)

    def test_a_change_is_measured_against_its_own_neighbourhood(self):
        row = S.compare(self.tilted(), self.tilted(**{"300": -5.0}))["risers"][0]
        self.assertEqual((row["hz"], row["delta"]), (55000000, 15.0))
        self.assertEqual((row["a_snr"], row["b_snr"]), (0.0, 15.0))

    def test_a_flat_sweep_is_unchanged_by_any_of_this(self):
        self.assertEqual(S.peaks(flat(200, **{"50": -10.0}))[0]["over_floor"], 30.0)


class Comparing(unittest.TestCase):
    def a(self):
        return flat()

    def b(self):
        return flat(**{"30": -10.0})

    def test_different_bin_widths_may_not_be_subtracted(self):
        self.assertFalse(S.compare(self.a(), dict(self.a(), step_hz=2000))["ok"])

    def test_a_riser_is_named_with_its_frequency(self):
        got = S.compare(self.a(), self.b())
        self.assertTrue(got["ok"])
        self.assertEqual((got["risers"][0]["hz"], got["risers"][0]["delta"]), (144030000, 30.0))

    def test_positive_means_b_gained_energy(self):
        self.assertGreater(S.compare(self.a(), self.b())["delta"][30], 0)

    def test_the_floor_row_is_always_there(self):
        row = S.compare(self.a(), self.b())["rows"][0]
        self.assertEqual(row["id"], "floor")
        self.assertEqual(row["name"], {"key": "bench.sweep.noise_floor", "vars": {}})

    def test_a_marked_frequency_becomes_a_row_with_its_delta(self):
        rows = S.compare(self.a(), self.b(), marks=[{"hz": 144030000, "name": "APRS"}])["rows"]
        aprs = [r for r in rows if r["name"] == "APRS"][0]
        self.assertAlmostEqual(aprs["delta"], 17.8, places=1)
        self.assertEqual(aprs["bw_hz"], S.DEFAULT_CHANNEL_BW_HZ)
        self.assertEqual(aprs["note"], {"key": "bench.sweep.channel_note", "vars": {"khz": "15"}})

    def test_and_it_carries_the_SNR_on_each_side(self):
        rows = S.compare(self.a(), self.b(), marks=[{"hz": 144030000, "name": "APRS"}])["rows"]
        aprs = [r for r in rows if r["name"] == "APRS"][0]
        self.assertIsNotNone(aprs["a_snr"])
        self.assertGreater(aprs["b_snr"], aprs["a_snr"])

    def test_a_mark_outside_the_sweep_is_dropped_not_guessed(self):
        rows = S.compare(self.a(), self.b(), marks=[{"hz": 999e6, "name": "nope"}])["rows"]
        self.assertEqual([r["id"] for r in rows], ["floor"])

    def test_two_sweeps_are_needed(self):
        got = S.compare(None, self.b())
        self.assertEqual((got["ok"], got["reason"]["key"]), (False, "bench.sweep.two_needed"))


class ThePresets(unittest.TestCase):
    def test_every_preset_is_a_legal_request(self):
        for p in S.PRESETS:
            ok, why = S.clamp_request(p["lo_hz"], p["hi_hz"], p["step_hz"], S.DEFAULT_DWELL_S)
            self.assertTrue(ok, (p["id"], why))

    def test_a_preset_is_found_by_id_or_None(self):
        self.assertEqual(S.preset("2m")["lo_hz"], 144000000)
        self.assertIsNone(S.preset("nope"))


class TheSuppressionSpanIsTheBANDS(unittest.TestCase):
    def wide(self, peak_at):
        step, n = 3906, 1024
        bins = [-30.0] * n
        i = int((peak_at - 144000000) / step)
        for k in range(-15, 16):
            bins[i + k] = -2.0 - abs(k) * 0.3
        return {"lo_hz": 144000000, "step_hz": step, "bins": bins}

    def test_one_wide_carrier_on_a_wide_sweep_is_named_ONCE(self):
        got = S.peaks(self.wide(147850000))
        self.assertEqual(len([p for p in got if abs(p["hz"] - 147850000) < 200000]), 1, got)

    def test_a_narrow_sweep_still_separates_adjacent_channels(self):
        bins = [-40.0] * 100
        bins[12], bins[25] = -10.0, -12.0
        hzs = [p["hz"] for p in S.peaks({"lo_hz": 162375000, "step_hz": 2000, "bins": bins})]
        self.assertIn(162399000, hzs)
        self.assertIn(162425000, hzs)

    def test_the_span_never_falls_below_a_few_bins(self):
        tiny = {"lo_hz": 144000000, "step_hz": 5000, "bins": [-40.0] * 5}
        self.assertGreaterEqual(S.suppression_hz(tiny), 4 * 5000)


class ALossIsAFindingToo(unittest.TestCase):
    def pair(self):
        return flat(200, **{"30": -10.0}), flat(200, **{"150": -15.0})

    def test_it_names_what_left_as_well_as_what_arrived(self):
        got = S.compare(*self.pair())
        self.assertEqual(got["risers"][0]["hz"], 144150000)
        self.assertEqual((got["falls"][0]["hz"], got["falls"][0]["delta"]), (144030000, -30.0))

    def test_neither_list_reports_the_instrument(self):
        b = {"lo_hz": 144000000, "step_hz": 1000,
             "bins": [-40.0 + (0.9 if i % 2 else -0.9) for i in range(100)]}
        got = S.compare(flat(), b)
        self.assertEqual((got["risers"], got["falls"]), ([], []))


class ANonPeakIsNotNamed(unittest.TestCase):
    def test_a_quiet_band_names_nothing_rather_than_five_noise_bins(self):
        self.assertEqual(S.peaks({"lo_hz": 144000000, "step_hz": 3906, "bins": [-30.0] * 1024}), [])

    def test_the_real_carrier_is_still_named(self):
        bins = [-30.0] * 1024
        bins[500] = -5.0
        got = S.peaks({"lo_hz": 144000000, "step_hz": 3906, "bins": bins})
        self.assertEqual([p["hz"] for p in got], [144000000 + 3906 * 500])


class EveryChangeRowCarriesBothLevels(unittest.TestCase):
    def pair(self):
        return flat(200, **{"30": -10.0}), flat(200, **{"150": -15.0})

    def test_a_riser_and_a_fall_say_what_they_moved_from_and_to(self):
        got = S.compare(*self.pair())
        self.assertEqual((got["risers"][0]["a"], got["risers"][0]["b"]), (-40.0, -15.0))
        self.assertEqual((got["falls"][0]["a"], got["falls"][0]["b"]), (-10.0, -40.0))

    def test_the_levels_are_the_bins_the_delta_came_from(self):
        got = S.compare(*self.pair())
        for row in got["risers"] + got["falls"]:
            self.assertAlmostEqual(row["b"] - row["a"], row["delta"], places=1)


class ComparingAcrossGains(unittest.TestCase):
    def sweep(self, level, gain):
        return {"lo_hz": 144000000, "step_hz": 1000, "gain": gain, "bins": [level] * 60}

    def test_it_warns_rather_than_refuses(self):
        got = S.compare(self.sweep(-30.0, 32.8), self.sweep(-40.0, 22.9))
        self.assertTrue(got["ok"])
        self.assertEqual(got["gain_warning"], {"key": "bench.sweep.gain_warning",
                                               "vars": {"a": 32.8, "b": 22.9}})

    def test_the_same_gain_says_nothing(self):
        self.assertNotIn("gain_warning", S.compare(self.sweep(-30.0, 32.8), self.sweep(-31.0, 32.8)))


class TheDwellReachesTheCap(unittest.TestCase):
    def test_the_form_can_ask_for_everything_the_api_allows(self):
        self.assertEqual(max(S.DWELL_CHOICES), S.MAX_DWELL_S)

    def test_every_rung_is_actually_accepted(self):
        for d in S.DWELL_CHOICES:
            self.assertTrue(S.clamp_request(144000000, 148000000, 5000, d)[0], d)


class TheRefusalNamesWhatTheOperatorCHOSE(unittest.TestCase):
    def wide(self):
        return {"lo_hz": 25000000, "step_hz": 86596.38, "bins": [0.0] * 2656}

    def narrow(self):
        return {"lo_hz": 144000000, "step_hz": 3906.25, "bins": [0.0] * 1025}

    def test_different_bands_are_refused_AS_DIFFERENT_BANDS(self):
        ok, why = S.comparable(self.narrow(), self.wide())
        self.assertFalse(ok)
        self.assertEqual(why["key"], "bench.sweep.different_ranges")
        self.assertEqual((why["vars"]["a_lo"], why["vars"]["b_lo"]), ("144.000", "25.000"))

    def test_the_same_band_at_two_resolutions_still_names_the_bin(self):
        b = {"lo_hz": 144000000, "step_hz": 5000.0, "bins": [0.0] * 801}
        ok, why = S.comparable(self.narrow(), b)
        self.assertEqual((ok, why["key"]), (False, "bench.sweep.different_bins"))
        self.assertEqual(why["vars"], {"a": 3906.25, "b": 5000.0})

    def test_the_top_comes_from_the_bins_not_the_request(self):
        self.assertAlmostEqual(S._hi_of(self.narrow()) / 1e6, 148.0, places=2)

    def test_two_identical_sweeps_still_compare(self):
        self.assertEqual(S.comparable(self.narrow(), dict(self.narrow())), (True, None))


class TheFloorRowIsTheHEADLINE(unittest.TestCase):
    def test_no_delta_describes_the_row(self):
        self.assertEqual(S.floor_note(None), {"key": "bench.sweep.floor_what", "vars": {}})

    def test_it_states_the_comparison(self):
        self.assertEqual(S.floor_note(-1.9), {"key": "bench.sweep.floor_less", "vars": {"db": "1.9"}})
        self.assertEqual(S.floor_note(2.4)["key"], "bench.sweep.floor_more")

    def test_equal_floors_make_no_claim(self):
        self.assertEqual(S.floor_note(-0.3)["key"], "bench.sweep.floor_same")

    def test_it_reaches_the_row_compare_builds(self):
        a = {"lo_hz": 144000000, "step_hz": 1000, "gain": 32.8, "bins": [-28.0] * 60}
        b = {"lo_hz": 144000000, "step_hz": 1000, "gain": 32.8, "bins": [-30.0] * 60}
        self.assertEqual(S.compare(a, b)["rows"][0]["note"],
                         {"key": "bench.sweep.floor_less", "vars": {"db": "2.0"}})


class TheFloorVerdictReadsTheTOTALNotTheDips(unittest.TestCase):
    def setUp(self):
        fx = json.loads((FIXTURES / "sweep-dummy-direct-vs-connector.json").read_text())
        self.direct, self.connector = fx["direct"], fx["connector"]

    def test_the_two_sweeps_hold_the_same_total_power(self):
        self.assertAlmostEqual(S.total_db(self.direct["bins"]), -44.7, places=1)
        self.assertAlmostEqual(S.total_db(self.connector["bins"]), -44.9, places=1)

    def test_the_spread_is_what_changed(self):
        self.assertLess(S.spread_db(self.direct["bins"]), 2.0)
        self.assertGreater(S.spread_db(self.connector["bins"]), 5.0)

    def test_it_no_longer_says_less_noise_and_says_the_floor_reads_the_dips(self):
        note = S.compare(self.direct, self.connector)["rows"][0]["note"]
        self.assertEqual(note["key"], "bench.sweep.floor_same_uneven_lower")
        self.assertEqual((note["vars"]["rough"], note["vars"]["smooth"]), ("B", "A"))
        self.assertTrue(note["vars"]["rough_spread"].startswith("5."))

    def test_the_row_still_shows_the_floors_it_always_did(self):
        row = S.compare(self.direct, self.connector)["rows"][0]
        self.assertEqual((row["a"], row["b"]), (S.floor_db(self.direct["bins"]), S.floor_db(self.connector["bins"])))
        self.assertEqual((row["a_total"], row["b_total"]),
                         (S.total_db(self.direct["bins"]), S.total_db(self.connector["bins"])))

    def test_a_flat_pair_is_told_as_before(self):
        n = S.floor_note(-2.0, total_delta=-2.0, a_spread=1.6, b_spread=1.7)
        self.assertEqual((n["key"], n["vars"]), ("bench.sweep.floor_less", {"db": "2.0"}))

    def test_a_real_rise_in_total_power_is_still_a_rise(self):
        n = S.floor_note(-2.5, total_delta=3.0, a_spread=1.7, b_spread=5.5)
        self.assertEqual(n["key"], "bench.sweep.floor_more_uneven_lower")
        self.assertEqual(n["vars"]["db"], "3.0")

    def test_an_uneven_A_with_a_higher_floor_says_higher(self):
        n = S.floor_note(2.5, total_delta=-3.0, a_spread=5.5, b_spread=1.7)
        self.assertEqual(n["key"], "bench.sweep.floor_less_uneven_lower")   # A moved by -2.5

    def test_an_uneven_A_whose_floor_rose_says_higher(self):
        n = S.floor_note(-2.5, total_delta=3.0, a_spread=5.5, b_spread=1.7)
        self.assertEqual(n["key"], "bench.sweep.floor_more_uneven_higher")
