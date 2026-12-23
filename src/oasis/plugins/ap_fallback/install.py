"""Install and remove the Wi-Fi access-point fallback. Run as root by the worker.

One onboard radio is either a client or an access point, never both. On boot
NetworkManager joins any saved network in range; oasis-netwatch waits, and if
no client link comes up it raises the OASIS-AP hotspot. A client link lost for
good falls back to the AP too. Rejoining a network happens on reboot, from
Setup's Wi-Fi section or from the masthead Wi-Fi picker (Wi-Fi control, its
API and oasis-netctl, are core since 2.150).

What it installs:
  - the NetworkManager OASIS-AP profile: WPA2, 10.42.0.1/24, DHCP for clients
  - oasis-netwatch + oasis-netwatch.service: the boot decision and drop monitor
  - avahi-daemon, so the station answers at http://<hostname>.local:8083

The AP's SSID and password are public by design (an EmComm hotspot): OASIS /
oasis-emcomm.
"""
import shutil
from importlib import resources
from pathlib import Path

from oasis.common import privileges

AP_CON = "OASIS-AP"               # core's Wi-Fi API names it too (server/api_wifi.py; a test holds them equal)
AP_ADDR = "10.42.0.1/24"
DEFAULT_SSID = "OASIS"
DEFAULT_PSK = "oasis-emcomm"
CHANNEL = 6
FALLBACK_IFACE = "wlan0"
UNIT = "oasis-netwatch.service"
UNIT_PATH = Path("/etc/systemd/system") / UNIT
NETWATCH_NAME = "oasis-netwatch"


def _netwatch_path():
    return Path(privileges.declared()["helper_dir"]) / NETWATCH_NAME


# No Restart=: the reconciler keeps it running while the plugin is installed
# (the manifest's keep_running; decision 15). Until it existed this unit
# carried Restart=on-failure, so a crashed watcher left no AP fallback.
UNIT_TEXT = """[Unit]
Description=OASIS Wi-Fi AP fallback watcher (prefer known Wi-Fi, else raise the OASIS AP)
After=NetworkManager.service
Wants=NetworkManager.service

[Service]
Type=simple
ExecStart={exec_start}

[Install]
WantedBy=multi-user.target
"""


def wifi_iface(ctx):
    """The Wi-Fi interface, asked of NetworkManager. wlan0 is a Pi name; an
    x86 box calls its radio e.g. wlp58s0, and an AP bound to a device that does
    not exist installs cleanly and never beacons. wifi-p2p devices are skipped."""
    r = ctx.run("nmcli", "-t", "-f", "DEVICE,TYPE", "device", check=False)
    for line in (r.stdout or "").splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[1].strip() == "wifi":
            return parts[0].strip()
    return FALLBACK_IFACE


def _prep_radio(ctx):
    """An AP will not beacon on a soft-blocked radio or with the regulatory
    domain unset (country 00), the usual reason it is "up" and invisible.
    The country comes from the station settings."""
    ctx.run("rfkill", "unblock", "wifi", check=False)
    country = (ctx.settings.get("country") or "").upper()
    if not country:
        return ctx.step("radio", ok=False, error="the station has no country set")
    if shutil.which("raspi-config"):
        ctx.run("raspi-config", "nonint", "do_wifi_country", country, check=False)
    iw = shutil.which("iw") or "/usr/sbin/iw"
    ctx.run(iw, "reg", "set", country, check=False)
    return ctx.step(f"radio unblocked, regulatory domain {country}")


def _avahi(ctx):
    if shutil.which("avahi-daemon") or Path("/usr/sbin/avahi-daemon").exists():
        ctx.run("systemctl", "enable", "--now", "avahi-daemon", check=False)
        return ctx.step("avahi-daemon")
    r = ctx.run("apt-get", "install", "-y", "avahi-daemon", check=False)
    if r.returncode != 0:
        # Not fatal: the station is still reachable at 10.42.0.1 on the AP.
        return ctx.step("avahi-daemon", ok=False,
                        error="could not install avahi-daemon; <hostname>.local will not resolve")
    ctx.run("systemctl", "enable", "--now", "avahi-daemon", check=False)
    return ctx.step("avahi-daemon")


def _ap_profile(ctx, iface):
    ctx.run("nmcli", "connection", "delete", AP_CON, check=False)
    ctx.run("nmcli", "connection", "add", "type", "wifi", "ifname", iface,
            "con-name", AP_CON, "autoconnect", "no", "ssid", DEFAULT_SSID)
    # 2.4 GHz with a fixed channel: brcmfmac AP mode is more reliable than with
    # an auto-selected one. WPA2-only (RSN/CCMP): a mixed mode makes Windows and
    # Android fall back to the WPS-PIN flow instead of asking for the password.
    ctx.run("nmcli", "connection", "modify", AP_CON,
            "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
            "802-11-wireless.channel", str(CHANNEL),
            "ipv4.method", "shared", "ipv4.addresses", AP_ADDR,
            "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.proto", "rsn",
            "wifi-sec.pairwise", "ccmp", "wifi-sec.group", "ccmp",
            "wifi-sec.pmf", "disable", "wifi-sec.psk", DEFAULT_PSK)
    return ctx.step(f"AP profile {AP_CON}: SSID {DEFAULT_SSID}, WPA2, {AP_ADDR.split('/')[0]}")


def _helpers(ctx, iface):
    repl = {"__AP_CON__": AP_CON, "__IFACE__": iface}
    source = resources.files("oasis.plugins.ap_fallback") / NETWATCH_NAME
    text = source.read_text()
    for k, v in repl.items():
        text = text.replace(k, v)
    ctx.write_root_file(_netwatch_path(), text, 0o755)
    return ctx.step("fallback watcher")


def _service(ctx):
    ctx.write_root_file(UNIT_PATH, UNIT_TEXT.format(exec_start=_netwatch_path()), 0o644)
    ctx.run("systemctl", "daemon-reload")
    ctx.run("systemctl", "enable", UNIT)
    # restart, not "enable --now": a watcher already running (an upgrade)
    # would otherwise keep the old script.
    ctx.run("systemctl", "restart", UNIT)
    return ctx.step(f"{UNIT} enabled and (re)started")


def refresh(ctx):
    """The root-owned files only, as this version writes them: no packages, no
    network, no service started or stopped. Run by install, and by the root
    worker after an update (a refresh_feature job)."""
    _helpers(ctx, wifi_iface(ctx))
    ctx.write_root_file(UNIT_PATH, UNIT_TEXT.format(exec_start=_netwatch_path()), 0o644)
    ctx.run("systemctl", "daemon-reload")
    return ctx.step(f"{UNIT}: the watcher's new code runs from its next start")


def install(ctx):
    if not shutil.which("nmcli") and not ctx.dry_run:
        ctx.step("NetworkManager", ok=False, error="nmcli not found; NetworkManager is required")
        return
    iface = wifi_iface(ctx)
    for step in (_prep_radio, _avahi):
        step(ctx)
    for step in (_ap_profile, _helpers):
        if not step(ctx, iface):
            return
    _service(ctx)


def remove(ctx):
    """Remove the watcher; netctl is core's and stays. The OASIS-AP profile is KEPT: it is
    the station's off-grid way in, nothing else recreates it, and deleting it
    could strand a box that boots with no known Wi-Fi. `nmcli connection delete
    OASIS-AP` removes it by hand."""
    ctx.run("systemctl", "disable", "--now", UNIT, check=False)
    for path in (UNIT_PATH, _netwatch_path()):
        ctx.remove_file(path)
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("watcher removed; the OASIS-AP profile was kept")
