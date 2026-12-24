"""APRS's RADIO option: a Bluetooth KISS radio linked into GrayWolf (the link,
its configure helper, and what GrayWolf is told)."""
import importlib.machinery
import importlib.util
import json
import socket
import threading
from pathlib import Path

import pytest

from oasis.common import db, devices, features, graph, hardware, services
from oasis.plugins.aprs import install, kiss, tnc
from oasis.plugins.aprs.graywolf_api import GraywolfError

HELPER_PATH = Path(features.folder("aprs")) / "aprs-kiss-configure"
MAC = "00:11:22:AA:BB:CC"


def helper():
    loader = importlib.machinery.SourceFileLoader("aprs_kiss_configure", str(HELPER_PATH))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("aprs_kiss_configure", loader))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    yield c
    c.close()


# -- the catalogue and the option ---------------------------------------------------------

def test_a_bluetooth_tnc_feeds_aprs_radio_or_winlink_never_aprs_itself():
    assert [names for _, names, _ in hardware.routes("bt-kiss")] == [("aprs-kiss",), ("winlink",)]
    spec = hardware.services()["aprs-kiss"]
    assert spec["into"] == "aprs" and spec["transmits"] is True and spec["unattended"] is True
    # GrayWolf hears one thing: the SDR feed, a radio's audio or a KISS radio.
    for svc in ("aprs", "feed", "aprs-kiss"):
        assert sorted(hardware.excludes(svc)) == sorted({"aprs", "feed", "aprs-kiss"} - {svc})


def test_radio_is_an_option_of_aprs_that_needs_a_kiss_radio():
    opt = features.manifest("aprs.kiss")
    assert opt["parent"] == "aprs" and opt["needs"] == ["aprs", "kiss_radio"]       # Bluetooth's, or a cable's (ax25)
    prov = features.service_providers()["aprs-kiss"]
    assert prov["plugin"] == "aprs.kiss" and prov["units"] == ["oasis-aprs-kiss"]
    assert prov["configure"] == "aprs-kiss-configure"
    assert graph.options_of("aprs") == ["aprs.feed", "aprs.kiss"]


def test_connecting_the_radio_takes_the_sdr_feed_off_and_aprs_reads_fed_through_it(conn):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    ht = devices.seen(conn, "bt-kiss", MAC, model="th-d75")
    devices.assign(conn, sdr, "rx", "feed")
    assert devices.assign(conn, ht, "kiss", "aprs-kiss") == [{"device": sdr, "port": "rx"}]
    installed = {"aprs", "aprs.feed", "aprs.kiss", "traffic", "bluetooth"}
    rows = {s["id"]: s for s in services.picture(conn, {ht: True}, installed, {"oasis-aprs-kiss": "ACTIVE", "graywolf": "ACTIVE"})}
    assert rows["aprs-kiss"]["state"] == "active" and rows["aprs-kiss"]["units"] == ["oasis-aprs-kiss"]
    assert rows["aprs"]["via"] == "aprs-kiss" and rows["aprs"]["feeder"] == {"device": ht, "port": "kiss"}
    assert rows["feed"]["feeder"] is None


def test_a_connection_from_before_the_option_is_let_go_at_start(conn):
    # .46, 2026-12-20: the TH-D75 on APRS itself, which started nothing.
    ht = devices.seen(conn, "bt-kiss", MAC, model="th-d75")
    conn.execute("INSERT INTO assignment VALUES (?, 'kiss', 'aprs', 'then')", (ht,))
    conn.execute("INSERT INTO assignment_service (service, device_id, port) VALUES ('aprs', ?, 'kiss')", (ht,))
    assert devices.tidy(conn) == [ht]
    assert devices.feeder(conn, "aprs") is None and devices.tidy(conn) == []


# -- the configure helper -----------------------------------------------------------------

def test_the_helper_names_the_radio_and_the_loopback_port(tmp_path, capsys):
    h, env = helper(), tmp_path / "oasis-aprs-kiss"
    args = ["--device", "btkiss-x", "--identity", MAC.lower(), "--port", "kiss", "--params", "{}", "--station", "{}"]
    assert h.main([*args, "--print"], env=str(env)) == 0
    said = json.loads(capsys.readouterr().out)["files"]
    assert not env.exists() and list(tmp_path.iterdir()) == []
    assert h.main(args, env=str(env)) == 0
    assert said == {str(env): env.read_text()} and f"MAC={MAC}\nPORT=8031\n" in env.read_text()
    assert h.main(["--device", "x", "--identity", "00:11;reboot"], env=str(env)) == 2


def test_the_unit_runs_as_the_operator_and_is_left_to_the_reconciler():
    unit = install.kiss_unit("op", "/r")
    assert "User=op" in unit and "oasis.plugins.aprs.kiss" in unit and "EnvironmentFile=/etc/default/oasis-aprs-kiss" in unit
    assert "Restart=" not in unit


# -- the link -----------------------------------------------------------------------------

def test_the_link_listens_on_loopback_only():
    srv = kiss.listener(0)
    try:
        assert srv.getsockname()[0] == "127.0.0.1"
    finally:
        srv.close()


def test_bytes_cross_both_ways_and_the_link_ends_with_the_radio():
    radio, far = socket.socketpair()
    wake, _wake_w = socket.socketpair()
    srv = kiss.listener(0)
    out = []
    t = threading.Thread(target=lambda: out.append(kiss.pump(radio, srv, wake)), daemon=True)
    t.start()
    gw = socket.create_connection(srv.getsockname(), timeout=5)
    gw.settimeout(5)
    far.settimeout(5)
    gw.sendall(b"\xc0\x00to-radio\xc0")
    assert far.recv(64) == b"\xc0\x00to-radio\xc0"
    far.sendall(b"\xc0\x00heard\xc0")
    assert gw.recv(64) == b"\xc0\x00heard\xc0"
    gw.close()                                      # GrayWolf restarts: the link stays, and takes it again
    again = socket.create_connection(srv.getsockname(), timeout=5)
    again.settimeout(5)
    again.sendall(b"back")                          # heard by the radio: the link has taken the new one
    assert far.recv(64) == b"back"
    far.sendall(b"again")
    assert again.recv(64) == b"again"
    far.close()                                     # the radio goes
    t.join(5)
    assert out == ["radio"]
    for s in (again, radio, srv, wake, _wake_w):
        s.close()


def test_a_stop_from_the_station_ends_the_link_as_stopped():
    radio, far = socket.socketpair()
    wake, wake_w = socket.socketpair()
    srv = kiss.listener(0)
    out = []
    t = threading.Thread(target=lambda: out.append(kiss.pump(radio, srv, wake)), daemon=True)
    t.start()
    wake_w.send(b"x")
    t.join(5)
    assert out == ["stopped"]
    for s in (radio, far, srv, wake, wake_w):
        s.close()


def test_graywolf_is_told_until_it_took_it_and_syslog_hears_each_change():
    stop, said = threading.Event(), []
    answers = iter([("unreachable", None), ("unreachable", None), ("unconfigured", None), ("ok", 3)])
    kiss.tell(8031, stop, lambda topic, data, level: said.append((topic, data["value"], data["channel"], data["syslog"], level)),
              state=lambda port: next(answers), retry_s=0)
    assert said == [("aprs.kiss", "unreachable", None, "aprs.syslog.kiss_unreachable", "warning"),
                    ("aprs.kiss", "unconfigured", None, "aprs.syslog.kiss_unconfigured", "warning"),
                    ("aprs.kiss", "ok", 3, "aprs.syslog.kiss_ok", "info")]


def test_nothing_runs_without_a_radio_configured(capsys):
    assert kiss.main(env={}) == 1
    assert "no radio configured" in capsys.readouterr().err


# -- what GrayWolf is told ----------------------------------------------------------------

class Gray:
    """GrayWolf's channels and KISS interfaces, as its API keeps them."""

    def __init__(self, channels=(), kiss=()):
        self.channels, self.kiss, self.calls, self.fail = list(channels), list(kiss), [], None

    def _call(self, method, path, body=None):
        self.calls.append((method, path))
        if self.fail and (method, path) == self.fail:
            raise GraywolfError(f"{method} {path}: HTTP 400")
        if (method, path) == ("GET", "/channels"):
            return list(self.channels)
        if (method, path) == ("GET", "/kiss"):
            return list(self.kiss)
        if (method, path) == ("POST", "/channels"):
            row = dict(body, id=max([c["id"] for c in self.channels] or [0]) + 1)
            self.channels.append(row)
            return row
        if (method, path) == ("POST", "/kiss"):
            row = dict(body, id=max([k["id"] for k in self.kiss] or [0]) + 1)
            self.kiss.append(row)
            return row
        if method == "PUT" and path.endswith("/enabled"):
            next(k for k in self.kiss if k["id"] == int(path.split("/")[2])).update(body)
            return {}
        if method == "PUT" and path.startswith("/kiss/"):
            next(k for k in self.kiss if k["id"] == int(path.split("/")[2])).update(body)
            return {}
        raise AssertionError((method, path))


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    return tmp_path


def test_graywolf_gets_a_channel_with_no_audio_and_a_kiss_interface_that_may_transmit(data):
    sdr = {"id": 1, "name": "VHF APRS RTL-SDR", "input_device_id": 1}
    g = Gray(channels=[sdr])
    assert tnc.ensure(g, 8031) == 2
    ch, iface = g.channels[1], g.kiss[0]
    assert ch["name"] == "OASIS KISS radio" and ch["input_device_id"] is None and ch["output_device_id"] == 0
    assert (iface["type"], iface["remote_host"], iface["remote_port"], iface["channel"]) == ("tcp-client", "127.0.0.1", 8031, 2)
    assert iface["mode"] == "tnc" and iface["allow_tx_from_governor"] is True and iface["enabled"] is True
    assert tnc.recorded() == {"channel": 2, "interface": 1}
    assert g.channels[0] == sdr                                 # the operator's own channel is not touched
    assert not any(path.startswith(("/messages", "/beacons", "/igate")) for _, path in g.calls)


def test_a_second_start_finds_its_own_and_only_switches_the_interface_back_on(data):
    g = Gray()
    tnc.ensure(g, 8031)
    assert tnc.disable(g) is True and g.kiss[0]["enabled"] is False
    g.calls.clear()
    assert tnc.ensure(g, 8031) == 1
    assert g.calls == [("GET", "/channels"), ("GET", "/kiss"), ("PUT", "/kiss/1")] and g.kiss[0]["enabled"] is True
    g.calls.clear()
    tnc.ensure(g, 8031)
    assert g.calls == [("GET", "/channels"), ("GET", "/kiss")]  # as it should be: nothing written
    assert len(g.channels) == 1 and len(g.kiss) == 1


def test_only_what_oasis_created_is_ours(data):
    # The operator's own interface and a channel that took our old id: neither is adopted.
    g = Gray()
    tnc.ensure(g, 8031)
    g.channels[0]["name"] = "My HT"                             # deleted, and the id given to another
    g.kiss.append({"id": 9, "type": "serial", "serial_device": "/dev/rfcomm0", "channel": 1, "enabled": True})
    assert tnc.ensure(g, 8031) == 2
    assert g.channels[0]["name"] == "My HT" and g.kiss[1]["type"] == "serial" and g.kiss[1]["channel"] == 1
    # Our interface goes to the new channel: a second one would dial the same link and each would cut the other.
    assert tnc.recorded() == {"channel": 2, "interface": 1} and g.kiss[0]["channel"] == 2 and len(g.kiss) == 2


def test_an_interface_graywolf_no_longer_holds_is_made_again(data):
    g = Gray()
    tnc.ensure(g, 8031)
    g.kiss.clear()                                              # deleted in GrayWolf's page
    g.kiss.append({"id": 1, "type": "serial", "serial_device": "/dev/ttyUSB0", "channel": 1, "enabled": True})   # its id reused
    assert tnc.ensure(g, 8031) == 1
    assert g.kiss[0]["type"] == "serial" and g.kiss[1]["type"] == "tcp-client" and tnc.recorded() == {"channel": 1, "interface": 2}


def test_why_graywolf_was_not_told(data):
    class Client(Gray):
        up, ok = True, True

        def __init__(self, user, password, timeout=None):
            super().__init__()

        def reachable(self):
            return self.up

        def _call(self, method, path, body=None):
            if not self.ok:
                raise GraywolfError("login: HTTP Error 401")
            return super()._call(method, path, body)

    assert tnc.state(8031, Client) == ("unconfigured", None)
    (data / "aprs").mkdir()
    (data / "aprs" / "graywolf.json").write_text(json.dumps({"username": "op", "password": "pw"}))
    assert tnc.state(8031, Client) == ("ok", 1)
    Client.ok = False
    assert tnc.state(8031, Client) == ("rejected", None)
    Client.up = False
    assert tnc.state(8031, Client) == ("unreachable", None)


def test_a_refusal_is_said_and_nothing_half_made_is_recorded_as_whole(data):
    g = Gray()
    g.fail = ("POST", "/kiss")
    with pytest.raises(GraywolfError):
        tnc.ensure(g, 8031)
    assert tnc.recorded() == {"channel": 1}                     # the channel is ours; the next try adds the interface
    g.fail = None
    assert tnc.ensure(g, 8031) == 1 and len(g.channels) == 1 and tnc.recorded() == {"channel": 1, "interface": 1}


def test_nothing_to_switch_off_before_anything_was_made(data):
    assert tnc.disable(Gray()) is False


# -- an RT-950 on its USB cable: the link the ax25 plugin runs ------------------------------

def test_a_cable_radio_runs_with_the_link_and_not_with_the_kernels_port(conn):
    cable = devices.seen(conn, "usb-serial", "3-2")
    devices.set_params(conn, cable, {"tnc": "ferrite"})
    devices.assign(conn, cable, "kiss", ["winlink", "aprs-kiss"])
    installed = {"aprs", "aprs.kiss", "ax25", "winlink", "traffic"}
    docs = {d["id"]: d for d in services.picture(conn, {cable: True}, installed, {})}
    assert docs["aprs-kiss"]["units"] == ["oasis-aprs-kiss", "oasis-serkiss"] and docs["aprs-kiss"]["chain"] is None
    assert docs["aprs-kiss"]["links"] == {"plugin": "ax25", "units": ["oasis-serkiss"]}
    assert "oasis-serkiss-attach" in docs["winlink"]["units"] and docs["winlink"]["links"] is None
    ht = devices.seen(conn, "bt-kiss", MAC, model="th-d75")
    devices.assign(conn, ht, "kiss", "aprs-kiss")
    docs = {d["id"]: d for d in services.picture(conn, {ht: True}, installed, {})}
    assert docs["aprs-kiss"]["units"] == ["oasis-aprs-kiss"] and docs["aprs-kiss"]["links"] is None


def test_winlink_and_aprs_on_one_cable_stay_two_rows_in_setup():
    assert hardware.cotenants()["winlink"] == {"winlink-gw"} and not hardware.cotenants()["aprs-kiss"]


def test_the_helper_of_a_cable_names_the_links_socket_and_records_the_device(tmp_path, capsys):
    h, env, dev = helper(), tmp_path / "oasis-aprs-kiss", tmp_path / "run" / "ser.device"
    args = ["--device", "usb-serial-3-2", "--identity", "3-2", "--port", "kiss", "--params", "{}", "--station", "{}"]
    assert h.main([*args, "--print"], env=str(env), device=str(dev)) == 0
    assert set(json.loads(capsys.readouterr().out)["files"]) == {str(env), str(dev)} and not env.exists()
    assert h.main(args, env=str(env), device=str(dev)) == 0
    assert "LINK=/run/oasis-serkiss/aprs\nPORT=8031\n" in env.read_text() and "MAC=" not in env.read_text()
    assert json.loads(dev.read_text()) == {"device": "usb-serial-3-2", "identity": "3-2"}
    assert h.main(["--device", "x", "--identity", "3-2/../x"], env=str(env), device=str(dev)) == 2


def test_a_cables_link_is_dialled_again_when_it_restarts_and_stops_at_once():
    import tempfile
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:          # a Unix socket's path is short
        path = f"{folder}/aprs"
        srv, (wake, wake_w), out = kiss.listener(0), socket.socketpair(), []
        t = threading.Thread(target=lambda: out.append(kiss.cable(path, srv, wake, redial_s=0.05)), daemon=True)
        t.start()                                                    # nothing there yet
        for n in range(2):                                           # the link, then the link restarted
            gw = socket.create_connection(srv.getsockname(), timeout=5)      # GrayWolf dials again too
            gw.settimeout(5)
            Path(path).unlink(missing_ok=True)
            link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            link.bind(path)
            link.listen(1)
            link.settimeout(5)
            far, _ = link.accept()
            far.settimeout(5)
            far.sendall(b"heard%d" % n)
            assert gw.recv(64) == b"heard%d" % n
            gw.sendall(b"send")
            assert far.recv(64) == b"send"
            far.close()
            link.close()
            assert gw.recv(64) == b""
            gw.close()
        wake_w.send(b"x")
        t.join(5)
        assert out == ["stopped"]
        for s in (srv, wake, wake_w):
            s.close()
