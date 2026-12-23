"""DIAG's STATION view: VERIFY, STORAGE and the saved report, through the API."""
import pytest

from oasis.common import db, features, manifest, paths, safety
from oasis.plugins.satellites import recordings
from oasis.plugins.speech import synth
from oasis.server import api_diag, api_diag_station
from oasis.server.app import create_app
from oasis.state import client as state_client

POST = {"X-OASIS-Request": "1"}
ADSB = {"key": "adsb", "id": "adsb", "base": False, "automatic": False, "installed": True, "plugin": "adsb",
        "state": "active", "feeder": None, "feeders": None, "via": None, "present": True, "running": True,
        "runs_alone": False, "transmits": False, "units": ["dump1090-fa.service"], "chain": False, "chain_units": [],
        "measures": False, "busy": False, "holds": False, "ladder": None, "helper": None, "settings": None, "files": {}}


@pytest.fixture
def station(monkeypatch, tmp_path):
    root = tmp_path / "oasis-station"
    data = root / "data"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("a")
    data.mkdir()
    monkeypatch.setenv("OASIS_DATA_DIR", str(data))
    monkeypatch.setattr(paths, "install_root", lambda: root)
    conn = db.connect()
    safety.seed(conn)                  # install seeds them
    conn.close()
    monkeypatch.setattr(state_client, "call", lambda name, args=None, **kw: [dict(ADSB)])
    monkeypatch.setattr(api_diag, "show", lambda names: {u: {"Id": u, "LoadState": "loaded", "ActiveState": "active"}
                                                         for u in names})
    line = {"t": 1000.0, "unit": "dump1090-fa.service", "msg": "decoding", "level": "info", "pid1": False, "suspect": False}
    monkeypatch.setattr(api_diag, "journal", lambda names: ([line], False))
    monkeypatch.setattr(api_diag, "_boot", lambda: 0.0)
    monkeypatch.setattr(api_diag, "_run", lambda argv, timeout=10: (None, "sudo: not found"))
    return {"client": create_app().test_client(), "root": root, "data": data}


def test_nothing_is_run_until_it_is_asked_for(station):
    body = station["client"].get("/api/diag/station").get_json()
    assert body["verify"] is None and body["storage"] is None and body["reports"] == []
    assert body["disk"]["total"] > 0 and body["parts"] == list(api_diag_station.PARTS)
    assert body["limits"] == {"warn": 90, "stop": 97}                   # safety's own, from state.db


def test_verify_finds_what_differs_and_is_kept(station):
    c, root = station["client"], station["root"]
    body = c.post("/api/diag/verify", headers=POST).get_json()["verify"]
    assert body["tree"]["available"] is False and body["grants"]["available"] is False
    manifest.write(root, "2.0.0")
    (root / "src" / "a.py").write_text("edited here")
    (root / "src" / "old.py").write_text("x")
    tree = c.post("/api/diag/verify", headers=POST).get_json()["verify"]["tree"]
    assert tree["counts"] == {"missing": 0, "altered": 1, "extra": 1} and tree["altered"][0]["path"] == "src/a.py"
    assert c.get("/api/diag/station").get_json()["verify"]["tree"]["counts"]["altered"] == 1       # kept in data/diag


def test_the_grants_against_what_privileges_declare(station, monkeypatch):
    from oasis.common import privileges
    units = privileges.all_units()
    granted = ", ".join(f"/usr/bin/systemctl {a} {u}" for u in units[1:] for a in privileges.declared()["unit_actions"])
    monkeypatch.setattr(api_diag, "_run", lambda argv, timeout=10: (f"(root) NOPASSWD: {granted}\n", ""))
    grants = api_diag_station.grants()
    assert grants["available"] is True and grants["units"] == len(units) - 1
    assert f"/usr/bin/systemctl start {units[0]}" in grants["missing"]
    assert any(p.endswith("oasis-netctl") for p in grants["older"])         # core's helper has no copy on this machine


def test_storage_gives_a_declared_part_its_own_row_and_budget(station, monkeypatch):
    data = station["data"]
    (data / "satellites" / "recordings").mkdir(parents=True)
    (data / "satellites" / "recordings" / "pass.wav").write_bytes(b"x" * 300_000)
    (data / "satellites" / "roster.json").write_bytes(b"x" * 2_000_000)
    (data / "nwr").mkdir()
    (data / "nwr" / "settings.json").write_text("{}")
    (data / "maps").mkdir()
    (data / "maps" / "world.pmtiles").write_bytes(b"x" * 9_000_000)
    (station["root"] / "backup").mkdir()
    (station["root"] / "backup" / "copy").write_bytes(b"x" * 200_000)
    monkeypatch.setattr(features, "installed_now", lambda: {"satellites"})
    body = station["client"].post("/api/diag/storage", headers=POST).get_json()["storage"]
    own = {r["id"]: r for r in body["own"]}
    assert own["satellites.recordings"]["budget"] == recordings.BUDGET_BYTES and own["satellites.recordings"]["size"] >= 300_000
    assert 2_000_000 <= own["satellites"]["size"] < 2_300_000                 # the recordings are not counted twice
    assert own["satellites"]["plugin"] == "satellites" and own["maps"]["plugin"] is None
    assert body["own"][0]["id"] == "maps" and own["maps"]["lamps"] == 10
    assert body["own"][-1]["id"] == "small" and own["small"]["n"] == 2 and "state.db" not in own     # settings, together
    beside = [r["id"] for r in body["beside"]]
    assert "backup" in beside and "oasis" in beside and beside[-1] == "rest"


def test_a_declared_budget_is_the_codes_own(station):
    declared = {f"{pid}.{e['id']}": e["budget_bytes"] for pid, m in features.manifests().items()
                for e in m.get("storage", [])}
    assert declared == {"satellites.recordings": recordings.BUDGET_BYTES, "speech.cache": synth.CACHE_BUDGET_BYTES}


def test_a_report_is_saved_where_the_operator_finds_it(station):
    c = station["client"]
    body = c.post("/api/diag/report", json={"parts": ["services", "journals", "verify"]}, headers=POST).get_json()
    assert body["saved"].startswith("oasis-report-") and ":" not in body["saved"]
    assert [r["name"] for r in body["reports"]] == [body["saved"]]
    text = (station["data"] / "user" / "reports" / body["saved"]).read_text()
    assert "adsb" in text and "held by running" in text and "dump1090-fa.service: decoding" in text
    assert "VERIFY has not been run" in text and "STORAGE" not in text and "OASIS EVENTS" not in text
    listed = c.get("/api/files/browse?root=reports").get_json()
    assert listed["ok"] is True


MACHINE = {"at": 1.0, "board": {"model": "Raspberry Pi 4 Model B Rev 1.4", "pi": True, "revision": "d03114", "serial": "x"},
           "cpu": {"model": "Cortex-A72", "arch": "aarch64", "cores": [{"mhz": 1800, "min": 600, "max": 1800}],
                   "min": 600, "max": 1800, "governor": "ondemand"},
           "memory": {"ram": 8 << 30, "available": 7 << 30, "swap": 2 << 30, "swap_free": 2 << 30, "swap_kind": "zram"},
           "system": {"os": "Debian GNU/Linux 13 (trixie)", "kernel": "6.18", "python": "3.13.5", "firmware": "2026-09-07", "up_s": 60},
           "power": None,
           "usb": {"buses": [{"bus": 1, "usb": "2", "speed": 480, "devices": [
               {"port": "1-1.2", "vid": "0bda", "pid": "2838", "maker": "RTLSDRBlog", "product": "Blog V4", "serial": "00000041",
                "speed": 480, "ma": 500, "hub": False, "kind": "rtl-sdr", "identity": "00000041", "part_of": None, "from_pi": False}]}],
                   "declared_ma": 100, "budget_ma": 1200},
           "sound": [{"index": 1, "id": "audioinjectorpi", "name": "audioinjector-pi-soundcard", "kind": "dra-pi"}],
           "boot_config": {"path": "/boot/firmware/config.txt", "overlays": ["i2s-mmap"], "params": []},
           "header": {"i2c": ["i2c-1"], "spi": [], "uart": ["ttyS0"], "bluetooth": []},
           "disks": [{"name": "mmcblk0", "model": None, "kind": "sd", "size": 31 << 30, "removable": False,
                      "parts": [{"name": "mmcblk0p2", "fstype": "ext4", "mount": "/", "size": 30 << 30}]}],
           "network": [{"name": "wlan0", "driver": "brcmfmac", "mac": "dc:a6", "up": True, "wireless": True, "mbps": None,
                        "ipv4": ["192.0.2.31"]}]}


def test_the_host_is_read_on_each_look_and_goes_in_the_report(station, monkeypatch):
    from oasis.common import host
    monkeypatch.setattr(host, "read", lambda: dict(MACHINE))
    c = station["client"]
    body = c.get("/api/diag/host").get_json()
    assert body["ok"] and body["board"]["model"].startswith("Raspberry Pi 4")
    saved = c.post("/api/diag/report", json={"parts": ["host"]}, headers=POST).get_json()["saved"]
    text = (station["data"] / "user" / "reports" / saved).read_text()
    assert "HOST: the machine" in text and "1-1.2" in text and "OASIS rtl-sdr" in text and "(hub's supply)" in text
    assert "sound: card 1 audioinjectorpi" in text and "OASIS dra-pi" in text and "SERVICES" not in text


# -- INSTALLS (the maintainer, 2026-10-24: a failed install's reason was only in data/installer-queue) --

def _job(q, job_id, feature, ok=None, error="", log=""):
    import json as _json
    if ok is None:
        (q / f"{job_id}.job.json").write_text(_json.dumps({"type": "install_feature", "payload": {"feature": feature}}))
    else:
        (q / f"{job_id}.result.json").write_text(_json.dumps({
            "ok": ok, "error": error, "steps": [], "finished_at": "2026-10-25T00:24:54+00:00",
            "job": {"type": "install_feature", "payload": {"feature": feature, "user": "op"}}}))
    (q / f"{job_id}.log").write_text(log)


def test_installs_lists_the_jobs_newest_first_with_their_feature_and_result(station):
    q = paths.data_dir() / "installer-queue"
    q.mkdir()
    _job(q, "20261025T001430966060-aaaa", "gps", ok=False, error="chrony.conf declares a refclock on our socket\nmore")
    _job(q, "20261025T002453720705-bbbb", "l76x", ok=False, error="l76x needs gps")
    _job(q, "20261025T003000000000-cccc", "adsb")                   # still queued
    (q / "recorded.json").write_text("{}")
    jobs = create_app().test_client().get("/api/diag/installs").get_json()["jobs"]
    assert [(j["feature"], j["state"], j["ok"]) for j in jobs] == [("adsb", "queued", None), ("l76x", "done", False),
                                                                    ("gps", "done", False)]
    assert jobs[2]["error"] == "chrony.conf declares a refclock on our socket"     # its first line


def test_a_jobs_log_is_masked_and_an_unknown_job_is_refused(station):
    q = paths.data_dir() / "installer-queue"
    q.mkdir()
    _job(q, "20261025T001430966060-aaaa", "winlink", ok=True, log="write /etc/pat.json\npassword = hunter2\nOK   settings\n")
    c = create_app().test_client()
    log = c.get("/api/diag/installs/20261025T001430966060-aaaa").get_json()["log"]
    assert "hunter2" not in log and "OK   settings" in log
    r = c.get("/api/diag/installs/20261025T000000000000-zzzz")
    assert r.status_code == 404 and r.get_json()["code"] == "diag.no_job"
