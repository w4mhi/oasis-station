"""Optional features: plugins (src/oasis/plugins/<id>/) and country packs
(src/oasis/countries/<cc>/, kind "country": what is country-bound, e.g. the US
pack's FCC lookup and ICS forms). Both declare themselves the same way, are
installed by the same worker and serve their web files the same way, at
/plugins/<id>/ and /countries/<cc>/ (folder() and base_url()).

A plugin declares itself in manifest.json:

    id                         the folder name; Setup shows the text
                               <id>.title and <id>.summary from its
                               configuration/<id>/languages/<lang>.json
    kind                       "platform" | "radio" | ...
    group                      where Setup lists it (GROUPS): "country", "boards" (what
                               lets the station talk to a device), "services", "station"
                               (the machine itself), "power" (what watches the station's
                               power: the battery), "screen" (what its own display shows:
                               one of them), "shared" (installed for others)
    countries                  "*" or a list of country codes it is offered in
    linux_only                 true when it needs systemd / NetworkManager
    install, remove            "module:function" run as root by the worker
    routes                     "module:attribute" Flask blueprint (optional)
    access                     {"METHOD /api/rule": "open" | "approved" | "master"}: each
                               write's level (server/access.py); a write not listed is master
    masthead                   [{"module": url, "css": url, "slot": "clock"}] items for the
                               layout: mount(slot, layout) in the network tile, or in the
                               clock's bottom-right with "slot": "clock" (SOUND)
    speaks                     [{"kind", "module"}]: what it can say aloud; the speech
                               plugin's player loads each module (start(voice)) and
                               plays what it hands over, if this screen speaks that kind
                               ("kiosk_text": the drawer's words on the kiosk, key
                               <id>.speak.<kind>.kiosk)
    map_layers                 [{"id", "module"}]: what it draws on the traffic map; the
                               map imports each module and calls mount(ctx) (OVERLAYS)
    options                    {name: {"needs", "services", "install", "remove", "refresh",
                               "keep_running", "data", "downloads", "apt", "capabilities", "caution"}}:
                               finer nodes installed on their own as "<id>.<name>" (APRS's
                               FEED); each needs its plugin; its services are its own
    capabilities               what it provides once installed: names other code and
                               other features' needs use ("sdr", "gps")
    gpio_set                   "module:function": the GPIO pins its settings hold; Setup
                               refuses a board (its "gpio") that takes one of them
    setup                      true: its settings in Setup once installed, under its
                               row, from web/setup.html (markup), setup.js (an ES module
                               exporting mount(container)) and setup.css; "section": a
                               section of its own instead (Bluetooth's pairing)
    ready                      "module:function" -> [text keys]: what its settings still
                               lack (Winlink's password); Setup shows NEEDS SETUP until empty
    conflicts                  features it cannot be installed beside (one HAT on the header:
                               the DRAWS and the DRA-Pi), declared on both; Setup will not
                               queue one while the other is installed or queued
    reboot                     true: installing or removing it takes effect after a reboot
                               (a HAT's overlay); Setup's queue says so before it runs
    caution                    true: Setup shows CAUTION on its row and the text <id>.caution
                               first in its detail, before anyone installs it (an option too)
    detect                     {method: "module:Class"} detection methods the plugin
                               brings to oasis-detect (a kind in hardware.json that
                               names this plugin may use them); loaded only while
                               the plugin is installed
    provides                   calls oasis-detect answers for this plugin, through
                               oasis-state: {"handler": "module:Class", "calls": [...],
                               "activity": [...] retained topics cleared when the
                               provider goes, "retained": [...], "logged": [...]}
    publishes                  {"retained", "logged", "activity", "calls"}: topics the plugin's
                               own processes publish to oasis-state (netwatch's Wi-Fi state,
                               oasis-nwr's flow) and calls they provide, with no provider
                               in oasis-detect
    services                   the hardware services (hardware.json) this plugin runs:
                               {service: {"units": [systemd units, the first decides
                               whether it runs], "page": url, "configure": helper}};
                               STATION draws them after the service, then the page;
                               the reconciler runs the helper (from "helpers") with
                               the feeding device before it starts the units; "flow":
                               a topic the plugin's provider publishes (in "activity")
                               whose data["flowing"] says whether the device's stream
                               carries anything: false while running is SILENT;
                               "settings": {"file": under data/, "station": [keys]}:
                               what a service that runs alone is configured from; a
                               change restarts it (Winlink's password, callsign, grid);
                               "print": a module (python -m <it> --print, as the
                               operator) saying an operator file it writes at start,
                               for DIAG's DIFFERS (Pat's config); "journal": units
                               DIAG reads and follows with the service, never judged
    keep_running               units the reconciler keeps running while the plugin
                               is installed, with no device (netwatch); an option's
                               while the option is (receiver.dmr)
    chain_units                a radio chain's units, each instance (the ax25 plugin's
                               oasis-kissbridge@0...): granted in sudoers; the reconciler
                               runs them with a service whose manifest says "chain"
                               (hardware.json's kind "chain", hardware.chain);
                               "{slot}" in a name: one per CAT slot (0..7)
    retired                    units the plugin ran under an old name: granted, and
                               stopped by the reconciler if found running
    helpers                    {name: {"source": path in the plugin, "args": "*"}}:
                               root helpers granted in sudoers, like privileges.json's
    data                       [{"id", "kind", "max_age_days", "size", "status", "refresh"}]:
                               the datasets it keeps, on the DATA card and refreshed by
                               the pass (common/datasets.py)
    core_rows                  {row: "module:function"}: a row of the masthead's CORE card it
                               reports (APRS Position: GrayWolf's position log), asked on
                               every sample (common/status.py)
    refresh                    "module:function": rewrites the root-owned files after an
                               update (no packages, nothing started)
    system_python              {module: Debian package}: what its daemon imports on the
                               system Python (numpy); never reachable from the web server
    safety                     {"battery": module}: a battery reader oasis-safety runs as its
                               child on the system Python while the plugin is installed
                               (common/battery.py judges what it says; the victron plugin)
    panels                     dashboard panels it brings, from web/panel/ (layout.json
                               places them)
    handbook                   [{"page", "group", "order", "stub"?}]: its handbook pages,
                               in web/handbook/ (common/handbook.py lists them)
    connect_ports              ports the browser opens itself (the CSP's connect-src)
    frame_ports                ports its panel frames (the CSP's frame-src: Pat's UI)
    traffic                    {"source": "module:Class"}: what it hears, onto the traffic
                               bus, run in oasis-traffic-sources
    apt                        the Debian packages it installs (ctx.apt_install() with no
                               arguments): the one list, which the offline bundle carries
    apt_sources                extra apt repositories its packages come from (FlightAware's,
                               trixie-backports): [{"base", "suite", "components", "arches",
                               "for" (the distribution's suite, else "suite"), "packages"
                               (only these taken from it)}], read by the bundle builder;
                               online, the feature adds the source itself
    downloads                  {name: {"version", "files": {dpkg arch: {"url", "sha256"}}}}:
                               every file it fetches, pinned (never "latest"); ctx.download
                               uses the bundle's copy or fetches it, checking the sha256
    bundle                     [{"file", "build", "max_age_days"}]: a file it prebuilds for the
                               offline stick: create-oasis-offline runs build ("module:
                               function", (dest, log)) on the build machine, again once
                               older than max_age_days, and puts it at bundle/<file>,
                               where the feature's installer looks (the FCC database)
    backup                     [{"id", "path", "owner"}]: what of its own lives outside data/
                               and backup copies with it ("~/" the operator's home; owner
                               "operator" or a user): GrayWolf's /var/lib/graywolf, Pat's mailbox
    winlink_inquiry            {request id: "module:function"}: a Winlink reply WINLINK's
                               APPLY hands over (satellites: keps, the orbits)
    storage                    [{"id", "path", "budget_bytes"}]: a part of its folder in data/
                               that DIAG's STORAGE lists on its own, against its budget (the
                               code's own constant: a test holds the two together)
    gpio                       the BCM pins it holds on the 40-pin header (I2C 2 and 3
                               shared): a fan's pin is refused while another holds it
    suites                     the distribution releases it exists for (/etc/os-release
                               VERSION_CODENAME; speech: trixie, no onnxruntime on noble)
    arches                     the dpkg architectures it exists for (dump1090-fa: arm only)
    voices                     [{"id", "model", "config"}]: the voices speech installs, each a
                               model's name and the two downloads that make it
    roots, forms               user-file folders and form kinds it adds
    needs                      what it cannot work without: a feature id, a capability
                               or "country:<cc>" (common/graph.py). Setup installs what
                               is missing first (asks when several could provide it),
                               the worker refuses to install without it, and one still
                               needed is never removed
    band_plans                 a country pack's band plan ids (configuration/<pack>/band-plans/<id>.json)
    same                       a country pack's SAME table (the nwr plugin's names)
    defaults                   a country pack's station settings it proposes ({"units", "aprs_frequency", "voice"}):
                               a new country puts them in place of values still at the old one's

Core is the bus and the matcher: anything found from catalogue data alone (USB
ids, sound card names) needs no plugin. A device that needs code of its own (a
protocol to speak, a tool to drive, an action to take) is a plugin.

INSTALLED is a per-host fact in state.db's `installed` table, written only by
the server (the operator's process). The root worker never touches state.db:
SQLite files created by root would lock the operator out of their own data.
The worker reports a result; the server records it.
"""
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from oasis import __version__
from oasis.common import codecopy, db, paths, privileges

MANIFEST_KEYS = {"id", "kind", "group", "countries", "install", "remove"}
GROUPS = ("country", "boards", "services", "station", "power", "screen", "shared")


class UnknownFeature(LookupError):
    pass


def plugins_dir():
    return Path(str(paths.package_files() / "plugins"))


def countries_dir():
    return Path(str(paths.package_files() / "countries"))


def _manifest_paths():
    return sorted(plugins_dir().glob("*/manifest.json")) + sorted(countries_dir().glob("*/manifest.json"))


def folder(feature):
    """The feature's folder: plugins/<id> or countries/<cc>."""
    kind = "countries" if manifest(feature).get("kind") == "country" else "plugins"
    return Path(str(paths.package_files() / kind)) / feature


def base_url(feature):
    """Where its own web files are served (its web/ folder)."""
    kind = "countries" if manifest(feature).get("kind") == "country" else "plugins"
    return f"/{kind}/{feature}"


@lru_cache(maxsize=1)
def manifests():
    """{id: manifest} for every plugin and country pack shipped with this oasis."""
    found = {}
    for path in _manifest_paths():
        m = json.loads(path.read_text())
        missing = MANIFEST_KEYS - m.keys()
        if missing:
            raise ValueError(f"{path}: manifest is missing {sorted(missing)}")
        if m["id"] != path.parent.name:
            raise ValueError(f"{path}: id {m['id']!r} does not match its folder")
        if (m["kind"] == "country") != (path.parent.parent.name == "countries"):
            raise ValueError(f"{path}: a country pack lives in countries/, and only there")
        if m["group"] not in GROUPS:
            raise ValueError(f"{path}: group {m['group']!r} is not one of {GROUPS}")
        if m["id"] in found:
            raise ValueError(f"{path}: id {m['id']!r} is taken")
        found[m["id"]] = m
    return found


def detection_plugins():
    """{id: manifest} for plugins that contribute to oasis-detect. When one of
    these is installed or removed, oasis-detect restarts to load or drop it."""
    return {pid: m for pid, m in manifests().items() if m.get("detect") or m.get("provides")}


def provided():
    """What every shipped plugin may provide, merged: {"calls", "activity",
    "retained", "logged"} as sets. oasis-state accepts these from a provider."""
    out = {"calls": set(), "activity": set(), "retained": set(), "logged": set()}
    for m in manifests().values():
        for key, values in out.items():
            values.update(m.get("provides", {}).get(key, []))
            values.update(m.get("publishes", {}).get(key, []))
    return out


def service_providers():
    """{service: {"plugin", "units", "page", "flow", "panel", "configure", "settings", "chain", "ax25_callsign",
    "ax25_frequency", "args", "files", "print", "journal"}} for every
    hardware service a shipped plugin runs, installed or not. One plugin per service.
    "plugin" may be an option; the spec is always read from the manifest declaring it."""
    by_option = {svc: oid for oid, o in options().items() for svc in o.get("services", [])}
    out = {}
    for pid, m in manifests().items():
        for svc, spec in m.get("services", {}).items():
            if svc in out:
                raise ValueError(f"service {svc!r} is run by both {out[svc]['plugin']} and {pid}")
            # An option's service is installed with the option (APRS's FEED).
            out[svc] = {"plugin": by_option.get(svc, pid), "units": list(spec.get("units", [])),
                        "page": spec.get("page"), "flow": spec.get("flow"), "panel": spec.get("panel"),
                        "configure": spec.get("configure"), "settings": spec.get("settings"),
                        "chain": bool(spec.get("chain")), "ax25_callsign": spec.get("ax25_callsign"),
                        "ax25_frequency": spec.get("ax25_frequency"), "args": spec.get("args"),
                        "files": list(spec.get("files", [])), "print": spec.get("print"),
                        "journal": list(spec.get("journal", []))}
    return out


def granted_units():
    """Every unit a shipped plugin may have the reconciler start or stop: its
    services' units and its keep_running ones. Granted in sudoers whether or
    not installed, so a grant never lags an install."""
    from oasis.common import hardware
    out = set()
    for m in manifests().values():
        for svc, spec in m.get("services", {}).items():
            if not hardware.automatic(svc):          # gpsd: the plugin's and hotplug's, never the reconciler's
                out.update(spec.get("units", []))
        out.update(m.get("keep_running", []))
        for o in m.get("options", {}).values():
            out.update(o.get("keep_running", []))        # an option's own (receiver.dmr's oasis-dmr)
        out.update(m.get("chain_units", []))        # a radio chain's (the ax25 plugin's), per instance
        out.update(m.get("retired", []))            # an old name, granted so the reconciler can stop it
    return sorted(u if "." in u else f"{u}.service" for u in hardware.every_slot(out))


def slot_units():
    """Every slot's instance of the per-device units (CAT's, and the radio
    chains numbered from a slot), chain units first: only the reconciler runs
    them, so one running that no service owns now is left over (its radio set
    back to none, or disconnected) and is stopped."""
    from oasis.common import hardware
    chain, own = set(), set()
    for m in manifests().values():
        chain.update(u for u in m.get("chain_units", []) if "{slot}" in u)
        for svc, spec in m.get("services", {}).items():
            if hardware.per_device(svc):
                own.update(u for u in spec.get("units", []) if "{slot}" in u)
    name = lambda u: u if "." in u else f"{u}.service"
    return [name(u) for u in hardware.every_slot(chain)] + [name(u) for u in hardware.every_slot(own)]


def battery_reader(installed):
    """(feature, module) of the installed plugin's battery reader (manifest "safety"), or (None, None)."""
    return next(((pid, m["safety"]["battery"]) for pid, m in sorted(manifests().items())
                 if pid in installed and (m.get("safety") or {}).get("battery")), (None, None))


def retired_units():
    """Units a plugin no longer runs under that name (manifest "retired"): the
    reconciler stops one it finds running, once after an update."""
    return sorted(u if "." in u else f"{u}.service" for m in manifests().values() for u in m.get("retired", []))


def granted_helpers():
    """{name: spec} of every shipped plugin's root helpers, sources resolved
    from the src tree (privileges.json's helpers are relative to src too)."""
    out = {}
    for pid, m in manifests().items():
        for name, spec in m.get("helpers", {}).items():
            out[name] = dict(spec, source=str(folder(pid).relative_to(Path(str(paths.package_files()))) / spec["source"]))
    return out


def options():
    """{"<plugin>.<option>": node} for every option a plugin declares (manifest
    "options"): a finer node of the feature graph, installed on its own
    (APRS's FEED). It needs its plugin, and whatever it declares."""
    out = {}
    for pid, m in manifests().items():
        for name, o in m.get("options", {}).items():
            oid = f"{pid}.{name}"
            out[oid] = {**o, "id": oid, "parent": pid, "kind": m["kind"], "countries": m["countries"],
                        "linux_only": m.get("linux_only", False), "needs": [pid, *o.get("needs", [])]}
    return out


def nodes():
    """Every node of the feature graph: plugins, country packs, options."""
    return {**manifests(), **options()}


def manifest(feature):
    m = manifests().get(feature) or options().get(feature)
    if m is None:
        raise UnknownFeature(feature)
    return m


def pinned(m):
    """{name: version} of the downloads a manifest (or an option) pins."""
    return {name: spec["version"] for name, spec in (m.get("downloads") or {}).items()}


def offered(country):
    """Plugins Setup offers for this station's country."""
    return [m for m in manifests().values()
            if m["countries"] == "*" or country in m["countries"]]


def gpio_held(ids):
    """{pin: [feature ids]} the given features declare (manifest "gpio")."""
    ms, out = manifests(), {}
    for fid in ids:
        for pin in ms.get(fid, {}).get("gpio", []):
            out.setdefault(pin, []).append(fid)
    return out


def gpio_set(ids):
    """{pin: [feature ids]} the given features' own settings hold (manifest
    "gpio_set": "module:function"), such as the pin a fan was set on."""
    ms, out = manifests(), {}
    for fid in ids:
        ref = ms.get(fid, {}).get("gpio_set")
        for pin in entry(ref)() if ref else []:
            out.setdefault(pin, []).append(fid)
    return out


def installed(conn):
    """Ids of the features (plugins, packs, options) installed on THIS host."""
    known = nodes()
    return {c for c in db.installed_components(conn) if c in known}


def installed_now():
    """Installed plugins, or none when the station has no data directory yet."""
    if not paths.data_dir().is_dir():
        return set()
    conn = db.connect()
    try:
        return installed(conn)
    finally:
        conn.close()


def future():
    """Hardware no plugin brings yet (configuration/core/future.json): [{"id",
    "group"}], listed by Setup as FUTURE RELEASE."""
    with open(paths.config("core", "future.json")) as f:
        return json.load(f)["features"]


def missing_settings(feature):
    """Text keys of what an installed feature's settings still lack (manifest
    "ready"); [] when complete, or when it cannot tell (Setup never blocks on it)."""
    ref = manifest(feature).get("ready")
    if not ref:
        return []
    try:
        return [str(k) for k in entry(ref)()]
    except Exception:       # a broken check must not take the Setup page down
        return []


def entry(ref):
    module, _, attr = ref.partition(":")
    return getattr(importlib.import_module(module), attr)


# -- run by the root worker ---------------------------------------------------

class Context:
    """What an installer gets: a logger, a command runner, the station settings,
    and helpers for the root-owned files every plugin needs."""

    def __init__(self, log, settings, dry_run=False):
        self.log = log
        self.settings = settings
        self.dry_run = dry_run
        self.steps = []
        self.manifest = {}              # the feature's own, set by _job

    def step(self, name, ok=True, error=None, reboot=False):
        """One step's outcome. reboot: the change takes effect only after a
        reboot (a config.txt overlay); the operator reboots, never oasis."""
        self.steps.append({"name": name, "ok": ok, **({"error": error} if error else {}),
                           **({"reboot": True} if reboot else {})})
        self.log(f"{'OK  ' if ok else 'FAIL'} {name}" + (f": {error}" if error else ""))
        return ok

    def run(self, *argv, input=None, check=True, timeout=120, env=None):
        self.log("$ " + " ".join(argv))
        if self.dry_run:
            return subprocess.CompletedProcess(argv, 0, "", "")
        r = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, **env} if env else None)
        for line in (r.stdout + r.stderr).splitlines():
            self.log("  " + line)
        if check and r.returncode != 0:
            raise RuntimeError(f"{argv[0]} exited {r.returncode}: {(r.stderr or r.stdout).strip()[:200]}")
        return r

    def apt_install(self, *packages, os_release="/etc/os-release"):
        """Install Debian packages, by default the feature's own (manifest
        "apt": the one list, which the offline bundle carries too), from the
        bundled repository for this machine's distribution
        (bundle/apt/<id>-<suite>-<arch>/) when the bundle has one, otherwise
        from the system's own sources (the network).

        With the bundle, apt reads ONLY that repository: nothing is fetched, apt
        takes just what is missing, and nothing installed is downgraded."""
        packages = packages or tuple(self.manifest.get("apt", []))
        repo = bundled_apt_repo(_os_release(os_release), self._dpkg_arch())
        opts = []
        if repo is not None and _from_copy() and not codecopy.pinned(repo):
            # [trusted=yes] below: apt checks each .deb against Packages, so Packages must be
            # the one install.sh saw; the bundle sits in the operator's tree.
            self.step("apt", ok=False, error=f"the bundle's {repo.name} changed since install.sh: "
                                             "run bash install.sh --sync")
            raise RuntimeError("the bundled apt repository is not the one install pinned")
        if repo is not None:
            self.log(f"apt: bundled repository {repo.name}")
            sources = Path(tempfile.gettempdir()) / "oasis-bundle.list"
            if not self.dry_run:
                sources.write_text(f"deb [trusted=yes] file:{repo} ./\n")
            # Sandbox user root: _apt cannot enter a 0700 home where the bundle sits; the
            # only source is this pinned file: repository, so no network method runs.
            opts = ["-o", f"Dir::Etc::SourceList={sources}", "-o", "Dir::Etc::SourceParts=/nonexistent",
                    "-o", "APT::Get::List-Cleanup=0", "-o", "APT::Sandbox::User=root"]
        else:
            self.log("apt: no bundled repository for this system; installing from the network")
        # The worker has no terminal: noninteractive, or debconf fills the log
        # with frontends it cannot start.
        quiet = {"DEBIAN_FRONTEND": "noninteractive"}
        self.run("apt-get", *opts, "update", timeout=600, env=quiet)
        self.run("apt-get", *opts, "install", "-y", "--no-install-recommends", *packages, timeout=1200, env=quiet)

    def apt_upgrade(self, packages, flag="/run/reboot-required"):
        """UPDATE: these packages brought to the candidate of the system's own
        sources (where the check found it), never the bundle's. Only installed
        ones move. Debian's reboot flag appearing is a reboot step."""
        if not packages:
            return None
        quiet = {"DEBIAN_FRONTEND": "noninteractive"}
        before = Path(flag).exists()
        self.run("apt-get", "update", check=False, timeout=600, env=quiet)      # offline: the lists as they are
        r = self.run("apt-get", "install", "-y", "--only-upgrade", "--no-install-recommends",
                     "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
                     "--no-remove", "-o", "DPkg::Lock::Timeout=60", *packages,
                     check=False, timeout=1200, env=quiet)
        if r.returncode != 0:           # offline with newer candidates known: the pins still go on
            lines = (r.stderr or r.stdout or "").strip().splitlines()
            return self.step("packages not upgraded: they wait for a link" + (f" ({lines[-1][:120]})" if lines else ""))
        reboot = not self.dry_run and not before and Path(flag).exists()
        return self.step("packages up to date" + ("; reboot for them to take effect" if reboot else ""), reboot=reboot)

    def bundled_repo(self, os_release="/etc/os-release"):
        """The bundle's apt repository for this machine, or None (installing
        from the network)."""
        return bundled_apt_repo(_os_release(os_release), self._dpkg_arch())

    def download(self, name):
        """A file the feature declares (manifest "downloads": a pinned version,
        a URL and a sha256 per architecture), for this machine: the offline
        bundle's copy when the stick carries it, else fetched. Either way its
        sha256 is checked. A feature fetches nothing it has not declared."""
        spec = self.manifest.get("downloads", {}).get(name)
        if spec is None:
            raise RuntimeError(f"{name} is not a declared download of this feature")
        arch = self._dpkg_arch()
        f = spec["files"].get(arch)
        if f is None:
            self.step(name, ok=False, error=f"{name} {spec['version']} has no build for {arch}")
            raise RuntimeError(f"no {name} for {arch}")
        filename = f["url"].rsplit("/", 1)[-1]
        bundled = paths.install_root() / "bundle" / "downloads" / name / filename
        if self.dry_run:
            self.log(f"would use {bundled} or fetch {f['url']}")
            return bundled
        if bundled.is_file() and _sha256(bundled) == f["sha256"]:
            self.log(f"{name} {spec['version']}: from the bundle")
            return bundled
        dest = Path(tempfile.mkdtemp()) / filename
        r = self.run("curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
                     "--connect-timeout", "30", "--output", str(dest), f["url"], check=False, timeout=600)
        if r.returncode != 0:
            self.step(name, ok=False, error=f"{name} {spec['version']} is not in the bundle and could not be "
                                            f"downloaded: this needs the internet")
            raise RuntimeError(f"{name} not downloaded")
        if _sha256(dest) != f["sha256"]:
            dest.unlink()
            self.step(name, ok=False, error=f"{filename} does not match its sha256")
            raise RuntimeError(f"{name}: wrong sha256")
        return dest

    def _dpkg_arch(self):
        try:
            r = subprocess.run(["dpkg", "--print-architecture"], capture_output=True, text=True, timeout=10)
            return r.stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None

    def write_root_file(self, dest, content, mode=0o644):
        """Write a root-owned file atomically."""
        self.log(f"write {dest} ({oct(mode)})")
        if self.dry_run:
            return
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.tmp")
        tmp.write_text(content)
        os.chmod(tmp, mode)
        os.chown(tmp, 0, 0)
        tmp.replace(dest)

    def remove_file(self, path):
        self.log(f"remove {path}")
        if not self.dry_run:
            Path(path).unlink(missing_ok=True)

    def install_helper(self, name, replacements=None):
        """Copy a declared helper into the root-owned helper directory."""
        target = privileges.helper_path(name)
        source = Path(str(paths.package_files())) / privileges.all_helpers()[name]["source"]
        text = source.read_text()
        for k, v in (replacements or {}).items():
            text = text.replace(k, v)
        self.write_root_file(target, text, 0o755)
        return target


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _os_release(path, sources="/etc/apt/sources.list.d"):
    """{"id": ..., "suite": ...} from /etc/os-release. Raspberry Pi OS says debian:
    its raspi source names it "raspios" (its own builds differ from Debian's)."""
    fields = {}
    try:
        for line in Path(path).read_text().splitlines():
            key, _, value = line.partition("=")
            fields[key] = value.strip().strip('"')
    except OSError:
        pass
    distro = fields.get("ID", "")
    if distro == "debian" and any((Path(sources) / f).exists() for f in ("raspi.sources", "raspi.list")):
        distro = "raspios"
    return {"id": distro, "suite": fields.get("VERSION_CODENAME", "")}


def _from_copy():
    """True in the root worker running the root-owned copy (common/codecopy.py)."""
    import oasis
    return codecopy.running_from_copy(oasis.__file__)


def bundled_apt_repo(release, arch, root=None):
    """The bundle's apt repository for this system, or None."""
    if not release.get("id") or not release.get("suite") or not arch:
        return None
    base = Path(root) if root else paths.install_root() / "bundle" / "apt"
    ids = [release["id"], "debian"] if release["id"] == "raspios" else [release["id"]]   # a stick before 2.332.24
    for distro in ids:
        repo = base / f"{distro}-{release['suite']}-{arch}"
        if (repo / "Packages").is_file():
            return repo
    return None


def country_defaults(country):
    """The station settings a country's pack proposes (manifest "defaults"), {} with none."""
    for m in manifests().values():
        if m.get("kind") == "country" and country in m.get("countries", []):
            return dict(m.get("defaults") or {})
    return {}


def _settings():
    """Station settings for an installer, read without writing (the worker is root)."""
    conn = db.connect_readonly()
    try:
        return db.station_settings(conn)
    finally:
        conn.close()


def watched_units():
    """Every unit oasis supervises: the plugins' and core's own."""
    from oasis.common import units
    core = [units.SERVER, units.STATE, units.DETECT, units.SAFETY, units.WEBSSH, units.REFRESH_SERVICE]
    return sorted({*granted_units(), *core})


_PACKAGE_DIRS = ("/usr/", "/lib", "/bin/", "/sbin/", "/opt/")


def stale_programs(units, run, proc="/proc", cgroups="/sys/fs/cgroup"):
    """{unit: sorted paths} of running units that still map a replaced file:
    a "(deleted)" mapping under a package's or oasis's own directory (never
    memfd, /tmp, /dev, /run, /var, /home, SysV). Reads only; never raises."""
    out = {}
    try:
        r = run("systemctl", "show", "-p", "Id", "-p", "ControlGroup", *units, check=False)
        if r.returncode != 0:
            return {}
        blocks = [dict(l.split("=", 1) for l in b.splitlines() if "=" in l) for b in r.stdout.split("\n\n")]
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    for b in blocks:
        unit, cg = b.get("Id"), b.get("ControlGroup")
        if not unit or not cg:
            continue                # not running
        paths = set()
        try:
            pids = (Path(str(cgroups) + cg) / "cgroup.procs").read_text().split()
        except OSError:
            continue
        for pid in pids:
            try:
                lines = (Path(proc) / pid / "maps").read_text(errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                f = line.split(None, 5)
                if len(f) == 6 and f[5].endswith(" (deleted)"):
                    path = f[5][:-len(" (deleted)")]
                    if path.startswith(_PACKAGE_DIRS):
                        paths.add(path)
        if paths:
            out[unit] = sorted(paths)
    return out


def _quiet_run(*argv, check=False):
    """A read-only command with nothing in the job's log (Context.run would log every unit OASIS writes or supervises)."""
    return subprocess.run(argv, capture_output=True, text=True, timeout=30)


def _stale_now(run=None):
    """One snapshot, or {} on any error: the check never fails the update."""
    try:
        return stale_programs(watched_units(), run or _quiet_run)
    except Exception:
        return {}


def _still_running_step(ctx, before, after):
    new = sorted(u for u, paths in after.items() if set(paths) - set(before.get(u, ())))
    if new:
        named = ", ".join(new[:6]) + (f" and {len(new) - 6} more" if len(new) > 6 else "")
        ctx.step(f"still running what this update replaced: {named}; reboot for it to take effect", reboot=True)


def _job(action, payload, log):
    feature = payload.get("feature")
    m = manifest(feature)
    ctx = Context(log, _settings(), dry_run=bool(payload.get("dry_run")))
    ctx.payload = payload           # e.g. the operator's user, a refresh asked for
    ctx.manifest = m
    watch = action == "install" and payload.get("update") and not ctx.dry_run
    before = _stale_now() if watch else {}
    if action == "install" and payload.get("update"):
        ctx.apt_upgrade(tuple(m.get("apt", [])))        # its own declared packages, never names from the job
    entry(m[action])(ctx)
    if watch:
        _still_running_step(ctx, before, _stale_now())
    if action in ("install", "refresh"):
        regenerate_sudoers(ctx, payload.get("user"))
    return with_downloads(ctx.steps, m, payload) if action == "install" else ctx.steps


def with_downloads(steps, m, payload):
    """An install's steps, ending with what it downloaded: the ledger records it
    from the result (the root copy's manifest, not the recorder's). Not a
    dataset pass (refresh) nor a dry run: they install no download."""
    if payload.get("refresh") or payload.get("dry_run"):
        return steps
    return [*steps, {"name": "downloads", "ok": True, "downloads": pinned(m)}]


def _installed_or_just_done(feature):
    """For the worker, before an install: whether `feature` is installed. Its
    latest good install or remove decides (one queued just before this is not
    recorded yet); a failed job decides nothing; with none, the ledger."""
    from oasis.common import jobs
    q = jobs.queue_dir()
    for path in sorted(q.glob(f"*{jobs.RESULT_SUFFIX}"), reverse=True) if q.is_dir() else []:
        try:
            result = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        job = result.get("job") or {}
        if (result.get("ok") and (job.get("payload") or {}).get("feature") == feature
                and job.get("type") in ("install_feature", "remove_feature")):
            return job["type"] == "install_feature"
    conn = db.connect_readonly()
    try:
        return feature in installed(conn)
    finally:
        conn.close()


def install_job(payload, log):
    from oasis.common import graph
    feature = payload.get("feature")
    for need in graph.needs(feature):
        if not payload.get("dry_run") and not any(_installed_or_just_done(p) for p in graph.providers(need)):
            raise RuntimeError(f"{feature} needs {need}, and nothing installed provides it")
    return _job("install", payload, log)


def remove_job(payload, log):
    return _job("remove", payload, log)


def refresh_job(payload, log):
    """An installed plugin's root-owned files rewritten by this version
    (manifest "refresh"): an update never touches them otherwise."""
    return _job("refresh", payload, log)


def check_updates_job(payload, log):
    """The daily look (common/updates.py): apt's lists refreshed from the system's
    sources. Installs nothing; whoever reads apt afterwards needs no root."""
    ctx = Context(log, {}, dry_run=bool(payload.get("dry_run")))
    ctx.run("apt-get", "update", timeout=600, env={"DEBIAN_FRONTEND": "noninteractive"})
    ctx.step("apt lists refreshed")
    return ctx.steps


def stale(conn):
    """The installed features (options too) whose root-owned files an older
    version wrote: the ledger's version differs from this one, and it can refresh."""
    ms = nodes()
    return sorted(pid for pid, version in db.installed_components(conn).items()
                  if version != __version__ and ms.get(pid, {}).get("refresh"))


def free_port_8080(ctx):
    """Stop and disable lighttpd: dump1090-fa DEPENDS on it (SkyAware, on port
    8080), and 8080 is GrayWolf's. OASIS never uses SkyAware (aircraft are in
    TRAFFIC). Run by both installers, so their order does not matter: GrayWolf
    failed with "bind: address already in use" on .46 (2026-10-02), after an
    ADS-B install whose comment said lighttpd was only a Recommends."""
    if not ctx.dry_run and ctx.run("systemctl", "cat", "lighttpd.service", check=False).returncode != 0:
        return None                                  # not installed: nothing on 8080 to free
    ctx.run("systemctl", "disable", "--now", "lighttpd.service", check=False)
    return ctx.step("lighttpd (SkyAware) stopped and disabled: port 8080 is GrayWolf's")


def regenerate_sudoers(ctx, user):
    """Rewrite the sudoers file from privileges.json; never install an invalid one."""
    if not user:
        return ctx.step("sudoers", ok=False, error="no operator user given")
    text = privileges.sudoers_text(user, shutil.which("systemctl") or "/usr/bin/systemctl")
    if not ctx.dry_run and not privileges.validate(text):
        return ctx.step("sudoers", ok=False, error="generated sudoers failed visudo; not installed")
    ctx.write_root_file(privileges.declared()["sudoers_path"], text, 0o440)
    return ctx.step("sudoers")


# -- run by the server --------------------------------------------------------


def record_finished(conn, on_reboot=None, on_recorded=None):
    """Record every finished job not recorded yet, in the order they ran, and
    return whether the installed set changed.

    The root worker never writes state.db, so a job counts only once this
    process records it. Recording used to wait for the Setup page to read the
    job back: a tab closed mid-install left the plugin installed on disk and
    absent from the ledger. Now any Setup read, and oasis-web starting, records
    whatever finished. Job ids sort in the order the worker runs them;
    installer-queue/recorded.json remembers the last one recorded. on_reboot
    (feature) is called for each newly recorded job that succeeded and needs a
    reboot to take effect; on_recorded (feature) for every job recorded, done
    either way (the reconciler holds a plugin's services while its job runs)."""
    from oasis.common import jobs
    q = jobs.queue_dir()
    if not q.is_dir():
        return False
    mark = q / jobs.RECORDED
    try:
        through = json.loads(mark.read_text()).get("through", "")
    except (OSError, ValueError):
        through = ""
    before = installed(conn)
    last = through
    for path in sorted(q.glob(f"*{jobs.RESULT_SUFFIX}")):
        job_id = path.name[:-len(jobs.RESULT_SUFFIX)]
        if job_id <= through:
            continue
        try:
            result = json.loads(path.read_text())
        except (OSError, ValueError):
            break                                   # being written: next time
        job = result.get("job") or {}
        record_result(conn, job.get("type"), job.get("payload") or {}, result)
        if on_recorded:
            on_recorded((job.get("payload") or {}).get("feature"))
        if on_reboot and result.get("ok") and any(s.get("reboot") for s in result.get("steps", [])):
            on_reboot((job.get("payload") or {}).get("feature"))
        last = job_id
    if last != through:
        tmp = q / f".{jobs.RECORDED}.tmp"
        tmp.write_text(json.dumps({"through": last}))
        tmp.replace(mark)
    return installed(conn) != before


def _downloads_of(result):
    """What an install job says it downloaded (its "downloads" step), or None."""
    for step in result.get("steps") or []:
        if isinstance(step.get("downloads"), dict):
            return step["downloads"]
    return None


def record_result(conn, job_type, payload, result):
    """Record a finished job in the per-host ledger. Idempotent."""
    if not result.get("ok") or payload.get("dry_run"):
        return
    feature = payload.get("feature")
    if job_type in ("install_feature", "refresh_feature"):
        db.record_installed(conn, feature, __version__, downloads=_downloads_of(result))
    elif job_type == "remove_feature":
        db.record_removed(conn, feature)
