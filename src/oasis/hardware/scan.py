"""What the kernel shows in /sys: USB devices and sound cards. Read-only, no
root, no subprocesses. Every function takes the sysfs root, so tests run
against a fake tree.

A USB device is named by its socket path, as the kernel names it: "1-1.3" is
port 3 of the hub on port 1 of bus 1. Its parent is the name without the last
".N" ("1-1"); a device on a root port ("1-1") hangs off the root hub "usb1".
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

DEVICE_NAME = re.compile(r"^\d+-\d+(\.\d+)*$")


class CannotLook(OSError):
    """sysfs could not be read: the answer is unknown, never absent."""


@dataclass
class UsbDevice:
    port: str
    vid: str
    pid: str
    serial: str = ""
    ttys: list = field(default_factory=list)
    nets: list = field(default_factory=list)

    @property
    def parent(self):
        if "." in self.port:
            return self.port.rsplit(".", 1)[0]
        return "usb" + self.port.split("-", 1)[0]


@dataclass
class SoundCard:
    index: int
    id: str
    usb_port: str = ""


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _listdir(path):
    try:
        return os.listdir(path)
    except OSError:
        return []


def usb_devices(sys_root="/sys"):
    base = Path(sys_root) / "bus" / "usb" / "devices"
    try:
        names = sorted(os.listdir(base))
    except OSError as exc:
        raise CannotLook(f"cannot read {base}: {exc}") from exc
    found = []
    for name in names:
        if not DEVICE_NAME.match(name):
            continue        # root hubs (usb1) and interfaces (1-1.3:1.0)
        d = base / name
        vid, pid = _read(d / "idVendor").lower(), _read(d / "idProduct").lower()
        if not vid or not pid:
            continue
        ttys, nets = [], []
        for iface in (n for n in names if n.startswith(name + ":")):
            nets += sorted(_listdir(base / iface / "net"))
            # A USB serial chip shows its tty directly (ttyUSB0); a CDC-ACM
            # device under tty/ (tty/ttyACM0).
            for entry in sorted(_listdir(base / iface)) + sorted(_listdir(base / iface / "tty")):
                if entry.startswith("tty") and entry != "tty":
                    ttys.append(f"/dev/{entry}")
        found.append(UsbDevice(port=name, vid=vid, pid=pid, serial=_read(d / "serial"), ttys=ttys, nets=nets))
    return found


def sound_cards(sys_root="/sys"):
    base = Path(sys_root) / "class" / "sound"
    try:
        names = os.listdir(base)
    except OSError as exc:
        raise CannotLook(f"cannot read {base}: {exc}") from exc
    cards = []
    for name in names:
        m = re.fullmatch(r"card(\d+)", name)
        if not m:
            continue
        # A USB card's device link ends in its interface (1-1.2:1.0): the part
        # before the colon is its socket.
        port = ""
        iface = Path(os.path.realpath(base / name / "device")).name
        if ":" in iface and DEVICE_NAME.match(iface.split(":", 1)[0]):
            port = iface.split(":", 1)[0]
        cards.append(SoundCard(index=int(m.group(1)), id=_read(base / name / "id"), usb_port=port))
    return sorted(cards, key=lambda c: c.index)


def hat(dt_root="/proc/device-tree"):
    """The fitted HAT's ID EEPROM ({"vendor", "product", "product_id"}), or None.

    A HAT identifies itself before any overlay is loaded: a DRAWS reads "NW
    Digital Radio" / "Digital Radio Amateur Work Station" with its sound card
    still off, so the board is recognised before its plugin brings it up."""
    base = Path(dt_root) / "hat"
    out = {}
    for field in ("vendor", "product", "product_id"):
        try:
            out[field] = (base / field).read_bytes().rstrip(b"\0").decode("utf-8", "replace").strip()
        except OSError:
            pass
    return out if out.get("product") else None
