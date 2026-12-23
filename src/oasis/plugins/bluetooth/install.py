"""Install and remove Bluetooth support. Run as root by the worker.

The plugin's work runs in oasis-detect, as the operator: finding paired TNCs
(detect.py) and pairing new ones (pairing.py), both beside this file. What a
station needs for them is BlueZ:
bluetoothd, bluetoothctl (the pairing agent) and sdptool (finding a radio's
serial port), all in the bluez package, which Raspberry Pi OS ships and a
server image may not. The operator talks to bluetoothd over D-Bus with no
group and no root: BlueZ's own policy lets the default context send to
org.bluez (read on .46, 2026-10-01).

Remove keeps bluez, and keeps every pairing: other things use Bluetooth, and a
radio paired by hand must not lose its pairing because a page went away.
"""
import shutil



def install(ctx):
    ctx.apt_install()
    ctx.step("bluez")
    # A server image may ship bluetoothd disabled.
    ctx.run("systemctl", "enable", "--now", "bluetooth.service", check=False)
    if not ctx.dry_run and not shutil.which("bluetoothctl"):
        ctx.step("bluetoothctl", ok=False, error="bluetoothctl not found after installing bluez")
        raise RuntimeError("bluetoothctl not found")
    ctx.step("bluetooth.service enabled")


def remove(ctx):
    ctx.step("pairing page removed; bluez and paired radios kept")
