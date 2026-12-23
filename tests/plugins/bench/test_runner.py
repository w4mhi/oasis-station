import array
import io
import threading

import pytest

from oasis.plugins.bench import runner, store, tune
from oasis.state import client

ROWS = [{"id": "rtl-sdr-1", "kind": "rtl-sdr", "identity": "00000001", "model": "V4", "label": None,
         "present": True, "assignments": {}},
        {"id": "rtl-sdr-41", "kind": "rtl-sdr", "identity": "00000041", "model": "V3", "label": None,
         "present": True, "assignments": {"rx": ["feed"]}}]
PLUGGED = [(0, "00000041"), (1, "00000001")]
CSV = "2026-10-05, 14:00:00, 144000000, 144010000, 5000.0, 10, -40.0, -41.0, -12.0\n"
LISTEN = {"tool": "tune", "mode": "listen", "serial": "00000001", "freq_hz": 144_390_000,
          "gain": 37.2, "ppm": 0, "vol": 0.5, "fir": 3}
PKT = "[0.3] N0CALL-9>APRS,WIDE1-1:!3500.00N/08000.00W>\n"


class FakeProc:
    def __init__(self, argv, out="", **kw):
        self.argv, self.stdout, self.stdin = argv, io.StringIO(out), io.BytesIO()
        self.returncode, self.terminated = None, False

    def communicate(self, timeout=None):
        self.returncode = 0
        return self.stdout.getvalue(), ""

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated, self.returncode = True, -15

    kill = terminate

    def wait(self, timeout=None):
        return self.returncode


@pytest.fixture
def bench(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: ["-d", "1"] if s == "00000001" else None)
    seen, procs = [], []
    decoder_out = [""]

    def popen(argv, **kw):
        out = CSV if argv[0] == "rtl_power" else decoder_out[0] if argv[0] in ("direwolf", "multimon-ng") else ""
        p = FakeProc(argv, out)
        p.kw = kw
        procs.append(p)
        return p
    b = runner.Bench(publish=seen.append, devices=lambda: ROWS, plugged=lambda: PLUGGED, popen=popen,
                     which=lambda name: "/usr/bin/" + name, run_dir=str(tmp_path), autostep=False,
                     snr=lambda: None)
    b.seen, b.procs, b.decoder_out = seen, procs, decoder_out
    yield b
    b.stop()


def wait_for(b, state):
    for _ in range(200):
        if b.view()["state"] == state:
            return
        threading.Event().wait(0.01)
    raise AssertionError(b.view())


def drained(b):
    """The reader thread has parsed every fake decoder line."""
    b._pipe._reader.join(2)
    b._pipe._pump.join(2)


# ── the brief's tests (device_args patched in the fixture) ──────────────────

def test_a_sweep_runs_on_the_free_dongle_saves_and_publishes(bench):
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m", "gain": 32.8, "dwell_s": 20, "label": "A"})
    wait_for(bench, "done")
    v = bench.view()
    assert bench.procs[0].argv[:3] == ["rtl_power", "-d", "1"]
    rec = store.sweep(v["sweep"]["id"])
    assert rec["bins"] == [-40.0, -41.0, -12.0]
    assert (rec["serial"], rec["model"], rec["preset"], rec["label"]) == ("00000001", "V4", "2m", "A")
    assert (rec["lo_hz"], rec["hi_hz"], rec["step_hz"], rec["dwell_s"], rec["gain"]) == \
        (144000000, 148000000, 5000.0, 20, 32.8)
    assert [s["state"] for s in bench.seen][0] == "sweeping" and bench.seen[-1]["state"] == "done"
    assert bench.procs[0].kw.get("start_new_session") is True


def test_a_held_dongle_is_refused_and_nothing_starts(bench):
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000041", "preset": "2m", "gain": 32.8, "dwell_s": 20})
    assert e.value.code == "bench.held" and bench.procs == []


def test_one_run_at_a_time(bench, monkeypatch):
    monkeypatch.setattr(runner.Bench, "_run_sweep", lambda self, *a: threading.Event().wait(0.5))
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m", "gain": 32.8, "dwell_s": 20})
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m", "gain": 32.8, "dwell_s": 20})
    assert e.value.code == "bench.busy" and e.value.values["tool_text"] == "bench.tool.sweep"
    assert str(e.value) == "ANTENNA SWEEP is already running."


def test_listen_runs_until_stop_whoever_watches(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    now[0] += 3600
    bench.tick()
    assert bench.view()["state"] == "listening"


def test_tune_uses_multimon_at_its_rate_when_direwolf_is_missing(bench):
    bench.which = lambda name: None if name == "direwolf" else "/usr/bin/" + name
    bench.start(LISTEN)
    radio, dec = bench.procs[0].argv, bench.procs[1].argv
    assert radio[radio.index("-s") + 1] == "22050" and dec[0] == "multimon-ng"
    bench.stop()


# ── refusals ─────────────────────────────────────────────────────────────────

def test_a_start_without_a_serial_is_refused(bench):
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "preset": "2m"})
    assert e.value.code == "bench.no_serial" and bench.procs == []


def test_a_free_dongle_that_is_not_enumerated_is_refused(bench, monkeypatch):
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: None)
    with pytest.raises(client.Refused) as e:
        bench.start(LISTEN)
    assert e.value.code == "bench.not_plugged" and bench.procs == []


@pytest.mark.parametrize("field,value", [("gain", 99), ("ppm", "x"), ("vol", 0), ("fir", 12),
                                         ("freq_hz", 5), ("mode", "scan")])
def test_a_bad_tune_number_is_refused_by_name(bench, field, value):
    with pytest.raises(client.Refused) as e:
        bench.start(dict(LISTEN, **{field: value}))
    assert e.value.code == "bench.bad_param" and e.value.values["param_text"] == f"bench.param.{field}"
    assert "{" not in str(e.value) and field not in str(e.value)
    assert bench.procs == []


def test_a_bad_custom_range_says_what_is_wrong_in_words(bench):
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000001", "lo_hz": 144000000, "hi_hz": 144000100,
                     "step_hz": 5000, "dwell_s": 20})
    assert e.value.code == "bench.bad_request" and e.value.values["reason_text"] == "bench.sweep.too_narrow"
    assert str(e.value) == "The range is narrower than four bins."
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m", "dwell_s": 999})
    assert e.value.code == "bench.bad_dwell" and str(e.value) == "Dwell must be 1–120 seconds."
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000001", "lo_hz": 100000000, "hi_hz": 200000000,
                     "step_hz": 1000, "dwell_s": 20})
    assert e.value.code == "bench.too_many_bins" and "{" not in str(e.value) and "100000" in str(e.value)
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000001", "preset": "6m"})
    assert e.value.values["param_text"] == "bench.param.preset"
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "nap", "serial": "00000001"})
    assert e.value.values["param_text"] == "bench.param.tool"


def test_no_decoder_is_refused(bench):
    bench.which = lambda name: None
    with pytest.raises(client.Refused) as e:
        bench.start(LISTEN)
    assert e.value.code == "bench.no_decoder" and bench.procs == []


# ── SWEEP ────────────────────────────────────────────────────────────────────

def test_a_custom_sweep_saves_no_preset(bench):
    bench.start({"tool": "sweep", "serial": "00000001", "lo_hz": 144000000, "hi_hz": 144100000,
                 "step_hz": 5000, "dwell_s": 10, "gain": 30})
    wait_for(bench, "done")
    rec = store.sweep(bench.view()["sweep"]["id"])
    assert rec["preset"] is None and rec["gain"] == 28.0 and rec["hi_hz"] == 144100000
    assert bench.procs[0].argv[bench.procs[0].argv.index("-f") + 1] == "144000000:144100000:5000"


def test_a_sweep_with_no_csv_fails(bench):
    bench._popen = lambda argv, **kw: bench.procs.append(FakeProc(argv, "")) or bench.procs[-1]
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m"})
    wait_for(bench, "failed")
    assert bench.view()["error"] == {"key": "bench.sweep.no_data", "vars": {}}


def test_stopping_a_sweep_terminates_rtl_power(bench):
    release = threading.Event()

    class Slow(FakeProc):
        def communicate(self, timeout=None):
            release.wait(2)
            return "", ""

        def terminate(self):
            FakeProc.terminate(self)
            release.set()
    bench._popen = lambda argv, **kw: bench.procs.append(Slow(argv)) or bench.procs[-1]
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m"})
    v = bench.stop()
    assert v["state"] == "stopped" and bench.procs[0].terminated
    bench._thread.join(2)
    assert bench.view()["state"] == "stopped" and bench.seen[-1]["state"] == "stopped"


# ── TUNE listen ──────────────────────────────────────────────────────────────

def test_listen_counts_packets_and_keeps_the_last_heard(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.decoder_out[0] = PKT * 3 + "audio level = 47(12/9)   [NONE]   ___\n"
    v = bench.start(LISTEN)
    assert v["state"] == "listening" and v["tune"]["decoder"] == "direwolf"
    drained(bench)
    bench.tick()
    t = bench.view()["tune"]
    assert t["decodes_30s"] == 3 and t["per_min"] == 6
    assert t["heard"][0]["src"] == "N0CALL-9" and t["heard"][0]["path"] == "WIDE1-1"
    assert t["demod"] == [12, 9]
    now[0] += tune.WINDOW_S + 1
    bench.keepalive()
    bench.tick()
    assert bench.view()["tune"]["decodes_30s"] == 0 and bench.view()["state"] == "listening"


def test_direwolf_gets_its_conf_and_both_children_their_own_session(bench, tmp_path):
    bench.start(LISTEN)
    assert (tmp_path / "oasis-tune.conf").read_text() == tune.CONF
    radio, dec = bench.procs
    assert dec.argv[dec.argv.index("-c") + 1] == str(tmp_path / "oasis-tune.conf")
    assert radio.kw["start_new_session"] and dec.kw["start_new_session"]
    assert "shell" not in radio.kw and "shell" not in dec.kw


def test_a_dead_pipeline_fails_the_run(bench):
    bench.start(LISTEN)
    bench.procs[0].returncode = 1
    bench.tick()
    v = bench.view()
    assert v["state"] == "failed" and v["error"] == {"key": "bench.tune.exited", "vars": {"rc": 1}}


def test_volume_changes_live_and_gain_restarts(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    pipe = bench._pipe
    bench.set({"vol": 2})
    assert bench._pipe is pipe and pipe.vol == 2.0 and len(bench.procs) == 2
    v = bench.set({"gain": 21})
    assert v["tune"]["gain"] == 20.7 and len(bench.procs) == 2
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    assert len(bench.procs) == 4 and bench.procs[0].terminated
    radio = bench.procs[2].argv
    assert radio[radio.index("-g") + 1] == "20.7"
    with pytest.raises(client.Refused) as e:
        bench.set({"ppm": 999})
    assert e.value.values["param_text"] == "bench.param.ppm"


def test_publishes_at_most_once_a_second_while_numbers_move(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    n = len(bench.seen)
    bench._pipe.level = 40
    bench.tick()
    bench._pipe.level = 41
    bench.tick()
    assert len(bench.seen) == n + 1
    now[0] += 1.0
    bench.tick()                                          # nothing moved: nothing sent
    assert len(bench.seen) == n + 1
    bench._pipe.level = 42
    bench.tick()
    assert len(bench.seen) == n + 2


# ── TUNE sweep ───────────────────────────────────────────────────────────────

def test_a_tune_sweep_walks_the_plan_and_ranks(bench, monkeypatch):
    monkeypatch.setattr(tune, "GAINS", [20.7, 37.2])
    monkeypatch.setattr(tune, "PPMS", [-5, 0, 5])
    monkeypatch.setattr(tune, "VOLS", [])
    monkeypatch.setattr(tune, "FIRS", [])
    now = [1000.0]
    bench.clock = lambda: now[0]
    # Decodes per step: gain 20.7 -> 1, gain 37.2 -> 4, ppm -5 -> 0, 0 -> 5, +5 -> 3.
    per_step = iter([1, 4, 0, 5, 3])
    bench.decoder_out[0] = PKT * next(per_step)
    v = bench.start(dict(LISTEN, mode="sweep"))
    assert (v["state"], v["tune"]["step"], v["tune"]["of"]) == ("tuning", 1, 5)
    assert v["tune"]["gain"] == 20.7 and v["tune"]["seconds_left"] == 5 * tune.STEP_S
    gains, windows = [], []
    for _ in range(5):
        drained(bench)
        bench._pipe.level = 50
        bench.tick()
        gains.append(bench.view()["tune"]["gain"])
        now[0] += tune.STEP_S
        bench.decoder_out[0] = PKT * next(per_step, 0)
        bench.tick()
        if bench.view()["state"] == "tuning":
            windows.append(bench.view()["tune"]["decodes_30s"])
    v = bench.view()
    assert v["state"] == "done"
    # the fifth is direwolf's mean level in the step: none here, the fake prints no level line
    assert v["tune"]["results"] == [["gain", 20.7, 1, 50, None], ["gain", 37.2, 4, 50, None],
                                    ["ppm", -5, 0, 50, None], ["ppm", 0, 5, 50, None], ["ppm", 5, 3, 50, None]]
    assert gains == [20.7, 37.2, 37.2, 37.2, 37.2]
    assert [w for w in windows] == [0, 0, 0, 0]            # each step starts its own 30 s window        # the ppm steps run at the ranked gain
    assert v["tune"]["best"] == {"gain": 37.2, "ppm": 0, "fir": 3, "vol": 0.5, "per_min": 5, "level": 50}
    assert all(p.terminated for p in bench.procs)


def _sweep(bench, per_step, steps):
    """Run a TUNE sweep to its end; the rtl_fm argv of each step."""
    now = [1000.0]
    bench.clock = lambda: now[0]
    it = iter(per_step)
    bench.decoder_out[0] = PKT * next(it)
    bench.start(dict(LISTEN, mode="sweep"))
    for _ in range(steps):
        drained(bench)
        bench._pipe.level = 50
        bench.tick()
        now[0] += tune.STEP_S
        bench.decoder_out[0] = PKT * next(it, 0)
        bench.tick()
    return [p.argv for p in bench.procs if p.argv[0] == "rtl_fm"]


def test_the_fir_stage_runs_last_at_the_best_gain_and_ppm_and_off_can_win(bench, monkeypatch):
    monkeypatch.setattr(tune, "GAINS", [20.7, 37.2])
    monkeypatch.setattr(tune, "PPMS", [-5, 5])
    monkeypatch.setattr(tune, "VOLS", [])
    monkeypatch.setattr(tune, "FIRS", [None, 0, 9])
    radios = _sweep(bench, [1, 4, 5, 3, 6, 4, 5], 7)
    v = bench.view()
    assert v["state"] == "done" and v["tune"]["of"] == 7
    assert [r[0] for r in v["tune"]["results"][4:]] == ["fir"] * 3
    fir_steps = radios[4:]
    assert [r[r.index("-p") + 1] for r in fir_steps] == ["-5"] * 3          # the ranked ppm
    assert [r[r.index("-g") + 1] for r in fir_steps] == ["37.2"] * 3        # the ranked gain
    assert "-F" not in fir_steps[0] and fir_steps[1][fir_steps[1].index("-F") + 1] == "0"
    assert fir_steps[2][fir_steps[2].index("-F") + 1] == "9"
    assert all(r[r.index("-F") + 1] == "3" for r in radios[:4])           # earlier stages at the base fir
    assert v["tune"]["best"] == {"gain": 37.2, "ppm": -5, "fir": None, "vol": 0.5, "per_min": 6, "level": 50}
    assert v["tune"]["fir"] is None


def test_an_unscored_fir_stage_keeps_the_base_fir(bench, monkeypatch):
    monkeypatch.setattr(tune, "GAINS", [37.2])
    monkeypatch.setattr(tune, "PPMS", [5])
    monkeypatch.setattr(tune, "VOLS", [])
    monkeypatch.setattr(tune, "FIRS", [None, 9])
    _sweep(bench, [4, 5, 1, 2], 4)
    assert bench.view()["tune"]["best"] == {"gain": 37.2, "ppm": 5, "fir": 3, "vol": 0.5, "per_min": 5, "level": 50}


def test_a_fir_win_is_best(bench, monkeypatch):
    monkeypatch.setattr(tune, "GAINS", [37.2])
    monkeypatch.setattr(tune, "PPMS", [5])
    monkeypatch.setattr(tune, "VOLS", [])
    monkeypatch.setattr(tune, "FIRS", [None, 9])
    _sweep(bench, [4, 5, 3, 7], 4)
    assert bench.view()["tune"]["best"] == {"gain": 37.2, "ppm": 5, "fir": 9, "vol": 0.5, "per_min": 7, "level": 50}


def test_a_start_without_fir_is_refused_but_an_explicit_null_is_off(bench):
    with pytest.raises(client.Refused) as e:
        bench.start({k: v for k, v in LISTEN.items() if k != "fir"})
    assert e.value.code == "bench.bad_param" and e.value.values["param_text"] == "bench.param.fir"
    assert bench.procs == []
    assert bench.start(dict(LISTEN, fir=None))["tune"]["fir"] is None


def test_listen_with_fir_off_passes_no_filter_flag(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(dict(LISTEN, fir=None))
    assert bench.procs[0].argv[0] == "rtl_fm" and "-F" not in bench.procs[0].argv
    assert bench.view()["tune"]["fir"] is None
    bench.set({"fir": 0})
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    assert bench.procs[2].argv[0] == "rtl_fm" and bench.procs[2].argv[bench.procs[2].argv.index("-F") + 1] == "0"


def test_a_tune_sweep_runs_the_values_picked_at_the_step_picked(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.decoder_out[0] = PKT * 4
    v = bench.start(dict(LISTEN, mode="sweep", gains=[49.6, 20.7], ppms=[], firs=[9], step_s=30))
    t = v["tune"]
    assert t["plan"] == [["gain", 20.7], ["gain", 49.6], ["fir", 9]] and t["step_s"] == 30
    assert (t["of"], t["gain"], t["seconds_left"]) == (3, 20.7, 90)
    drained(bench)
    bench.tick()
    now[0] += 29
    bench.tick()
    assert bench.view()["tune"]["step"] == 1 and bench.view()["tune"]["seconds_left"] == 61
    now[0] += 1
    bench.decoder_out[0] = PKT * 6
    bench.tick()
    assert bench.view()["tune"]["step"] == 2
    for _ in range(2):
        drained(bench)
        bench.tick()
        now[0] += 30
        bench.decoder_out[0] = PKT * 3
        bench.tick()
    v = bench.view()
    assert v["state"] == "done" and [r[:2] for r in v["tune"]["results"]] == t["plan"]
    radios = [p.argv for p in bench.procs if p.argv[0] == "rtl_fm"]
    assert all(r[r.index("-p") + 1] == "0" for r in radios)                # no ppm stage: the base ppm
    assert radios[2][radios[2].index("-g") + 1] == "49.6"                  # fir at the ranked gain
    assert v["tune"]["best"] == {"gain": 49.6, "ppm": 0, "fir": 9, "vol": 0.5, "per_min": 6, "level": 0}


@pytest.mark.parametrize("extra, param", [
    ({"gains": [37.0]}, "bench.param.gains"), ({"ppms": [1]}, "bench.param.ppms"),
    ({"firs": [12]}, "bench.param.firs"), ({"step_s": 90}, "bench.param.step_s"),
    ({"gains": [], "ppms": [], "firs": []}, "bench.param.plan"),
])
def test_a_tune_sweep_refuses_a_bad_selection(bench, extra, param):
    with pytest.raises(client.Refused) as e:
        bench.start(dict(LISTEN, mode="sweep", **dict({"gains": [0.0], "ppms": [0], "firs": [None], "step_s": 60}, **extra)))
    assert e.value.code == "bench.bad_param" and e.value.values["param_text"] == param
    assert bench.procs == [] and bench.view()["state"] == "idle"


def test_listen_ignores_a_selection_and_carries_no_plan(bench):
    v = bench.start(dict(LISTEN, gains=[], ppms=[], firs=[], step_s=7))
    assert v["state"] == "listening" and v["tune"]["plan"] is None and v["tune"]["step_s"] is None


# ── the pipeline ─────────────────────────────────────────────────────────────

class Chunks:
    """A pipe read() that hands back odd-sized chunks, then EOF."""
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def read(self, n):
        return self.chunks.pop(0) if self.chunks else b""

    def close(self):
        pass


class Sink(io.BytesIO):
    def close(self):
        self.closed_ = True


def test_the_pump_keeps_samples_aligned_across_odd_reads():
    samples = array.array("h", [100, -200, 300])
    raw = samples.tobytes()
    procs = []

    def popen(argv, **kw):
        p = FakeProc(argv)
        if argv[0] == "rtl_fm":
            p.stdout = Chunks([raw[:3], raw[3:]])
        else:
            p.stdin = Sink()
        procs.append(p)
        return p
    pipe = runner.Pipeline(["rtl_fm"], ["direwolf"], "direwolf", 2.0, popen)
    pipe.start()
    pipe._pump.join(2)
    out = array.array("h")
    out.frombytes(procs[1].stdin.getvalue())
    assert list(out) == [200, -400, 600] and procs[1].stdin.closed_
    pipe.stop()
    assert all(p.terminated for p in procs)


def test_stop_kills_a_child_that_ignores_terminate():
    class Stubborn(FakeProc):
        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            if self.returncode is None:
                import subprocess
                raise subprocess.TimeoutExpired("x", timeout)
            return self.returncode

        def kill(self):
            self.returncode = -9
    procs = []
    pipe = runner.Pipeline(["rtl_fm"], ["direwolf"], "direwolf", 1.0,
                           lambda argv, **kw: procs.append(Stubborn(argv)) or procs[-1])
    pipe.start()
    pipe.stop()
    assert [p.returncode for p in procs] == [-9, -9]


def test_the_autostep_thread_ends_with_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: ["-d", "1"])
    b = runner.Bench(publish=lambda v: None, devices=lambda: ROWS, plugged=lambda: PLUGGED,
                     popen=lambda argv, **kw: FakeProc(argv), which=lambda n: "/usr/bin/" + n,
                     run_dir=str(tmp_path))
    b.start(LISTEN)
    assert b._thread.is_alive()
    b.stop()
    b._thread.join(2)
    assert not b._thread.is_alive() and b.view()["state"] == "stopped"


def test_a_crashed_sweep_thread_fails_the_run(bench, monkeypatch):
    def boom(self, *a):
        raise RuntimeError("boom")
    monkeypatch.setattr(runner.Bench, "_run_sweep", boom)
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m"})
    wait_for(bench, "failed")
    assert bench.view()["error"] == {"key": "bench.run_crashed", "vars": {}}
    assert bench.seen[-1]["state"] == "failed"


def test_a_crashed_tune_loop_fails_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: ["-d", "1"])
    procs = []
    b = runner.Bench(publish=lambda v: None, devices=lambda: ROWS, plugged=lambda: PLUGGED,
                     popen=lambda argv, **kw: procs.append(FakeProc(argv)) or procs[-1],
                     which=lambda n: "/usr/bin/" + n, run_dir=str(tmp_path))
    monkeypatch.setattr(runner.Bench, "tick", lambda self: 1 / 0)
    b.start(LISTEN)
    b._thread.join(2)
    assert b.view()["state"] == "failed" and b.view()["error"]["key"] == "bench.run_crashed"
    assert all(p.terminated for p in procs)


def test_an_unwritable_run_dir_is_refused(bench, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    bench.run_dir = str(blocker / "sub")
    with pytest.raises(client.Refused) as e:
        bench.start(LISTEN)
    assert e.value.code == "bench.no_run_dir" and bench.procs == []


def test_a_step_starts_after_its_pipeline_is_up(bench, monkeypatch):
    monkeypatch.setattr(tune, "GAINS", [20.7, 37.2])
    monkeypatch.setattr(tune, "PPMS", [0])
    monkeypatch.setattr(tune, "VOLS", [])
    now = [1000.0]
    bench.clock = lambda: now[0]
    real = bench._popen

    def slow(argv, **kw):                  # every spawn costs 5 s of clock
        now[0] += 5
        return real(argv, **kw)
    bench._popen = slow
    bench.start(dict(LISTEN, mode="sweep"))
    assert bench._step_t0 == now[0]
    now[0] += tune.STEP_S
    bench.tick()
    assert bench.view()["tune"]["step"] == 2 and bench._step_t0 == now[0]


# ── the dongle taken mid-run ─────────────────────────────────────────────────

TAKEN = [dict(ROWS[0], assignments={"rx": ["oasis-aprs"]}), ROWS[1]]
GONE = {"key": "bench.taken", "vars": {"serial": "00000001", "services": "oasis-aprs"}}


def test_a_dongle_assigned_mid_listen_ends_the_run_within_thirty_seconds(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    bench.devices = lambda: TAKEN
    now[0] += runner.TAKEN_CHECK_S - 1
    bench.keepalive()
    bench.tick()
    assert bench.view()["state"] == "listening"          # not checked yet
    now[0] += 1
    bench.tick()
    v = bench.view()
    assert v["state"] == "failed" and v["error"] == GONE
    assert all(p.terminated for p in bench.procs) and bench.seen[-1]["error"] == GONE


def test_a_dongle_assigned_mid_sweep_is_caught_at_the_next_step(bench, monkeypatch):
    monkeypatch.setattr(tune, "GAINS", [20.7, 37.2])
    monkeypatch.setattr(tune, "PPMS", [0])
    monkeypatch.setattr(tune, "VOLS", [])
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(dict(LISTEN, mode="sweep"))
    bench.devices = lambda: TAKEN
    bench._checked_at = now[0] + tune.STEP_S            # only the restart may notice
    now[0] += tune.STEP_S
    bench.tick()
    v = bench.view()
    assert v["state"] == "failed" and v["error"] == GONE and len(bench.procs) == 2


def test_a_dead_bus_during_the_recheck_does_not_end_the_run(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)

    def down():
        raise client.StateUnavailable("down")
    bench.devices = down
    now[0] += runner.TAKEN_CHECK_S
    bench.keepalive()
    bench.tick()
    assert bench.view()["state"] == "listening"
    bench.set({"gain": 21})                              # a restart re-checks too
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    assert bench.view()["state"] == "listening" and len(bench.procs) == 4


def test_a_sweep_stopped_while_rtl_power_reads_saves_nothing(bench, monkeypatch):
    saved = []
    monkeypatch.setattr(store, "save_sweep", lambda rec: saved.append(rec) or "x")

    class StoppedMid(FakeProc):
        def communicate(self, timeout=None):
            bench._lock.acquire()
            bench._view["state"] = "stopped"             # stop() won the race; it publishes
            bench._lock.release()
            return CSV, ""
    bench._popen = lambda argv, **kw: bench.procs.append(StoppedMid(argv)) or bench.procs[-1]
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m"})
    bench._thread.join(2)
    assert saved == [] and bench.view()["state"] == "stopped"


# ── live changes settle; the old rtl_fm is gone first ────────────────────────

def test_a_burst_of_gain_changes_restarts_once_with_the_last(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    real = bench._popen

    def checked(argv, **kw):            # the old pair is reaped before the new rtl_fm spawns
        assert all(p.returncode is not None for p in bench.procs[:2])
        return real(argv, **kw)
    for g in (20.7, 25.4, 29.7, 33.8, 40.2):
        v = bench.set({"gain": g})
        assert v["tune"]["gain"] == g and len(bench.procs) == 2      # shown at once, nothing spawned
        now[0] += 0.3
        bench.keepalive()
        bench.tick()
    bench._popen = checked
    assert len(bench.procs) == 2
    now[0] += runner.SETTLE_S - 0.31
    bench.tick()
    assert len(bench.procs) == 2                         # not yet: 1.5 s after the LAST change
    now[0] += 0.02
    bench.tick()
    radios = [p for p in bench.procs if p.argv[0] == "rtl_fm"]
    assert len(radios) == 2 and radios[1].argv[radios[1].argv.index("-g") + 1] == "40.2"
    assert bench.procs[0].returncode is not None and bench.view()["state"] == "listening"
    bench.tick()
    assert len(bench.procs) == 4                         # one restart, not one per change


def test_a_stuck_old_rtl_fm_fails_the_run_and_nothing_reopens_the_dongle(bench):
    import subprocess

    class Stuck(FakeProc):
        def terminate(self):
            self.terminated = True

        kill = terminate

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("rtl_fm", timeout)
    now = [1000.0]
    bench.clock = lambda: now[0]
    real = bench._popen
    bench._popen = lambda argv, **kw: (bench.procs.append(Stuck(argv)) or bench.procs[-1]) \
        if argv[0] == "rtl_fm" else real(argv, **kw)
    bench.start(LISTEN)
    bench.set({"gain": 21})
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    v = bench.view()
    assert v["state"] == "failed" and v["error"] == {"key": "bench.tune.stuck", "vars": {}}
    assert len(bench.procs) == 2 and bench.seen[-1]["error"]["key"] == "bench.tune.stuck"


def test_volume_is_immediate_while_a_restart_settles(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    bench.set({"gain": 21})
    pipe = bench._pipe
    bench.set({"vol": 1.5})
    assert pipe.vol == 1.5 and len(bench.procs) == 2
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    assert bench._pipe is not pipe and bench._pipe.vol == 1.5


def test_a_tune_sweep_still_takes_only_the_volume(bench):
    bench.start(dict(LISTEN, mode="sweep"))
    with pytest.raises(client.Refused) as e:
        bench.set({"gain": 21})
    assert e.value.code == "bench.busy" and bench._settle_at is None


class Undying(FakeProc):
    """A child that outlives terminate, kill and every wait, until freed."""
    def terminate(self):
        self.terminated = True

    kill = terminate

    def wait(self, timeout=None):
        import subprocess
        raise subprocess.TimeoutExpired(self.argv[0], timeout)


def test_a_set_returns_while_a_slow_restart_holds_the_run(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    real, entered, release = bench._popen, threading.Event(), threading.Event()

    def blocked(argv, **kw):
        if argv[0] == "rtl_fm":
            entered.set()
            release.wait(5)
        return real(argv, **kw)
    bench._popen = blocked
    bench.set({"gain": 21})
    now[0] += runner.SETTLE_S
    bench.keepalive()
    t = threading.Thread(target=bench.tick)
    t.start()
    assert entered.wait(2)                       # the tick holds _ctl inside the spawn
    done = threading.Event()
    threading.Thread(target=lambda: (bench.set({"vol": 1.75}), done.set())).start()
    assert done.wait(1)                          # the web request did not wait for it
    assert bench.view()["tune"]["vol"] == 1.75
    release.set()
    t.join(2)
    assert bench._pipe.vol == 1.75 and len(bench.procs) == 4   # the vol reached the new pipeline


def test_a_run_ended_while_a_change_settles_shows_what_rtl_fm_ran_with(bench):
    bench.start(LISTEN)
    bench.set({"gain": 21, "fir": 0})
    assert bench.view()["tune"]["gain"] == 20.7
    v = bench.stop()
    assert (v["tune"]["gain"], v["tune"]["fir"]) == (37.2, 3) and bench._settle_at is None
    assert len(bench.procs) == 2


def test_a_stuck_rtl_fm_blocks_only_its_own_dongle_until_it_is_gone(bench, monkeypatch):
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: {"00000001": ["-d", "1"], "00000002": ["-d", "2"]}.get(s))
    bench.devices = lambda: ROWS + [dict(ROWS[0], id="rtl-sdr-2", identity="00000002")]
    bench.plugged = lambda: PLUGGED + [(2, "00000002")]
    now = [1000.0]
    bench.clock = lambda: now[0]
    real = bench._popen
    bench._popen = lambda argv, **kw: (bench.procs.append(Undying(argv)) or bench.procs[-1]) \
        if argv[0] == "rtl_fm" else real(argv, **kw)
    bench.start(LISTEN)
    bench.set({"gain": 21})
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    assert bench.view()["error"]["key"] == "bench.tune.stuck"
    bench._popen = real
    with pytest.raises(client.Refused) as e:
        bench.start(LISTEN)
    assert e.value.code == "bench.tune_stuck" and len(bench.procs) == 2
    assert bench.start(dict(LISTEN, serial="00000002"))["serial"] == "00000002"   # another dongle is fine
    bench.stop()
    bench.procs[0].returncode = -9               # it finally exits
    assert bench.start(LISTEN)["state"] == "listening" and len(bench.procs) == 6


def test_a_decoder_that_will_not_die_is_stuck_too(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    real = bench._popen
    bench._popen = lambda argv, **kw: (bench.procs.append(Undying(argv)) or bench.procs[-1]) \
        if argv[0] == "direwolf" else real(argv, **kw)
    bench.start(LISTEN)
    bench.set({"ppm": 3})
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    v = bench.view()
    assert bench.procs[0].returncode is not None             # rtl_fm exited
    assert v["state"] == "failed" and v["error"]["key"] == "bench.tune.stuck" and len(bench.procs) == 2
    assert v["tune"]["ppm"] == 0
    assert bench.start(LISTEN)["state"] == "listening"       # the dongle itself was released


def test_a_change_the_restart_already_picked_up_does_not_restart_twice(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(LISTEN)
    real = bench._popen

    def late(argv, **kw):               # a change lands while the restart spawns
        if argv[0] == "rtl_fm":
            bench._settle_at = now[0] + runner.SETTLE_S
        return real(argv, **kw)
    bench.set({"gain": 21})
    bench._popen = late
    now[0] += runner.SETTLE_S
    bench.keepalive()
    bench.tick()
    assert len(bench.procs) == 4 and bench._settle_at is None


def test_a_band_takes_the_bin_asked_and_keeps_both_asked_and_got(bench):
    # rtl_power's bin is a maximum: the CSV's step (5000.0 here) is what it used.
    bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m", "step_hz": 6000, "gain": 32.8,
                 "dwell_s": 20, "label": "B"})
    wait_for(bench, "done")
    argv = bench.procs[0].argv
    assert argv[argv.index("-f") + 1] == "144000000:148000000:6000"
    rec = store.sweep(bench.view()["sweep"]["id"])
    assert (rec["req_step_hz"], rec["step_hz"]) == (6000, 5000.0)
    assert store.sweeps()[0]["req_step_hz"] == 6000 and store.sweeps()[0]["step_hz"] == 5000.0


def test_a_band_with_too_fine_a_bin_is_refused_with_the_reason(bench):
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "sweep", "serial": "00000001", "preset": "2m", "step_hz": 500, "gain": 32.8,
                     "dwell_s": 20})
    assert e.value.code == "bench.too_many_bins" and bench.procs == []
# ── the SNR, the tries and direwolf's lines ─────────────────────────────────

class Halving:
    """An SNR reader: half the first sample's value, so a test can steer it."""

    def __call__(self, pcm):
        return array.array("h", pcm[:2])[0] / 2


DW = ("DCD 0 = 1\nN0CALL-9 audio level = 54(14/14)    |||||_|__\n" + PKT + "DCD 0 = 0\n"
      "DCD 0 = 1\nDCD 0 = 0\n"
      "ADEVICE0: Sample rate approx. 48.0 k, 0 errors, receive audio level CH0 33\n")


def test_the_tries_and_the_log_reach_the_view(bench):
    bench.decoder_out[0] = DW
    bench.start(LISTEN)
    drained(bench)
    bench.tick()
    dw = bench.view()["tune"]["dw"]
    ok, bad = sorted(dw["attempts"], key=lambda e: e["result"])
    assert (ok["result"], ok["src"], ok["decoders"], ok["of"], ok["tones"]) == ("decoded", "N0CALL-9", 6, 9, [14, 14])
    assert (dw["dw_level"], dw["dw_tones"]) == (54, [14, 14])          # the last decode's, for the bar
    assert (bad["result"], bad["why"]) == ("failed", "bench.why.noise")
    assert (dw["decoded"], dw["failed"]) == (1, 1) and dw["since"] is not None
    kinds = [(e["kind"], e["id"]) for e in dw["log"]]
    # the decoded DCD keeps its lines, all with its id; the empty one is one line
    assert kinds == [("dcd", ok["id"]), ("", ok["id"]), ("pk", ok["id"]), ("dcd", ok["id"]), ("fail", bad["id"])]
    assert dw["log"][-1]["text"] is None and dw["log"][-1]["ms"] == bad["ms"]
    assert not any("Sample rate" in (e["text"] or "") for e in dw["log"])     # the stats are the bar's


def test_reset_clears_the_tries_and_the_log(bench):
    bench.decoder_out[0] = DW
    bench.start(LISTEN)
    drained(bench)
    bench.tick()
    since = bench.view()["tune"]["dw"]["since"]
    bench.set({"reset": True})
    dw = bench.view()["tune"]["dw"]
    assert dw["attempts"] == [] and dw["log"] == [] and dw["decoded"] == 0 and dw["since"] >= since


def test_the_pump_reads_the_snr_of_each_block(tmp_path, monkeypatch):
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: ["-d", "1"])
    audio_ = array.array("h", [100, 0] * 4800).tobytes()

    def popen(argv, **kw):
        p = FakeProc(argv)
        p.stdout = io.BytesIO(audio_ if argv[0] == "rtl_fm" else b"")
        return p
    pipe = runner.Pipeline(["rtl_fm"], ["direwolf"], "direwolf", 1.0, popen, snr=Halving())
    pipe.start()
    pipe._pump.join(2)
    assert pipe.snr == 50 and pipe.snr_peak() == 50
    assert {s for _, s in pipe.blocks(0, 2e9)} == {50}
    pipe.stop()


def test_without_numpy_the_snr_is_none_and_tune_still_runs(bench):
    bench._make_snr = lambda: None
    bench.start(LISTEN)
    assert bench.view()["state"] == "listening" and bench._pipe.snr is None


def test_listen_streams_its_audio_until_the_run_ends(bench):
    bench.start(LISTEN)
    assert bench.taps.is_open()
    bench.stop()
    assert not bench.taps.is_open()


# ── VOL as a sweep stage ────────────────────────────────────────────────────

def test_a_vol_step_sets_the_volume_and_owns_it(bench, monkeypatch):
    now = [1000.0]
    bench.clock = lambda: now[0]
    bench.start(dict(LISTEN, mode="sweep", gains=[], ppms=[], firs=[], vols=[0.5, 0.8], step_s=30))
    assert bench.view()["tune"]["vol"] == 0.5 and bench._pipe.vol == 0.5
    with pytest.raises(client.Refused) as e:
        bench.set({"vol": 0.9})
    assert e.value.code == "bench.busy"
    now[0] += 31
    bench.tick()
    assert bench.view()["tune"]["vol"] == 0.8


def test_each_step_keeps_direwolfs_level_and_the_best_carries_vol(bench):
    now = [1000.0]
    bench.clock = lambda: now[0]
    heard = "N0CALL-9 audio level = 52(20/20)    |||||||__\n" + PKT
    bench.decoder_out[0] = heard * 4
    bench.start(dict(LISTEN, mode="sweep", gains=[], ppms=[], firs=[], vols=[0.5], step_s=30))
    drained(bench)
    bench.tick()
    now[0] += 31
    bench.tick()
    v = bench.view()["tune"]
    assert v["results"][0][:3] == ["vol", 0.5, 4] and v["results"][0][4] == 52
    assert v["best"]["vol"] == 0.5 and v["vol"] == 0.5


def test_identify_reads_a_free_dongles_tuner_and_keeps_it_on_its_device(tmp_path):
    kept, read = [], []
    b = runner.Bench(publish=lambda v: None, devices=lambda: ROWS, plugged=lambda: PLUGGED, run_dir=str(tmp_path),
                     read_tuner=lambda i: read.append(i) or "Rafael Micro R820T", record=lambda d, t: kept.append((d, t)))
    assert b.identify({"serial": "00000001"}) == {"serial": "00000001", "tuner": "Rafael Micro R820T"}
    assert read == [1] and kept == [("rtl-sdr-1", "Rafael Micro R820T")]          # by its index, never index 0
    with pytest.raises(client.Refused):
        b.identify({"serial": "00000041"})                     # held by the APRS feed: never opened
    assert read == [1]


def test_identify_waits_while_a_run_holds_an_sdr(bench):
    bench.read_tuner = lambda i: pytest.fail("opened during a run")
    bench.start(LISTEN)
    with pytest.raises(client.Refused):
        bench.identify({"serial": "00000001"})


def test_a_dongle_that_would_not_open_keeps_nothing(tmp_path):
    kept = []
    b = runner.Bench(publish=lambda v: None, devices=lambda: ROWS, plugged=lambda: PLUGGED, run_dir=str(tmp_path),
                     read_tuner=lambda i: None, record=lambda d, t: kept.append(t))
    assert b.identify({"serial": "00000001"})["tuner"] is None and kept == []
