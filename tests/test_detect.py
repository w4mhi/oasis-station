"""The detector against fake /sys trees shaped like the bench (pi5draws): the
Digirig's hub tree, three u-blox 7 pucks with no serial, the display's touch
controller, DRAWS's sound card."""
import io
import json
import os

import pytest

from oasis.hardware import match, scan, watch


class FakeSys:
    def __init__(self, root):
        self.root = root
        (root / "bus" / "usb" / "devices").mkdir(parents=True)
        (root / "class" / "sound").mkdir(parents=True)
        (root / "devices").mkdir()

    def usb(self, port, vid, pid, serial=None, tty=None, acm=None):
        d = self.root / "bus" / "usb" / "devices" / port
        d.mkdir()
        (d / "idVendor").write_text(vid + "\n")
        (d / "idProduct").write_text(pid + "\n")
        if serial is not None:
            (d / "serial").write_text(serial + "\n")
        iface = self.root / "bus" / "usb" / "devices" / f"{port}:1.0"
        iface.mkdir()
        if tty:
            (iface / tty).mkdir()
        if acm:
            (iface / "tty" / acm).mkdir(parents=True)
        return self

    def card(self, index, card_id, usb_port=None):
        c = self.root / "class" / "sound" / f"card{index}"
        c.mkdir()
        (c / "id").write_text(card_id + "\n")
        target = self.root / "devices" / (f"{usb_port}:1.0" if usb_port else f"platform-sound{index}")
        target.mkdir(exist_ok=True)
        os.symlink(target, c / "device")
        return self

    def unplug(self, port):
        base = self.root / "bus" / "usb" / "devices"
        for p in list(base.iterdir()):
            if p.name == port or p.name.startswith(port + ":"):
                for sub in sorted(p.rglob("*"), reverse=True):
                    sub.rmdir() if sub.is_dir() else sub.unlink()
                p.rmdir()


@pytest.fixture
def fake(tmp_path):
    return FakeSys(tmp_path)


def sightings(fake):
    s, d = watch.scan_once(fake.root)
    return {x.key: x.info for x in s}, d


def bench(fake):
    fake.usb("1-1", "0484", "5750")                                    # touch controller
    fake.usb("3-1", "0424", "2412")                                    # Digirig: hub
    fake.usb("3-1.1", "0d8c", "013c").card(2, "Device", "3-1.1")       #   CM108
    fake.usb("3-1.2", "10c4", "ea60", serial="d4c1a2b3", tty="ttyUSB0")  #  CP210x
    fake.card(0, "draws")
    return fake


def test_the_bench_is_seen_as_the_catalogue_names_it(fake):
    found, dups = sightings(bench(fake))
    assert dups == []
    assert found == {
        ("digirig", "d4c1a2b3"): {"usb_port": "3-1", "tty": "/dev/ttyUSB0", "alsa_card": "Device", "alsa_index": 2},
        ("draws", None): {"alsa_card": "draws", "alsa_index": 0},
    }


def test_a_digirig_with_the_other_sound_chip_is_a_digirig(fake):
    # Seen on .46 (2026-10-18): a Digirig whose sound chip is 0d8c:0012, not 013c.
    fake.usb("3-1", "0424", "2412")
    fake.usb("3-1.1", "10c4", "ea60", serial="7e52b2aa", tty="ttyUSB0")
    fake.usb("3-1.2", "0d8c", "0012").card(3, "Device", "3-1.2")
    found, _ = sightings(fake)
    assert found == {("digirig", "7e52b2aa"): {"usb_port": "3-1", "tty": "/dev/ttyUSB0", "alsa_card": "Device", "alsa_index": 3}}


def test_a_lone_cp210x_is_a_usb_serial_port_and_a_lone_cm108_a_digirig_lite(fake):
    # A CAT cable or a radio's own USB chip (an IC-7300): a port RADIO SETUP can put any radio on.
    fake.usb("1-2", "10c4", "ea60", serial="aaaa1111", tty="ttyUSB1")
    fake.usb("1-3", "0d8c", "013c").card(1, "Device", "1-3")
    found, _ = sightings(fake)
    assert sorted(found) == [("digirig-lite", "1-3"), ("usb-serial", "1-2")]   # both named by their socket


def ic705(fake, port="3-1"):
    # As .46 shows it (2026-10-16): a hub, the radio's two CDC-ACM ports (if00 CAT, if02 GPS), a PCM2901.
    fake.usb(port, "0451", "2046")
    fake.usb(f"{port}.2", "0c26", "0036", serial="IC-705 12004094", acm="ttyACM0")
    (fake.root / "bus" / "usb" / "devices" / f"{port}.2:1.2" / "tty" / "ttyACM1").mkdir(parents=True)
    fake.usb(f"{port}.4", "08bb", "2901").card(3, "CODEC", f"{port}.4")
    return fake


def test_the_ic705_is_one_radio_by_its_serial(fake):
    found, dups = sightings(ic705(fake))
    assert dups == []
    assert found == {("ic-705", "IC-705 12004094"):
                     {"usb_port": "3-1", "tty": "/dev/ttyACM0", "alsa_card": "CODEC", "alsa_index": 3}}


def test_a_lone_pcm2901_is_not_an_ic705(fake):
    fake.usb("3-1", "08bb", "2901").card(3, "CODEC", "3-1")                # a SignaLink, say
    assert sightings(fake) == ({}, [])


def test_three_u_blox_pucks_are_three_devices_by_socket(fake):
    for i, port in enumerate(["1-2", "3-2", "3-3"]):
        fake.usb(port, "1546", "01a7", acm=f"ttyACM{i}")
    found, dups = sightings(fake)
    assert dups == []
    assert set(found) == {("gps-usb", "1-2"), ("gps-usb", "3-2"), ("gps-usb", "3-3")}
    assert found[("gps-usb", "3-2")]["tty"] == "/dev/ttyACM1"


def test_two_rtl_sdrs_on_the_factory_serial_are_a_duplicate(fake):
    fake.usb("1-2", "0bda", "2838", serial="00000001")
    fake.usb("1-3", "0bda", "2838", serial="00000001")
    fake.usb("1-4", "0bda", "2832", serial="00000003")
    found, dups = sightings(fake)
    assert set(found) == {("rtl-sdr", "00000003")}
    assert [(d.kind, d.identity, d.ports) for d in dups] == [("rtl-sdr", "00000001", ["1-2", "1-3"])]


def test_a_serial_keyed_device_with_no_serial_is_not_sighted(fake):
    fake.usb("1-2", "0bda", "2838")
    found, dups = sightings(fake)
    assert found == {} and [(d.kind, d.identity) for d in dups] == [("rtl-sdr", "")]


def test_dra_pi_by_its_card_name(fake):
    fake.card(1, "audioinjectorpi")
    found, _ = sightings(fake)
    assert set(found) == {("dra-pi", None)}


def test_events_are_a_snapshot_then_edges(fake):
    bench(fake)
    t = watch.Tracker()
    first = watch.step(t, fake.root)
    assert [e["event"] for e in first] == ["snapshot"]
    assert {(p["kind"], p["identity"]) for p in first[0]["present"]} == {("digirig", "d4c1a2b3"), ("draws", None)}
    assert watch.step(t, fake.root) == []                       # nothing changed, nothing said

    fake.usb("1-2", "0bda", "2838", serial="00000003")
    assert watch.step(t, fake.root) == [{"event": "present", "kind": "rtl-sdr", "identity": "00000003",
                                         "info": {"usb_port": "1-2"}}]
    fake.unplug("1-2")
    assert watch.step(t, fake.root) == [{"event": "absent", "kind": "rtl-sdr", "identity": "00000003"}]


def test_a_digirig_unplugged_whole_is_one_absence(fake):
    bench(fake)
    t = watch.Tracker()
    watch.step(t, fake.root)
    for port in ("3-1.1", "3-1.2", "3-1"):
        fake.unplug(port)
    assert watch.step(t, fake.root) == [{"event": "absent", "kind": "digirig", "identity": "d4c1a2b3"}]


def test_could_not_look_is_unknown_and_the_next_look_is_a_snapshot(fake, tmp_path):
    bench(fake)
    t = watch.Tracker()
    watch.step(t, fake.root)
    events = watch.step(t, tmp_path / "nowhere")
    assert [e["event"] for e in events] == ["unknown"]          # never a list of absences
    assert [e["event"] for e in watch.step(t, fake.root)] == ["snapshot"]


def test_once_prints_json_lines(fake):
    bench(fake)
    out = io.StringIO()
    watch.emit(watch.step(watch.Tracker(), fake.root), out)
    line = json.loads(out.getvalue())
    assert line["event"] == "snapshot" and "at" in line


def test_uevent_filter_takes_usb_and_sound_only():
    assert watch._relevant(b"add@/devices/x\0ACTION=add\0SUBSYSTEM=usb\0")
    assert watch._relevant(b"remove@/devices/x\0ACTION=remove\0SUBSYSTEM=sound\0")
    assert not watch._relevant(b"change@/devices/x\0ACTION=change\0SUBSYSTEM=net\0")


def test_a_hat_is_recognised_before_its_overlay_and_enabled_after(tmp_path):
    # .46: the DRAWS EEPROM reads this with the sound card still off.
    from oasis.hardware import match, scan
    dt = tmp_path / "hat"
    dt.mkdir()
    (dt / "vendor").write_bytes(b"NW Digital Radio\0")
    (dt / "product").write_bytes(b"Digital Radio Amateur Work Station\0")
    (dt / "product_id").write_bytes(b"0x0004\0")
    hat = scan.hat(tmp_path)
    assert hat == {"vendor": "NW Digital Radio", "product": "Digital Radio Amateur Work Station", "product_id": "0x0004"}
    sightings, _ = match.match([], [], hat=hat)
    draws = [s for s in sightings if s.kind == "draws"]
    assert draws and draws[0].info["enabled"] is False and "links" not in draws[0].info
    sightings, _ = match.match([], [scan.SoundCard(index=2, id="draws")], hat=hat)
    assert [s.info["enabled"] for s in sightings if s.kind == "draws"] == [True]
    assert scan.hat(tmp_path / "nothing") is None
