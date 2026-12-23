"""Install and remove the BigTreeTech 7-inch panel's clock: a PCF8563 at 0x51 on the
display ribbon's own I2C bus (i2c-10, i2c_csi_dsi), never on the header's. Run as
root by the worker; from old oasis's features/rtc-raspad, rewritten:

  - config.txt, in our markers: `dtoverlay=i2c-rtc,pcf8563,i2c_csi_dsi` (the chip
    as /dev/rtc0 at boot). The panel's own `vc4-kms-dsi-7inch,dsi1` is added when
    no 7-inch line is there, beside the stock vc4-kms-v3d, outside our block, and
    never removed: it is the screen (the maintainer, 2026-10-28).
  - nothing for boot: the kernel sets the system clock from the chip as its driver
    registers it (.28, 2026-10-28). /lib/udev/hwclock-set is never edited;
    fake-hwclock is left alone (it never moves the clock backwards). A udev rule
    2.317.0 wrote is removed (it only failed).
  - the chip written once (hwclock -w) when the system clock is synced; after
    that chrony's rtcsync (Debian's default) keeps it.
"""
import os
from pathlib import Path

CONFIG = "/boot/firmware/config.txt"
BEGIN = "# --- OASIS BigTreeTech panel clock (plugins/rtc_bigtreetech/install.py) ---"
END = "# --- end OASIS BigTreeTech panel clock ---"
RTC = "dtoverlay=i2c-rtc,pcf8563,i2c_csi_dsi"
PANEL = "dtoverlay=vc4-kms-dsi-7inch,dsi1"
STOCK = "dtoverlay=vc4-kms-v3d"
OLD_UDEV_RULE = "/etc/udev/rules.d/85-oasis-rtc.rules"    # 2.317.0's, redundant: taken away


def add_block(text):
    """(text, changed): our block, once, under [all]."""
    lines = text.split("\n")
    want = ["[all]", RTC]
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
    return "\n".join(lines).rstrip("\n") + "\n", True


def add_panel(text):
    """(text, changed): the panel's overlay when no 7-inch line is there: after the stock
    vc4-kms-v3d, else first in the file (before any [filter])."""
    lines = text.split("\n")
    if any(line.strip().startswith("dtoverlay=vc4-kms-dsi-7inch") for line in lines):
        return text, False
    if STOCK in [line.strip() for line in lines]:
        i = [line.strip() for line in lines].index(STOCK)
        lines.insert(i + 1, PANEL)
        return "\n".join(lines), True
    return PANEL + "\n" + text, True


def _write(ctx, path, text):
    """config.txt is on the FAT boot partition: a temp file renamed into place."""
    ctx.log(f"write {path}")
    if ctx.dry_run:
        return
    tmp = Path(path).with_name(f".{Path(path).name}.oasis-tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _read(ctx, path):
    return Path(path).read_text() if not ctx.dry_run else ""


def refresh(ctx):
    """config.txt as this version writes it."""
    ctx.remove_file(OLD_UDEV_RULE)
    text = _read(ctx, CONFIG)
    text, panel = add_panel(text)
    text, block = add_block(text)
    if panel or block:
        _write(ctx, CONFIG, text)
    ctx.step("config.txt: the panel's clock" + (" and its screen overlay" if panel else "")
             + ("; reboot for it to take effect" if panel or block else ""), reboot=panel or block)


def install(ctx):
    refresh(ctx)
    synced = not ctx.dry_run and ctx.run("timedatectl", "show", "--property=NTPSynchronized", "--value",
                                         check=False).stdout.strip() == "yes"
    if synced and Path("/dev/rtc0").exists():
        ctx.run("/usr/sbin/hwclock", "--rtc=/dev/rtc0", "--utc", "-w", check=False)
        ctx.step("the panel's clock set from the system's")
    else:
        ctx.step("the panel's clock is set at the first sync after the reboot")


def remove(ctx):
    text = _read(ctx, CONFIG)
    new, changed = remove_block(text)
    if changed:
        _write(ctx, CONFIG, new)
    ctx.remove_file(OLD_UDEV_RULE)
    ctx.step("the panel's clock block removed; the screen's overlay kept", reboot=changed)
