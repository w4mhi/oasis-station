"""TUNE's decisions: argv, line parsers, volume, plan, ranking, clamps."""
import array

import pytest

from oasis.plugins.bench import tune as T


def test_the_radio_is_opened_by_index_and_auto_gain_is_no_flag():
    argv = T.radio_argv("00000001", 144_390_000, 48000, "auto", 5, 3,
                        device_args=lambda s: ["-d", "4"])
    assert argv[:3] == ["rtl_fm", "-d", "4"] and "-g" not in argv
    assert argv[argv.index("-p") + 1] == "5" and argv[-1] == "-"


def test_the_radio_refuses_what_the_sweep_refuses():
    with pytest.raises(ValueError, match="bench.no_serial"):
        T.radio_argv("", 144_390_000, 48000, 32.8, 0, 0, device_args=lambda s: ["-d", "0"])
    with pytest.raises(ValueError, match="bench.not_plugged"):
        T.radio_argv("x", 144_390_000, 48000, 32.8, 0, 0, device_args=lambda s: None)


def test_the_radio_argv_is_whole():
    argv = T.radio_argv("s", 144_390_000, 22050, 32.8, -5, 9, device_args=lambda s: ["-d", "1"])
    assert argv == ["rtl_fm", "-d", "1", "-M", "fm", "-f", "144390000", "-s", "22050",
                    "-F", "9", "-g", "32.8", "-p", "-5", "-"]


def test_fir_off_is_no_filter_flag_at_all():
    # rtl_fm without -F averages; -F 0 is the CIC, so off and 0 are different filters.
    argv = T.radio_argv("s", 144_390_000, 22050, 32.8, -5, None, device_args=lambda s: ["-d", "1"])
    assert "-F" not in argv and "None" not in argv
    assert T.radio_argv("s", 144_390_000, 22050, 32.8, -5, 0, device_args=lambda s: ["-d", "1"])[9:11] == ["-F", "0"]


def test_direwolf_first_multimon_when_it_is_missing():
    assert T.decoder(lambda b: "/usr/bin/" + b) == "direwolf"
    assert T.decoder(lambda b: None if b == "direwolf" else "/usr/bin/" + b) == "multimon"
    assert T.decoder(lambda b: None) is None
    assert T.rate_for("multimon") == 22050 and T.rate_for("direwolf") == 48000


def test_decoder_argv():
    assert T.decoder_argv("direwolf", "/c") == [
        "direwolf", "-t", "0", "-a", "2", "-d", "o", "-c", "/c", "-r", "48000", "-D", "1", "-"]     # DCD: attempts
    assert T.decoder_argv("multimon", "/c") == [
        "multimon-ng", "-t", "raw", "-a", "AFSK1200", "-"]


def test_both_decoders_lines_become_packets():
    p = T.parse("direwolf", "[0.4] N0CALL-9>APRS,WIDE1-1,WIDE2-1:!3300.00N/08400.00W>")
    assert (p.src, p.dest, p.path) == ("N0CALL-9", "APRS", "WIDE1-1,WIDE2-1")
    m = T.parse("multimon", "AFSK1200: fm N0CALL-9 to APRS-0 via WIDE1-1 UI^ pid=F0")
    assert (m.src, m.dest, m.path) == ("N0CALL-9", "APRS-0", "WIDE1-1")
    lv = T.parse("direwolf", "audio level = 47(12/9)   [NONE]   |||||||__")
    assert (lv.level, lv.lo, lv.hi) == (47, 12, 9)
    st = T.parse("direwolf", "ADEVICE0: Sample rate approx. 48.0 k, 0 errors, receive audio level CH0 49")
    assert (st.rate_k, st.errors, st.level) == (48.0, 0, 49)


def test_parse_details():
    p = T.parse("direwolf", "[0.4] KJ4XYZ-9>APDW17,WIDE1-1,WIDE2-1:!3358.12N/08412.55W#hi")
    assert p.payload.startswith("!3358.12N")
    assert T.parse("direwolf", "[0.4] A>B:x").path == ""
    assert T.parse("multimon", "AFSK1200: fm A to B UI").path == ""
    assert isinstance(T.parse("direwolf", "KJ4XYZ-9 audio level = 46(6/6)   [NONE]"), T.Level)
    # the stats line holds "audio level" but is not a Level
    st = T.parse("direwolf", "ADEVICE0: Sample rate approx. 21.5 k, 3 errors, receive audio level CH0 48")
    assert isinstance(st, T.Stat) and st.errors == 3
    for kind in ("direwolf", "multimon"):
        assert T.parse(kind, "Ready to accept AGW client application 0 ...") is None
        assert T.parse(kind, "") is None


def test_volume_scales_clips_and_gives_a_level():
    pcm = array.array("h", [16384, -16384, 0, 0]).tobytes()
    out, level = T.scale(pcm, 2.0)
    assert array.array("h", out).tolist() == [32767, -32767, 0, 0] and level == 100
    assert T.scale(pcm, 1.0)[1] == 50


def test_scale_of_nothing():
    assert T.scale(b"", 1.0) == (b"", 0)


def test_the_plan_is_61_steps_gain_then_ppm_then_fir_then_vol():
    plan = T.plan()
    assert len(plan) == 61 and len(T.GAINS) == 29
    assert [p[0] for p in plan[:29]] == ["gain"] * 29
    assert [p[0] for p in plan[29:50]] == ["ppm"] * 21
    assert [p[1] for p in plan[29:50]] == list(range(-50, 51, 5)) == T.PPMS
    assert plan[50:53] == [("fir", None), ("fir", 0), ("fir", 9)]
    assert plan[53:] == [("vol", v) for v in T.VOLS] and T.VOLS == [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    assert (T.WINDOW_S, T.STEP_S, T.STEP_MIN_PKTS) == (30, 60, 3)
    assert (T.DIREWOLF_RATE, T.MULTIMON_RATE) == (48000, 22050)
    assert "MODEM 1200" in T.CONF and T.CONF.startswith("ADEVICE - null")


def test_the_decoder_opens_no_network_port():
    # direwolf's defaults are AGW 8000 and KISS 8001: a station modem's ports, and a TNC on the LAN.
    assert T.CONF == "ADEVICE - null\nACHANNELS 1\nCHANNEL 0\nMODEM 1200\nAGWPORT 0\nKISSPORT 0\n"


def test_time_left_is_a_worst_case_and_only_shrinks():
    assert T.seconds_left(50, 0, 0.0) == 50 * 60
    assert T.seconds_left(50, 0, 30.0) == 49 * 60 + 30
    assert T.seconds_left(50, 49, 60.0) == 0
    assert T.seconds_left(50, 50, 0.0) == 0 and T.seconds_left(50, 99, 0.0) == 0


def test_a_step_under_the_bar_is_never_chosen():
    assert T.rank([("gain", 32.8, 2, 50)]) is None
    best = T.rank([("gain", 32.8, 3, 40), ("gain", 37.2, 5, 60), ("ppm", 0, 4, 50), ("ppm", 5, 6, 50)])
    assert best == {"gain": 37.2, "ppm": 5}


def test_ranking_rules():
    assert T.rank([("gain", 10.0, 4, 40.0), ("gain", 20.0, 9, 70.0)])["gain"] == 20.0
    # level nearest 50 only breaks a tie
    assert T.rank([("gain", 10.0, 5, 20.0), ("gain", 20.0, 5, 49.0)])["gain"] == 20.0
    assert T.rank([]) is None and T.rank(None) is None
    best = T.rank([("gain", 20.0, 9, 50.0), ("ppm", -5, 1, 50.0)])
    assert best == {"gain": 20.0, "ppm": None}


def test_fir_is_ranked_only_when_a_fir_step_scored():
    gp = [("gain", 20.0, 9, 50.0), ("ppm", 5, 8, 50.0)]
    assert "fir" not in T.rank(gp)                                       # not reached
    assert "fir" not in T.rank(gp + [("fir", None, 2, 50.0), ("fir", 9, 1, 50.0)])   # none scored
    off = T.rank(gp + [("fir", None, 7, 50.0), ("fir", 0, 4, 50.0), ("fir", 9, 5, 50.0)])
    assert "fir" in off and off["fir"] is None                           # off won: present, None
    assert T.rank(gp + [("fir", None, 3, 50.0), ("fir", 9, 6, 50.0)])["fir"] == 9
    assert T.rank([("fir", 0, 4, 50.0)]) == {"gain": None, "ppm": None, "fir": 0}


def test_summary_and_band():
    rows = [("gain", 1, 5, 40.0), ("gain", 2, 1, 10.0), ("gain", 3, 0, 0.0)]
    assert T.summary(rows) == {"scored": 1, "inconclusive": 2, "total": 3}
    assert [T.level_band(v) for v in (5, 50, 90)] == ["low", "good", "high"]


def test_the_gain_snaps_to_a_rung_the_tuner_has():
    assert T.snap_gain(34.2) == 33.8
    assert T.snap_gain(0.0) == 0.0 and T.snap_gain(50.0) == 49.6
    for v in (0.4, 5.0, 13.9, 21.0, 41.0, 49.9):
        assert T.snap_gain(v) in T.GAINS


def test_ranked_tells_not_scored_from_off_won():
    assert not T.ranked(None, "gain")
    r = {"gain": None, "ppm": 5}
    assert not T.ranked(r, "gain") and T.ranked(r, "ppm") and not T.ranked(r, "fir")
    assert T.ranked(dict(r, fir=None), "fir")                   # off won


def test_fir_clamps_to_off_or_0_to_9():
    assert T.clamp("fir", None) is None
    assert T.clamp("fir", 0) == 0 and T.clamp("fir", 9) == 9
    with pytest.raises(ValueError):
        T.clamp("fir", 10)


def test_gain_may_be_automatic_for_listen_and_it_reaches_rtl_fm_as_no_g():
    # The maintainer, 2026-10-26: LIVE SETTINGS store what was heard, AUTO included (NWR, ADS-B run on it).
    assert T.clamp("gain", "auto") == "auto" and T.clamp("gain", " AUTO ") == "auto"
    assert T.clamp("gain", "auto", "pluto") == "auto"
    assert "-g" not in T.radio_argv("00000001", 144_390_000, 48_000, "auto", 0, 3, device_args=lambda s: ["-d", "1"])


def test_clamps_refuse_rather_than_pass_through():
    assert T.clamp("gain", 34.2) == 33.8 and T.clamp("vol", "0.5") == 0.5
    for name, bad in (("ppm", 201), ("fir", 10), ("vol", 0), ("freq_hz", 10_000_000), ("x", 1)):
        with pytest.raises(ValueError):
            T.clamp(name, bad)


def test_clamps_return_numbers_and_refuse_shell_shapes():
    assert T.clamp("vol", "0.503") == 0.5 and T.clamp("ppm", "-5") == -5
    assert T.clamp("fir", "9") == 9 and T.clamp("freq_hz", "144390000") == 144_390_000
    for bad in ("1; rm -rf /", "$(id)", "`id`", "1 | nc x 1", "--", ""):
        for name in ("gain", "ppm", "vol", "fir", "freq_hz"):
            with pytest.raises(ValueError):
                T.clamp(name, bad)
    for name, bad in (("gain", 99), ("gain", -1), ("ppm", -201), ("vol", 9), ("fir", -1),
                      ("freq_hz", 1_767_000_000)):
        with pytest.raises(ValueError):
            T.clamp(name, bad)


def test_the_plan_runs_the_values_picked_and_skips_an_empty_stage():
    assert T.plan([37.2, 20.7], [], [None, 4], []) == [("gain", 37.2), ("gain", 20.7), ("fir", None), ("fir", 4)]
    assert T.plan([], [5], [], []) == [("ppm", 5)]
    assert T.plan() == T.plan(T.GAINS, T.PPMS, T.FIRS, T.VOLS)
    assert T.plan([], [], [], [0.5, 0.7]) == [("vol", 0.5), ("vol", 0.7)]


def test_a_selection_keeps_grid_order_and_drops_duplicates():
    s = T.selection({"gains": [49.6, 0.0, 49.6], "ppms": [5, -5], "firs": [9, None, 3], "vols": [0.7, 0.5], "step_s": 30})
    assert s == {"gains": [0.0, 49.6], "ppms": [-5, 5], "firs": [None, 3, 9], "vols": [0.5, 0.7], "step_s": 30}
    assert T.selection({}) == {"gains": T.GAINS, "ppms": T.PPMS, "firs": T.FIRS, "vols": T.VOLS, "step_s": 60}
    # a page from before VOL sends no vols: its sweep has no VOL stage
    assert T.selection({"gains": [0.0], "ppms": [], "firs": [], "step_s": 60})["vols"] == []
    assert T.selection({}, "pluto")["vols"] == [] and T.selection({}, "pluto")["firs"] == []
    assert T.VOL_CHOICES == [round(0.1 * i, 1) for i in range(1, 16)]
    assert T.selection({"gains": [], "ppms": [], "firs": [None], "step_s": 60})["firs"] == [None]
    assert T.STEP_CHOICES == (30, 60, 120) and T.FIR_CHOICES == [None, *range(10)]


@pytest.mark.parametrize("args, bad", [
    ({"gains": [37.0]}, "gains"), ({"gains": [True]}, "gains"), ({"gains": "37.2"}, "gains"),
    ({"ppms": [3]}, "ppms"), ({"ppms": [5.0]}, "ppms"), ({"ppms": [False]}, "ppms"),
    ({"firs": [10]}, "firs"), ({"firs": [-1]}, "firs"), ({"firs": ["9"]}, "firs"), ({"firs": None}, "firs"),
    ({"step_s": 45}, "step_s"), ({"step_s": "60"}, "step_s"), ({"step_s": True}, "step_s"),
    ({"vols": [0.35]}, "vols"), ({"vols": [2.0]}, "vols"), ({"vols": "0.5"}, "vols"), ({"vols": [True]}, "vols"),
    ({"gains": [], "ppms": [], "firs": [], "vols": []}, "plan"),
])
def test_a_selection_refuses_what_the_grids_do_not_hold(args, bad):
    full = {"gains": [0.0], "ppms": [0], "firs": [None], "step_s": 60}
    with pytest.raises(ValueError) as e:
        T.selection(dict(full, **args))
    assert str(e.value) == bad


@pytest.mark.parametrize("drop", ["gains", "ppms", "firs", "step_s"])
def test_half_a_selection_is_refused_naming_the_first_missing(drop):
    full = {"gains": [0.0], "ppms": [0], "firs": [None], "step_s": 60}
    part = {k: v for k, v in full.items() if k != drop}
    with pytest.raises(ValueError) as e:
        T.selection(part)
    assert str(e.value) == drop
    assert T.selection(full)["step_s"] == 60


def test_time_left_runs_at_the_chosen_step():
    assert T.seconds_left(10, 0, 0.0, 30) == 300
    assert T.seconds_left(10, 9, 100.0, 120) == 20


def test_vol_is_ranked_by_decodes_then_direwolfs_level_nearest_50():
    gp = [("gain", 20.0, 9, 40.0), ("ppm", 0, 8, 40.0)]
    assert "vol" not in T.rank(gp)
    best = T.rank(gp + [("vol", 0.5, 9, 25.0, 52), ("vol", 0.8, 6, 40.0, 81)])
    assert best["vol"] == 0.5
    # a tie in decodes goes to direwolf's level nearest 50, not ours (ours says nothing on FM)
    tie = T.rank(gp + [("vol", 0.5, 7, 25.0, 48), ("vol", 0.9, 7, 45.0, 88)])
    assert tie["vol"] == 0.5
    assert T.ranked(tie, "vol") and not T.ranked(T.rank(gp), "vol")
    assert "vol" not in T.rank(gp + [("vol", 0.5, 2, 25.0, 50)])          # under the bar
