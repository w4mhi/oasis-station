"""Install and remove traffic: the traffic bus (oasis-traffic), the sources
host with its recorder (oasis-traffic-sources), and the TRAFFIC tab. Run as
root by the worker; the plugins that hear something require it (adsb, aprs,
nwr). Nothing to download: it runs on the venv.

Its two units are never enabled: the reconciler keeps them running while the
plugin is installed (manifest keep_running), the bus first. Remove stops and
deletes them; traffic.db (data/) is kept.
"""

from oasis.common import paths

BUS = "oasis-traffic.service"
SOURCES = "oasis-traffic-sources.service"
STATE = "oasis-state.service"
HEADER = "# Written by the OASIS traffic plugin (plugins/traffic/install.py); remove the plugin to remove it.\n"


def bus_unit(user, root, venv_python, data_dir):
    # Its own runtime directory: /run/oasis is oasis-state's and goes when oasis-state stops.
    return HEADER + f"""[Unit]
Description=OASIS traffic bus (what is heard on the air)
After={STATE}

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
RuntimeDirectory=oasis-traffic
ExecStart={venv_python} -m oasis.plugins.traffic
"""


def sources_unit(user, root, venv_python, data_dir):
    # It exits by itself when the installed traffic sources change; the reconciler starts it again.
    return HEADER + f"""[Unit]
Description=OASIS traffic sources (each plugin's adapter onto the traffic bus) and the recorder
After={BUS} {STATE}
Wants={BUS}

[Service]
Type=simple
User={user}
WorkingDirectory={root}
Environment=OASIS_DATA_DIR={data_dir}
ExecStart={venv_python} -m oasis.plugins.traffic.sources
"""


def install(ctx):
    return refresh(ctx)


def refresh(ctx):
    """The two units, as this version writes them."""
    user = (getattr(ctx, "payload", {}) or {}).get("user")
    if not user:
        return ctx.step("traffic units: no operator user given (run install to write them)")
    # The operator's venv, never sys.executable: the root worker runs a copy on the system Python.
    root = paths.install_root()
    args = (user, root, root / ".venv" / "bin" / "python", paths.data_dir())
    ctx.write_root_file(f"/etc/systemd/system/{BUS}", bus_unit(*args))
    ctx.write_root_file(f"/etc/systemd/system/{SOURCES}", sources_unit(*args))
    ctx.run("systemctl", "daemon-reload")
    return ctx.step("the traffic bus and its sources, left to the reconciler while installed")


def remove(ctx):
    for unit in (SOURCES, BUS):
        ctx.run("systemctl", "stop", unit, check=False)
        ctx.remove_file(f"/etc/systemd/system/{unit}")
    ctx.run("systemctl", "daemon-reload", check=False)
    ctx.step("traffic removed: the bus and its sources stopped; traffic.db is kept")
