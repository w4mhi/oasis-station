"""Install and remove the 52Pi EP-0152 fan HAT. Run as root by the worker.

  - config.txt, in our markers after [all]: I2C on and the kernel's
    pwm-gpio-fan overlay on GPIO 14 on the operator's preset (Setup). The
    overlay loads at boot: install, and a change of preset, end in "reboot
    needed"; oasis never reboots.
  - refused while config.txt turns the UART on (the L76X, a serial console:
    GPIO 14 is its transmit line) or loads the DRA-Pi (GPIO 5)
  - oasis-ep0152.service, the daemon for the LEDs and the OLED (the system
    Python, as the operator, in the gpio and i2c groups), kept running while
    the plugin is installed (keep_running; no Restart=, decision 15)
"""
import os
from pathlib import Path

from oasis.common import paths
from oasis.plugins.ep0152 import board, settings

UNIT = "oasis-ep0152.service"
SYSTEM_PYTHON = "/usr/bin/python3"
HEADER = "# Written by the OASIS ep0152 plugin (plugins/ep0152/install.py); remove the plugin to remove it.\n"
WHY = {"uart": "config.txt turns the UART on (the L76X or a serial console): GPIO 14 is the fan's",
       "drapi": "config.txt loads the DRA-Pi: GPIO 5 is one of this HAT's LEDs"}


def unit(user, root, data_dir):
    return HEADER + f"""[Unit]
Description=OASIS 52Pi EP-0152 fan HAT (LEDs, OLED; the fan is the kernel's)
After=multi-user.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.ep0152
"""


def _read(ctx):
    return Path(board.CONFIG).read_text() if not ctx.dry_run else ""


def _write(ctx, text):
    """config.txt is on the FAT boot partition: a temp file renamed into place."""
    ctx.log(f"write {board.CONFIG}")
    if ctx.dry_run:
        return
    tmp = Path(board.CONFIG).with_name(".config.txt.oasis-tmp")
    tmp.write_text(text)
    os.replace(tmp, board.CONFIG)


def refresh(ctx):
    """The root-owned files only, as this version and the operator's settings
    write them. Run by install, by the worker after an update, and when the
    fan's preset changes (a refresh_feature job)."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{UNIT}", unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    ctx.step("oasis-ep0152: the LEDs and the OLED, kept running while the plugin is installed")
    s = settings.load()
    new, changed = board.add_block(_read(ctx), s["preset"])
    if changed:
        _write(ctx, new)
    ctx.step(f"config.txt: the fan on GPIO 14, preset {s['preset']}"
             + ("; reboot for it to take effect" if changed else ""), reboot=changed)
    return changed


def install(ctx):
    bad = board.clashes(_read(ctx))
    if bad:
        ctx.step(bad[0], ok=False, error=WHY[bad[0]])
        raise RuntimeError(WHY[bad[0]])
    ctx.apt_install()
    ctx.step("python3-smbus, python3-pil, python3-libgpiod, i2c-tools")
    user = (getattr(ctx, "payload", {}) or {}).get("user")
    if user:
        ctx.run("usermod", "-aG", "i2c,gpio", user)
    refresh(ctx)


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(f"/etc/systemd/system/{UNIT}")
    ctx.run("systemctl", "daemon-reload", check=False)
    new, changed = board.remove_block(_read(ctx))
    if changed:
        _write(ctx, new)
    ctx.step("the HAT's daemon and our config.txt block removed (the fan runs flat out after the reboot)",
             reboot=changed)
