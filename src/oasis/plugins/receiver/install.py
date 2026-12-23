"""Install and remove the receiver: the RADIO tab's daemon (oasis-receiver).
Run as root by the worker.

  - The radio plugin, required: the sources, the DSP and their packages
    (numpy on the system Python, rtl-sdr, libiio-utils).
  - oasis-receiver.service, left to the reconciler: it runs while a device is
    connected to RADIO in STATION (decision 15), with no Restart= of its own.
  - receiver-configure, which the reconciler runs before each start with the
    connected device; it writes /etc/default/oasis-receiver.

Remove stops and disables the daemon and deletes oasis's files; the memory banks and the last station (data/receiver/) are kept.

The DMR option (receiver.dmr) builds DSD-FME and mbelib here, from the commits the
manifest pins (never shipped: mbelib's notice, 2026-10-22), into DMR_DIR, mbelib
linked in so one file is installed; oasis-dmr is kept running by the reconciler.

The SCRIBE option (receiver.scribe) downloads Whistle (Cactus Compute, Apache-2.0):
its `needle` program for this architecture and the model, at the commits the
manifest pins, into SCRIBE_DIR. Never the pip wrapper (it sends telemetry). oasis-
scribe is kept running by the reconciler; it writes only once START is pressed, until STOP or a reboot.
"""
import os
import shlex
import shutil
import tempfile

from oasis.common import jsonfile, paths, privileges

UNIT = "oasis-receiver.service"
ENV = "/etc/default/oasis-receiver"
HELPER = "receiver-configure"
SYSTEM_PYTHON = "/usr/bin/python3"
HEADER = "# Written by the OASIS receiver plugin (plugins/receiver/install.py); remove the plugin to remove it.\n"
SCRIBE_UNIT = "oasis-scribe.service"
SCRIBE_DIR = "/usr/local/lib/oasis-scribe"
DMR_UNIT = "oasis-dmr.service"
DMR_DIR = "/usr/local/lib/oasis-dmr"
DSD_COMMIT = "587181f4dea29f1ce73758f7f0e6f940b5c5a028"
MBELIB_COMMIT = "30dc79074ca022366a27d705b8023011d9600339"


def unit(user, root, data_dir):
    # No Restart=: the reconciler. EnvironmentFile: receiver-configure's.
    # PYTHONPATH: the system Python imports the daemon from the tree.
    return HEADER + f"""[Unit]
Description=OASIS receiver (the RADIO tab's daemon, port 8090)
After=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
EnvironmentFile={ENV}
RuntimeDirectory=oasis-receiver
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.receiver
"""


def install(ctx):
    refresh(ctx)
    return ctx.step("connect a radio to RADIO in STATION")


def refresh(ctx):
    """The root-owned files only, as this version writes them: no packages, no
    network, no service started or stopped. Run by install, and by the root
    worker after an update (a refresh_feature job)."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{UNIT}", unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    ctx.step("oasis-receiver left to the reconciler: it runs while a device is connected to RADIO in STATION")
    ctx.install_helper(HELPER)
    return ctx.step("receiver-configure: tells the receiver which radio is connected")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    for path in (f"/etc/systemd/system/{UNIT}", ENV, str(privileges.helper_path(HELPER))):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("receiver removed: the daemon stopped and disabled; the packages and the memory banks are kept")


# -- receiver.dmr ------------------------------------------------------------------

def dmr_unit(user, root, data_dir):
    # No Restart=: the reconciler keeps it running while the option is installed.
    return HEADER + f"""[Unit]
Description=OASIS DMR (DSD-FME on MONITOR's audio, port 8085)
After=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.receiver.dmr
"""


def dmr_record():
    return paths.data_dir() / "receiver" / "dmr-installed.json"


def _dmr_built():
    rec = jsonfile.read_json(str(dmr_record()), default={})
    return (isinstance(rec, dict) and rec.get("commits") == [DSD_COMMIT, MBELIB_COMMIT]
            and bool(rec.get("files")) and all(os.path.exists(f) for f in rec["files"]))


def _build_dmr(ctx):
    """mbelib (static only, so DSD-FME links it in), then DSD-FME; its binary into DMR_DIR."""
    dsd, mbe = ctx.download("dsd-fme-src"), ctx.download("mbelib-src")
    work = tempfile.mkdtemp(prefix="oasis-dmr-")
    try:
        prefix = os.path.join(work, "prefix")
        ctx.run("tar", "-xzf", str(mbe), "-C", work)
        ctx.run("tar", "-xzf", str(dsd), "-C", work)
        q = shlex.quote
        mbe_src, dsd_src = os.path.join(work, f"mbelib-{MBELIB_COMMIT}"), os.path.join(work, f"dsd-fme-{DSD_COMMIT}")
        ctx.run("sh", "-c", f"cmake -S {q(mbe_src)} -B {q(mbe_src)}/build -DCMAKE_BUILD_TYPE=Release "
                            f"-DCMAKE_INSTALL_PREFIX={q(prefix)} && make -C {q(mbe_src)}/build -j2 install "
                            f"&& rm -f {q(prefix)}/lib/libmbe.so*", timeout=900)
        # RTL-SDR and Codec2 left out: the receiver owns the radio, and DMR needs neither.
        ctx.run("sh", "-c", f"cmake -S {q(dsd_src)} -B {q(dsd_src)}/build -DCMAKE_BUILD_TYPE=Release "
                            f"-DCMAKE_PREFIX_PATH={q(prefix)} -DCMAKE_DISABLE_FIND_PACKAGE_RTLSDR=TRUE "
                            f"-DCMAKE_DISABLE_FIND_PACKAGE_CODEC2=TRUE && make -C {q(dsd_src)}/build -j2",
                timeout=1800)
        if ctx.dry_run:
            return ctx.step("DSD-FME: built (dry run)")
        os.makedirs(DMR_DIR, exist_ok=True)
        target = os.path.join(DMR_DIR, "dsd-fme")
        shutil.copy2(os.path.join(dsd_src, "build", "dsd-fme"), target)
        os.chmod(target, 0o755)
        jsonfile.write_json(str(dmr_record()), {"commits": [DSD_COMMIT, MBELIB_COMMIT], "files": [target]})
        return ctx.step(f"DSD-FME {DSD_COMMIT[:7]} with mbelib {MBELIB_COMMIT[:7]}: built into {DMR_DIR}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install_dmr(ctx):
    ctx.apt_install()                           # the option's: the build tools and DSD-FME's libraries
    ctx.step("the build tools and DSD-FME's libraries")
    if _dmr_built():
        ctx.step(f"DSD-FME {DSD_COMMIT[:7]}: already built")
    else:
        _build_dmr(ctx)
    user = (getattr(ctx, "payload", {}) or {}).get("user")
    if user and not ctx.dry_run:
        ctx.run("chown", f"{user}:", str(dmr_record()), check=False)
    refresh_dmr(ctx)
    if not ctx.dry_run and not os.access(os.path.join(DMR_DIR, "dsd-fme"), os.X_OK):
        ctx.step("verify", ok=False, error=f"{DMR_DIR}/dsd-fme is missing")
        raise RuntimeError("DSD-FME incomplete")
    return ctx.step("DMR: choose DMR in MONITOR's MODE; names from your radioid file in user/dmr")


def refresh_dmr(ctx):
    """The option's root-owned file: oasis-dmr's unit (never a build)."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{DMR_UNIT}", dmr_unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("oasis-dmr left to the reconciler: it runs while the option is installed")


def remove_dmr(ctx):
    ctx.run("systemctl", "disable", "--now", DMR_UNIT, check=False)
    ctx.remove_file(f"/etc/systemd/system/{DMR_UNIT}")
    rec = jsonfile.read_json(str(dmr_record()), default={}) or {}
    for path in rec.get("files") or []:
        ctx.remove_file(path)
    if not ctx.dry_run:
        shutil.rmtree(DMR_DIR, ignore_errors=True)
    ctx.remove_file(str(dmr_record()))
    ctx.remove_file(str(paths.data_dir() / "receiver" / "dmr-ids.db"))
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("DMR removed: the build packages and your files in user/dmr are kept")


def scribe_unit(user, root, data_dir):
    # No Restart=: the reconciler keeps it running while the option is installed.
    return HEADER + f"""[Unit]
Description=OASIS SCRIBE (Whistle on MONITOR's audio, port 8086)
After=network-online.target

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
Environment=OASIS_DATA_DIR={data_dir}
Environment=OASIS_SCRIBE_DIR={SCRIBE_DIR}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.receiver.scribe
"""


def install_scribe(ctx):
    needle, model = ctx.download("needle"), ctx.download("whistle")
    if not ctx.dry_run:
        os.makedirs(SCRIBE_DIR, exist_ok=True)
        shutil.copyfile(needle, os.path.join(SCRIBE_DIR, "needle"))
        os.chmod(os.path.join(SCRIBE_DIR, "needle"), 0o755)
        shutil.copyfile(model, os.path.join(SCRIBE_DIR, "whistle.cact"))
        os.chmod(os.path.join(SCRIBE_DIR, "whistle.cact"), 0o644)
    ctx.step(f"Whistle {ctx.manifest['downloads']['whistle']['version']} and needle into {SCRIBE_DIR}")
    refresh_scribe(ctx)
    if not ctx.dry_run and not os.access(os.path.join(SCRIBE_DIR, "needle"), os.X_OK):
        ctx.step("verify", ok=False, error=f"{SCRIBE_DIR}/needle is missing")
        raise RuntimeError("needle missing")
    return ctx.step("SCRIBE: press SCRIBE START in MONITOR; English, text only")


def refresh_scribe(ctx):
    """The option's root-owned file: oasis-scribe's unit."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{SCRIBE_UNIT}", scribe_unit(user, paths.install_root(), paths.data_dir()))
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("oasis-scribe left to the reconciler: it runs while the option is installed")


def remove_scribe(ctx):
    ctx.run("systemctl", "disable", "--now", SCRIBE_UNIT, check=False)
    ctx.remove_file(f"/etc/systemd/system/{SCRIBE_UNIT}")
    if not ctx.dry_run:
        shutil.rmtree(SCRIBE_DIR, ignore_errors=True)
    ctx.remove_file(str(paths.data_dir() / "receiver" / "scribe-state.json"))
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("SCRIBE removed: the transcripts in data/receiver/scribe/ are kept")
