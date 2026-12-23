import re
import sys

import pytest

from oasis.common import db, features, jobs, layout
from oasis.server import api_wifi as wifi
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def test_every_manifest_is_complete_and_its_entries_resolve():
    assert "ap_fallback" in features.manifests()
    for pid, m in features.manifests().items():
        assert features.MANIFEST_KEYS <= m.keys(), pid
        assert callable(features.entry(m["install"])) and callable(features.entry(m["remove"]))
        if m.get("routes"):
            assert features.entry(m["routes"]).name


def test_plugin_web_files_have_no_inline_handlers():
    for path in features.plugins_dir().rglob("web/*"):
        if path.suffix in (".html", ".js"):
            assert not re.search(r"\son[a-z]+\s*=\s*[\"']", path.read_text()), path


def test_offered_by_country():
    assert any(m["id"] == "ap_fallback" for m in features.offered("US"))
    assert any(m["id"] == "ap_fallback" for m in features.offered("GB"))


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    conn.close()
    return tmp_path


def _install(station):
    conn = db.connect()
    db.record_installed(conn, "ap_fallback", "2.1.0")
    conn.close()


def test_dry_run_install_and_remove_write_nothing(station):
    log = []
    steps = features.install_job({"feature": "ap_fallback", "dry_run": True, "user": "op"}, log.append)
    assert steps and all(s["ok"] for s in steps), steps
    assert any("oasis-netwatch" in line for line in log)
    assert not any("oasis-netctl" in line for line in log)            # core's since 2.150: install.sh lays it
    assert any(line.startswith("write /etc/sudoers.d/oasis") for line in log)
    steps = features.remove_job({"feature": "ap_fallback", "dry_run": True}, log.append)
    assert all(s["ok"] for s in steps)


def test_plugin_routes_answer_only_when_installed(station):
    conn = db.connect()
    c = create_app().test_client()
    assert c.get("/api/rmsgw/settings").status_code == 404
    db.record_installed(conn, "rmsgw", "2.0.0")
    conn.close()
    assert create_app().test_client().get("/api/rmsgw/settings").status_code == 200


def test_plugin_web_files_served_only_when_installed(station):
    c = create_app().test_client()
    assert c.get("/plugins/ap_fallback/wifi-picker.js").status_code == 404
    _install(station)
    assert c.get("/plugins/ap_fallback/wifi-picker.js").status_code == 200
    assert c.get("/plugins/ap_fallback/../install.py").status_code == 404
    assert c.get("/plugins/ap_fallback/manifest.json").status_code == 404


def test_masthead_and_capabilities_follow_installation(station):
    assert layout.masthead_items() == [] and layout.capabilities() == []
    _install(station)
    assert layout.masthead_items()[0]["module"].endswith("wifi-picker.js")
    assert {"wifi_picker", "wifi_fallback"} <= set(layout.capabilities())


def test_setup_choice_queues_a_job_and_the_result_is_recorded(station, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    c = create_app().test_client()
    rows = [r for r in c.get("/api/setup/features").get_json()["features"] if not r.get("future")]
    assert [r["id"] for r in rows] == ["adsb", "ap_fallback", "aprs", "ax25", "bench", "bluetooth", "cat", "dashboard", "drapi", "draws", "eoc", "ep0152", "gps", "kiosk", "l76x", "nwr", "pluto", "pwm_fan", "radio", "receiver", "rgb_cooling_hat", "rmsgw", "rtc_bigtreetech", "rtl_sdr", "satellites", "speech", "survey", "traffic", "victron", "winlink", "us"]
    assert not next(r for r in rows if r["id"] == "ap_fallback")["installed"]
    job = c.post("/api/setup/features", json={"feature": "ap_fallback", "selected": True},
                 headers=H).get_json()["job"]
    assert c.get(f"/api/setup/jobs/{job}").get_json()["state"] == "queued"
    jobs.run_pending({"install_feature": lambda p, log: [{"name": "x", "ok": True}]})
    assert c.get(f"/api/setup/jobs/{job}").get_json()["result"]["ok"]
    row = next(r for r in c.get("/api/setup/features").get_json()["features"] if r["id"] == "ap_fallback")
    assert row["installed"] and row["selected"]


def test_a_caution_reaches_its_row_and_only_its_row(station, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    rows = create_app().test_client().get("/api/setup/features").get_json()["features"]
    every = rows + [o for r in rows for o in r["options"]]
    flagged = {r["id"]: r["caution"] for r in every if r["caution"]}
    assert sorted(flagged) == ["receiver.dmr", "rtc_bigtreetech"]
    assert "8,359,197" in flagged["receiver.dmr"] and "2028" in flagged["receiver.dmr"]
    assert "7-inch panel" in flagged["rtc_bigtreetech"]
    assert all("caution" in r for r in every)


def test_a_failed_install_is_not_recorded(station, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    c = create_app().test_client()
    job = c.post("/api/setup/features", json={"feature": "ap_fallback", "selected": True},
                 headers=H).get_json()["job"]
    jobs.run_pending({"install_feature": lambda p, log: [{"name": "nmcli", "ok": False, "error": "no NM"}]})
    assert c.get(f"/api/setup/jobs/{job}").get_json()["result"]["error"] == "no NM"
    assert not next(r for r in c.get("/api/setup/features").get_json()["features"] if r["id"] == "ap_fallback")["installed"]


def test_linux_only_features_are_refused_elsewhere(station, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    c = create_app().test_client()
    assert c.post("/api/setup/features", json={"feature": "ap_fallback", "selected": True},
                  headers=H).status_code == 409
    assert c.get("/api/setup/features").get_json()["features"][0]["available"] is False


def test_setup_rejects_bad_input(station):
    c = create_app().test_client()
    assert c.post("/api/setup/features", json={"feature": "nope", "selected": True}, headers=H).status_code == 400
    assert c.post("/api/setup/features", json={"feature": "ap_fallback", "selected": "yes"}, headers=H).status_code == 400


# -- the Wi-Fi helpers' parsing ---------------------------------------------------

def test_terse_split_keeps_escaped_colons():
    assert wifi.split_terse(r"*:My\:Net:70:WPA2") == ["*", "My:Net", "70", "WPA2"]


def test_scan_parsing_dedupes_and_sorts():
    out = "*:Home:40:WPA2\n:Cafe:80:--\n:Home:30:WPA2\n::90:WPA2\n"
    nets = wifi.parse_scan(out)
    assert [n["ssid"] for n in nets] == ["Cafe", "Home"]
    assert nets[1]["in_use"] and not nets[0]["secure"]


def test_status_parsing():
    assert wifi.parse_status("OASIS-AP:802-11-wireless:wlan0\n") == ("ap", "OASIS-AP", "wlan0")
    assert wifi.parse_status("Home:802-11-wireless:wlan0\n") == ("client", "Home", "wlan0")
    assert wifi.parse_status("Wired:802-3-ethernet:eth0\n") == ("none", None, None)


def test_link_quality():
    text = "Inter-| sta-|\n face | tus |\n wlan0: 0000   63.  -47.  -256\n"
    assert wifi.wireless_quality_pct(text) == 90
    assert wifi.wireless_quality_pct("h\nh\n wlan0: 0000 0. 0. 0\n") is None


def test_setup_tells_the_reconciler_a_job_runs_and_when_it_is_done(station, monkeypatch):
    from oasis.state import client as state_client
    told = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(state_client, "call", lambda name, args=None, **kw: told.append((name, args)))
    c = create_app().test_client()
    c.post("/api/setup/features", json={"feature": "ap_fallback", "selected": True}, headers=H)
    assert ("plugins.busy", {"feature": "ap_fallback"}) in told
    jobs.run_pending({"install_feature": lambda p, log: [{"name": "x", "ok": True}]})
    c.get("/api/setup/features")
    assert ("plugins.done", {"feature": "ap_fallback"}) in told


def test_every_manifest_key_is_documented():
    import re
    doc = features.__doc__
    documented = set()
    for names in re.findall(r"^    ([a-z_, ]+?)\s{2,}", doc, re.M):
        documented |= {n.strip() for n in names.split(",")}
    used = set()
    for m in features.manifests().values():
        used |= set(m)
    assert used - documented == set()


def test_speakers_follow_installation(station):
    # What installed plugins can say aloud reaches the page (/api/layout "speakers").
    assert layout.speakers() == []
    conn = db.connect()
    for fid in ("speech", "nwr"):
        db.record_installed(conn, fid, "2.0.0")
    conn.close()
    kinds = {(s["plugin"], s["kind"]) for s in layout.speakers()}
    assert kinds == {("speech", "bell"), ("nwr", "nwr")}
    assert all(s["module"].startswith(f"/plugins/{s['plugin']}/") for s in layout.speakers())
    assert any(m.get("slot") == "clock" for m in layout.masthead_items())


def test_every_feature_names_a_setup_group():
    for fid, m in features.manifests().items():
        assert m["group"] in features.GROUPS, fid


def test_a_row_says_what_its_settings_lack_and_who_it_is_installed_for(station, monkeypatch):
    conn = db.connect()
    for f in ("winlink", "ax25"):
        db.record_installed(conn, f, "2.0.0")
    db.select_feature(conn, "ax25", True, pulled=True)
    conn.close()
    rows = {r["id"]: r for r in create_app().test_client().get("/api/setup/features").get_json()["features"]}
    assert rows["winlink"]["missing"] == ["the Winlink password"] and rows["winlink"]["group"] == "services"
    assert rows["ax25"]["pulled"] and rows["ax25"]["used_by"] == ["Winlink (Pat)"]
    assert rows["bluetooth"]["setup_place"] == "section" and rows["draws"]["reboot"] is True
    assert "wifi_fallback" in rows["ap_fallback"]["capabilities"]           # the Setup panel's OFFLINE ACCESS
    from oasis.plugins.winlink import settings as winlink_settings
    winlink_settings.save_password("example")
    rows = {r["id"]: r for r in create_app().test_client().get("/api/setup/features").get_json()["features"]}
    assert rows["winlink"]["missing"] == []


def test_a_broken_settings_check_never_takes_setup_down(monkeypatch):
    monkeypatch.setattr(features, "entry", lambda ref: (lambda: 1 / 0))
    assert features.missing_settings("winlink") == []


def test_reboot_is_pending_only_for_this_boot(station, monkeypatch):
    from oasis.common import sysinfo
    from oasis.server import api_setup
    monkeypatch.setattr(sysinfo, "boot_id", lambda: "boot-2")
    conn = db.connect()
    for boot in ("boot-1", "boot-2"):
        conn.execute("INSERT INTO event (at, topic, source, level, data) VALUES ('2026-10-09T10:00:00+00:00', "
                     "'state.reboot_needed', 'oasis-web', 'warning', ?)",
                     (f'{{"feature": "{"drapi" if boot == "boot-1" else "draws"}", "boot": "{boot}"}}',))
    conn.commit()
    assert [f["id"] for f in api_setup.reboot_pending(conn)] == ["draws"]
    conn.close()


def test_reboot_is_confirmed_refused_while_a_job_waits_and_logged_before_it_goes(station, monkeypatch):
    import subprocess
    from oasis.state import client as state_client
    told, ran = [], []
    monkeypatch.setattr(state_client, "call", lambda name, args=None, **kw: told.append(name))
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    c = create_app().test_client()
    assert c.post("/api/setup/reboot", json={}, headers=H).status_code == 400
    monkeypatch.setattr(sys, "platform", "linux")
    jobs.submit("install_feature", {"feature": "ap_fallback"})
    assert c.post("/api/setup/reboot", json={"confirm": True}, headers=H).get_json()["code"] == "setup.reboot_busy"
    jobs.run_pending({"install_feature": lambda p, log: [{"name": "x", "ok": True}]})
    assert c.post("/api/setup/reboot", json={"confirm": True}, headers=H).get_json()["ok"]
    assert ran == [["sudo", "-n", "/usr/bin/systemctl", "reboot"]] and "reboot_asked" in told


def test_the_hardware_rail_lists_what_a_person_plugs_in(station):
    hw = {h["kind"]: h for h in create_app().test_client().get("/api/setup/hardware").get_json()["hardware"]}
    assert "draws-audio" not in hw and "gps-draws" not in hw            # a board's parts ride with it
    assert hw["pluto"]["feature"] == "pluto" and not hw["pluto"]["feature_installed"]
    assert hw["digirig"]["feature"] is None and hw["digirig"]["feature_installed"]
    assert hw["rtl-sdr"]["title"] == "RTL-SDR"


def test_what_can_run_reads_the_catalogue_the_other_way(station):
    body = create_app().test_client().get("/api/setup/hardware").get_json()
    svc = {s["id"]: s for s in body["services"]}
    assert svc["adsb"]["kinds"] == ["rtl-sdr"] and svc["adsb"]["feature"] == "adsb"
    assert "draws" in svc["aprs"]["kinds"] and "draws-audio" not in svc["aprs"]["kinds"]   # the board, not its part
    assert svc["feed"]["feature"] == "aprs.feed" and not svc["feed"]["installed"]
    assert svc["satellites"]["feature"] == "satellites.listen" and not svc["satellites"]["installed"]
    assert svc["winlink"]["cotenants"] == ["winlink-gw"] and svc["adsb"]["cotenants"] == []   # one route, one row
    assert body["devices"] is None            # oasis-state not running here: unknown, never "none"


def test_what_can_run_carries_the_devices_now(station, monkeypatch):
    from oasis.state import client as state_client
    monkeypatch.setattr(state_client, "call", lambda name, args=None, **kw: [
        {"id": "rtl-sdr-1", "kind": "rtl-sdr", "present": True, "label": None, "params": {}}])
    body = create_app().test_client().get("/api/setup/hardware").get_json()
    assert body["devices"] == [{"kind": "rtl-sdr", "present": True, "label": None}]


def test_future_hardware_is_listed_dim_and_never_a_feature(station):
    ids = [f["id"] for f in features.future()]
    assert "rtc_witty_pi" in ids and "gps_l76x" not in ids                     # the L76X ships (2.153)
    for f in features.future():
        assert f["id"] not in features.nodes(), f"{f['id']} ships now: remove it from future.json"
        assert f["group"] in features.GROUPS
        for other in f.get("conflicts", []):                 # declared both ways, like a manifest's
            peer = next((g for g in features.future() if g["id"] == other), None)
            assert peer is None or f["id"] in peer.get("conflicts", []), (f["id"], other)
    rows = {r["id"]: r for r in create_app().test_client().get("/api/setup/features").get_json()["features"]}
    assert not rows["rtc_bigtreetech"].get("future")                            # ships now (2.317)
    # Planned but hidden (the maintainer, 2026-10-28): still in future.json, not in Setup.
    assert {"rtc_witty_pi", "rtc_pi5_charging"} <= set(ids) and not {"rtc_witty_pi", "rtc_pi5_charging"} & set(rows)
    assert "rtc_pi5" not in rows                                                # the Pi 5's clock itself works already
    r = create_app().test_client().post("/api/setup/queue", json={"install": ["rtc_witty_pi"], "remove": []}, headers=H)
    assert r.get_json()["install"] == []                    # never queued: not a feature


def test_the_setup_page_is_the_dashboard_s_panel(station):
    c = create_app().test_client()
    r = c.get("/setup/?open=satellites")
    assert r.status_code == 302 and r.headers["Location"].endswith("/?panel=setup&open=satellites")
    assert c.get("/setup/").headers["Location"].endswith("/?panel=setup")
