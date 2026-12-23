"""DIAG's API: the reconciler's facts (stubbed) read with systemd's states and
the journal (stubbed), the settings handed over and the host files, secrets
masked on the way out."""
import json
import os
import time

import pytest

from oasis.common import db, diag
from oasis.server import api_diag
from oasis.server.app import create_app
from oasis.state import client as state_client

ADSB = {"key": "adsb", "id": "adsb", "base": False, "automatic": False, "installed": True, "plugin": "adsb",
        "state": "stopped", "feeder": {"device": "rtl-1", "port": "rx"}, "present": True, "running": True,
        "transmits": False, "units": ["dump1090-fa.service"], "chain": False, "chain_units": [], "measures": True,
        "flowing": None, "busy": False, "holds": False, "ladder": {"attempts": 2, "confirming": False, "next_s": 240},
        "helper": {"name": "adsb-configure",
                   "args": ["--device", "rtl-1", "--identity", "00000001", "--port", "rx", "--params",
                            json.dumps({"gain": "49.6", "api_token": "s3cret"}), "--station", json.dumps({"callsign": "N0CALL"})]},
        "settings": None, "files": {}}
WINLINK = {"key": "winlink", "id": "winlink", "base": False, "automatic": False, "installed": True, "plugin": "winlink",
           "state": "stopped", "feeder": {"device": "draws", "port": "left"}, "present": True, "running": True,
           "runs_alone": True, "transmits": True, "units": ["pat.service", "oasis-tnc-draws.service"], "chain": True,
           "chain_units": ["oasis-tnc-draws.service"], "measures": False, "busy": False, "holds": False, "ladder": None,
           "helper": None, "settings": {"file": "winlink/settings.json", "station": ["callsign"]}, "files": {}}


@pytest.fixture
def station(monkeypatch, tmp_path):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect().close()
    world = {"facts": [dict(ADSB), dict(WINLINK)], "show": {}, "journal": []}
    monkeypatch.setattr(state_client, "call", lambda name, args=None, **kw: [dict(f) for f in world["facts"]])
    monkeypatch.setattr(api_diag, "show", lambda names: {u: dict(world["show"].get(u, {"Id": u, "LoadState": "loaded",
                                                                                       "ActiveState": "inactive"}))
                                                         for u in names})
    monkeypatch.setattr(api_diag, "journal", lambda names: ([ln for ln in world["journal"] if ln["unit"] in names], False))
    monkeypatch.setattr(api_diag, "_boot", lambda: 0.0)
    world["client"] = create_app().test_client()
    world["data"] = tmp_path
    return world


def rows(station):
    return {r["key"]: r for r in station["client"].get("/api/diag").get_json()["rows"]}


def test_every_service_is_read_and_cores_own_processes_are_there(station):
    station["show"]["dump1090-fa.service"] = {"Id": "dump1090-fa.service", "LoadState": "loaded", "ActiveState": "failed",
                                              "SubState": "failed", "Result": "exit-code", "ExecMainStatus": "1",
                                              "StateChangeTimestamp": "@1700000000"}
    found = rows(station)
    adsb = found["adsb"]
    assert (adsb["verdict"], adsb["owner"], adsb["held"]) == ("down", "service", "units")
    assert adsb["units"] == [{"unit": "dump1090-fa.service", "chain": False, "active": "failed", "sub": "failed",
                              "result": "exit-code", "status": "1", "since": 1700000000, "missing": False}]
    assert adsb["ladder"] == {"attempts": 2, "confirming": False, "next_s": 240}
    assert {"core:web", "core:state", "core:detect", "core:safety"} <= set(found)
    assert found["core:web"]["core"] is True and found["core:web"]["id"] == "oasis-web"
    # A chain is drawn in the order it starts: the chain's units, then the service's own.
    assert [u["unit"] for u in found["winlink"]["units"]] == ["oasis-tnc-draws.service", "pat.service"]


def test_without_oasis_state_core_still_answers(station, monkeypatch):
    def gone(*a, **k):
        raise state_client.StateUnavailable("down")
    monkeypatch.setattr(state_client, "call", gone)
    assert set(rows(station)) == {f"core:{name}" for name, _ in diag.CORE}


def test_who_stopped_it_is_the_later_event(station):
    station["facts"][0]["running"] = False
    conn = db.connect()
    with conn:
        conn.execute("INSERT INTO service_intent (service, running, changed_at) VALUES ('adsb', 0, '2026-10-12T10:00:00+00:00')")
        conn.execute("INSERT INTO event (at, topic, source, level, data) VALUES (?, 'hardware.intent', 'oasis-web', 'info', ?)",
                     ("2026-10-12T09:00:00+00:00", json.dumps({"service": "adsb", "running": False})))
    adsb = rows(station)["adsb"]
    assert (adsb["verdict"], adsb["stopped"]) == ("stopped", {"by": "operator", "at": "2026-10-12T10:00:00+00:00"})
    with conn:
        conn.execute("INSERT INTO event (at, topic, source, level, data) VALUES (?, 'safety.stopped', 'oasis-safety', 'error', ?)",
                     ("2026-10-12T10:00:00+00:00", json.dumps({"services": ["adsb", "nwr"]})))
    conn.close()
    adsb = rows(station)["adsb"]
    assert (adsb["verdict"], adsb["owner"], adsb["stopped"]["by"]) == ("safety", "system", "safety")


def test_what_oasis_handed_over_with_its_secrets_masked(station):
    (station["data"] / "winlink").mkdir()
    (station["data"] / "winlink" / "settings.json").write_text(json.dumps({"password": "hunter2", "listen": ["telnet"]}))
    handed = station["client"].get("/api/diag/adsb").get_json()["handed"]
    assert handed[0] == {"title": "device", "rows": [["device", "rtl-1"], ["port", "rx"], ["identity", "00000001"]]}
    assert handed[1] == {"name": "adsb-configure", "rows": [["gain", "49.6"], ["api_token", diag.MASK]]}
    assert handed[2] == {"title": "station", "rows": [["callsign", "N0CALL"]]}
    own = station["client"].get("/api/diag/winlink").get_json()["handed"]
    assert own[1] == {"name": "data/winlink/settings.json", "rows": [["password", diag.MASK], ["listen", '["telnet"]']]}
    assert "hunter2" not in json.dumps(own)
    assert station["client"].get("/api/diag/nope").status_code == 404


def test_host_files_their_state_and_their_text(station, tmp_path):
    conf, gone = tmp_path / "dump1090-fa", tmp_path / "missing.conf"
    conf.write_text("RECEIVER_SERIAL=00000001\nPASSWORD=hunter2\n")
    old = time.time() - 600
    os.utime(conf, (old, old))
    station["facts"][0]["files"] = {str(conf): "dump1090-fa.service", str(gone): "dump1090-fa.service"}
    station["show"]["dump1090-fa.service"] = {"Id": "dump1090-fa.service", "LoadState": "loaded", "ActiveState": "active",
                                              "ExecMainStartTimestamp": f"@{int(time.time()) - 60}",
                                              "FragmentPath": str(tmp_path / "unit.service"), "NeedDaemonReload": "yes"}
    (tmp_path / "unit.service").write_text("[Service]\nExecStart=/usr/bin/dump1090-fa\n")
    c = station["client"]
    files = c.get("/api/diag/adsb").get_json()["files"]
    assert [(os.path.basename(f["path"]), f["state"]) for f in files] == [
        ("dump1090-fa", "as_started"), ("missing.conf", "missing"), ("unit.service", "changed")]
    os.utime(conf, None)                                    # edited after the service started
    assert c.get("/api/diag/adsb").get_json()["files"][0]["state"] == "changed"
    body = c.get("/api/diag/adsb/file/0").get_json()
    assert body["lines"] == ["RECEIVER_SERIAL=00000001", f"PASSWORD={diag.MASK}"] and body["cut"] is False
    assert c.get("/api/diag/adsb/file/1").get_json()["lines"] == []
    assert c.get("/api/diag/adsb/file/9").status_code == 404


def test_a_host_file_against_what_oasis_would_write(station, tmp_path, monkeypatch):
    conf, other = tmp_path / "dump1090-fa", tmp_path / "other.conf"
    conf.write_text("RECEIVER_SERIAL=00000001\nRECEIVER_GAIN=60\n")
    other.write_text("untouched\n")
    station["facts"][0]["files"] = {str(conf): "dump1090-fa.service", str(other): "dump1090-fa.service"}
    would = {"files": {str(conf): "RECEIVER_SERIAL=00000001\nRECEIVER_GAIN=60\n"}}
    monkeypatch.setattr(api_diag, "would_write", lambda fact: would)
    c = station["client"]
    body = c.get("/api/diag/adsb").get_json()
    assert [f["generated"] for f in body["files"]] == ["same", None] and body["refused"] is None
    assert c.get("/api/diag/adsb/file/0").get_json()["diff"] is None
    would["files"][str(conf)] = "RECEIVER_SERIAL=00000002\nRECEIVER_GAIN=60\n"
    assert c.get("/api/diag/adsb").get_json()["files"][0]["generated"] == "differs"
    assert c.get("/api/diag/adsb/file/0").get_json()["diff"] == [
        ["-", "RECEIVER_SERIAL=00000001"], ["+", "RECEIVER_SERIAL=00000002"], ["", "RECEIVER_GAIN=60"]]
    monkeypatch.setattr(api_diag, "would_write", lambda fact: {"refused": "serial 'x' is not an SDR serial"})
    body = c.get("/api/diag/adsb").get_json()
    assert body["refused"] == "serial 'x' is not an SDR serial" and body["files"][0]["generated"] is None


def test_the_helper_is_asked_only_when_its_copy_can_say(tmp_path, monkeypatch):
    copy = tmp_path / "adsb-configure"
    monkeypatch.setattr(api_diag.privileges, "helper_path", lambda name: copy)
    fact = {"helper": {"name": "adsb-configure", "args": ["--device", "d"]}}
    asked = []
    monkeypatch.setattr(api_diag, "_run", lambda argv, timeout=10: asked.append(argv) or ('{"files": {"/etc/x": "a"}}', ""))
    assert api_diag.would_write({"helper": None}) is None
    assert api_diag.would_write(fact) is None                       # no copy on this machine
    copy.write_text("an older copy: it ignores what it does not know, and would write")
    assert api_diag.would_write(fact) is None and asked == []
    copy.write_text('ap.add_argument("--print")')
    assert api_diag.would_write(fact) == {"files": {"/etc/x": "a"}}
    assert asked == [[str(copy), "--device", "d", "--print"]]
    monkeypatch.setattr(api_diag, "_run", lambda argv, timeout=10: ("", "refusing serial\n"))
    assert api_diag.would_write(fact) == {"refused": "refusing serial"}


def test_a_printer_is_asked_as_the_operator_beside_the_helper(tmp_path, monkeypatch):
    """Pat's config: the manifest's `print` module says the operator file; with a
    helper too (Winlink's ax25-configure) both say theirs."""
    asked = []

    def run(argv, timeout=10):
        asked.append(argv)
        return ('{"files": {"/home/op/.config/pat/config.json": "{}\\n"}}', "") if "-m" in argv else ('{"files": {"/etc/ax25/axports": "a"}}', "")
    monkeypatch.setattr(api_diag, "_run", run)
    assert api_diag.would_write({"helper": None, "printer": "oasis.plugins.winlink.config"}) == {
        "files": {"/home/op/.config/pat/config.json": "{}\n"}}
    assert asked[-1][1:] == ["-m", "oasis.plugins.winlink.config", "--print"]
    copy = tmp_path / "ax25-configure"
    copy.write_text('ap.add_argument("--print")')
    monkeypatch.setattr(api_diag.privileges, "helper_path", lambda name: copy)
    both = api_diag.would_write({"helper": {"name": "ax25-configure", "args": []}, "printer": "oasis.plugins.winlink.config"})
    assert set(both["files"]) == {"/etc/ax25/axports", "/home/op/.config/pat/config.json"}
    monkeypatch.setattr(api_diag, "_run", lambda argv, timeout=10: ("", "Traceback\n"))
    assert api_diag.would_write({"helper": None, "printer": "x"}) == {"refused": "Traceback"}



def line(unit, msg, t, suspect=False):
    return {"t": float(t), "unit": unit, "msg": msg, "level": "info", "pid1": False, "suspect": suspect}


def test_the_journal_since_the_last_start_with_the_first_error_and_oasis_events(station):
    station["show"]["dump1090-fa.service"] = {"Id": "dump1090-fa.service", "LoadState": "loaded", "ActiveState": "failed",
                                              "ExecMainStartTimestamp": "@1000"}
    station["journal"] = [line("dump1090-fa.service", "an earlier run", 500),
                          line("dump1090-fa.service", "starting", 1000),
                          line("dump1090-fa.service", "usb_claim_interface error -6", 1001, suspect=True)]
    conn = db.connect()
    with conn:
        for at, topic, data in (("1970-01-01T00:05:00+00:00", "service.failed", {"service": "adsb", "base": False}),
                                ("1970-01-01T00:16:30+00:00", "service.start", {"service": "adsb", "base": False, "attempt": 2}),
                                ("1970-01-01T00:16:35+00:00", "service.start", {"service": "nwr", "base": False}),
                                ("1970-01-01T00:16:36+00:00", "service.start", {"service": "adsb", "base": True})):
            conn.execute("INSERT INTO event (at, topic, source, level, data) VALUES (?, ?, 'oasis-state', 'info', ?)",
                         (at, topic, json.dumps(data)))
    conn.close()
    c = station["client"]
    body = c.get("/api/diag/adsb/journal").get_json()
    assert [ln["msg"] for ln in body["lines"]] == ["starting", "usb_claim_interface error -6"]
    assert body["first"] == 1
    assert [(e["topic"], e["data"].get("attempt")) for e in body["events"]] == [("service.start", 2)]   # its own, this run's
    whole = c.get("/api/diag/adsb/journal?since=boot").get_json()
    assert len(whole["lines"]) == 3 and [e["topic"] for e in whole["events"]] == ["service.failed", "service.start"]
    assert c.get("/api/diag/adsb/journal?unit=pat.service").status_code == 404      # not one of its units


def test_systemctl_show_is_read_by_unit(monkeypatch):
    text = ("Id=a.service\nActiveState=active\nExecMainStartTimestamp=@1700000000\n\n"
            "Id=b.service\nActiveState=failed\nResult=exit-code\n")
    monkeypatch.setattr(api_diag, "_run", lambda argv, timeout=10: (text, ""))
    shown = api_diag.show(["a.service", "b.service", "c.service"])
    assert shown["a.service"]["ActiveState"] == "active" and shown["b.service"]["Result"] == "exit-code"
    assert shown["c.service"] == {}
    assert api_diag._stamp("@1700000000") == 1700000000 and api_diag._stamp("") is None and api_diag._stamp("@0") is None
