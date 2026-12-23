"""Install and remove the Waveshare L76X GPS HAT (Quectel L76: GPS, BeiDou,
QZSS), wired to the 40-pin header's UART (TX/RX/5V/GND, no USB). Run as root by
the worker. Its NMEA reaches gpsd and chrony through the gps plugin, which this
one needs; what it adds is the port, from old oasis's features/gps-L76X:

  - config.txt, in our markers: `enable_uart=1` (the header's UART on), and
    `dtoverlay=pps-gpio,gpiopin=4` when the operator says its 1PPS is wired to
    GPIO 4 (Setup's setting; some revisions need pin 4 of Q1 soldered to it).
    A reboot takes either into effect.
  - the serial login console off that port: its `console=serial0,...` token
    out of cmdline.txt and the serial-getty units masked, or a login shell
    steals every byte the GPS sends. What was there is recorded and put back
    on remove.
  - udev: the header's UART (whatever node serial0 names: ttyS0 on a Pi 4 with
    Bluetooth, ttyAMA0 on a Pi 5) is /dev/oasis-l76x and goes to gpsd through
    gpsd's own gpsdctl@, as the DRAWS GPS does; its PPS is /dev/oasis-l76x-pps.
    The gps plugin's refclock script then takes the L76X as the clock's source,
    and its PPS locked to it.

Not with the DRAWS (manifest "conflicts"): its GPS takes the same role.
"""
import json
import os
import re
from pathlib import Path

from oasis.common import fan_curve
from oasis.plugins.l76x import settings

CONFIG = "/boot/firmware/config.txt"
CMDLINE = "/boot/firmware/cmdline.txt"
BEGIN = "# --- OASIS L76X GPS (plugins/l76x/install.py) ---"
END = "# --- end OASIS L76X GPS ---"
UART = "enable_uart=1"
PPS = "dtoverlay=pps-gpio,gpiopin=4"
CONSOLE = re.compile(r"console=(?:serial0|ttyAMA0|ttyS0),\d+\s*")
GETTYS = ("serial-getty@ttyS0.service", "serial-getty@ttyAMA0.service", "serial-getty@serial0.service")
UDEV_RULE = "/etc/udev/rules.d/99-oasis-l76x.rules"      # after Pi OS's 99-com.rules, which names serial0
RECORD = "/var/lib/oasis/l76x-console.json"              # what the console was, for remove
LINK = "oasis-l76x"
PPS_LINK = "oasis-l76x-pps"
PPS_NAME = "pps@4.-1"                                   # the kernel's name for a pps-gpio on GPIO 4 (to check on .31)
HEADER = "# Written by the OASIS l76x plugin (plugins/l76x/install.py); remove the plugin to remove it.\n"

UDEV_TEXT = HEADER + f"""# The header's UART, whatever node serial0 names, to gpsd (gpsd's own gpsdctl@).
SUBSYSTEM=="tty", SYMLINK=="serial0", SYMLINK+="{LINK}", TAG+="systemd", ENV{{SYSTEMD_WANTS}}+="gpsdctl@%k.service"
# Its 1PPS, when the overlay is loaded: a name of its own (/dev/ppsN follows driver order).
SUBSYSTEM=="pps", ATTR{{name}}=="{PPS_NAME}", SYMLINK+="{PPS_LINK}"
"""


def block(pps):
    return ["[all]", UART, *([PPS] if pps else [])]


def add_block(text, pps):
    """(text, changed): our block, once and current."""
    lines = text.split("\n")
    want = block(pps)
    if BEGIN in lines and END in lines:
        if lines[lines.index(BEGIN) + 1:lines.index(END)] == want:
            return text, False
        text, _ = remove_block(text)
    return text.rstrip("\n") + "\n\n" + "\n".join([BEGIN, *want, END]) + "\n", True


def remove_block(text):
    """(text, changed): our block and only our block taken out."""
    lines = text.split("\n")
    if BEGIN not in lines:
        return text, False
    start, end = lines.index(BEGIN), lines.index(END)
    del lines[start:end + 1]
    while 0 < start < len(lines) and lines[start - 1] == "" and lines[start] == "":
        del lines[start]
    return "\n".join(lines), True


def strip_console(cmdline):
    """(cmdline, the tokens taken out): the serial console off the GPS's port."""
    taken = [m.group(0).strip() for m in CONSOLE.finditer(cmdline)]
    text = re.sub(r"[ \t]+", " ", CONSOLE.sub("", cmdline)).strip() + "\n"
    return text, taken


def restore_console(cmdline, tokens):
    """The console tokens put back at the front, as the OS writes them."""
    if not tokens:
        return cmdline
    return " ".join([*tokens, cmdline.strip()]) + "\n"


def _write(ctx, path, text):
    """config.txt and cmdline.txt are on the FAT boot partition: a temp file renamed into place."""
    ctx.log(f"write {path}")
    if ctx.dry_run:
        return
    tmp = Path(path).with_name(f".{Path(path).name}.oasis-tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _read(ctx, path):
    return Path(path).read_text() if not ctx.dry_run else ""


def _console_off(ctx):
    cmdline = _read(ctx, CMDLINE)
    text, taken = strip_console(cmdline)
    masked = []
    for unit in GETTYS:
        state = ctx.run("systemctl", "is-enabled", unit, check=False).stdout.strip() if not ctx.dry_run else ""
        if state not in ("", "not-found", "masked"):
            ctx.run("systemctl", "disable", "--now", unit, check=False)
            ctx.run("systemctl", "mask", unit, check=False)
            masked.append(unit)
    if taken:
        _write(ctx, CMDLINE, text)
    record = Path(RECORD)
    old = json.loads(record.read_text()) if not ctx.dry_run and record.exists() else {"tokens": [], "units": []}
    if taken or masked:
        doc = {"tokens": old["tokens"] + taken, "units": sorted(set(old["units"]) | set(masked))}
        ctx.write_root_file(RECORD, json.dumps(doc) + "\n", 0o644)
    ctx.step("serial console off the GPS's port" + (" (a reboot frees it)" if taken else ""), reboot=bool(taken))
    return bool(taken)


def refresh(ctx):
    """The root-owned files only, as this version and the operator's setting
    write them. Run by install, by the worker after an update, and when the
    PPS setting changes (a refresh_feature job)."""
    pps = settings.load()["pps"]
    ctx.write_root_file(UDEV_RULE, UDEV_TEXT)
    ctx.run("udevadm", "control", "--reload")
    ctx.run("udevadm", "trigger", "--action=add", "--subsystem-match=tty", "--subsystem-match=pps", check=False)
    ctx.step("udev: the header's UART to gpsd, its PPS named")
    text = _read(ctx, CONFIG)
    new, changed = add_block(text, pps)
    if changed:
        _write(ctx, CONFIG, new)
    ctx.step(f"config.txt: UART on{', PPS on GPIO 4' if pps else ', no PPS'}"
             + ("; reboot for it to take effect" if changed else ""), reboot=changed)
    return changed


def install(ctx):
    text = _read(ctx, CONFIG)
    if any(line.strip() == "dtoverlay=draws" for line in text.splitlines()):
        ctx.step("DRAWS", ok=False, error="config.txt loads the DRAWS overlay: its GPS takes the same role")
        raise RuntimeError("the DRAWS overlay is loaded")
    if fan_curve.holds_pin(text, 14):                      # a fan on the UART's transmit line (the 52Pi EP-0152)
        ctx.step("GPIO 14", ok=False, error="config.txt runs a fan on GPIO 14 (the EP-0152): the UART's transmit line")
        raise RuntimeError("a fan holds GPIO 14")
    _console_off(ctx)
    refresh(ctx)


def remove(ctx):
    text = _read(ctx, CONFIG)
    new, changed = remove_block(text)
    if changed:
        _write(ctx, CONFIG, new)
    record = Path(RECORD)
    if not ctx.dry_run and record.exists():
        doc = json.loads(record.read_text())
        if doc["tokens"]:
            _write(ctx, CMDLINE, restore_console(_read(ctx, CMDLINE), doc["tokens"]))
        for unit in doc["units"]:
            ctx.run("systemctl", "unmask", unit, check=False)
            ctx.run("systemctl", "enable", unit, check=False)
    for path in (UDEV_RULE, RECORD):
        ctx.remove_file(path)
    ctx.run("udevadm", "control", "--reload", check=False)
    ctx.step("UART block, udev rule removed; the serial console put back as it was", reboot=changed)
