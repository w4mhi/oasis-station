"""The nwr plugin's stdlib half: its routes, settings, configure helper, unit,
and the daemon's flow, calls and header socket (no numpy, no radio)."""
import importlib.machinery
import importlib.util
import json
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

from oasis.common import db, features
from oasis.plugins.nwr import __main__ as daemon
from oasis.plugins.nwr import install, same, settings
from oasis.server.app import create_app
from oasis.state import client

H = {"X-OASIS-Request": "1"}
PLUGIN = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "nwr"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    monkeypatch.setattr(features, "installed_now", lambda: {"nwr", "us"})
    same.table.cache_clear()
    yield create_app().test_client()
    same.table.cache_clear()


def test_settings_save_the_channel_and_the_watch_list(app, monkeypatch):
    monkeypatch.setattr(client, "call", lambda *a, **k: (_ for _ in ()).throw(client.StateUnavailable("down")))
    r = app.post("/api/nwr/settings", headers=H, json={"channel": 162_450_000, "watch": ["053033", "53061"]})
    body = r.get_json()
    assert r.status_code == 200 and body["channel"] == 162_450_000 and body["applied"] is False
    assert [w["name"] for w in body["watch"]] == ["King County", "Snohomish County"]
    assert settings.load() == {"channel": 162_450_000, "watch": ["53033", "53061"]}
    for bad in ({"channel": 146_520_000}, {"watch": "53033"}, {"watch": ["king"]}):
        assert app.post("/api/nwr/settings", headers=H, json=bad).status_code == 400, bad


def test_a_new_channel_is_applied_while_the_watch_runs(app, monkeypatch):
    calls = []
    monkeypatch.setattr(client, "call", lambda name, args, path=None: calls.append((name, args)) or {})
    body = app.post("/api/nwr/settings", headers=H, json={"channel": None}).get_json()
    assert body["applied"] is True and calls == [("nwr.channel", {"channel": None})]


def test_test_and_ack_say_when_their_owner_is_not_running(app, monkeypatch):
    def refuse(name, args, path=None):
        raise client.StateRefused("state.no_provider", name=name)
    monkeypatch.setattr(client, "call", refuse)
    r = app.post("/api/nwr/test", headers=H, json={})
    assert r.status_code == 409 and r.get_json()["code"] == "nwr.not_running"
    assert app.post("/api/nwr/ack", headers=H, json={"ids": []}).status_code == 400

    def unknown(name, args, path=None):
        raise client.StateRefused("state.unknown_call", name=name)
    monkeypatch.setattr(client, "call", unknown)
    r = app.post("/api/nwr/ack", headers=H, json={"ids": ["a"]})
    assert r.status_code == 409 and r.get_json()["code"] == "nwr.sources_down"


def test_ack_goes_to_the_traffic_bus(app, monkeypatch):
    seen = []
    monkeypatch.setattr(client, "call", lambda name, args, path=None: seen.append((name, args, path)) or {"acked": ["a"]})
    assert app.post("/api/nwr/ack", headers=H, json={"ids": ["a"]}).get_json() == {"ok": True, "acked": ["a"]}
    assert seen[0][0] == "nwr.ack" and seen[0][2].endswith("traffic.sock")


def test_the_county_picker_searches_the_us_table(app):
    rows = app.get("/api/nwr/counties?q=king,%20wa").get_json()["counties"]
    assert rows[0] == {"code": "53033", "name": "King County", "state": "WA"}
    # A wide search shows 25 and says how many there are, so none looks missing.
    body = app.get("/api/nwr/counties?q=wa").get_json()
    assert len(body["counties"]) == 25 and body["total"] > 25


# -- the daemon's pieces ----------------------------------------------------------

class FakeWatch:
    def __init__(self, channel=162_450_000, margin=15.2, powers=None):
        self.channel, self.margin, self.powers = channel, margin, powers or {162_450_000: -10.0}
        self.pins = []

    def set_pin(self, hz):
        self.pins.append(hz)


def test_the_flow_meter_is_the_margin_and_a_weak_band_warns():
    np = pytest.importorskip("numpy")                          # flow() names the channel from capture
    del np
    good = daemon.flow(True, FakeWatch(), "00000042")
    assert good["flowing"] and good["level"] == 0.3 and good["quality"] is None     # 15.2 dB of the 50 dB scale (2026-10-08)
    assert good["reading"] == {"key": "nwr.reading", "vars": {"ch": "WX5"}}
    assert good["lead"] == {"key": "nwr.lead", "vars": {"db": "15"}}
    weak = daemon.flow(True, FakeWatch(margin=0.4), "00000042")
    assert weak["quality"] == "warn" and weak["reading"]["key"] == "nwr.reading.weak"
    assert daemon.flow(False, FakeWatch(), "x")["level"] == 0.0


def test_the_header_socket_hands_every_line_to_every_client():
    folder = tempfile.mkdtemp(dir="/tmp")                     # an AF_UNIX path must be short
    try:
        path = folder + "/same.sock"
        h = daemon.Headers(path)
        clients = []
        for _ in range(2):
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            c.connect(path)
            clients.append(c)
        end = time.monotonic() + 2
        while len(h.clients) < 2 and time.monotonic() < end:
            time.sleep(0.01)
        h.send("ZCZC-WXR-RWT-053033+0015-2751535-KSEW/NWS-")
        for c in clients:
            c.settimeout(2)
            assert c.recv(200) == b"ZCZC-WXR-RWT-053033+0015-2751535-KSEW/NWS-\n"
            c.close()
        h.sock.close()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_a_test_is_a_test_event_in_a_watched_county(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    settings.save({"watch": ["53033"]})
    sent = []
    answer = daemon.requests(FakeWatch(), type("H", (), {"send": lambda self, line: sent.append(line)})(),
                             threading.Lock())
    out = answer("nwr.test", {}, "oasis-web")
    assert same.parse(sent[0])["event"] == "RWT" and same.parse(sent[0])["areas"] == ["053033"]
    assert out["header"] in sent[0]
    with pytest.raises(client.Refused):
        answer("nwr.test", {"event": "TOR"}, "oasis-web")    # a station never makes a warning


def test_a_channel_call_moves_the_watch_at_once():
    pytest.importorskip("numpy")
    w = FakeWatch()
    answer = daemon.requests(w, None, threading.Lock())
    answer("nwr.channel", {"channel": 162_550_000}, "oasis-web")
    assert w.pins == [162_550_000]
    with pytest.raises(client.Refused):
        answer("nwr.channel", {"channel": 146_520_000}, "oasis-web")


# -- install, the helper and the manifest ----------------------------------------

def _helper():
    path = PLUGIN / "nwr-configure"
    loader = importlib.machinery.SourceFileLoader("nwr_configure", str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("nwr_configure", loader))
    loader.exec_module(mod)
    return mod


def test_configure_names_the_dongle_or_the_pluto_and_refuses_the_rest(tmp_path):
    h, env = _helper(), tmp_path / "oasis-nwr"
    assert h.main(["--device", "rtl-sdr-00000042", "--identity", "00000042", "--params", '{"gain": "30"}'],
                  env=str(env)) == 0
    assert "SOURCE=rtl\nSERIAL=00000042\nGAIN=30\nPPM=0\n" in env.read_text()
    assert h.main(["--device", "pluto", "--params", "{}"], env=str(env)) == 0
    assert "SOURCE=pluto:ip:pluto.local\n" in env.read_text()
    assert h.main(["--device", "rtl-sdr-x", "--identity", "0042;rm", "--params", "{}"], env=str(env)) == 2


def test_the_unit_runs_on_the_system_python_with_its_own_runtime_directory():
    text = install.unit("oasis", "/home/oasis/oasis-station", "/home/oasis/oasis-station/data")
    assert "ExecStart=/usr/bin/python3 -m oasis.plugins.nwr" in text and "Restart=" not in text
    assert "RuntimeDirectory=oasis-nwr" in text and "EnvironmentFile=/etc/default/oasis-nwr" in text
    assert json.loads((PLUGIN / "manifest.json").read_text())["apt"] == ["multimon-ng"]   # radio brings numpy


def test_the_manifest_declares_what_its_processes_publish():
    m = json.loads((PLUGIN / "manifest.json").read_text())
    assert m["countries"] == ["US"] and m["services"]["nwr"]["flow"] == "nwr.flow" and "radio" in m["needs"]
    assert m["publishes"]["activity"] == ["nwr.flow"] and set(m["publishes"]["calls"]) == set(daemon.CALLS)
    assert m["publishes"]["retained"] == ["nwr.alerts"]
