"""The stable names of a CAT radio's ports: /dev/oasis-<serial>-<port>, or
/dev/oasis-usb-<socket>-cat for a kind keyed by its USB socket (a plain cable).

Never ttyACMn: the gps plugin keeps a clock source per ttyACM name, and the
numbers follow plug order."""
import re

from oasis.common import hardware
from oasis.common.usbaudio import port_tty as tty, udev_serial  # noqa: F401  (one copy, in core)


def socket_tty(socket):
    return f"/dev/oasis-usb-{socket}-cat"


def cat_tty(dev):
    """The CAT port of a device ({kind, identity})."""
    if hardware.kinds().get(dev.get("kind"), {}).get("identity") == "usb.port":
        return socket_tty(dev.get("identity") or "")
    return tty(dev.get("identity") or "", "cat")

# A radio's GPS port also gets this one name, the one gpsd opens: chrony's source
# for it (the gps plugin) is named after it. One radio GPS per station.
GPS_PORT = "gps"
GPS_LINK = "/dev/oasis-cat-gps"
GPSD_UNIT = r"gpsdctl@oasis\x2dcat\x2dgps.service"     # systemd-escape: a bare "-" in %I is a "/"





def card_id(kind):
    """The ALSA name the plugin's udev rule gives a radio's sound card ("IC705"):
    every PCM2901 calls itself CODEC."""
    return re.sub(r"[^0-9A-Za-z]", "", kind).upper()[:15]


def shared_pcm(kind):
    """Its shared capture (dsnoop), so LISTEN and Direwolf hear at once."""
    return f"{card_id(kind).lower()}_shared_in"


# The shared capture of a radio sound card known only by its index (a DigiRig's
# CM108): a pcm that takes the card's number, "oasis_cat_shared:3" (install.alsa_text).
SHARED_BY_INDEX = "oasis_cat_shared"
