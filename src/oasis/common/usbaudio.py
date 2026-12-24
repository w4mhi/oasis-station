"""A radio's sound card by its place: the card on the same USB hub as the
radio's serial port (the IC-705's PCM2901 beside its CAT port, a DigiRig's CM108
beside its CP2102N), never by its name: a CM108 is "Device" on every DigiRig.

And the stable name of such a port, /dev/oasis-<serial>-<port>, as the cat
plugin's udev rule writes it. A radio interface that is only a sound card (a
DigiRig Lite: no serial, no tty) is found by its own USB socket, its card and its
PTT's HID node alike."""
import os
import re
from pathlib import Path


def udev_serial(serial):
    """The serial as udev writes it in ID_SERIAL_SHORT: whitespace runs to one
    "_", any other character outside udev's set to "_"."""
    s = re.sub(r"\s+", "_", serial.strip())
    return re.sub(r"[^0-9A-Za-z#+\-.:=@_]", "_", s)


def port_tty(serial, port):
    return f"/dev/oasis-{udev_serial(serial)}-{port}"


def card_beside(tty, sys_root="/sys"):
    """The ALSA card index of the sound card on the same USB hub as the tty, or None."""
    try:
        iface = Path(os.path.realpath(Path(sys_root) / "class" / "tty" / Path(os.path.realpath(tty)).name / "device"))
    except OSError:
        return None
    # Up to the USB device itself: a CDC port's tty sits on its interface (3-1.2:1.0),
    # a USB serial chip's one level lower (3-1.2:1.0/ttyUSB0, a DigiRig).
    device = iface.parent
    while ":" in device.name and device.parent != device:
        device = device.parent                  # 3-1.2, the radio's own USB device
    hub = device.parent                         # 3-1, the radio's hub
    for card in sorted((Path(sys_root) / "class" / "sound").glob("card*")):
        try:
            path = Path(os.path.realpath(card / "device"))
        except OSError:
            continue
        if path.parent.parent == hub and path.parent != device:
            return int(card.name[4:])
    return None


def _at(port, node):
    """True when a /sys path is one of this USB device's interfaces (3-1: 3-1:1.0, 3-1:1.3),
    never a device behind it on a hub (3-1.2:1.0)."""
    return any(part.startswith(port + ":") for part in Path(node).parts)


def card_at(port, sys_root="/sys"):
    """The ALSA card index of the sound card on this USB socket, or None."""
    for card in sorted((Path(sys_root) / "class" / "sound").glob("card*")):
        try:
            if port and _at(port, os.path.realpath(card / "device")):
                return int(card.name[4:])
        except (OSError, ValueError):
            continue
    return None


def tty_at(port, sys_root="/sys"):
    """The /dev/tty* of the serial port on this USB socket, or None: ttyUSBn's
    number changes when a cable drops while its port is open."""
    for node in sorted((Path(sys_root) / "class" / "tty").glob("tty[UA]*")):
        try:
            if port and _at(port, os.path.realpath(node / "device")):
                return f"/dev/{node.name}"
        except OSError:
            continue
    return None


def hidraw_at(port, sys_root="/sys"):
    """The /dev/hidrawN of the HID interface on this USB socket (a CM108's GPIO), or None."""
    for node in sorted((Path(sys_root) / "class" / "hidraw").glob("hidraw*")):
        try:
            if port and _at(port, os.path.realpath(node / "device")):
                return f"/dev/{node.name}"
        except OSError:
            continue
    return None
