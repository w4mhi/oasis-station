"""Install and remove ADS-B: FlightAware's dump1090-fa, left for the
reconciler to start. Run as root by the worker.

  - FlightAware publishes dump1090-fa for the Raspberry Pi only (manifest
    "arches": arm64, armhf): their repository has no amd64 index at all. x86 is
    refused with the reason until the bundle carries a build of its own.
  - Offline, dump1090-fa and its dependencies come from the bundle (its
    builder reads FlightAware's trixie repository, manifest "apt_sources").
    Online, the repository arrives first as FlightAware's own
    flightaware-apt-repository package (its keyring and a sources file for this
    OS), a pinned download installed with dpkg.
  - dump1090-fa-minimal is removed first when present: it ships the same
    /usr/bin/dump1090-fa and dpkg stops on the file conflict.
  - Nothing starts it: the unit is disabled and a drop-in sets Restart=no, so
    the reconciler alone starts, stops and restarts it (decision 15; the
    package's own unit restarts itself).
  - Its configure helper (adsb-configure) is installed root-owned and granted
    in sudoers: the reconciler pins the connected dongle before each start.
  - lighttpd comes with dump1090-fa (a Depends, not a Recommends: this said
    otherwise until GrayWolf could not bind 8080 on .46): SkyAware on port 8080,
    which is GrayWolf's. OASIS never uses it: stopped and disabled.

Remove stops and disables it and deletes oasis's files; the package stays (old
oasis's policy: removing an apt package can take others with it).
"""
import os

from oasis.common import features, privileges

ENV_FILE = "/etc/default/dump1090-fa"
UNIT = "dump1090-fa.service"
DROPIN = "/etc/systemd/system/dump1090-fa.service.d/oasis.conf"
HELPER = "adsb-configure"

HEADER = "# Written by the OASIS adsb plugin (plugins/adsb/install.py); remove the plugin to remove it.\n"
DROPIN_TEXT = HEADER + """# The reconciler alone restarts it (decision 15): the package's unit would too.
[Service]
Restart=no
"""
APT_ENV = {"DEBIAN_FRONTEND": "noninteractive"}


def _installed(ctx, package):
    return not ctx.dry_run and ctx.run("dpkg", "-s", package, check=False).returncode == 0


def install(ctx):
    arch, arches = ctx._dpkg_arch(), ctx.manifest.get("arches", [])
    if arch not in arches:
        ctx.step("dump1090-fa", ok=False, error=f"FlightAware publishes dump1090-fa for {' and '.join(arches)} "
                                                f"only; this machine is {arch}")
        raise RuntimeError("no dump1090-fa for this architecture")
    if _installed(ctx, "dump1090-fa-minimal"):
        ctx.run("apt-get", "remove", "-y", "dump1090-fa-minimal", env=APT_ENV)
        ctx.step("dump1090-fa-minimal removed (it conflicts with dump1090-fa)")
    if ctx.bundled_repo() is None and not _installed(ctx, "flightaware-apt-repository"):
        ctx.run("dpkg", "-i", str(ctx.download("flightaware-apt-repository")), env=APT_ENV)
        ctx.step("FlightAware repository")
    ctx.apt_install()
    ctx.step("dump1090-fa")
    refresh(ctx)
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.step("dump1090-fa left to the reconciler: disabled, Restart=no")
    features.free_port_8080(ctx)
    _verify(ctx)


def refresh(ctx):
    """The root-owned files only, as this version writes them: no packages, no
    network, no service started or stopped. Run by install, and by the root
    worker after an update (a refresh_feature job)."""
    ctx.write_root_file(DROPIN, DROPIN_TEXT)
    ctx.run("systemctl", "daemon-reload")
    ctx.install_helper(HELPER)
    return ctx.step("adsb-configure: pins the connected SDR before each start")


def _verify(ctx):
    """What the station now has, read back: the package's config file, which
    the configure helper edits and must never have to create."""
    if ctx.dry_run:
        return ctx.step("verify (dry run)")
    if not os.path.exists(ENV_FILE):
        ctx.step("verify", ok=False, error=f"{ENV_FILE} is missing after the install")
        raise RuntimeError("dump1090-fa config missing")
    return ctx.step("verify: dump1090-fa installed; connect an RTL-SDR to ADS-B in STATION, the aircraft show in TRAFFIC")


def remove(ctx):
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    ctx.remove_file(DROPIN)
    ctx.remove_file(str(privileges.helper_path(HELPER)))
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("ADS-B removed: dump1090-fa stopped and disabled; the package is kept")
