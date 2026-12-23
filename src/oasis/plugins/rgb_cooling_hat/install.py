"""Install and remove the RGB Cooling HAT. Run as root by the worker.

  - I2C on (`dtparam=i2c_arm=on` in our markers in config.txt; a reboot only
    when nothing had it on already) and the operator in the i2c group
  - oasis-rgb-fan.service, the daemon (python -m oasis.plugins.rgb_cooling_hat
    on the system Python, as the operator), kept running by the reconciler
    while the plugin is installed (keep_running; no Restart=, decision 15)
  - old oasis's daemon retired, by its exact names (rgb-cooling-hat.service,
    /opt/rgb-cooling-hat; still running on .31, 2026-10-09): two daemons must
    never drive one HAT's fan
"""
from pathlib import Path

from oasis.common import paths

UNIT = "oasis-rgb-fan.service"
SYSTEM_PYTHON = "/usr/bin/python3"
CONFIG = "/boot/firmware/config.txt"
BEGIN = "# --- OASIS RGB Cooling HAT (plugins/rgb_cooling_hat/install.py) ---"
END = "# --- end OASIS RGB Cooling HAT ---"
I2C = "dtparam=i2c_arm=on"
OLD_UNIT = "rgb-cooling-hat.service"
OLD_FILES = (f"/etc/systemd/system/{OLD_UNIT}", "/opt/rgb-cooling-hat")
HEADER = "# Written by the OASIS rgb_cooling_hat plugin (plugins/rgb_cooling_hat/install.py); remove the plugin to remove it.\n"


def unit(user, root, data_dir):
    return HEADER + f"""[Unit]
Description=OASIS RGB Cooling HAT (fan by temperature, LEDs, OLED)
After=multi-user.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.rgb_cooling_hat
"""


def i2c_on(text):
    """Whether config.txt turns I2C on already (a commented line does not count)."""
    return any(line.strip() == I2C for line in text.splitlines())


def add_block(text):
    lines = text.split("\n")
    if BEGIN in lines:
        return text, False
    return text.rstrip("\n") + "\n\n" + "\n".join([BEGIN, "[all]", I2C, END]) + "\n", True


def remove_block(text):
    lines = text.split("\n")
    if BEGIN not in lines:
        return text, False
    start, end = lines.index(BEGIN), lines.index(END)
    del lines[start:end + 1]
    while 0 < start < len(lines) and lines[start - 1] == "" and lines[start] == "":
        del lines[start]
    return "\n".join(lines), True


def _write_config(ctx, text):
    ctx.log(f"write {CONFIG}")
    if not ctx.dry_run:
        tmp = Path(CONFIG).with_name(".config.txt.oasis-tmp")
        tmp.write_text(text)
        tmp.replace(CONFIG)


def _retire_old(ctx):
    if not ctx.dry_run and not any(Path(p).exists() for p in OLD_FILES):
        return
    ctx.run("systemctl", "disable", "--now", OLD_UNIT, check=False)
    for path in OLD_FILES:
        ctx.log(f"remove {path} (old oasis's)")
        if not ctx.dry_run and Path(path).is_dir():
            ctx.run("rm", "-rf", path)
        else:
            ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload")
    ctx.step(f"old oasis's {OLD_UNIT} and /opt/rgb-cooling-hat retired")


def refresh(ctx):
    """The root-owned files only, as this version writes them."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{UNIT}", unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("oasis-rgb-fan: the HAT's daemon, kept running while the plugin is installed")


def install(ctx):
    ctx.apt_install()
    ctx.step("python3-smbus, python3-pil, i2c-tools")
    _retire_old(ctx)
    user = (getattr(ctx, "payload", {}) or {}).get("user")
    if user:
        ctx.run("usermod", "-aG", "i2c", user)
    text = Path(CONFIG).read_text() if not ctx.dry_run else ""
    reboot = not i2c_on(text)
    new, changed = add_block(text)
    if changed:
        _write_config(ctx, new)
    ctx.step("I2C on" + ("; reboot for it to take effect" if reboot else " (it was already)"), reboot=reboot)
    refresh(ctx)


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(f"/etc/systemd/system/{UNIT}")
    ctx.run("systemctl", "daemon-reload", check=False)
    text = Path(CONFIG).read_text() if not ctx.dry_run else ""
    new, changed = remove_block(text)
    if changed:
        _write_config(ctx, new)
    ctx.step("the HAT's daemon removed (its fan left as the daemon left it: on); our I2C line taken out",
             reboot=changed and not i2c_on(new))
