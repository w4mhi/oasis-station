"""The KISS radio on a USB serial cable: its setting, the one wire it shares
with CAT, the link that outlives the cable, and what passes from the radio."""
import json
import os
import time
import tty

import pytest

from oasis.common import db, devices, features, hardware, services, usbaudio
from oasis.plugins.ax25 import install, serkiss
from oasis.plugins.winlink import config

CABLE = "usb-serial-3-2"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "state.db"))
    devices.seen(c, "usb-serial", "3-2")
    yield c
    c.close()


def call(text, ssid=0, last=False):
    return bytes(ord(ch) << 1 for ch in text.ljust(6)) + bytes([0x60 | ssid << 1 | last])


def frame(info=b"hello", dst="N0CALL", src="N0CALL"):
    body = call(dst) + call(src, 10, last=True) + b"\x00\xf0" + info
    return b"\xc0\x00" + body.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc") + b"\xc0"


# -- the setting and the wire ------------------------------------------------------------

def test_the_kiss_end_needs_the_setting_and_goes_with_it(conn):
    with pytest.raises(devices.DeviceError) as err:
        devices.assign(conn, CABLE, "kiss", "winlink")
    assert err.value.code == "hardware.port_needs_setting"
    devices.set_params(conn, CABLE, {"tnc": "ferrite"})
    devices.assign(conn, CABLE, "kiss", "winlink")
    assert devices.device(conn, CABLE)["names"] == ["RT-950 Pro (Ferrite)"]
    devices.set_params(conn, CABLE, {"tnc": "none"})
    assert devices.device(conn, CABLE)["assignments"] == {}


def test_cat_and_kiss_are_one_wire(conn):
    devices.set_params(conn, CABLE, {"tnc": "ferrite", "rig": 1022})
    devices.assign(conn, CABLE, "cat", "cat")
    assert devices.assign(conn, CABLE, "kiss", "winlink") == [{"device": CABLE, "port": "cat"}]
    assert devices.device(conn, CABLE)["assignments"] == {"kiss": ["winlink"]}
    assert devices.assign(conn, CABLE, "cat", "cat") == [{"device": CABLE, "port": "kiss"}]
    assert devices.device(conn, CABLE)["assignments"] == {"cat": ["cat"]}


def test_only_ports_on_one_wire_exclude_each_other():
    assert hardware.shared_ports("usb-serial", "kiss") == ["cat"] and hardware.shared_ports("usb-serial", "cat") == ["kiss"]
    assert hardware.shared_ports("digirig", "cat") == [] and hardware.shared_ports("draws-audio", "left") == []


def test_shares_names_another_port_of_the_kind():
    import copy
    for wrong in ("kiss", "nope"):
        doc = copy.deepcopy(hardware.catalogue())
        next(p for p in doc["kinds"]["usb-serial"]["ports"] if p["id"] == "kiss")["shares"] = wrong
        assert any("shares must name" in p for p in hardware.check(doc))


def test_winlink_runs_the_cables_chain_and_dials_ser_also_while_it_is_unplugged(conn):
    devices.set_params(conn, CABLE, {"tnc": "ferrite"})
    devices.assign(conn, CABLE, "kiss", "winlink")
    for present in (True, False):
        rows = {r["id"]: r for r in services.picture(conn, {CABLE: present}, {"winlink", "ax25"}, {})}
        assert rows["winlink"]["units"] == ["pat", "oasis-serkiss", "oasis-serkiss-attach"]
    assert config.radio_port(conn) == "ser"


# -- finding the cable ---------------------------------------------------------------------

def plug(sys_root, socket, name):
    node = sys_root / "devices" / "usb3" / socket / f"{socket}:1.0" / name
    node.mkdir(parents=True)
    at = sys_root / "class" / "tty" / name
    at.mkdir(parents=True)
    (at / "device").symlink_to(node)
    return at


def test_the_cable_is_found_by_its_socket_whatever_its_number(tmp_path):
    plug(tmp_path, "3-1", "ttyUSB0")
    was = plug(tmp_path, "3-2", "ttyUSB1")
    assert usbaudio.tty_at("3-2", str(tmp_path)) == "/dev/ttyUSB1"
    (was / "device").unlink()
    was.rmdir()
    assert usbaudio.tty_at("3-2", str(tmp_path)) is None
    plug(tmp_path, "3-2.4", "ttyUSB5")                                # behind a hub there: another socket
    assert usbaudio.tty_at("3-2", str(tmp_path)) is None and usbaudio.tty_at("", str(tmp_path)) is None


# -- what passes from the radio --------------------------------------------------------------

def test_frames_pass_whole_however_they_are_cut():
    want = frame(b"a\xc0b\xdbc") + frame(b"")
    for n in (1, 2, 7, len(want)):
        f = serkiss.Frames()
        assert b"".join(f.feed(want[i:i + n]) for i in range(0, len(want), n)) == want


def test_the_junk_of_a_transmission_never_passes():
    f, junk = serkiss.Frames(), bytes([0xff, 0xf7, 0x7f, 0xbf, 0xdb, 0x00]) * 1000
    assert f.feed(junk) == b"" and len(f.buf) <= serkiss.FRAME_MAX
    assert f.feed(frame()) == frame()                                  # the frame's own FEND ends the junk
    assert f.feed(b"\xff\x7f" + frame() + b"\xfe\xc0" + frame(b"2")) == frame() + frame(b"2")


@pytest.mark.parametrize("raw", [b"", b"\x00", b"\x00\xff\xff", b"\x06\x01", b"\x10" + frame()[2:-1],
                                 frame()[1:-1] + b"\xdb", b"\x00" + call("N0CALL", last=True) + b"\x00\xf0",
                                 b"\x00" + call("N0CA!L") + call("N0CALL", last=True) + b"\x00"])
def test_what_is_not_an_ax25_frame_is_refused(raw):
    assert not serkiss.well_formed(raw)


# -- the link --------------------------------------------------------------------------------

class Cable:
    """A pty as the serial port: the link opens its far end by name."""

    def __init__(self):
        self.radio, far = os.openpty()
        tty.setraw(far)
        self.path = os.ttyname(far)
        os.close(far)
        os.set_blocking(self.radio, False)

    def heard(self):
        try:
            return os.read(self.radio, 4096)
        except (BlockingIOError, OSError):
            return b""


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(serkiss, "SPEED", serkiss.termios.B9600)       # macOS ptys take no more
    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(slave, False)
    at, said = {"path": None}, []
    link = serkiss.Link(master, lambda: at["path"], said.append, look_s=0.02)
    yield link, slave, at, said
    for fd in (master, slave, *([link.port] if link.port is not None else [])):
        os.close(fd)


def turn(link, seconds=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        link.step(0.01)


def test_the_link_outlives_the_cable_and_never_sends_what_waited(rig):
    link, kernel, at, said = rig
    first = Cable()
    at["path"] = first.path
    turn(link)
    assert said == [True]
    os.write(kernel, frame(b"out"))
    turn(link)
    assert first.heard() == frame(b"out")
    os.write(first.radio, b"\xff\xff" + frame(b"in"))
    turn(link)
    assert os.read(kernel, 4096) == frame(b"in")

    at["path"] = None
    os.close(first.radio)                                              # the cable drops off USB
    turn(link)
    assert said == [True, False] and link.port is None
    os.write(kernel, frame(b"stale"))
    turn(link)

    second = Cable()                                                   # back, under another name
    at["path"] = second.path
    turn(link)
    assert said == [True, False, True] and second.heard() == b""
    os.write(kernel, frame(b"new"))
    turn(link)
    assert second.heard() == frame(b"new")
    os.close(second.radio)


def test_the_link_waits_for_a_cable_that_was_never_there(rig):
    link, kernel, at, said = rig
    at["path"] = "/dev/nope"
    turn(link)
    assert said == [False] and link.port is None


def test_the_link_reads_the_socket_the_helper_recorded(tmp_path):
    (tmp_path / "ser.device").write_text(json.dumps({"device": CABLE, "identity": "3-2"}))
    assert serkiss.socket_of(str(tmp_path / "ser.device")) == "3-2"


def test_the_units_never_restart_and_attach_follows_the_link():
    link, attach = install.serkiss_unit("op", "/home/op", "/r"), install.serattach_unit()
    assert "User=op" in link and "oasis.plugins.ax25.serkiss" in link and "RuntimeDirectory=oasis-serkiss" in link
    assert "BindsTo=oasis-serkiss.service" in attach and "kissattach /run/oasis-serkiss/kiss ser" in attach
    assert "kissparms -c 1 -p ser" in attach
    for text in (link, attach):
        assert "Restart=" not in text and "[Install]" not in text


def test_syslog_takes_the_links_line():
    # .46, 2026-12-23: an undeclared topic is dropped by oasis-state without a word.
    assert serkiss.TOPIC in features.provided()["logged"]
