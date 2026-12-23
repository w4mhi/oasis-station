"""rtl-sdr-rename: the dongle chosen by its USB socket, its twins off the bus
for the write, the serial read back from the EEPROM."""
import importlib.machinery
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from oasis.common import hardware

HELPER = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "rtl_sdr" / "rtl-sdr-rename"


def load():
    loader = importlib.machinery.SourceFileLoader("rtl_sdr_rename", str(HELPER))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


R = load()


def bus(tmp_path, dongles):
    for port, serial in dongles:
        d = tmp_path / port
        d.mkdir()
        (d / "idVendor").write_text("0bda\n")
        (d / "idProduct").write_text("2838\n")
        (d / "serial").write_text(serial + "\n")
        (d / "authorized").write_text("1")
    (tmp_path / "1-1").mkdir()                      # a hub: not an RTL-SDR
    (tmp_path / "1-1" / "idVendor").write_text("2109\n")
    (tmp_path / "1-1" / "idProduct").write_text("3431\n")
    return str(tmp_path)


class Eeprom:
    """rtl_eeprom: answers the write, then the read-back."""

    def __init__(self, written=None, write_rc=0, said=""):
        self.calls, self.written, self.write_rc, self.said = [], written, write_rc, said

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw.get("input")))
        if "-s" in argv:
            return SimpleNamespace(returncode=self.write_rc, stdout=self.said, stderr="")
        return SimpleNamespace(returncode=0, stdout=f"Serial number:\t\t{self.written}\n", stderr="")


def test_the_ids_are_the_catalogues():
    assert R.IDS == {tuple(p) for p in hardware.kinds()["rtl-sdr"]["detect"]["usb"]}


def test_the_dongles_are_listed_by_socket(tmp_path):
    root = bus(tmp_path, [("1-1.2", "00000001"), ("1-1.3", "00000042")])
    assert R.rtl_ports(root) == [{"port": "1-1.2", "serial": "00000001"}, {"port": "1-1.3", "serial": "00000042"}]


def test_a_twin_is_off_the_bus_for_the_write_and_back_after(tmp_path):
    root = bus(tmp_path, [("1-1.2", "00000001"), ("1-1.3", "00000001"), ("1-1.4", "00000042")])
    seen = {}
    eeprom = Eeprom(written="ADSB1090")

    def devices():
        seen["twin"] = (tmp_path / "1-1.3" / "authorized").read_text()
        return [(0, "00000001"), (1, "00000042")]          # the twin is gone from librtlsdr's list
    ok, out = R.rename("1-1.2", "ADSB1090", root=root, run=eeprom, devices=devices, settle=lambda s: None)
    assert ok and out == {"port": "1-1.2", "old": "00000001", "new": "ADSB1090"}
    assert seen["twin"] == "0" and (tmp_path / "1-1.3" / "authorized").read_text() == "1"
    assert eeprom.calls[0] == (["rtl_eeprom", "-d", "0", "-s", "ADSB1090"], "y\n")


def test_what_it_refuses(tmp_path):
    root = bus(tmp_path, [("1-1.2", "00000001"), ("1-1.4", "00000042")])
    go = lambda port, new, **kw: R.rename(port, new, root=root, run=Eeprom(written=new), settle=lambda s: None,
                                          devices=lambda: [(0, "00000001"), (1, "00000042")], **kw)
    assert go("1-1.2", "a b") == (False, "bad_args")
    assert go("1-1.2", "x" * 17) == (False, "bad_args")
    assert go("1-1", "NEW1") == (False, "not_rtl")                  # the hub
    assert go("1-1.2", "00000001") == (False, "same")
    assert go("1-1.2", "00000042") == (False, "taken")
    assert R.rename("1-1.2", "NEW1", root=root, run=Eeprom(write_rc=1, said="usb_claim_interface error -6"),
                    devices=lambda: [(0, "00000001")], settle=lambda s: None) == (False, "busy")
    assert R.rename("1-1.2", "NEW1", root=root, run=Eeprom(written="00000001"),
                    devices=lambda: [(0, "00000001")], settle=lambda s: None) == (False, "not_verified")
