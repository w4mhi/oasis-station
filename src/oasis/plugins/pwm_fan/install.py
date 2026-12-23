"""Install and remove PWM Cooling: any PWM fan the firmware drives by a
temperature curve, in our markers in config.txt. Run as root by the worker.

  - the Pi 5's fan connector: dtparam=fan_temp<N>... under [pi5]
  - a fan on GPIO 12, 13, 18 or 19: dtoverlay=pwm-fan (hardware PWM)
  - on any other pin: dtoverlay=pwm-gpio-fan (the kernel's software PWM)

The curve is the preset's (common/fan_curve.py). It loads at boot: a change
ends in "reboot needed"; oasis never reboots. No pin yet (a Pi without the
connector, before Setup has one): nothing written, Setup says NEEDS SETUP.
"""
import os
from pathlib import Path

from oasis.common import fan_curve
from oasis.plugins.pwm_fan import settings

CONFIG = "/boot/firmware/config.txt"
BEGIN = "# --- OASIS PWM Cooling (plugins/pwm_fan/install.py) ---"
END = "# --- end OASIS PWM Cooling ---"


def block(where, preset):
    if where == "pi5":
        return fan_curve.pi5_lines(preset)
    return ["[all]", fan_curve.gpio_line(where, preset)]


def add_block(text, where, preset):
    """(text, changed): our block, once and current."""
    lines = text.split("\n")
    want = block(where, preset)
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


def outside(text):
    """config.txt without our block: what others wrote."""
    return remove_block(text)[0]


def _read(ctx):
    return Path(CONFIG).read_text() if not ctx.dry_run else ""


def _write(ctx, text):
    """config.txt is on the FAT boot partition: a temp file renamed into place."""
    ctx.log(f"write {CONFIG}")
    if ctx.dry_run:
        return
    tmp = Path(CONFIG).with_name(".config.txt.oasis-tmp")
    tmp.write_text(text)
    os.replace(tmp, CONFIG)


def refresh(ctx):
    """Our block as the settings say. Run by install, by the worker after an
    update, and when Setup changes them (a refresh_feature job)."""
    s = settings.load()
    text = _read(ctx)
    if s["where"] is None:
        new, changed = remove_block(text)
        if changed:
            _write(ctx, new)
        ctx.step("no fan pin chosen yet: choose it in Setup (PWM Cooling, SETTINGS)", reboot=changed)
        return changed
    if s["where"] != "pi5" and fan_curve.holds_pin(outside(text), s["where"]):
        ctx.step("pin", ok=False, error=f"config.txt already runs a fan on GPIO {s['where']}")
        raise RuntimeError(f"GPIO {s['where']} holds another fan")
    new, changed = add_block(text, s["where"], s["preset"])
    if changed:
        _write(ctx, new)
    where = "the Pi 5's fan connector" if s["where"] == "pi5" else f"GPIO {s['where']}"
    ctx.step(f"config.txt: the fan on {where}, preset {s['preset']}"
             + ("; reboot for it to take effect" if changed else ""), reboot=changed)
    return changed


def install(ctx):
    refresh(ctx)


def remove(ctx):
    new, changed = remove_block(_read(ctx))
    if changed:
        _write(ctx, new)
    ctx.step("our fan block removed: the firmware's own behaviour after the reboot", reboot=changed)
