"""Install and remove the satellites plugin (layer 1, pass prediction). Run as
root by the worker.

  - python3-sgp4 on the system Python: the predictor's propagator.
  - oasis-satpredict.service, the predictor (the plugin's keep_running: the
    reconciler runs it while the plugin is installed), no Restart= of its own.
  - The roster, data/satellites/roster.json, first that applies:
      1. already built, and no refresh asked: kept
      2. the offline bundle's copy (bundle/plugins/satellites/roster.json)
      3. the network: SatNOGS and CelesTrak (roster.fetch)
    REFRESH in the Setup section runs this job with refresh set: straight to 3.
    Handed to the operator: root runs the job, the operator's processes read
    and replace it.

Remove stops the predictor and deletes its unit; the roster and the settings
are kept (an offline station may not get them back).

The listen option (satellites.listen; needs radio for the engine and numpy):
oasis-satellites.service, left to the reconciler (it runs while an SDR is
connected to SATELLITES in STATION), and satellites-configure, which writes
/etc/default/oasis-satellites before each start. Removing it keeps the
recordings and the trims (data/satellites/).
"""
import shutil
from pathlib import Path

from oasis.common import paths, privileges
from oasis.plugins.satellites import roster

UNIT = "oasis-satpredict.service"
LISTEN_UNIT = "oasis-satellites.service"
LISTEN_ENV = "/etc/default/oasis-satellites"
HELPER = "satellites-configure"
SYSTEM_PYTHON = "/usr/bin/python3"
HEADER = "# Written by the OASIS satellites plugin (plugins/satellites/install.py); remove the plugin to remove it.\n"


def unit(user, root, data_dir):
    return HEADER + f"""[Unit]
Description=OASIS satellite predictor (passes and positions, port 8091)
After=network.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.satellites
"""


def folder():
    return paths.data_dir() / "satellites"


def bundled():
    return Path(paths.install_root()) / "bundle" / "plugins" / "satellites" / "roster.json"


def build_bundle(dest, log=print):
    """The offline bundle's copy (manifest "bundle"; create-oasis-offline runs it on
    the build machine): SatNOGS and CelesTrak, as REFRESH fetches them."""
    doc = roster.fetch(log)
    if not doc["satellites"]:
        raise RuntimeError("SatNOGS and CelesTrak gave no satellite this station can use")
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    roster.save(doc, Path(dest))
    return doc["count"]


def install(ctx):
    payload = getattr(ctx, "payload", {}) or {}
    if not payload.get("refresh"):
        ctx.apt_install()
        ctx.step("python3-sgp4")
        refresh(ctx)
    if ctx.dry_run:
        return ctx.step("roster (dry run)")
    target = folder() / "roster.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    have = roster.load(target)
    if have and not payload.get("refresh"):
        ctx.step(f"satellite roster present: {have['count']} satellites, built {have.get('built_at')}")
    elif bundled().exists() and not payload.get("refresh") and roster.load(bundled()):
        shutil.copyfile(bundled(), target)
        ctx.step(f"satellite roster from the offline bundle: {roster.load(target)['count']} satellites")
    else:
        doc = roster.fetch(ctx.log)
        if not doc["satellites"]:
            ctx.step("satellite roster", ok=False, error="SatNOGS and CelesTrak gave no satellite this station can use")
            raise RuntimeError("empty roster")
        roster.save(doc, target)
        ctx.step(f"satellite roster built: {doc['count']} satellites from SatNOGS and CelesTrak")
    user = payload.get("user")
    if user:
        ctx.run("chown", "-R", f"{user}:", str(target.parent))
    return None


def refresh(ctx):
    """The root-owned files only, as this version writes them."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{UNIT}", unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("oasis-satpredict: the predictor, kept running while the plugin is installed")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(f"/etc/systemd/system/{UNIT}")
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("satellites removed: the predictor stopped; the roster and the settings are kept (data/satellites)")


def listen_unit(user, root, data_dir):
    # No Restart=: the reconciler. EnvironmentFile: satellites-configure's.
    return HEADER + f"""[Unit]
Description=OASIS satellite listening (Doppler-tracked downlinks, port 8092)
After=network.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
EnvironmentFile={LISTEN_ENV}
RuntimeDirectory=oasis-satellites
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.satellites.satellites
"""


def install_listen(ctx):
    ctx.apt_install()                   # direwolf: a packet downlink decoded while it is heard
    ctx.step(", ".join(ctx.manifest["apt"]))
    refresh_listen(ctx)
    return ctx.step("listening: connect an RTL-SDR, the Pluto or a CAT radio's audio to SATELLITES in STATION")


def refresh_listen(ctx):
    """The listen option's root-owned files: its unit and its configure helper."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{LISTEN_UNIT}", listen_unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    ctx.install_helper(HELPER)
    return ctx.step("satellites-configure: tells the listener which radio is connected")


def remove_listen(ctx):
    ctx.run("systemctl", "disable", "--now", LISTEN_UNIT, check=False)
    for path in (f"/etc/systemd/system/{LISTEN_UNIT}", LISTEN_ENV, str(privileges.helper_path(HELPER))):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("listening removed: the daemon stopped; the recordings and the trims are kept (data/satellites)")



def install_lrpt(ctx):
    """SatDump, Debian trixie's package: Meteor's LRPT pictures from a recorded pass."""
    from oasis.common import features
    suite, suites = features._os_release("/etc/os-release")["suite"], ctx.manifest.get("suites", [])
    if suite not in suites:
        ctx.step("satdump", ok=False, error=f"SatDump is packaged for {' and '.join(suites)} only; "
                                            f"this system is {suite or 'unknown'}")
        raise RuntimeError("no satdump package for this system")
    ctx.apt_install()
    ctx.step("satdump")
    return ctx.step("Meteor LRPT: START on a Meteor's LRPT downlink records the pass, SatDump decodes it after")


def remove_lrpt(ctx):
    ctx.step("Meteor LRPT removed: the satdump package, the recordings and the pictures are kept")
