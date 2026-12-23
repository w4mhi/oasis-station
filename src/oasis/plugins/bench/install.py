"""Install and remove the bench (oasis-bench). Run as root by the worker.

  - rtl-sdr (rtl_power, rtl_fm) and direwolf, the decoder TUNE scores with.
  - oasis-bench.service, kept running by the reconciler while installed: it
    holds no radio until a run starts, and opens only a free one.
Remove stops and disables it and deletes oasis's files; packages and
data/bench/ are kept.
"""
import shutil

from oasis.common import paths

UNIT = "oasis-bench.service"
SYSTEM_PYTHON = "/usr/bin/python3"
HEADER = "# Written by the OASIS bench plugin (plugins/bench/install.py); remove the plugin to remove it.\n"


def unit(user, root, data_dir):
    # No Restart=: the reconciler. RuntimeDirectory: direwolf's scratch conf.
    return HEADER + f"""[Unit]
Description=OASIS bench (SWEEP and TUNE on a free RTL-SDR)
After=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
RuntimeDirectory=oasis-bench
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.bench
"""


def install(ctx):
    ctx.apt_install()
    ctx.step(", ".join(ctx.manifest["apt"]))
    refresh(ctx)
    _verify(ctx)


def refresh(ctx):
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{UNIT}", unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("oasis-bench left to the reconciler: it runs while the bench is installed")


def _verify(ctx):
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    missing = [b for b in ("rtl_power", "rtl_fm", "direwolf") if shutil.which(b) is None]
    if missing:
        ctx.step("verify", ok=False, error=f"missing: {', '.join(missing)}")
        raise RuntimeError("tools missing")
    return ctx.step("verify: rtl_power, rtl_fm and direwolf are there")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(f"/etc/systemd/system/{UNIT}")
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("bench removed: the daemon stopped and disabled; the packages and data/bench/ are kept")
