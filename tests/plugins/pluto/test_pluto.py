"""The Pluto: its installer against a scripted NetworkManager, its network probe
against a real socket, and how one radio reached two ways becomes one sighting."""
import json
import socket
import subprocess
import threading
from pathlib import Path

import pytest

from oasis.common import features
from oasis.hardware import match
from oasis.plugins.pluto import detect as network
from oasis.hardware.scan import UsbDevice
from oasis.plugins.pluto import install as pluto


class ScriptedNM(features.Context):
    """A Context whose commands answer from a script: {argv tuple prefix: stdout}."""

    def __init__(self, script, tmp_path):
        super().__init__(lambda line: None, {}, dry_run=False)
        self.script, self.calls, self.tmp = script, [], tmp_path

    def run(self, *argv, input=None, check=True, timeout=120, env=None):
        self.calls.append(argv)
        out = next((v for k, v in self.script.items() if argv[:len(k)] == k), "")
        return subprocess.CompletedProcess(argv, 0, out, "")

    def remove_file(self, path):
        Path(path).unlink(missing_ok=True)


AS_SET = "eth0\nyes\n10\nauto\n4\n2147483647\nyes\nlink-local\n"     # what .46 printed


@pytest.fixture
def nm(tmp_path, monkeypatch):
    monkeypatch.setattr(pluto, "OLD_STATE", tmp_path / "pluto.json")

    def make(script):
        return ScriptedNM(script, tmp_path)
    return make


def test_install_adds_its_own_profile_and_leaves_the_os_profile_alone(nm):
    ctx = nm({("nmcli", "-t", "-f", "UUID,NAME"): "75a1:netplan-eth0\n91db:oasis-eth0\n02a6:oasis-eth0\n",
              ("nmcli", "-g"): AS_SET})
    assert pluto._profile(ctx) is True
    # Any oasis-eth0 already there is replaced, never doubled (.46 had four).
    assert ("nmcli", "connection", "delete", "uuid", "91db") in ctx.calls
    assert ("nmcli", "connection", "delete", "uuid", "02a6") in ctx.calls
    add = next(c for c in ctx.calls if c[:3] == ("nmcli", "connection", "add"))
    assert add[:9] == ("nmcli", "connection", "add", "type", "ethernet", "ifname", "eth0", "con-name", "oasis-eth0")
    settings = dict(zip(add[9::2], add[10::2]))
    assert settings == {"connection.autoconnect": "yes", "connection.autoconnect-priority": "10",
                        "ipv4.method": "auto", "ipv4.link-local": "fallback", "ipv4.dhcp-timeout": "infinity",
                        "ipv4.may-fail": "yes", "ipv6.method": "link-local"}
    assert not any(c[:3] == ("nmcli", "connection", "modify") for c in ctx.calls)


def test_a_profile_not_as_set_is_a_failed_step(nm):
    lines = AS_SET.replace("2147483647", "15")
    ctx = nm({("nmcli", "-g"): lines})
    assert pluto._profile(ctx) is False
    assert ctx.steps[-1]["error"] == "not as set: ipv4.dhcp-timeout"


def test_install_undoes_the_first_versions_change_by_names(nm, tmp_path):
    (tmp_path / "pluto.json").write_text(json.dumps({
        "connection": "netplan-eth0", "created": False, "interface": "eth0",
        "previous": {"connection.interface-name": "", "ipv4.link-local": "0", "ipv4.dhcp-timeout": "0"}}))
    ctx = nm({})
    pluto._undo_first_version(ctx)
    assert ("nmcli", "connection", "modify", "netplan-eth0", "connection.interface-name", "",
            "ipv4.link-local", "default", "ipv4.dhcp-timeout", "0") in ctx.calls
    assert not (tmp_path / "pluto.json").exists()


def test_remove_deletes_every_oasis_eth0(nm):
    ctx = nm({("nmcli", "-t", "-f", "UUID,NAME"): "75a1:netplan-eth0\n91db:oasis-eth0\n"})
    pluto.remove(ctx)
    assert [c for c in ctx.calls if c[:3] == ("nmcli", "connection", "delete")] == [
        ("nmcli", "connection", "delete", "uuid", "91db")]


# -- the probe -------------------------------------------------------------------

@pytest.fixture
def iiod():
    """A one-shot server that answers VERSION like a Pluto+ (iiod 0.21)."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        with conn:
            if conn.recv(64).startswith(b"VERSION"):
                conn.sendall(b"0.21.v0.21\n")
    threading.Thread(target=serve, daemon=True).start()
    yield srv.getsockname()[1]
    srv.close()


def test_a_radio_that_answers_is_present(iiod):
    assert network.probe("127.0.0.1", iiod, link=lambda ip: "ethernet") == (
        True, {"address": "127.0.0.1", "iiod": "0.21.v0.21", "links": ["ethernet"]})


def test_each_address_that_answers_names_its_link(monkeypatch):
    # A Pluto on both cables: pluto.local resolves to its link-local Ethernet
    # address and to its USB adapter's.
    monkeypatch.setattr(network.socket, "getaddrinfo", lambda *a: [
        (2, 1, 6, "", ("169.254.2.35", 30431)), (2, 1, 6, "", ("192.168.2.1", 30431))])
    local = {"169.254.2.35": "169.254.126.227", "192.168.2.1": "192.168.2.10"}
    ifaces = {"169.254.126.227": "eth0", "192.168.2.10": "eth1"}
    answer, info = network.probe(
        "pluto.local", 30431,
        ask=lambda a, p, t: (True, local[a], "0.21.v0.21"),
        link=lambda ip: network.link_of(ip, ifaces, on_usb=lambda i: i == "eth1"))
    assert answer is True and info["links"] == ["ethernet", "usb"]
    # Only the USB adapter answers: the Pluto is on USB alone, not on Ethernet.
    answer, info = network.probe(
        "pluto.local", 30431,
        ask=lambda a, p, t: (True, local[a], "v") if a == "192.168.2.1" else (False, None, None),
        link=lambda ip: network.link_of(ip, ifaces, on_usb=lambda i: i == "eth1"))
    assert info["links"] == ["usb"] and info["address"] == "192.168.2.1"


def test_a_refused_port_or_unknown_name_is_absent():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert network.probe("127.0.0.1", port)[0] is False
    assert network.probe("no-such-pluto.invalid", 30431)[0] is False


def test_link_changes_are_read_from_netlink_messages():
    def msg(kind):
        return (16).to_bytes(4, "little") + kind.to_bytes(2, "little") + bytes(10)
    assert network.link_events(msg(network.RTM_NEWLINK))
    assert network.link_events(msg(24) + msg(network.RTM_DELLINK))
    assert not network.link_events(msg(24))          # a route, not a link


def test_the_watcher_reports_changes_and_keeps_its_answer_on_unknown():
    answers = iter([(True, {"address": "169.254.2.35"}), (None, {}), (False, {})])
    clock = [100.0]
    w = network.Watcher({"pluto": {"detect": {"network": {"host": "pluto.local", "port": 30431}}}},
                        probe_fn=lambda h, p: next(answers), clock=lambda: clock[0])
    assert w.probe_all() is True
    assert w.sightings() == [("pluto", None, {"address": "169.254.2.35", "uri": "ip:pluto.local"})]
    assert w.next_at == 100.0 + network.WATCHDOG_S
    assert w.probe_all() is False                     # timed out: still present
    assert w.sightings()
    assert w.probe_all() is True and w.sightings() == []     # refused: absent


def test_after_a_link_change_it_asks_every_5_s_for_90_s_then_backs_off():
    # .46, 2026-10-18: a Pluto replugged after a power cut had its link at once and
    # its IIO server ~70 s later; with the backoff already at 60 s it showed late.
    clock = [100.0]
    w = network.Watcher({"pluto": {"detect": {"network": {"host": "pluto.local", "port": 30431}}}},
                        probe_fn=lambda h, p: (False, {}), clock=lambda: clock[0])
    w.targets[0].failures = 9                         # long absent: the ladder is at its top
    w.next_at = 160.0                                 # its next probe a minute out
    w.link_changed()
    assert w.next_at == 100.0 + network.AFTER_LINK_S
    for t in (102.0, 107.0, 185.0):
        clock[0] = t
        w.probe_all()
        assert w.next_at == t + network.QUICK_EVERY_S
    clock[0] = 191.0                                  # 90 s are over: the normal pace
    w.probe_all()
    assert w.next_at == 191.0 + network.RETRY_S[-1]


# -- one radio, two ways in ------------------------------------------------------

PLUTO_USB = UsbDevice(port="3-1", vid="0456", pid="b673", nets=["eth1"], ttys=["/dev/ttyACM0"])


def test_a_pluto_on_usb_alone():
    s, d = match.match([PLUTO_USB], [])
    assert d == [] and len(s) == 1
    assert (s[0].kind, s[0].identity) == ("pluto", None)
    assert s[0].info["links"] == ["usb"] and s[0].info["net"] == "eth1" and s[0].info["uri"] == "ip:pluto.local"


def test_the_same_pluto_on_usb_and_ethernet_is_one_device():
    s, d = match.match([PLUTO_USB], [], extra=[
        ("pluto", None, {"address": "169.254.2.35", "uri": "ip:pluto.local", "links": ["ethernet"]}, "network")])
    assert d == [] and len(s) == 1
    assert s[0].info["links"] == ["ethernet", "usb"]


def test_two_plutos_on_usb_are_a_duplicate():
    second = UsbDevice(port="3-2", vid="0456", pid="b673")
    s, d = match.match([PLUTO_USB, second], [])
    assert s == [] and [(x.kind, x.ports) for x in d] == [("pluto", ["3-1", "3-2"])]
