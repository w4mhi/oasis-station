"""BENCH with the Pluto (specs/2026-10-11-bench-pluto-spec.md): the Pluto as a
radio of the bench, its sweep and TUNE, and CALIBRATE on any SDR."""
import threading

import pytest

from oasis.plugins.bench import calibrate, plutosweep, runner, store, tune, tuners
from oasis.server.app import create_app
from oasis.state import client

PLUTO = {"id": "pluto", "kind": "pluto", "identity": None, "model": None, "label": None, "present": True,
         "assignments": {}, "params": {"gain": "40", "ppm": 3}}
RTL = {"id": "rtl-sdr-1", "kind": "rtl-sdr", "identity": "00000001", "model": "V4", "label": None,
       "present": True, "assignments": {}, "params": {"gain": "37.2", "ppm": -2}}
PLUGGED = [(0, "00000001")]


# ── the radio list ───────────────────────────────────────────────────────────

def test_the_pluto_is_a_radio_free_held_or_absent():
    s = tuners.split([RTL, PLUTO], PLUGGED)
    assert [(t["serial"], t["kind"]) for t in s["free"]] == [("00000001", "rtl-sdr"), ("pluto", "pluto")]
    assert s["free"][1]["params"] == {"gain": "40", "ppm": 3, "rx": None} and s["free"][1]["device"] == "pluto"
    held = tuners.split([dict(PLUTO, assignments={"rx": ["satellites"]})], [])
    assert held["held"][0]["serial"] == "pluto" and held["held"][0]["services"] == ["satellites"]
    assert tuners.split([dict(PLUTO, present=False)], []) == {"free": [], "held": []}
    with pytest.raises(client.Refused) as e:
        tuners.pick(held, "pluto")
    assert e.value.code == "bench.held"


# ── runs, on a stand-in radio ─────────────────────────────────────────────────

class FakeProc:
    def __init__(self, argv):
        self.argv, self.returncode, self.terminated = argv, None, False

        class Empty:
            def read(self, n=-1):
                return b""

            def readline(self):
                return b""

            def close(self):
                pass
        self.stdout, self.stdin = Empty(), Empty()
        self.stdin.write = lambda b: None
        self.stdin.flush = lambda: None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated, self.returncode = True, -15

    kill = terminate

    def wait(self, timeout=None):
        return self.returncode


class FakePluto:
    bytes_per_iq, default_rate = 4, 2_400_000

    def __init__(self, gain="auto", ppm=0):
        self.gain, self.ppm, self.prepared = gain, ppm, []

    def prepare(self, lo, rate):
        self.prepared.append((lo, rate))

    def argv(self, lo, rate):
        return ["iio_readdev", "-u", "ip:pluto.local"]


@pytest.fixture
def bench(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("oasis.common.sdr.device_args", lambda s: ["-d", "0"] if s == "00000001" else None)
    made, procs = [], []

    def source(dongle, gain="auto", ppm=0):
        s = FakePluto(gain, ppm)
        s.kind = dongle.get("kind")
        made.append(s)
        return s
    monkeypatch.setattr(runner, "_source", source)

    def popen(argv, **kw):
        p = FakeProc(argv)
        procs.append(p)
        return p
    b = runner.Bench(publish=lambda v: None, devices=lambda: [RTL, PLUTO], plugged=lambda: PLUGGED, popen=popen,
                     which=lambda name: "/usr/bin/" + name, run_dir=str(tmp_path), autostep=False)
    b.made, b.procs = made, procs
    yield b
    b.stop()


def wait_for(b, state):
    for _ in range(300):
        if b.view()["state"] == state:
            return b.view()
        threading.Event().wait(0.01)
    raise AssertionError(b.view())


def test_a_pluto_sweep_runs_its_own_sweeper_and_saves(bench, monkeypatch):
    asked = {}

    def measure(source, popen, lo, hi, step, dwell, alive, on_proc):
        asked.update(lo=lo, hi=hi, step=step, dwell=dwell, gain=source.gain, ppm=source.ppm)
        return {"lo_hz": lo + step // 2, "step_hz": step, "bins": [-60.0, -58.5, -61.0]}
    monkeypatch.setattr(plutosweep, "measure", measure)
    bench.start({"tool": "sweep", "serial": "pluto", "preset": "70cm", "gain": 44, "dwell_s": 20})
    v = wait_for(bench, "done")
    assert asked == {"lo": 430_000_000, "hi": 440_000_000, "step": 10000, "dwell": 20, "gain": 40, "ppm": 3}
    rec = store.sweep(v["sweep"]["id"])
    assert rec["serial"] == "pluto" and rec["gain"] == 40 and rec["bins"] == [-60.0, -58.5, -61.0]


def test_a_pluto_sweep_reaches_past_rtl_powers_ceiling(bench, monkeypatch):
    monkeypatch.setattr(plutosweep, "measure", lambda *a, **k: None)
    bench.start({"tool": "sweep", "serial": "pluto", "lo_hz": 2_400_000_000, "hi_hz": 2_450_000_000,
                 "step_hz": 20000, "dwell_s": 10, "gain": 40})
    assert wait_for(bench, "failed")["error"]["key"] == "bench.sweep.no_data"
    with pytest.raises(client.Refused):
        bench.start({"tool": "sweep", "serial": "pluto", "lo_hz": 50_000_000, "hi_hz": 60_000_000,
                     "step_hz": 5000, "dwell_s": 10, "gain": 40})


def test_tune_on_the_pluto_prepares_it_and_reads_its_iq_through_direwolf(bench):
    pytest.importorskip("numpy")
    bench.start({"tool": "tune", "mode": "listen", "serial": "pluto", "freq_hz": 144_390_000,
                 "gain": 43, "ppm": 3, "vol": 1.0})
    v = bench.view()
    assert v["tune"]["gain"] == 45 and v["tune"]["fir"] is None and v["tune"]["decoder"] == "direwolf"
    pluto = bench.made[-1]
    assert pluto.prepared == [(144_390_000 - 576_000, 2_304_000)] and (pluto.gain, pluto.ppm) == (45, 3)
    assert [p.argv[0] for p in bench.procs] == ["iio_readdev", "direwolf"]


def test_tune_on_the_pluto_needs_direwolf(bench):
    bench.which = lambda name: None if name == "direwolf" else "/usr/bin/" + name
    with pytest.raises(client.Refused) as e:
        bench.start({"tool": "tune", "mode": "listen", "serial": "pluto", "freq_hz": 144_390_000,
                     "gain": 40, "ppm": 0, "vol": 1.0})
    assert e.value.code == "bench.no_direwolf"


def test_a_tune_sweep_on_the_pluto_ranks_its_gains_and_no_fir(bench):
    pytest.importorskip("numpy")
    bench.start({"tool": "tune", "mode": "sweep", "serial": "pluto", "freq_hz": 144_390_000, "gain": 40, "ppm": 0,
                 "vol": 1.0, "gains": [30, 40], "ppms": [0, 5], "firs": [3], "step_s": 30})
    assert bench.view()["tune"]["plan"] == [["gain", 30], ["gain", 40], ["ppm", 0], ["ppm", 5]]


def test_calibrate_measures_with_no_correction_and_suggests_one(bench, monkeypatch):
    seen = {}

    def capture(source, popen, freq, seconds, alive, on_proc):
        seen.update(freq=freq, seconds=seconds, ppm=source.ppm, gain=source.gain)
        return "power", 2.93
    monkeypatch.setattr(calibrate, "capture", capture)
    monkeypatch.setattr(calibrate, "analyse", lambda p, df, f, bw: {"offset_hz": -487.5, "error_ppm": -3.0,
                                                                     "suggested_ppm": 3, "snr_db": 22.4, "spectrum": None})
    bench.start({"tool": "cal", "serial": "00000001", "freq_hz": 162_550_000, "bw_hz": 12000, "seconds": 20,
                 "gain": "auto", "name": "NWR WX1"})
    v = wait_for(bench, "done")
    assert seen == {"freq": 162_550_000, "seconds": 20, "ppm": 0, "gain": "auto"}
    c = v["cal"]
    assert (c["suggested_ppm"], c["current_ppm"], c["snr_db"], c["name"]) == (3, -2, 22.4, "NWR WX1")


def test_calibrate_says_when_the_reference_is_too_weak_or_absent(bench, monkeypatch):
    monkeypatch.setattr(calibrate, "capture", lambda *a, **k: ("power", 2.93))
    monkeypatch.setattr(calibrate, "analyse", lambda *a: {"snr_db": 2.1})
    bench.start({"tool": "cal", "serial": "pluto", "freq_hz": 162_550_000, "bw_hz": 12000, "seconds": 10})
    v = wait_for(bench, "failed")
    assert v["error"] == {"key": "bench.cal.weak", "vars": {"snr": 2.1, "min": calibrate.MIN_SNR_DB}}
    monkeypatch.setattr(calibrate, "capture", lambda *a, **k: None)
    bench.start({"tool": "cal", "serial": "pluto", "freq_hz": 162_550_000, "bw_hz": 12000, "seconds": 10})
    assert wait_for(bench, "failed")["error"]["key"] == "bench.cal.no_data"


@pytest.mark.parametrize("bad,param", [({"seconds": 15}, "bench.param.seconds"), ({"bw_hz": 50}, "bench.param.bw_hz"),
                                       ({"freq_hz": 30_000_000}, "bench.param.freq_hz")])
def test_calibrate_refuses_what_it_cannot_measure(bench, bad, param):
    args = dict({"tool": "cal", "serial": "pluto", "freq_hz": 162_550_000, "bw_hz": 12000, "seconds": 10}, **bad)
    with pytest.raises(client.Refused) as e:
        bench.start(args)
    assert e.value.values["param_text"] == param


# ── the arithmetic ───────────────────────────────────────────────────────────

def test_the_sweepers_hops_cover_the_band_off_dc():
    los = plutosweep.hops(144_000_000, 148_000_000)
    assert len(los) == 5 and los[0] == 144_000_000 - 120_000
    assert los[-1] + 0.45 * plutosweep.RATE >= 148_000_000
    assert plutosweep.nfft_for(5000) == 512 and plutosweep.nfft_for(100) == 32768
    assert plutosweep.clamp_gain(44) == 40 and plutosweep.clamp_gain("x") == plutosweep.DEFAULT_GAIN


def test_the_sweepers_bins_gather_the_power_that_fell_in_them():
    np = pytest.importorskip("numpy")
    out = plutosweep.gather(100, 140, 10, [(np.array([100, 105, 131]), np.array([1.0, 3.0, 10.0]))])
    assert out["lo_hz"] == 105 and out["step_hz"] == 10
    assert out["bins"][0] == pytest.approx(10 * np.log10(2.0), abs=0.01)
    assert out["bins"][3] == pytest.approx(10.0, abs=0.01)
    assert out["bins"][0] < out["bins"][1] < out["bins"][2] < out["bins"][3]   # nothing fell there: between its neighbours


def test_calibrate_finds_the_carrier_and_the_correction():
    np = pytest.importorskip("numpy")
    n, df, f = calibrate.NFFT, 96000 / calibrate.NFFT, 162_550_000
    rng = np.random.default_rng(1)
    power = rng.exponential(1.0, n)
    freqs = (np.arange(n) - n // 2) * df
    power += 400 * np.exp(-0.5 * ((freqs - (-487.65)) / 900) ** 2)     # an FM carrier, 3 ppm low
    r = calibrate.analyse(power, df, f, 12000)
    assert r["offset_hz"] == pytest.approx(-487.65, abs=40)
    assert r["error_ppm"] == pytest.approx(-3.0, abs=0.25) and r["suggested_ppm"] == 3
    assert r["snr_db"] > 10 and len(r["spectrum"]["bins"]) <= calibrate.SHOW_POINTS + 1


def test_calibrate_refuses_to_read_noise_as_a_carrier():
    np = pytest.importorskip("numpy")
    power = np.random.default_rng(2).exponential(1.0, calibrate.NFFT)
    r = calibrate.analyse(power, 96000 / calibrate.NFFT, 162_550_000, 12000)
    assert set(r) == {"snr_db"} and r["snr_db"] < calibrate.MIN_SNR_DB


def test_the_plutos_tune_values_are_its_own():
    assert tune.clamp("gain", 43, "pluto") == 45 and tune.clamp("gain", 43) == 43.4
    assert tune.clamp("fir", 3, "pluto") is None
    assert tune.clamp("freq_hz", 2_400_000_000, "pluto") == 2_400_000_000
    with pytest.raises(ValueError):
        tune.clamp("freq_hz", 2_400_000_000)
    assert tune.selection({"gains": [5], "ppms": [], "firs": [3], "step_s": 30}, "pluto")["firs"] == []


# ── APPLY ────────────────────────────────────────────────────────────────────

@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    calls = []

    def call(name, args=None, **kw):
        calls.append((name, args))
        if name == "devices":
            return [RTL, dict(PLUTO, assignments={"rx": ["satellites"]})]
        if name == "set_params":
            return args["params"]
        raise client.StateRefused("state.no_provider")
    monkeypatch.setattr(client, "call", call)
    monkeypatch.setattr("oasis.common.sdr.enumerate_devices", lambda: PLUGGED)
    monkeypatch.setattr("oasis.common.features.installed_now", lambda: {"bench", "rtl_sdr", "radio"})
    c = create_app().test_client()
    c.calls = calls
    return c


H = {"X-OASIS-Request": "1"}


def test_apply_on_the_pluto_writes_its_gain_and_ppm_only(app):
    r = app.post("/api/bench/apply", json={"serial": "pluto", "gain": 45, "ppm": 3, "fir": 3, "vol": 1.0}, headers=H)
    assert r.status_code == 200
    assert app.calls[-1] == ("set_params", {"device": "pluto", "params": {"gain": "45", "ppm": 3}})
    assert app.post("/api/bench/apply", json={"serial": "pluto", "gain": 43, "ppm": 3}, headers=H).status_code == 400
    assert app.post("/api/bench/apply", json={"serial": "pluto", "gain": "auto", "ppm": -7}, headers=H).status_code == 200
    assert app.calls[-1][1]["params"] == {"gain": "auto", "ppm": -7}             # no rx: the stored port stays
    app.post("/api/bench/apply", json={"serial": "pluto", "gain": 45, "ppm": 3, "rx": 2}, headers=H)
    assert app.calls[-1][1]["params"] == {"gain": "45", "ppm": 3, "rx": "2"}
    assert app.post("/api/bench/apply", json={"serial": "pluto", "gain": 45, "ppm": 3, "rx": "2"}, headers=H).status_code == 400


def test_the_bench_offers_the_plutos_choices_and_the_references(app):
    d = app.get("/api/bench").get_json()
    assert d["pluto"]["tune_gains"] == tune.PLUTO_GAINS and d["pluto"]["gains"] == list(plutosweep.GAIN_CHOICES)
    assert d["cal"]["seconds"] == list(calibrate.SECONDS)
    assert d["cal"]["references"][-1] == {"name": "NWR WX1", "hz": 162_550_000, "bw_hz": 12000}
    assert all(step[0] != "fir" for step in d["pluto"]["plan"])
