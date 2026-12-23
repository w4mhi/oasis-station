"""Install and remove the RMS gateway. Run as root by the worker.

rmsgw has no release, tag or Debian package, so it is built here from the
commit the manifest pins (its tarball a declared download, the bundle's copy
first), installed under /usr/local with its files in /etc/rmsgw, and every
file it put down is recorded (data/rmsgw/installed.json): remove deletes
exactly those, never `make uninstall`, never the build packages.

  oasis-rmsgw             ax25d on oasis-ax25d.conf: answers the gateway's callsign, runs rmsgw per connection
  oasis-rmsgw-aci.timer   hourly while the gateway runs: rmsgw-aci (the channel on winlink.org)

No unit has Restart= (decision 15); the reconciler starts both with the service.
"""
import os
import pwd
import shlex
import shutil
import tempfile

from oasis.common import jsonfile, paths, privileges

COMMIT = "3147f017545f43c4b83ef6a037b8b0e38d0719af"
ROOT = "/"                          # where the build is copied (tests point it elsewhere)
HEADER = "# Written by the OASIS rmsgw plugin (plugins/rmsgw/install.py); remove the plugin to remove it.\n"
UNITS = ("oasis-rmsgw.service", "oasis-rmsgw-aci.service", "oasis-rmsgw-aci.timer")
HELPERS = ("rmsgw-configure", "rmsgw-aci")
GENERATED = ("/etc/ax25/oasis-ax25d.conf", "/etc/rmsgw/gateway.conf", "/etc/rmsgw/channels.xml", "/etc/rmsgw/sysop.xml")
STATE_DIR = "/var/lib/oasis-rmsgw"
USER = "rmsgw"
BINARIES = ("/usr/local/bin/rmsgw", "/usr/local/bin/rmsgw_aci", "/usr/sbin/ax25d")


def rmsgw_unit():
    # Type=exec: under systemd ax25d stays in the foreground (it forks only when its parent is not PID 1).
    return HEADER + """[Unit]
Description=OASIS RMS gateway (ax25d answers; rmsgw per connection)
After=network.target

[Service]
Type=exec
ExecStart=/usr/sbin/ax25d -l -c /etc/ax25/oasis-ax25d.conf
"""


def aci_service(helper):
    return HEADER + f"""[Unit]
Description=OASIS RMS gateway channel listing (ACI, winlink.org)

[Service]
Type=oneshot
ExecStart={helper}
"""


def aci_timer():
    # Counted from its start: it runs only while the reconciler keeps it with the gateway; nothing enables it.
    return HEADER + """[Unit]
Description=OASIS RMS gateway channel listing, hourly

[Timer]
OnActiveSec=5min
OnUnitActiveSec=1h
RandomizedDelaySec=300
"""


def installed_path():
    return paths.data_dir() / "rmsgw" / "installed.json"


def _dest(path):
    return os.path.join(ROOT, path.lstrip("/"))


def _user(ctx):
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    try:
        pwd.getpwnam(user)
    except KeyError:
        return None
    return user


def _built():
    rec = jsonfile.read_json(str(installed_path()), default={})
    return isinstance(rec, dict) and rec.get("commit") == COMMIT and all(
        os.path.exists(_dest(f)) for f in rec.get("files", [])) and bool(rec.get("files"))


def _copy_stage(stage):
    """Copy the staged tree into place; rmsgw's own files in /etc/rmsgw only
    where none exists (ours are generated, the operator's kept). The list written."""
    files = []
    for top, _dirs, names in os.walk(stage):
        for name in names:
            src = os.path.join(top, name)
            rel = os.path.relpath(src, stage)
            target = "/" + rel
            if rel.startswith("etc/rmsgw/") and (name.endswith(".dist") or os.path.lexists(_dest(target))):
                continue
            os.makedirs(os.path.dirname(_dest(target)), exist_ok=True)
            shutil.copy2(src, _dest(target), follow_symlinks=False)
            files.append(target)
    return sorted(files)


def _build(ctx):
    tarball = ctx.download("rmsgw-src")
    work = tempfile.mkdtemp(prefix="oasis-rmsgw-")
    try:
        src, stage = os.path.join(work, f"rmsgw-{COMMIT}"), os.path.join(work, "stage")
        ctx.run("tar", "-xzf", str(tarball), "-C", work)
        ctx.run("sh", "-c", f"cd {shlex.quote(src)} && ./autogen.sh && "
                            "./configure --prefix=/usr/local --sysconfdir=/etc && make -j2", timeout=1800)
        ctx.run("sh", "-c", f"cd {shlex.quote(src)} && make install DESTDIR={shlex.quote(stage)}", timeout=600)
        if ctx.dry_run:
            return ctx.step("rmsgw: built (dry run)")
        files = _copy_stage(stage)
        jsonfile.write_json(str(installed_path()), {"commit": COMMIT, "files": files})
        return ctx.step(f"rmsgw {COMMIT[:7]} built and installed ({len(files)} files)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install(ctx):
    ctx.apt_install()                           # the manifest's: the build tools and rmsgw's runtime
    ctx.step("the build tools and rmsgw's runtime packages")
    # Exit 9: the user exists already.
    ctx.run("useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", "--user-group", USER, check=False)
    if _built():
        ctx.step(f"rmsgw {COMMIT[:7]}: already built")
    else:
        _build(ctx)
    ctx.run("install", "-d", "-o", USER, "-g", USER, "/etc/rmsgw/stat")
    ctx.run("install", "-d", "-m", "0700", STATE_DIR)
    user = _user(ctx)
    if user and not ctx.dry_run:
        ctx.run("chown", "-R", f"{user}:", str(installed_path().parent))
    refresh(ctx)
    _verify(ctx)


def refresh(ctx):
    """The root-owned files, as this version writes them (never a build)."""
    settings = str(paths.data_dir() / "rmsgw" / "settings.json")
    ctx.install_helper("rmsgw-configure", {"@SETTINGS@": settings})
    aci = ctx.install_helper("rmsgw-aci")
    ctx.write_root_file("/etc/systemd/system/oasis-rmsgw.service", rmsgw_unit())
    ctx.write_root_file("/etc/systemd/system/oasis-rmsgw-aci.service", aci_service(aci))
    ctx.write_root_file("/etc/systemd/system/oasis-rmsgw-aci.timer", aci_timer())
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("the gateway's units, rmsgw-configure and rmsgw-aci")


def _verify(ctx):
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    missing = [b for b in BINARIES if not os.access(_dest(b), os.X_OK)]
    if missing:
        ctx.step("verify", ok=False, error=f"missing: {', '.join(missing)}")
        raise RuntimeError("rmsgw incomplete")
    return ctx.step("verify: the RMS gateway is installed")


def remove(ctx):
    for unit in ("oasis-rmsgw-aci.timer", "oasis-rmsgw-aci.service", "oasis-rmsgw.service"):
        ctx.run("systemctl", "stop", unit, check=False)
    for name in UNITS:
        ctx.remove_file(f"/etc/systemd/system/{name}")
    for name in HELPERS:
        ctx.remove_file(str(privileges.helper_path(name)))
    rec = jsonfile.read_json(str(installed_path()), default={})
    for path in [*GENERATED, *((rec or {}).get("files") or [])]:
        ctx.remove_file(_dest(path))
    if not ctx.dry_run:
        shutil.rmtree(_dest("/etc/rmsgw"), ignore_errors=True)      # upstream's install made it: ours
        shutil.rmtree(_dest(STATE_DIR), ignore_errors=True)
    ctx.remove_file(str(installed_path()))
    ctx.run("userdel", USER, check=False)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("RMS gateway removed: the build packages and your settings are kept")
