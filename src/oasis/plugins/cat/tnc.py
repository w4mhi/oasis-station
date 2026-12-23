"""A CAT radio's TNC config: Direwolf on the radio's own sound card, keyed
through its rigctld (PTT RIG), generated before each start of
oasis-tnc-cat@<slot> (as the operator). The radio is the one in that CAT slot
that Winlink (or the RMS gateway) is connected to in STATION: the IC-705, or a
DigiRig (its card found beside its serial chip, its RX gain and TX level set
here). A DigiRig with no radio chosen (an HT on audio cables) has no CAT:
Direwolf keys its RTS or DTR itself. PTT vox: no PTT line at all. A
DigiRig Lite is only a CM108 sound card: its card and its GPIO PTT found by its
own USB socket.

    python3 -m oasis.plugins.cat.tnc SLOT     # what the unit runs

The rules carried from the HATs' (ax25 tnc.py): a KISS port of its own and
KISSPORT 0 (else Direwolf opens 8001 too, the DRAWS's); AGWPORT 0; MAXV22 0.
Stdlib only."""
import sqlite3
import sys
from pathlib import Path

from oasis.common import db, devices, hardware, paths, station, usbaudio
from oasis.plugins.cat import audio, names, rig

KISS = 8021                      # slot 0's; slot n's is KISS + n
UNIT = "oasis-tnc-cat@{slot}"
CONF = "oasis-cat-{slot}.conf"
SERVICES = ("winlink", "winlink-gw")


def conf_path(home=None, slot=0):
    return Path(home or Path.home()) / ".config" / "direwolf" / CONF.replace("{slot}", str(slot))


def radio_device(conn, slot=0):
    """The device (a devices.device dict) of the CAT radio in this slot a radio
    service is connected to, or None. A kind whose chain is CAT's: the IC-705, a DigiRig."""
    marks = ",".join("?" * len(SERVICES))
    for kind, did in conn.execute(f"SELECT d.kind, d.id FROM assignment_service s JOIN device d ON d.id = s.device_id"
                                  f" WHERE s.service IN ({marks})", SERVICES):
        if (hardware.kinds().get(kind, {}).get("chain") or {}).get("plugin") == "cat" and (devices.slot_of(conn, did) or 0) == slot:
            return devices.device(conn, did)
    return None


def radio_kind(conn, slot=0):
    dev = radio_device(conn, slot)
    return dev["kind"] if dev else None


def own_card(dev):
    """True for an interface that is its own sound card (a DigiRig Lite: "card": "self")."""
    return (hardware.kinds()[dev["kind"]].get("audio") or {}).get("card") == "self"


def cat_less(dev):
    """True for a radio interface run with no CAT (a DigiRig, radio none; a DigiRig Lite)."""
    if own_card(dev):
        return True
    port = next((p["id"] for p in hardware.kinds()[dev["kind"]].get("ports", []) if p.get("with")), None)
    return port is not None and hardware.with_port(dev["kind"], port, dev["params"]) is None


def build(callsign, kind, slot=0, card=None, ptt=None):
    """card: the sound card's index for a radio whose card has no name of its own
    (a DigiRig's CM108 is "Device" on every DigiRig): the shared capture by number.
    ptt: (tty, "RTS" or "DTR"), or ("CM108", gpio, hidraw), for Direwolf to key
    itself; "vox": no PTT (the radio keys on the audio); else through rigctld."""
    call = (callsign or "N0CALL").strip().upper()
    adevice = (f"{names.shared_pcm(kind)} plughw:{names.card_id(kind)},0" if card is None
               else f"{names.SHARED_BY_INDEX}:{card} plughw:{card},0")
    return (f"# Written by OASIS (plugins/cat/tnc.py) before each start of {UNIT.replace('{slot}', str(slot))}; "
            "edits are lost.\n"
            f"ADEVICE {adevice}\nARATE 48000\nACHANNELS 1\n\n"
            f"CHANNEL 0\nMYCALL {call}\nMODEM 1200\n"
            + ("\n" if ptt == "vox" else f"PTT {' '.join(str(x) for x in ptt)}\n\n" if ptt
               else f"PTT RIG 2 127.0.0.1:{rig.port(slot)}\n\n") +
            f"KISSPORT 0\nKISSPORT {KISS + slot} 0\nAGWPORT 0\nMAXV22 0\n")


def main(argv=None, home=None):
    argv = sys.argv[1:] if argv is None else argv
    slot = int(argv[0]) if argv and argv[0].isdigit() else 0
    unit = UNIT.replace("{slot}", str(slot))
    try:
        conn = db.connect_readonly() if paths.state_db_path().exists() else None
        dev = radio_device(conn, slot) if conn is not None else None
        values = db.station_settings(conn) if conn is not None else station.defaults()
    except (sqlite3.Error, OSError, ValueError) as exc:
        print(f"{unit}: {exc}", file=sys.stderr)
        return 1
    if dev is None:
        print(f"{unit}: no CAT radio in slot {slot} is connected to a radio service", file=sys.stderr)
        return 1
    card = None
    if own_card(dev):                                                  # a DigiRig Lite: all on its socket
        card, hid = usbaudio.card_at(dev["identity"] or ""), usbaudio.hidraw_at(dev["identity"] or "")
        if card is None or hid is None:
            print(f"{unit}: no sound card or no HID PTT on {dev['id']}'s USB socket", file=sys.stderr)
            return 1
        levels(card, dev["params"])
        ptt = ("CM108", int(dev["params"].get("ptt_gpio") or 3), hid)
    else:
        if hardware.kinds()[dev["kind"]].get("plugin") != "cat":      # a DigiRig: its card by its place
            card = find_card(names.cat_tty(dev))
            if card is None:
                print(f"{unit}: no sound card beside {dev['id']}'s serial port", file=sys.stderr)
                return 1
            levels(card, dev["params"])
        how = str(dev["params"].get("ptt") or "rts")
        if cat_less(dev) and how == "cat":
            print(f"{unit}: PTT by CAT needs a radio chosen in RADIO SETUP on {dev['id']}", file=sys.stderr)
            return 1
        ptt = "vox" if how == "vox" else (names.cat_tty(dev), how.upper()) if cat_less(dev) else None
    path = conf_path(home, slot)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(str(values.get("callsign") or ""), dev["kind"], slot, card, ptt), encoding="utf-8")
    return 0


def find_card(tty):
    return audio.find_card(tty)


def levels(card, params, run=None):
    """A DigiRig's (or a Lite's) CM108 before Direwolf: AGC off, its RX gain, its TX level."""
    import subprocess
    run = run or subprocess.run
    audio.set_gain(params.get("rx_gain", 0), run=run)(card)
    run(["amixer", "-q", "-c", str(card), "cset", "name=Speaker Playback Volume", str(params.get("tx_level", 44))],
        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit(main())
