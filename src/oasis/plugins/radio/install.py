"""Install and remove radio: the SDR sources and DSP the plugins that
demodulate IQ themselves share (receiver, nwr). Run as root by the worker.

It needs an SDR ("sdr": RTL-SDR support or the Pluto, which bring rtl_sdr or
the libiio tools). Its own package: python3-numpy (the DSP runs on the system
Python, never the operator's venv: the root worker must not write into that).
Remove keeps it: other software may use it.
"""
SYSTEM_PYTHON = "/usr/bin/python3"


def install(ctx):
    ctx.apt_install()
    ctx.step(", ".join(ctx.manifest["apt"]))
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    if ctx.run(SYSTEM_PYTHON, "-c", "import numpy", check=False).returncode != 0:
        ctx.step("verify", ok=False, error="the system Python cannot import numpy")
        raise RuntimeError("numpy missing")
    return ctx.step("verify: numpy imports on the system Python")


def remove(ctx):
    return ctx.step("radio removed: nothing of its own to delete; the packages are kept")
