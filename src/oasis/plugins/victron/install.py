"""Install and remove the battery: a Victron Smart Battery Sense heard over
Bluetooth (Instant Readout). Run as root by the worker. What it brings is the
system Python's Bluetooth and AES (python3-bleak, python3-pycryptodome): its
reader runs on the system Python, started by oasis-safety (manifest "safety").
Remove keeps data/victron/ (the sensor and its key) and the packages."""


def install(ctx):
    ctx.apt_install()
    return ctx.step(", ".join(ctx.manifest["apt"]))


def remove(ctx):
    return ctx.step("battery removed: oasis-safety stops its reader; the packages and data/victron/ are kept")
