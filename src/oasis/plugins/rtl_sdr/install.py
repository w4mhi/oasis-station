"""Install and remove RTL-SDR support: rtl-sdr (librtlsdr and its tools,
rtl_sdr among them) for the features that listen with an RTL-SDR dongle. It
provides the capability "sdr", as the Pluto does. Remove keeps the package.

The kernel's DVB-T driver is blacklisted: when a tool lets go of a dongle
("Reattached kernel driver") it binds again and can leave the dongle unreadable.
"""
import shutil

from oasis.common import privileges

BLACKLIST = "/etc/modprobe.d/oasis-rtl-sdr.conf"
HELPER = "rtl-sdr-rename"           # BENCH's RENAME: the dongle's EEPROM serial
MODULES = ("rtl2832_sdr", "dvb_usb_rtl28xxu", "rtl2832", "rtl2830")     # unload order: users first
TEXT = ("# Written by the OASIS rtl_sdr plugin (plugins/rtl_sdr/install.py); remove the plugin to remove it.\n"
        "# The DVB-T driver must not claim RTL-SDR dongles.\n"
        + "".join(f"blacklist {m}\n" for m in MODULES))


def install(ctx):
    ctx.apt_install()
    ctx.step("rtl-sdr")
    refresh(ctx)
    for mod in MODULES:                       # a dongle in use is on usbfs, not on these
        ctx.run("modprobe", "-r", mod, check=False)
    ctx.step("DVB-T driver unloaded where it was loaded")
    if not ctx.dry_run and shutil.which("rtl_sdr") is None:
        ctx.step("verify", ok=False, error="rtl_sdr is not there after installing rtl-sdr")
        raise RuntimeError("rtl_sdr missing")
    return ctx.step("verify: rtl_sdr is there; plug in an SDR")


def refresh(ctx):
    """The blacklist (it applies at the next boot; install also unloads) and the rename helper."""
    ctx.write_root_file(BLACKLIST, TEXT)
    ctx.install_helper(HELPER)
    return ctx.step(f"{BLACKLIST}: the DVB-T driver is blacklisted; {HELPER} in place")


def remove(ctx):
    ctx.remove_file(BLACKLIST)
    ctx.remove_file(str(privileges.helper_path(HELPER)))
    return ctx.step("RTL-SDR support removed: the blacklist is gone, the package is kept")
