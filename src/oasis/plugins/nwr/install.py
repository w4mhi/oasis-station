"""Install and remove the weather watch (oasis-nwr). Run as root by the worker.

  - multimon-ng, the SAME decoder. The radio plugin, required, brings the
    sources, the DSP and their packages.
  - oasis-nwr.service, left to the reconciler: it runs while a radio is
    connected to NWR in STATION, with no Restart= of its own.
  - nwr-configure, run by the reconciler before each start.

Remove stops and disables the daemon and deletes oasis's files; the packages
and the settings (data/nwr/) are kept.
"""
import shutil

from oasis.common import paths, privileges

UNIT = "oasis-nwr.service"
ENV = "/etc/default/oasis-nwr"
HELPER = "nwr-configure"
SYSTEM_PYTHON = "/usr/bin/python3"
HEADER = "# Written by the OASIS nwr plugin (plugins/nwr/install.py); remove the plugin to remove it.\n"


def unit(user, root, data_dir):
    # No Restart=: the reconciler. RuntimeDirectory: /run/oasis-nwr, the header socket's.
    return HEADER + f"""[Unit]
Description=OASIS weather watch (NOAA Weather Radio SAME alerts)
After=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
RuntimeDirectory=oasis-nwr
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
EnvironmentFile={ENV}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.nwr
"""


def install(ctx):
    ctx.apt_install()
    ctx.step(", ".join(ctx.manifest["apt"]))
    refresh(ctx)
    _verify(ctx)


def refresh(ctx):
    """The root-owned files only, as this version writes them."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{UNIT}", unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    ctx.step("oasis-nwr left to the reconciler: it runs while a radio is connected to NWR in STATION")
    ctx.install_helper(HELPER)
    return ctx.step("nwr-configure: tells the weather watch which radio is connected")


def _verify(ctx):
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    missing = [b for b in ("multimon-ng", "stdbuf") if shutil.which(b) is None]
    if missing:
        ctx.step("verify", ok=False, error=f"missing: {', '.join(missing)}")
        raise RuntimeError("tools missing")
    return ctx.step("verify: multimon-ng is there; connect a radio to NWR in STATION")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    for path in (f"/etc/systemd/system/{UNIT}", ENV, str(privileges.helper_path(HELPER))):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("nwr removed: the daemon stopped and disabled; the packages and the settings are kept")
