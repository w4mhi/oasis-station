"""A HAT's TNC config: direwolf on the board's sound card, generated from data/
before each start (the unit's ExecStartPre, as the operator): the station's
callsign, and the PTT (and carrier LED) lines found on this Pi.

  draws-audio  one direwolf for both DRAWS ports (a second one on the card dies
               "device busy"), channel 0 the left mDin6, channel 1 the right,
               each on its own KISS port (8001 + channel)
  dra-pi       the DRA-Pi's one mono port, KISS 8011; DCD lights its green
               carrier LED while direwolf hears a carrier (the board has no
               carrier input)

    python3 -m oasis.plugins.ax25.tnc [draws-audio|dra-pi]     # what the unit runs

Old oasis's, kept: a KISS port per channel (one shared port needs userspace
mkiss to split it, which corrupted Winlink sessions); MAXV22 0 (RMS gateways
mishandle AX.25 2.2's XID teardown and left direwolf keyed ~30 s after a
session). Debian's direwolf has no libgpiod: PTT is sysfs, whose numbers are
the 40-pin bank's base plus the BCM pin (Pi 5: pinctrl-rp1 at 569, so BCM 12
is 581). Stdlib only.
"""
import glob
import os
import sqlite3
import sys
from pathlib import Path

from oasis.common import db, hardware, paths, station

KIND = "draws-audio"
# Each HAT's sound card (its plugin's shared capture, and the card's playback),
# channels, first KISS port and config file.
TNCS = {
    "draws-audio": {"adevice": "draws_shared_in plughw:draws,0", "channels": 2, "kiss": 8001, "conf": "oasis-draws.conf",
                    "unit": "oasis-tnc-draws"},
    "dra-pi": {"adevice": "drapi_shared_in plughw:audioinjectorpi,0", "channels": 1, "kiss": 8011, "conf": "oasis-drapi.conf",
               "unit": "oasis-tnc-drapi"},
}
KISS_BASE = TNCS[KIND]["kiss"]
GPIO_DIR = "/sys/class/gpio"


def conf_path(home=None, kind=KIND):
    return Path(home or Path.home()) / ".config" / "direwolf" / TNCS[kind]["conf"]


def header_base(gpio_dir=GPIO_DIR):
    """The sysfs base of the 40-pin bank: the widest chip that is the SoC's pin
    controller (rp1 on a Pi 5, bcm/pinctrl before), never an expander. None
    when there is none: then nothing is keyed, rather than a guessed line."""
    best = None
    for chip in sorted(glob.glob(os.path.join(gpio_dir, "gpiochip*"))):
        try:
            base = int(Path(chip, "base").read_text().strip())
            n = int(Path(chip, "ngpio").read_text().strip())
            label = Path(chip, "label").read_text().strip().lower()
        except (OSError, ValueError):
            continue
        if any(w in label for w in ("rp1", "bcm", "pinctrl")) and 40 <= n <= 80 and (best is None or n > best[1]):
            best = (base, n)
    return None if best is None else best[0]


def _pin(value):
    return None if value is None else int(str(value).removeprefix("gpio"))


def ports(kind=KIND):
    """[(channel, PTT BCM pin, DCD BCM pin or None)] of a HAT's ports, from the catalogue ("gpio12")."""
    return [(p.get("channel", 0), _pin(p["ptt"]), _pin(p.get("dcd"))) for p in hardware.kinds()[kind]["ports"]]


def build(callsign, base, kind=KIND):
    if base is None:
        raise ValueError("the 40-pin GPIO bank was not found: no PTT line to key")
    tnc = TNCS[kind]
    call = (callsign or "N0CALL").strip().upper()
    chans = "".join(f"\nCHANNEL {ch}\nMYCALL {call}\nMODEM 1200\nPTT GPIO {base + ptt}\n"
                    + (f"DCD GPIO {base + dcd}\n" if dcd is not None else "") for ch, ptt, dcd in ports(kind))
    kiss = "\n".join(f"KISSPORT {tnc['kiss'] + ch} {ch}" for ch, _, _ in ports(kind))
    if tnc["kiss"] != 8001:
        # direwolf opens its default 8001 beside ours unless told not to (.65, 1.7).
        kiss = "KISSPORT 0\n" + kiss
    return (f"# Written by OASIS (plugins/ax25/tnc.py) before each start of {tnc['unit']}; edits are lost.\n"
            f"ADEVICE {tnc['adevice']}\nARATE 48000\nACHANNELS {tnc['channels']}\n{chans}\n{kiss}\n"
            "AGWPORT 0\n"                         # KISS only: nothing else reaches the radio
            "MAXV22 0\n")


def callsign(conn=None):
    values = station.defaults()
    try:
        if conn is None and paths.state_db_path().exists():
            conn = db.connect_readonly()
        if conn is not None:
            values = db.station_settings(conn)
    except (sqlite3.Error, OSError, ValueError):
        pass
    return str(values.get("callsign") or "").strip().upper()


def main(home=None, gpio_dir=GPIO_DIR, kind=KIND):
    try:
        text = build(callsign(), header_base(gpio_dir), kind)
    except ValueError as exc:
        print(f"{TNCS[kind]['unit']}: {exc}", file=sys.stderr)
        return 1
    path = conf_path(home, kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(kind=sys.argv[1] if len(sys.argv) > 1 else KIND))
