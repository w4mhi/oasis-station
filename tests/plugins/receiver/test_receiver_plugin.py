"""The receiver plugin's 2.x half: its routes (no numpy, a dead daemon is an
answer), receiver-configure, the unit it writes, and the RADIO panel it brings
to the layout. Runs on the project venv, which has no numpy, on purpose."""
import importlib.machinery
import importlib.util
import json
import re
from pathlib import Path

import pytest

from oasis.common import db, features, layout
from oasis.plugins.receiver import install, routes
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}
PLUGIN = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "receiver"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    monkeypatch.setattr(features, "installed_now", lambda: {"receiver", "radio"})
    monkeypatch.setattr(routes, "BASE", "http://127.0.0.1:9")        # nothing listens there: a dead daemon
    return create_app().test_client()


def test_a_daemon_that_is_not_running_is_an_answer_not_a_failure(client):
    r = client.get("/api/receiver/status")
    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True and body["running"] is False
    assert body["last_error"] == routes.DAEMON_DOWN and body["stream_port"] == 8090
    assert body["config_errors"] == []


def test_a_control_with_no_daemon_says_why_in_the_station_language(client):
    r = client.post("/api/receiver/tune", json={"hz": 146_520_000}, headers=H)
    assert r.status_code == 503 and r.get_json()["code"] == "receiver.daemon_down"
    assert "STATION" in r.get_json()["error"]


def test_every_control_needs_the_oasis_header(client):
    for path in ("tune", "mode", "gain", "span", "window", "squelch", "marks", "deemphasis", "memories", "scan/clear", "scan/choices"):
        assert client.post(f"/api/receiver/{path}", json={}).status_code == 403, path


def test_the_squelch_is_db_and_the_marks_frequencies_refused_in_words(client, monkeypatch):
    for bad in (11, -2, 42, "10", None, True):
        r = client.post("/api/receiver/squelch", json={"db": bad}, headers=H)
        assert r.status_code == 400 and r.get_json()["code"] == "receiver.bad_squelch", bad
    assert client.post("/api/receiver/marks", json={"marks": "x"}, headers=H).get_json()["code"] == "receiver.bad_marks"
    sent = []
    monkeypatch.setattr(routes, "_daemon_json", lambda path, payload=None: (sent.append((path, payload)) or ({"marks": payload["marks"]}, 200)))
    assert client.post("/api/receiver/marks", json={"marks": [462_562_500]}, headers=H).get_json()["marks"] == [462_562_500]
    client.post("/api/receiver/squelch", json={"db": 10}, headers=H)
    assert sent == [("/marks", {"marks": [462_562_500]}), ("/squelch", {"db": 10})]


def test_the_window_edge_goes_to_the_daemon_as_hz(client, monkeypatch):
    sent = []
    monkeypatch.setattr(routes, "_daemon_json", lambda path, payload=None: (sent.append((path, payload)) or ({"running": True, "changed": True}, 200)))
    r = client.post("/api/receiver/window", json={"lo_hz": 123_850_000}, headers=H)
    assert r.status_code == 200 and r.get_json()["changed"] is True
    assert sent == [("/window", {"lo_hz": 123_850_000})]


def test_the_memory_banks_live_in_the_data_directory(client, tmp_path):
    r = client.post("/api/receiver/memories", headers=H, json={"bank": "stored", "memories": [
        {"f": 146_520_000, "mode": "NFM", "label": "Calling"}]})
    assert r.status_code == 200 and r.get_json()["count"] == 1
    assert (tmp_path / "receiver" / "receiver-memories.json").is_file()
    banks = client.get("/api/receiver/memories").get_json()
    assert banks["counts"] == {"presets": 0, "stored": 1}
    assert client.post("/api/receiver/memories", headers=H, json={"bank": "nope", "memories": []}
                       ).get_json()["code"] == "receiver.bad_bank"


def test_the_routes_answer_only_while_installed(client, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert client.get("/api/receiver/status").status_code == 404


def test_the_page_and_the_routes_agree_on_the_dead_daemon_sentinel():
    js = (PLUGIN / "web" / "panel" / "model.js").read_text()
    assert re.search(r"DAEMON_DOWN\s*=\s*['\"]" + re.escape(routes.DAEMON_DOWN) + "['\"]", js)


# -- receiver-configure ------------------------------------------------------------

def _helper():
    path = PLUGIN / "receiver-configure"
    loader = importlib.machinery.SourceFileLoader("receiver_configure", str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("receiver_configure", loader))
    loader.exec_module(mod)
    return mod


def test_configure_names_the_dongle_by_serial_or_addresses_the_pluto(tmp_path):
    h = _helper()
    env = tmp_path / "oasis-receiver"
    assert h.main(["--device", "rtl-sdr-00000042", "--identity", "00000042",
                   "--params", json.dumps({"gain": "30", "ppm": 2})], env=str(env)) == 0
    assert "SOURCE=rtl\nSERIAL=00000042\nGAIN=30\nPPM=2\n" in env.read_text()
    assert h.main(["--device", "pluto", "--params", "{}"], env=str(env)) == 0
    assert "SOURCE=pluto:ip:pluto.local\nSERIAL=\nGAIN=auto\n" in env.read_text()


def test_the_pluto_gets_its_ppm_and_its_receive_port(tmp_path):
    # Before 2.168.1 the Pluto's ppm was written as 0, whatever BENCH stored.
    h = _helper()
    env = tmp_path / "oasis-receiver"
    assert h.main(["--device", "pluto", "--params", json.dumps({"gain": "45", "ppm": 3, "rx": "2"})], env=str(env)) == 0
    assert "GAIN=45\nPPM=3\nRX=2\n" in env.read_text()
    assert h.main(["--device", "pluto", "--params", json.dumps({"rx": "3"})], env=str(env)) == 2


def test_configure_writes_the_stations_country_for_its_calling_frequency(tmp_path):
    h = _helper()
    env = tmp_path / "oasis-receiver"
    assert h.main(["--device", "pluto", "--station", json.dumps({"country": "RO"})], env=str(env)) == 0
    assert "RX=1\nCOUNTRY=RO\n" in env.read_text()
    for bad in ({"country": "ro; rm"}, {}, "not json"):
        assert h.main(["--device", "pluto", "--station", bad if isinstance(bad, str) else json.dumps(bad)], env=str(env)) == 0
        assert "COUNTRY=\n" in env.read_text(), bad


def test_the_calling_frequency_is_the_countrys():
    from oasis.common import channels
    assert channels.calling_hz("RO") == 145_000_000
    assert channels.calling_hz("US") == 146_520_000
    assert channels.calling_hz("") == 146_520_000


def test_a_start_out_of_range_is_declared_for_syslog():
    m = json.loads((PLUGIN / "manifest.json").read_text())
    assert "receiver.start_moved" in m["publishes"]["logged"]


def test_configure_refuses_what_would_reach_a_command_line(tmp_path):
    h = _helper()
    env = tmp_path / "oasis-receiver"
    assert h.main(["--device", "rtl-sdr-x", "--identity", "0042;rm -rf", "--params", "{}"], env=str(env)) == 2
    assert h.main(["--device", "rtl-sdr-x", "--identity", "0042", "--params", '{"gain": "-g 9"}'],
                  env=str(env)) == 2
    assert not env.exists()


# -- the unit ----------------------------------------------------------------------

def test_the_daemon_runs_on_the_system_python_left_to_the_reconciler():
    text = install.unit("oasis", "/home/oasis/oasis-station", "/home/oasis/oasis-station/data")
    assert "ExecStart=/usr/bin/python3 -m oasis.plugins.receiver" in text
    assert "Environment=PYTHONPATH=/home/oasis/oasis-station/src" in text
    assert "EnvironmentFile=/etc/default/oasis-receiver" in text and "Restart=" not in text
    assert json.loads((PLUGIN / "manifest.json").read_text())["needs"] == ["radio"]     # numpy comes with radio


def test_the_manifest_declares_numpy_for_the_system_python_only():
    m = json.loads((PLUGIN / "manifest.json").read_text())
    assert m["system_python"] == {"numpy": "python3-numpy"}
    assert m["services"]["receiver"]["units"] == ["oasis-receiver"]
    assert m["services"]["receiver"]["configure"] == "receiver-configure"


# -- the SIGINT panel (RADIO until 2.232: RADIO is the cat plugin's now) --------------

def test_the_sigint_panel_appears_only_while_the_plugin_is_installed(monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert "sigint" not in [p["id"] for p in layout.panels()]
    monkeypatch.setattr(features, "installed_now", lambda: {"receiver", "traffic", "aprs"})    # TRAFFIC needs APRS or ADS-B
    sigint = next(p for p in layout.panels() if p["id"] == "sigint")
    assert sigint["base"] == "/plugins/receiver/panel/"
    ids = [p["id"] for p in layout.panels()]
    assert ids.index("sigint") == ids.index("traffic") + 1                # layout.json's order: the tab after TRAFFIC


def test_the_panel_files_are_served_from_the_plugin(client):
    for name in ("panel.html", "panel.js", "panel.css", "model.js", "sdr.js", "chirp.js", "stations-csv.js"):
        assert client.get(f"/plugins/receiver/panel/{name}").status_code == 200, name
    # The station's one player is the radio plugin's: RADIO and WEATHER's listening share it.
    assert client.get("/plugins/radio/station-audio.js").status_code == 200


def test_the_panel_does_not_style_its_own_container():
    css = (PLUGIN / "web" / "panel" / "panel.css").read_text()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    # The container itself (#radio-panel ending a selector), never what is inside it.
    for rule in re.findall(r"([^{}]*)\{([^}]*)\}", css):
        if any(re.search(r"#radio-panel\s*$", sel.strip()) for sel in rule[0].split(",")):
            assert not re.search(r"\b(display|position)\s*:", rule[1]), rule


def test_save_writes_the_memory_file_into_its_own_folder(client, tmp_path):
    r = client.post("/api/receiver/memory-file", headers=H,
                    json={"filename": "seattle.csv", "content": "name,frequency,mode\nKISW,99.9,WFM\n"})
    assert r.status_code == 200 and r.get_json()["saved"] == "radio-memory/seattle.csv"
    assert (tmp_path / "user" / "radio-memory" / "seattle.csv").read_text().endswith("WFM\n")
    for bad in ("../x.csv", "x.sh", ".hidden.csv", ""):
        assert client.post("/api/receiver/memory-file", headers=H,
                           json={"filename": bad, "content": "x"}).status_code == 400, bad


def test_a_pluto_frequency_is_kept_in_memory(client):
    r = client.post("/api/receiver/memories", headers=H, json={"bank": "stored", "memories": [
        {"f": 2_400_000_000, "mode": "NFM", "label": "2.4 GHz"}]})
    assert r.get_json()["count"] == 1 and r.get_json()["dropped"] == 0


def test_mon_takes_15_marks_at_most_as_monitor_draws():
    from oasis.plugins.receiver import settings
    js = (PLUGIN / "web" / "panel" / "monitor-model.js").read_text()
    assert f"export const COLUMNS = {settings.MAX_MARKS};" in js                      # one number, both sides
    assert settings.clean_marks(list(range(1, 16))) == list(range(1, 16))
    assert settings.clean_marks(list(range(1, 17))) is None


def test_a_16th_mark_is_refused_and_a_stored_longer_list_keeps_its_first_15(client, tmp_path):
    from oasis.plugins.receiver import settings
    r = client.post("/api/receiver/marks", json={"marks": list(range(1, 17))}, headers=H).get_json()
    assert r["code"] == "receiver.too_many_marks"
    settings.save(str(tmp_path), marks=list(range(1, 30)))
    assert settings.load(str(tmp_path))["marks"] == list(range(1, 16))


def test_a_squelch_saved_in_percent_comes_back_in_db(tmp_path):
    from oasis.common import jsonfile
    from oasis.plugins.receiver import settings as rx
    jsonfile.write_json(rx.path(str(tmp_path)), {"squelch_pct": 35, "marks": [462_562_500]})
    assert rx.load(str(tmp_path)) == {"squelch_db": 10, "marks": [462_562_500],       # 35 % was 10.5 dB
                                      "scan_kept": [], "scan_ignored": []}
    jsonfile.write_json(rx.path(str(tmp_path)), {"squelch_pct": 100})
    assert rx.load(str(tmp_path))["squelch_db"] == 30
    jsonfile.write_json(rx.path(str(tmp_path)), {"squelch_db": 9})
    assert rx.load(str(tmp_path))["squelch_db"] == 0                                    # not a step: open


def test_scan_clear_asks_the_daemon_and_says_when_it_is_down(client, monkeypatch):
    sent = []
    monkeypatch.setattr(routes, "_daemon_json", lambda path, payload=None: (sent.append(path) or ({"ok": True}, 200)))
    assert client.post("/api/receiver/scan/clear", json={}, headers=H).get_json() == {"ok": True}
    assert sent == ["/activity/clear"]
    monkeypatch.setattr(routes, "_daemon_json", lambda path, payload=None: ({}, 503))
    assert client.post("/api/receiver/scan/clear", json={}, headers=H).get_json()["code"] == "receiver.daemon_down"


def test_scan_keeps_15_lines_at_most_and_an_ignored_one_remembers_its_ring(tmp_path):
    from oasis.plugins.receiver import settings as rx
    assert rx.clean_scan([2, 1, 1], [{"hz": 5, "ringed": 1}]) == ([1, 2], [{"hz": 5, "ringed": True}])
    assert rx.clean_scan(list(range(1, 17)), []) is None
    assert rx.clean_scan([1], [{"hz": 1}]) is None                     # kept or ignored, never both
    assert rx.clean_scan([], [{"hz": "x"}]) is None and rx.clean_scan([], "x") is None
    rx.save(str(tmp_path), scan_kept=[462_562_500], scan_ignored=[{"hz": 467_215_000, "ringed": False}])
    got = rx.load(str(tmp_path))
    assert (got["scan_kept"], got["scan_ignored"]) == ([462_562_500], [{"hz": 467_215_000, "ringed": False}])


def test_scan_choices_reach_the_daemon_cleaned_or_are_refused_in_words(client, monkeypatch):
    sent = []
    monkeypatch.setattr(routes, "_daemon_json", lambda path, payload=None: (sent.append((path, payload)) or ({"scan": payload}, 200)))
    r = client.post("/api/receiver/scan/choices", json={"kept": [3, 3], "ignored": [{"hz": 7, "ringed": True}]}, headers=H)
    assert r.get_json()["ok"] is True
    assert sent == [("/scan/choices", {"kept": [3], "ignored": [{"hz": 7, "ringed": True}]})]
    r = client.post("/api/receiver/scan/choices", json={"kept": list(range(1, 17)), "ignored": []}, headers=H)
    assert r.get_json()["code"] == "receiver.too_many_marks"
    r = client.post("/api/receiver/scan/choices", json={"kept": [1], "ignored": [{"hz": 1}]}, headers=H)
    assert r.get_json()["code"] == "receiver.bad_scan"


# -- DMR (the receiver.dmr option) ----------------------------------------------------

def test_dmr_is_refused_without_the_option_and_status_says_whether_it_is_there(client, monkeypatch):
    r = client.post("/api/receiver/mode", json={"mode": "DMR"}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "receiver.no_dmr"
    body = client.get("/api/receiver/status").get_json()
    assert body["dmr"] is False and body["dmr_port"] == 8085
    monkeypatch.setattr(features, "installed_now", lambda: {"receiver", "radio", "receiver.dmr"})
    assert client.get("/api/receiver/status").get_json()["dmr"] is True
    r = client.post("/api/receiver/mode", json={"mode": "DMR"}, headers=H)
    assert r.get_json()["code"] == "receiver.daemon_down"           # past the gate: the daemon is asked


def test_the_dmr_option_pins_its_sources_and_is_kept_running():
    o = json.loads((PLUGIN / "manifest.json").read_text())["options"]["dmr"]
    assert o["keep_running"] == ["oasis-dmr"] and o["capabilities"] == ["dmr"]
    for name, commit in (("dsd-fme-src", install.DSD_COMMIT), ("mbelib-src", install.MBELIB_COMMIT)):
        files = o["downloads"][name]["files"]
        assert set(files) == {"arm64", "amd64"}
        assert all(commit in f["url"] and re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) for f in files.values())
    assert "oasis-dmr.service" in features.granted_units()
    assert ("receiver.dmr", ["oasis-dmr.service"]) in services_kept({"receiver", "radio", "receiver.dmr"})
    assert not any(sid == "receiver.dmr" for sid, _ in services_kept({"receiver", "radio"}))


def services_kept(installed):
    from oasis.common import services
    return services.kept_running(installed)


def test_the_dmr_daemon_runs_on_the_system_python_left_to_the_reconciler():
    text = install.dmr_unit("oasis", "/home/oasis/oasis-station", "/home/oasis/oasis-station/data")
    assert "ExecStart=/usr/bin/python3 -m oasis.plugins.receiver.dmr" in text
    assert "User=oasis" in text and "Restart=" not in text


def test_dmr_dry_run_install_and_remove_write_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    ctx = features.Context(lambda line: None, {}, dry_run=True)
    ctx.manifest = features.options()["receiver.dmr"]
    ctx.payload = {"user": "oasis"}
    ctx._dpkg_arch = lambda: "arm64"                                # no dpkg on a Mac
    install.install_dmr(ctx)
    install.remove_dmr(ctx)
    assert all(st["ok"] for st in ctx.steps), ctx.steps
    assert not list(tmp_path.iterdir())


# -- SCRIBE (the receiver.scribe option) ------------------------------------------------

def test_scribe_needs_the_option_and_status_says_whether_it_is_there(client, monkeypatch):
    r = client.post("/api/receiver/scribe", json={"on": True}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "receiver.no_scribe"
    body = client.get("/api/receiver/status").get_json()
    assert body["scribe"] is False and body["scribe_port"] == 8086
    monkeypatch.setattr(features, "installed_now", lambda: {"receiver", "radio", "receiver.scribe"})
    assert client.get("/api/receiver/status").get_json()["scribe"] is True
    assert client.post("/api/receiver/scribe", json={"on": "yes"}, headers=H).get_json()["code"] == "receiver.scribe_bad"
    r = client.post("/api/receiver/scribe", json={"on": True}, headers=H)
    assert r.get_json()["code"] == "receiver.scribe_down"            # past the gate: oasis-scribe is asked


def test_the_scribe_option_pins_whistle_and_is_kept_running():
    o = json.loads((PLUGIN / "manifest.json").read_text())["options"]["scribe"]
    assert o["keep_running"] == ["oasis-scribe"] and o["capabilities"] == ["scribe"]
    for name in ("needle", "whistle"):
        files = o["downloads"][name]["files"]
        assert set(files) == {"arm64", "amd64"}
        assert all("/resolve/main/" not in f["url"] and re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) for f in files.values())
    assert "oasis-scribe.service" in features.granted_units()
    assert ("receiver.scribe", ["oasis-scribe.service"]) in services_kept({"receiver", "radio", "receiver.scribe"})


def test_the_scribe_daemon_runs_on_the_system_python_left_to_the_reconciler():
    text = install.scribe_unit("oasis", "/home/oasis/oasis-station", "/home/oasis/oasis-station/data")
    assert "ExecStart=/usr/bin/python3 -m oasis.plugins.receiver.scribe" in text
    assert "User=oasis" in text and "Restart=" not in text and f"OASIS_SCRIBE_DIR={install.SCRIBE_DIR}" in text


def test_scribe_dry_run_install_and_remove_write_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    ctx = features.Context(lambda line: None, {}, dry_run=True)
    ctx.manifest = features.options()["receiver.scribe"]
    ctx.payload = {"user": "oasis"}
    ctx._dpkg_arch = lambda: "arm64"
    install.install_scribe(ctx)
    install.remove_scribe(ctx)
    assert all(st["ok"] for st in ctx.steps), ctx.steps
    assert not list(tmp_path.iterdir())


def test_scribe_save_and_how_long_it_keeps(client, monkeypatch, tmp_path):
    from oasis.plugins.receiver import scribe_store
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    scribe_store.Store().add({"id": "2026-10-22-191648-1", "day": "2026-10-22", "t": "19:16:48", "hz": 441.825,
                              "dur": 7.0, "db": 30.1, "text": "N0ABC, this is ~W~ for N0CALL."})
    r = client.get("/api/receiver/scribe/save?day=2026-10-22")
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    assert re.search(r'filename="scribe-2026-10-22-\d{6}\.txt"', r.headers["Content-Disposition"])
    assert "[W] for N0CALL." in r.get_data(as_text=True)
    assert client.get("/api/receiver/scribe/save?day=../etc").status_code == 400
    assert client.get("/api/receiver/scribe/settings").get_json()["keep_days"] == 30
    assert client.put("/api/receiver/scribe/settings", json={"keep_days": 365}, headers=H).get_json()["keep_days"] == 365
    r = client.put("/api/receiver/scribe/settings", json={"keep_days": 400}, headers=H)
    assert r.get_json()["code"] == "receiver.scribe_keep_days"


def test_scribe_glossary_kept_whole_or_added_to_and_bad_words_refused(client, monkeypatch, tmp_path):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    assert client.get("/api/receiver/scribe/glossary").get_json()["terms"] == []
    r = client.put("/api/receiver/scribe/glossary", json={"terms": ["Lakeview", "Example Valley"]}, headers=H)
    assert r.status_code == 200 and r.get_json()["terms"] == ["Example Valley", "Lakeview"]
    assert client.post("/api/receiver/scribe/glossary/add", json={"term": "Carlton"}, headers=H).get_json()["terms"] == [
        "Carlton", "Example Valley", "Lakeview"]
    bad = client.post("/api/receiver/scribe/glossary/add", json={"term": "a=b"}, headers=H)
    assert bad.status_code == 400 and "glossary" in bad.get_json()["error"]
    assert client.put("/api/receiver/scribe/glossary", json={"terms": "Lakeview"}, headers=H).status_code == 400
    assert client.get("/api/receiver/scribe/glossary").get_json()["terms"] == ["Carlton", "Example Valley", "Lakeview"]

