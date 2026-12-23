import pytest

from oasis.plugins.bench import store
from oasis.server.app import create_app
from oasis.state import client

H = {"X-OASIS-Request": "1"}
ROWS = [{"id": "rtl-sdr-00000001", "kind": "rtl-sdr", "identity": "00000001", "model": "V4", "label": None,
         "present": True, "assignments": {}},
        {"id": "rtl-sdr-00000041", "kind": "rtl-sdr", "identity": "00000041", "model": "V3", "label": None,
         "present": True, "assignments": {"rx": ["feed"]}}]
REC = {"label": "attic", "environment": "", "serial": "00000001", "model": "V4", "freq_hz": 144_390_000,
       "gain": 37.2, "ppm": 5, "fir": 3, "vol": 0.5, "decoder": "direwolf", "per_min": 14, "level": 52}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    calls = []

    def call(name, args=None, **kw):
        calls.append((name, args))
        if name == "devices":
            return ROWS
        if name == "bench.start":
            return {"state": "sweeping"}
        if name == "bench.identify":
            return {"serial": args["serial"], "tuner": "Rafael Micro R820T"}
        if name == "set_params":
            return {"gain": args["params"]["gain"], "ppm": args["params"]["ppm"]}
        raise client.StateRefused("state.no_provider")
    monkeypatch.setattr(client, "call", call)
    monkeypatch.setattr("oasis.common.sdr.enumerate_devices", lambda: [(0, "00000041"), (1, "00000001")])
    monkeypatch.setattr("oasis.common.sdr.usb_words", lambda: {"00000001": ("Realtek", "RTL2838UHIDIR")})
    monkeypatch.setattr("oasis.common.features.installed_now", lambda: {"bench", "rtl_sdr"})
    c = create_app().test_client()
    c.calls = calls
    return c


def test_the_state_says_which_dongle_is_free(app):
    d = app.get("/api/bench").get_json()
    assert [t["serial"] for t in d["tuners"]["free"]] == ["00000001"]
    assert d["channels"][0] == 144_390_000 and d["plan"][0] == ["gain", 0.0] and d["tune_gains"][0] == 0.0
    assert len(d["tune_gains"]) == 29 and d["tune_ppms"] == list(range(-50, 51, 5))
    assert d["tune_firs"] == [None, *range(10)] and d["steps_s"] == [30, 60, 120] and d["step_s"] == 60
    assert d["tune_vols"][:3] == [0.1, 0.2, 0.3] and d["plan"][-1] == ["vol", 1.0]
    assert not any(step[0] == "vol" for step in d["pluto"]["plan"])          # APPLY stores no VOL on the Pluto


def test_each_dongle_says_what_it_reports_and_identify_is_forwarded(app):
    free = app.get("/api/bench").get_json()["tuners"]["free"][0]
    assert free["words"] == ["Realtek", "RTL2838UHIDIR"] and free["tuner"] is None
    r = app.post("/api/bench/identify", json={"serial": "00000001"}, headers=H)
    assert r.get_json() == {"ok": True, "serial": "00000001", "tuner": "Rafael Micro R820T"}
    assert ("bench.identify", {"serial": "00000001"}) in app.calls


def test_start_is_forwarded_to_the_daemon(app):
    r = app.post("/api/bench/start", json={"tool": "sweep", "serial": "00000001"}, headers=H)
    assert r.status_code == 200 and ("bench.start", {"tool": "sweep", "serial": "00000001"}) in app.calls


def test_a_stopped_daemon_is_not_running_and_a_dead_bus_is_503(app, monkeypatch):
    r = app.post("/api/bench/stop", json={}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "bench.not_running"

    def down(*a, **k):
        raise client.StateUnavailable("down")
    monkeypatch.setattr(client, "call", down)
    r = app.post("/api/bench/stop", json={}, headers=H)
    assert r.status_code == 503 and r.get_json()["code"] == "bench.bus_down"


def test_a_refusal_from_the_run_keeps_its_code(app, monkeypatch):
    def refuse(*a, **k):
        raise client.StateRefused("bench.held", serial="00000041", services="feed")
    monkeypatch.setattr(client, "call", refuse)
    r = app.post("/api/bench/start", json={}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "bench.held" and "feed" in r.get_json()["error"]


def test_apply_writes_the_sdrs_own_params_free_or_in_use(app):
    r = app.post("/api/bench/apply", json={"serial": "00000001", "gain": 37.2, "ppm": 5}, headers=H)
    assert r.status_code == 200
    assert ("set_params", {"device": "rtl-sdr-00000001", "params": {"gain": "37.2", "ppm": 5}}) in app.calls
    r = app.post("/api/bench/apply", json={"serial": "00000041", "gain": "auto", "ppm": 5}, headers=H)
    assert r.status_code == 200
    assert app.calls[-1] == ("set_params", {"device": "rtl-sdr-00000041", "params": {"gain": "auto", "ppm": 5}})
    assert app.post("/api/bench/apply", json={"serial": "00000001", "gain": "AUTO", "ppm": 5},
                    headers=H).status_code == 400
    assert app.post("/api/bench/apply", json={"serial": "00000001", "gain": 34.2, "ppm": 5},
                    headers=H).status_code == 400
    assert app.post("/api/bench/apply", json={"serial": "00000001", "gain": 37.2, "ppm": 201},
                    headers=H).status_code == 400
    r = app.post("/api/bench/apply", json={"serial": "99999999", "gain": 37.2, "ppm": 0}, headers=H)
    assert r.status_code == 404 and r.get_json()["code"] == "bench.unknown_dongle"


def test_records_export_and_import(app):
    assert app.post("/api/bench/records", json=REC, headers=H).status_code == 200
    r = app.get("/api/bench/records/export")
    assert "oasis-bench-records.json" in r.headers["Content-Disposition"]
    doc = r.get_json()
    assert doc["oasis_bench"] == 1 and len(doc["records"]) == 1
    assert app.post("/api/bench/records/import", json=doc, headers=H).get_json()["imported"] == 1
    assert len(app.get("/api/bench/records").get_json()["records"]) == 2


def test_a_bad_record_names_its_field_and_a_damaged_file_says_so(app, tmp_path):
    r = app.post("/api/bench/records", json=dict(REC, ppm="x"), headers=H)
    assert r.status_code == 400 and r.get_json()["code"] == "bench.bad_record" and "PPM" in r.get_json()["error"]
    assert app.post("/api/bench/records/import", json={"records": []}, headers=H).get_json()["code"] \
        == "bench.bad_import"
    store.records_path().parent.mkdir(parents=True, exist_ok=True)
    store.records_path().write_text("{not json")
    r = app.post("/api/bench/records", json=REC, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "bench.records_file"
    assert store.records_path().read_text() == "{not json"


def test_a_record_can_be_deleted_once(app):
    rid = app.post("/api/bench/records", json=REC, headers=H).get_json()["record"]["id"]
    assert app.post(f"/api/bench/records/{rid}/delete", headers=H).status_code == 200
    assert app.post(f"/api/bench/records/{rid}/delete", headers=H).get_json()["code"] == "bench.no_record"


def _sweep(sid, preset, bins):
    store.sweeps_dir().mkdir(parents=True, exist_ok=True)
    import json
    (store.sweeps_dir() / f"{sid}.json").write_text(json.dumps(
        {"id": sid, "at": 1, "serial": "00000001", "label": "", "lo_hz": 144_000_000, "hi_hz": 148_000_000,
         "step_hz": 5000, "gain": 32.8, "dwell_s": 20, "preset": preset, "bins": bins}))


def test_saved_sweeps_list_label_compare_and_delete(app):
    n = 800
    _sweep("20261005-100000-aaaa", "2m", [-60.0] * n)
    _sweep("20261005-100100-bbbb", "2m", [-55.0] * n)
    assert [s["id"] for s in app.get("/api/bench/sweeps").get_json()["sweeps"]][0] == "20261005-100100-bbbb"
    assert app.get("/api/bench/sweeps/nope").status_code == 404
    assert app.post("/api/bench/sweeps/20261005-100000-aaaa/label", json={"label": "attic"},
                    headers=H).status_code == 200
    d = app.get("/api/bench/compare?a=20261005-100000-aaaa&b=20261005-100100-bbbb").get_json()
    assert d["ok"] and [r["name"] for r in d["rows"]][1:] == ["APRS", "SSB call", "ISS", "FM call"] and isinstance(d["rows"][0]["name"], dict)
    assert [m["name"] for m in d["marks"]] == ["APRS", "SSB call", "ISS", "FM call"]
    assert app.get("/api/bench/compare?a=x&b=y").status_code == 404
    assert app.post("/api/bench/sweeps/20261005-100000-aaaa/delete", headers=H).status_code == 200
    assert app.post("/api/bench/sweeps/20261005-100000-aaaa/delete", headers=H).status_code == 404


def test_apply_to_an_unplugged_dongle_and_a_bad_field_in_words(app, monkeypatch):
    monkeypatch.setattr("oasis.common.sdr.enumerate_devices", lambda: [(0, "00000041")])
    r = app.post("/api/bench/apply", json={"serial": "00000001", "gain": 37.2, "ppm": 0}, headers=H)
    assert r.status_code == 404 and r.get_json()["code"] == "bench.unknown_dongle"
    r = app.post("/api/bench/records", json=dict(REC, per_min=-1), headers=H)
    assert "Packets per minute" in r.get_json()["error"] and "per_min" not in r.get_json()["error"]


def test_a_broken_state_db_does_not_fail_the_panel(app, monkeypatch):
    import sqlite3

    def boom():
        raise sqlite3.DatabaseError("bad")
    monkeypatch.setattr("oasis.common.db.connect", boom)
    from oasis.common import paths
    paths.state_db_path().write_text("x")
    assert app.get("/api/bench").get_json()["channels"][0] == 144_390_000


def test_a_label_must_be_text(app):
    r = app.post("/api/bench/sweeps/20261005-100000-aaaa/label", json={"label": 5}, headers=H)
    assert r.status_code == 400 and r.get_json()["code"] == "bench.bad_label"


@pytest.mark.parametrize("stored", ["junk", None, [1]])
def test_a_malformed_stored_aprs_frequency_falls_back_to_the_default(app, monkeypatch, tmp_path, stored):
    from oasis.common import station
    from oasis.plugins.bench import routes

    class Conn:
        def close(self):
            pass
    monkeypatch.setattr(routes.paths, "state_db_path", lambda: tmp_path)
    monkeypatch.setattr(routes.db, "connect", Conn)
    monkeypatch.setattr(routes.db, "station_settings", lambda conn: {"aprs_frequency": stored})
    want = int(round(float(station.defaults()["aprs_frequency"]) * 1e6))
    assert app.get("/api/bench").get_json()["channels"][0] == want


def test_the_channels_are_the_regions_list_with_the_feeds_first(app, monkeypatch, tmp_path):
    from oasis.plugins.bench import routes

    class Conn:
        def close(self):
            pass
    monkeypatch.setattr(routes.paths, "state_db_path", lambda: tmp_path)
    monkeypatch.setattr(routes.db, "connect", Conn)
    monkeypatch.setattr(routes.db, "station_settings", lambda conn: {"aprs_frequency": 144.8, "country": "US"})
    d = app.get("/api/bench").get_json()
    assert d["channels"][:2] == [144_800_000, 144_390_000]          # the FEED's, then the country's
    assert len(d["channels"]) == len(set(d["channels"]))            # JP and CN share one frequency
    assert d["channel_names"]["144800000"] == "EU 144.800" and d["channel_names"]["144640000"] == "JP · CN 144.640"
    assert d["listen_only"] == [145_825_000]


def test_a_tune_sweep_on_a_listen_only_channel_is_refused(app):
    r = app.post("/api/bench/start", json={"tool": "tune", "mode": "sweep", "serial": "00000001",
                                           "freq_hz": 145_825_000}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "bench.listen_only"
    assert not any(c[0] == "bench.start" for c in app.calls)


def _station(monkeypatch, tmp_path, **settings):
    from oasis.plugins.bench import routes

    class Conn:
        def close(self):
            pass
    monkeypatch.setattr(routes.paths, "state_db_path", lambda: tmp_path)
    monkeypatch.setattr(routes.db, "connect", Conn)
    monkeypatch.setattr(routes.db, "station_settings", lambda conn: settings)


def test_the_2m_marks_follow_the_feed_and_the_region(app, monkeypatch, tmp_path):
    _station(monkeypatch, tmp_path, aprs_frequency=144.8, country="RO")
    two = next(p for p in app.get("/api/bench").get_json()["presets"] if p["id"] == "2m")
    assert {m["name"]: m["hz"] for m in two["marks"]} == {"APRS": 144_800_000, "SSB call": 144_300_000, "FM call": 145_500_000, "ISS": 145_825_000}
    _station(monkeypatch, tmp_path, aprs_frequency=144.39, country="US")
    two = next(p for p in app.get("/api/bench").get_json()["presets"] if p["id"] == "2m")
    assert {m["name"]: m["hz"] for m in two["marks"]}["FM call"] == 146_520_000
    _station(monkeypatch, tmp_path, aprs_frequency=144.39, country="AU")      # no calling frequency known
    two = next(p for p in app.get("/api/bench").get_json()["presets"] if p["id"] == "2m")
    assert "FM call" not in {m["name"] for m in two["marks"]}


def test_a_saved_sweep_carries_its_peaks(app):
    bins = [-60.0] * 800
    bins[78] = -20.0                                     # 144.390 MHz, 40 dB over the floor
    _sweep("20261005-100000-cccc", "2m", bins)
    d = app.get("/api/bench/sweeps/20261005-100000-cccc").get_json()
    assert d["sweep"]["peaks"][0]["hz"] == 144_390_000


def test_apply_writes_all_four_feed_settings(app):
    r = app.post("/api/bench/apply", json={"serial": "00000001", "gain": 37.2, "ppm": 5, "fir": 3, "vol": 0.5}, headers=H)
    assert r.status_code == 200
    assert ("set_params", {"device": "rtl-sdr-00000001",
                           "params": {"gain": "37.2", "ppm": 5, "fir": "3", "vol": 0.5}}) in app.calls
    app.post("/api/bench/apply", json={"serial": "00000001", "gain": 37.2, "ppm": 5, "fir": None, "vol": 1}, headers=H)
    assert app.calls[-1][1]["params"]["fir"] == "off" and app.calls[-1][1]["params"]["vol"] == 1.0
    for bad in ({"fir": 12}, {"fir": "3"}, {"vol": 0}, {"vol": 9}, {"vol": True}):
        r = app.post("/api/bench/apply", json={"serial": "00000001", "gain": 37.2, "ppm": 5, **bad}, headers=H)
        assert r.status_code == 400, bad

