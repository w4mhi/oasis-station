"""Install and remove Winlink (Pat): over telnet for now; RF comes with the
radio interfaces. Run as root by the worker.

  - Pat is its upstream .deb at the version the manifest pins (sha256 per
    architecture), from the offline bundle or fetched; apt installs the file.
  - Pat's web/dist comes from the same version's source tarball: the overlay
    hooks Pat's page, so the two move together. Extracted to SHARE, root-owned.
  - Pat's Standard Forms (pinned zip) are left in SHARE; Pat's start step seeds
    them into the operator's Pat folder once.
  - pat.service is ours (the package ships only pat@.service): the operator's
    user, the config generated from data/ before each start (config.py), Pat's
    UI files from oasis-web (PAT_WEB_DEV_ADDR), Pat on loopback behind its gate
    (gate.py). No Restart=, not enabled: the reconciler alone runs it (decision 15).

Remove stops Pat and deletes oasis's files; the package and the operator's
mail and Pat config are kept.
"""
import pwd
import shutil
import tarfile
from pathlib import Path

from oasis.common import paths, privileges
from oasis.plugins.winlink import config, patui

UNIT = "pat.service"
UNIT_PATH = f"/etc/systemd/system/{UNIT}"
SHARE = config.SHARE
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive"}
STORE_HELPER = "winlink-audio-store"
HEADER = "# Written by the OASIS winlink plugin (plugins/winlink/install.py); remove the plugin to remove it.\n"
SYSTEM_PYTHON = "/usr/bin/python3"


def unit(user, home, root):
    return HEADER + f"""[Unit]
Description=Pat Winlink client (OASIS)
After=network-online.target

[Service]
Type=simple
User={user}
Environment=HOME={home}
Environment=PYTHONPATH={root}/src
Environment=PAT_WEB_DEV_ADDR=http://127.0.0.1:8083/winlink/patui
WorkingDirectory={root}
ExecStartPre={SYSTEM_PYTHON} -m oasis.plugins.winlink.config
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.winlink.gate /usr/bin/pat http
"""


def _user(ctx):
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    try:
        return user, pwd.getpwnam(user).pw_dir
    except KeyError:
        return user, f"/home/{user}"


def extract_dist(tarball, dest):
    """Pat's web/dist from its source tarball into dest (no source maps)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    with tarfile.open(tarball) as tar:
        members = []
        for m in tar.getmembers():
            parts = Path(m.name).parts
            if len(parts) > 3 and parts[1:3] == ("web", "dist") and not m.name.endswith(".map"):
                m.name = str(Path(*parts[3:]))
                members.append(m)
        if not any(m.name == "index.html" for m in members):
            raise RuntimeError("Pat's source tarball has no web/dist/index.html")
        tar.extractall(tmp, members=members, filter="data")
    shutil.rmtree(dest, ignore_errors=True)
    tmp.rename(dest)
    return dest


def install(ctx):
    deb = ctx.download("pat")
    ctx.run("apt-get", "install", "-y", "--no-install-recommends", str(deb), env=APT_ENV, timeout=900)
    ctx.step(f"Pat {ctx.manifest['downloads']['pat']['version']}")
    if not ctx.dry_run:
        SHARE.mkdir(parents=True, exist_ok=True)
        extract_dist(ctx.download("pat-web"), patui.DIST)
        forms = ctx.download("pat-forms")
        for old in SHARE.glob("Standard_Forms_*.zip"):
            old.unlink()
        shutil.copyfile(forms, SHARE / forms.name)
    ctx.step("Pat's web files and Standard Forms")
    refresh(ctx)
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.step("Pat left to the reconciler; set the Winlink password in Setup")
    _verify(ctx)


def refresh(ctx):
    """The root-owned unit, as this version writes it."""
    user, home = _user(ctx)
    ctx.write_root_file(UNIT_PATH, unit(user, home, paths.install_root()))
    ctx.install_helper(STORE_HELPER)
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("pat.service: the config is generated from Setup before each start; winlink-audio-store")


def _verify(ctx):
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    if ctx.run("dpkg", "-s", "pat", check=False).returncode != 0:
        ctx.step("verify", ok=False, error="the pat package is not installed")
        raise RuntimeError("pat missing")
    if not (patui.DIST / "index.html").is_file():
        ctx.step("verify", ok=False, error="Pat's web files are missing")
        raise RuntimeError("pat web missing")
    return ctx.step("verify: Pat installed")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(UNIT_PATH)
    ctx.remove_file(str(privileges.helper_path(STORE_HELPER)))
    if not ctx.dry_run:
        shutil.rmtree(SHARE, ignore_errors=True)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("Winlink removed: Pat stopped; the package, the mail and Pat's config are kept")
