"""Install and remove APRS: GrayWolf, and its options FEED (an SDR's APRS
channel into it) and RADIO (a Bluetooth KISS radio into it). Run as root by
the worker.

  - GrayWolf is its upstream .deb, the version the manifest pins with its
    sha256 per architecture ("downloads"): the offline bundle's copy, or
    fetched (decided 2026-10-05: pinned, never "latest"; an update is a commit).
    apt installs the file, so its dependencies come with it.
  - GrayWolf's own configuration is the operator's: callsign, beacons,
    digipeater, iGate and interfaces are set in its web UI (port 8080). OASIS
    writes only what it created there, by recorded id: an alert's beacon, and
    RADIO's channel and KISS interface. It transmits by its own rules (unattended).
  - Nothing starts it but the reconciler: disabled, Restart=no drop-in. It
    runs with nothing connected too (APRS-IS, and the web UI it is set in).
  - FEED is an option (manifest "options", decided 2026-10-05: off by default,
    GrayWolf needs no SDR): oasis-aprs-feed (an SDR's APRS channel into
    GrayWolf's SDR UDP input on 127.0.0.1:7355, measured), its unit, and
    aprs-feed-configure, which the reconciler runs before each start with the
    device and the station's APRS frequency. It needs SDR radio support.

  - RADIO is an option too (decided 2026-12-20): oasis-aprs-kiss (a KISS radio
    into GrayWolf, which it tells through its API), its unit, and
    aprs-kiss-configure. It needs a KISS radio: Bluetooth's, or a cable's (ax25).

Remove stops and disables GrayWolf (its options are removed first) and
deletes oasis's files; the packages stay.
"""
from oasis.common import features, paths, privileges

UNIT = "graywolf.service"
DROPIN = "/etc/systemd/system/graywolf.service.d/oasis.conf"
FEED_UNIT = "oasis-aprs-feed.service"
FEED_ENV = "/etc/default/oasis-aprs-feed"
HELPER = "aprs-feed-configure"
KISS_UNIT = "oasis-aprs-kiss.service"
KISS_ENV = "/etc/default/oasis-aprs-kiss"
KISS_HELPER = "aprs-kiss-configure"
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive"}

HEADER = "# Written by the OASIS aprs plugin (plugins/aprs/install.py); remove the plugin to remove it.\n"
DROPIN_TEXT = HEADER + """# The reconciler alone starts and restarts it (decision 15).
[Service]
Restart=no
"""


SYSTEM_PYTHON = "/usr/bin/python3"


def feed_unit(user, root):
    # No Restart=: the reconciler. EnvironmentFile: aprs-feed-configure's. The
    # system Python: the Pluto's path demodulates with numpy (python3-numpy).
    return HEADER + f"""[Unit]
Description=OASIS APRS feed (an SDR into GrayWolf, measured)
After={UNIT}

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
EnvironmentFile={FEED_ENV}
RuntimeDirectory=oasis-aprs-feed
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.aprs.feed
"""


def kiss_unit(user, root):
    # No Restart=: the reconciler. EnvironmentFile: aprs-kiss-configure's.
    return HEADER + f"""[Unit]
Description=OASIS APRS radio link (a KISS radio into GrayWolf)
After=bluetooth.target {UNIT}

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=PYTHONPATH={root}/src
EnvironmentFile={KISS_ENV}
ExecStart={SYSTEM_PYTHON} -m oasis.plugins.aprs.kiss
"""


def install(ctx):
    deb = ctx.download("graywolf")
    ctx.run("apt-get", "install", "-y", "--no-install-recommends", str(deb), env=APT_ENV, timeout=900)
    ctx.step(f"GrayWolf {ctx.manifest['downloads']['graywolf']['version']}")
    features.free_port_8080(ctx)                     # SkyAware, if ADS-B brought it, holds GrayWolf's port
    refresh(ctx)
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.step("GrayWolf left to the reconciler: it runs once this is recorded; set it up in its web UI (port 8080)")
    _verify(ctx)


def refresh(ctx):
    """The root-owned files only, as this version writes them: no packages, no
    network, no service started or stopped. Run by install, and by the root
    worker after an update (a refresh_feature job)."""
    ctx.write_root_file(DROPIN, DROPIN_TEXT)
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("GrayWolf's drop-in: the reconciler alone starts it")


def install_feed(ctx):
    refresh_feed(ctx)
    return ctx.step("FEED: connect an RTL-SDR (rtl_fm, RTL-SDR support) or the Pluto to APRS FEED in STATION")


def refresh_feed(ctx):
    """FEED's root-owned files: its unit and its configure helper."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{FEED_UNIT}", feed_unit(user, paths.install_root()))
    ctx.run("systemctl", "daemon-reload")
    ctx.install_helper(HELPER)
    return ctx.step("aprs-feed-configure: tunes the connected radio to the station's APRS frequency")


def install_kiss(ctx):
    refresh_kiss(ctx)
    return ctx.step("RADIO: pair a KISS radio in Setup, put it in KISS mode and connect it to APRS RADIO in STATION")


def refresh_kiss(ctx):
    """RADIO's root-owned files: its unit and its configure helper."""
    user = (getattr(ctx, "payload", {}) or {}).get("user") or "root"
    ctx.write_root_file(f"/etc/systemd/system/{KISS_UNIT}", kiss_unit(user, paths.install_root()))
    ctx.run("systemctl", "daemon-reload")
    ctx.install_helper(KISS_HELPER)
    return ctx.step("aprs-kiss-configure: names the connected radio to its link")


def _verify(ctx):
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    if ctx.run("dpkg", "-s", "graywolf", check=False).returncode != 0:
        ctx.step("verify", ok=False, error="the graywolf package is not installed")
        raise RuntimeError("graywolf missing")
    return ctx.step("verify: GrayWolf installed")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(DROPIN)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("APRS removed: GrayWolf stopped and disabled; the package and GrayWolf's own data are kept")


def remove_feed(ctx):
    ctx.run("systemctl", "disable", "--now", FEED_UNIT, check=False)
    for path in (f"/etc/systemd/system/{FEED_UNIT}", FEED_ENV, str(privileges.helper_path(HELPER))):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("FEED removed: oasis-aprs-feed stopped and disabled")


def remove_kiss(ctx):
    ctx.run("systemctl", "disable", "--now", KISS_UNIT, check=False)
    for path in (f"/etc/systemd/system/{KISS_UNIT}", KISS_ENV, str(privileges.helper_path(KISS_HELPER))):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("RADIO removed: oasis-aprs-kiss stopped; its channel and its interface stay in GrayWolf, switched off")
