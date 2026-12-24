"""The hardware catalogue: configuration/core/hardware.json, read and checked.

What oasis supports, not what a station has: a station's devices, their
parameter values and their assignments are rows in state.db. This module only
reads the file, refuses one that contradicts itself, and answers questions
about it (which kinds can feed a service, which routes a port offers).

The file is checked whole at load. A route naming a service the file does not
define, a part whose board does not list it, a default outside its own range:
each is an error at start, never a surprise when a device is plugged in.
"""
import json
import re
from functools import lru_cache

from oasis.common import paths

# usb.port is the physical socket (1-1.3): for a device that reports no serial,
# such as the u-blox 7 GPS. The same device in another socket is a new device.
IDENTITIES = {"usb.serial", "usb.port", "uri", "bluetooth.mac", "fixed"}
# The methods core implements. Any other is brought by the kind's plugin (its
# manifest's "detect"), and sees nothing until that plugin is installed.
DETECTS = {"usb", "usb_tree", "alsa", "nmea", "hat"}
AUDIO_KEYS = {"card", "pcm", "channels", "control", "tnc_unit", "raw_max", "raw_step", "kiss"}
AUDIO_OPTIONAL = {"tx_control"}         # a radio whose transmit level OASIS sets (the IC-705's USB MOD)
PARAM_TYPES = {"int", "number", "string", "choice", "bool"}
TRANSMITS = {True, False, "by-mode"}
MODES = {"rx", "rxtx"}


def restart_params(kind, values):
    """The settings a service restarts for: all but the live ones (applied at once by their plugin)."""
    schema = kinds().get(kind, {}).get("params", {})
    return {k: v for k, v in (values or {}).items() if not schema.get(k, {}).get("live")}


def port_ready(kind, port, values):
    """False while the port's `requires` parameter is still at its default."""
    spec = next((p for p in kinds().get(kind, {}).get("ports", []) if p.get("id") == port), {})
    req = spec.get("requires")
    if req is None:
        return True
    default = kinds()[kind]["params"][req]["default"]
    return values.get(req, default) != default


def usb_ids(ident):
    """A usb_tree child's [vid, pid] pairs: one pair, or a list of them (one
    chip made in several revisions: the Digirig's sound chip)."""
    return [ident] if ident and isinstance(ident[0], str) else list(ident or [])


def _usb_pair(v):
    return isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) and re.fullmatch(r"[0-9a-f]{4}", x) for x in v)


def _plugin_methods(plugin):
    """The detect methods a plugin's manifest brings; None when no such plugin."""
    if plugin is None:
        return set()
    from oasis.common import features        # features -> db -> station: import late
    m = features.manifests().get(plugin)
    return None if m is None else set(m.get("detect", {}))


class InvalidCatalogue(ValueError):
    """configuration/core/hardware.json contradicts itself."""


def _route_services(route):
    s = route["service"]
    return tuple(s) if isinstance(s, list) else (s,)


def _check_param(where, name, spec, problems):
    kind = spec.get("type")
    if kind not in PARAM_TYPES:
        problems.append(f"{where}: param {name} has unknown type {kind!r}")
        return
    if "default" not in spec:
        return          # no default: the value is required (bt-kiss channel comes from SDP)
    value = spec["default"]
    if kind == "int" and (isinstance(value, bool) or not isinstance(value, int)):
        problems.append(f"{where}: param {name} default {value!r} is not an int")
    if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        problems.append(f"{where}: param {name} default {value!r} is not a number")
    if kind == "bool" and not isinstance(value, bool):
        problems.append(f"{where}: param {name} default {value!r} is not a bool")
    if kind in ("string", "choice") and not isinstance(value, str):
        problems.append(f"{where}: param {name} default {value!r} is not text")
    if "choices" in spec and value not in spec["choices"]:
        problems.append(f"{where}: param {name} default {value!r} is not one of its choices")
    if "min" in spec and isinstance(value, (int, float)) and value < spec["min"]:
        problems.append(f"{where}: param {name} default is below its min")
    if "max" in spec and isinstance(value, (int, float)) and value > spec["max"]:
        problems.append(f"{where}: param {name} default is above its max")
    if "pattern" in spec and isinstance(value, str) and not re.fullmatch(spec["pattern"], value):
        problems.append(f"{where}: param {name} default {value!r} does not match its pattern")
    if kind == "choice" and not spec.get("choices"):
        problems.append(f"{where}: param {name} is a choice with no choices")
    # named: a text whose value is part of the device's name ("Icom IC-7000", set by RADIO SETUP).
    if "named" in spec and (spec["named"] is not True or kind != "string"):
        problems.append(f"{where}: param {name} named is true, on a string")
    # db: [dB at 0, dB per step], shown beside the number; live: applied at once by its plugin, nothing restarts.
    db = spec.get("db")
    if db is not None and not (isinstance(db, list) and len(db) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in db)):
        problems.append(f"{where}: param {name} db is [dB at 0, dB per step]")
    if "live" in spec and spec["live"] is not True:
        problems.append(f"{where}: param {name} live is true")
    # editor: the panel whose own page edits it (RADIO's SETUP); STATION only shows it, with a way there.
    if "editor" in spec and not (isinstance(spec["editor"], str) and re.fullmatch(r"[a-z0-9_]{1,40}", spec["editor"])):
        problems.append(f"{where}: param {name} editor names a panel")
    # guide: the plugin's module with the setting's instructions (open()): STATION opens it once a choice is made.
    if "guide" in spec and not (isinstance(spec["guide"], str) and re.fullmatch(r"/plugins/[a-z0-9_]+/[a-z0-9-]+\.js", spec["guide"])):
        problems.append(f"{where}: param {name} guide is a plugin's module")
    # labels: a choice's name on screen where the value is an id (a radio model); names stay English.
    labels = spec.get("labels", {})
    if not isinstance(labels, dict) or set(labels) - set(spec.get("choices", [])) or \
            not all(isinstance(v, str) and v for v in labels.values()):
        problems.append(f"{where}: param {name} labels name some of its choices, each with text")


def check(doc):
    """Every problem in a catalogue, as a list of sentences. Empty means sound."""
    problems = []
    families, kinds, services = doc.get("families", {}), doc.get("kinds", {}), doc.get("services", {})
    for name, svc in services.items():
        if svc.get("transmits") not in TRANSMITS:
            problems.append(f"service {name}: transmits must be true, false or \"by-mode\"")
        for other in svc.get("excludes", []):
            if other not in services:
                problems.append(f"service {name}: excludes unknown service {other!r}")
            elif name not in services[other].get("excludes", []):
                problems.append(f"service {name}: excludes {other}, but {other} does not say so")
        if "into" in svc and svc["into"] not in services:
            problems.append(f"service {name}: flows into unknown service {svc['into']!r}")
        runs = svc.get("runs", [])
        if not isinstance(runs, list) or not all(isinstance(u, str) and u for u in runs):
            problems.append(f"service {name}: runs must be a list of unit names")
        if not isinstance(svc.get("automatic", False), bool):
            problems.append(f"service {name}: automatic must be true or false")
        elif svc.get("automatic") and (svc.get("excludes") or svc.get("into")):
            problems.append(f"service {name}: an automatic service takes every device; it excludes nothing and flows into nothing")
        if "panel" in svc and not isinstance(svc["panel"], str):
            problems.append(f"service {name}: panel must name a panel tab")
        if not isinstance(svc.get("page", False), bool):
            problems.append(f"service {name}: page must be true or false")
        if not isinstance(svc.get("runs_alone", False), bool):
            problems.append(f"service {name}: runs_alone must be true or false")
        if "inside_note" in svc and not isinstance(svc["inside_note"], str):
            problems.append(f"service {name}: inside_note must be a text key")
        if not isinstance(svc.get("connect_inside", False), bool):
            problems.append(f"service {name}: connect_inside must be true or false")
        # per_device: runs once per device that feeds it (cat@<device>), each in a slot.
        if not isinstance(svc.get("per_device", False), bool):
            problems.append(f"service {name}: per_device must be true or false")
        elif svc.get("per_device") and (svc.get("automatic") or svc.get("excludes") or svc.get("into")
                                        or any(o.get("into") == name for o in services.values())):
            problems.append(f"service {name}: a per-device service is connected, excludes nothing and flows nowhere")
        elif svc.get("per_device") and not all("{slot}" in u for u in runs):
            problems.append(f"service {name}: a per-device service's units carry {{slot}}")
    for name, kind in kinds.items():
        where = f"kind {name}"
        if kind.get("family") not in families:
            problems.append(f"{where}: unknown family {kind.get('family')!r}")
        identity = kind.get("identity")
        if identity not in IDENTITIES:
            problems.append(f"{where}: unknown identity {identity!r}")
        elif identity != "fixed":
            field = identity.rsplit(".", 1)[-1]
            if "{" + field + "}" not in kind.get("id", ""):
                problems.append(f"{where}: id template must contain {{{field}}}")
        board = kind.get("part_of")
        if board:
            if kinds.get(board, {}).get("family") != "board" or name not in kinds[board].get("parts", []):
                problems.append(f"{where}: part_of {board!r}, which does not list it as a part")
            if "detect" in kind:
                problems.append(f"{where}: a part is detected through its board, not on its own")
        elif "detect" not in kind:
            problems.append(f"{where}: no detect")
        brought = _plugin_methods(kind.get("plugin"))
        if brought is None:
            problems.append(f"{where}: no plugin named {kind['plugin']!r}")
            brought = set()
        for method in kind.get("detect", {}):
            if method not in DETECTS and method not in brought:
                problems.append(f"{where}: detect method {method!r} is neither core's nor its plugin's")
        audio = kind.get("audio")
        # card "beside:<port>": found by its place beside that port (a DigiRig's, "Device" on every one);
        # control null: no trim here (the DigiRig's RX gain is its STATION setting).
        if audio is not None and (not isinstance(audio, dict) or set(audio) - AUDIO_OPTIONAL != AUDIO_KEYS
                                  or not isinstance(audio.get("channels"), int) or "chain" not in kind
                                  or (str(audio.get("card")).startswith("beside:")
                                      and audio["card"][7:] not in {p.get("id") for p in kind.get("ports", [])})):
            problems.append(f"{where}: audio needs a chain and exactly {sorted(AUDIO_KEYS)}, "
                            f"and may have {sorted(AUDIO_OPTIONAL)}")
        # links: a service that is no AX.25 one, and the chain's units it runs with (APRS on a cable's link).
        for svc, linked in ((kind.get("chain") or {}).get("links") or {}).items():
            if svc not in services or not linked or not set(linked) <= set(kind["chain"].get("units", [])):
                problems.append(f"{where}: links name a service and units of its chain")
        usb = set(kind.get("detect", {})) & {"usb", "usb_tree"}
        # rename: its plugin can write a new identity into the device (STATION's RENAME).
        if "rename" in kind and (kind["rename"] is not True or not kind.get("plugin") or kind.get("identity") != "usb.serial"):
            problems.append(f"{where}: rename is true, on a kind keyed by usb.serial with a plugin")
        port_ids = {p.get("id") for p in kind.get("ports", [])}
        for port in kind.get("ports", []):
            # with: a route on this port runs only while the named port's service runs.
            if "with" in port and (port["with"] not in port_ids or port["with"] == port.get("id")):
                problems.append(f"{where} port {port.get('id')}: with must name another of its ports")
            # shares: one wire, so connecting either port releases the other (a serial cable's CAT and KISS).
            if "shares" in port and (port["shares"] not in port_ids or port["shares"] == port.get("id")):
                problems.append(f"{where} port {port.get('id')}: shares must name another of its ports")
            # requires: the port is used once that parameter is set off its default (a DigiRig's rig).
            req = port.get("requires")
            if req is not None and "default" not in kind.get("params", {}).get(req, {}):
                problems.append(f"{where} port {port.get('id')}: requires names a parameter with a default")
            iface = port.get("usb_interface")
            if iface is not None and (not usb or not isinstance(iface, str) or not re.fullmatch(r"[0-9a-f]{2}", iface)):
                problems.append(f"{where} port {port.get('id')}: usb_interface must be two hex digits, on a USB kind")
        tree = kind.get("detect", {}).get("usb_tree")
        if tree and kind.get("identity_from") not in tree.get("children", {}):
            problems.append(f"{where}: identity_from must name one of its usb_tree children")
        for role, ident in (tree or {}).get("children", {}).items():
            pairs = usb_ids(ident) if isinstance(ident, list) else []
            if not pairs or not all(_usb_pair(p) for p in pairs):
                problems.append(f"{where}: usb_tree child {role} is a [vid, pid] or a list of them")
        if kind.get("family") == "board":
            if not kind.get("parts"):
                problems.append(f"{where}: a board with no parts")
            for part in kind.get("parts", []):
                if kinds.get(part, {}).get("part_of") != name:
                    problems.append(f"{where}: part {part!r} does not name it as part_of")
            if "ports" in kind:
                problems.append(f"{where}: a board has parts, not ports")
        elif not kind.get("ports"):
            problems.append(f"{where}: no ports")
        for ref in ("conflicts", "displaced_by"):
            for other in kind.get(ref, []):
                if other not in kinds:
                    problems.append(f"{where}: {ref} names unknown kind {other!r}")
                elif ref == "conflicts" and name not in kinds[other].get("conflicts", []):
                    problems.append(f"{where}: conflicts with {other}, but {other} does not say so")
        for model, spec in kind.get("models", {}).items():
            if spec.get("family") not in families:
                problems.append(f"{where}: model {model} has unknown family {spec.get('family')!r}")
        for pname, spec in kind.get("params", {}).items():
            _check_param(where, pname, spec, problems)
        port_ids = [p.get("id") for p in kind.get("ports", [])]
        if len(port_ids) != len(set(port_ids)):
            problems.append(f"{where}: duplicate port ids")
        for port in kind.get("ports", []):
            seen = set()
            for route in port.get("routes", []):
                names = _route_services(route)
                for svc in names:
                    if svc not in services:
                        problems.append(f"{where} port {port.get('id')}: unknown service {svc!r}")
                # A service alone and in a shared route is two routes (Winlink on
                # its own, or with the gateway); the same route twice is a mistake.
                if frozenset(names) in seen:
                    problems.append(f"{where} port {port.get('id')}: route {'+'.join(names)} offered twice")
                seen.add(frozenset(names))
                mode = route.get("mode")
                by_mode = any(services.get(s, {}).get("transmits") == "by-mode" for s in names)
                if by_mode and mode not in MODES:
                    problems.append(f"{where} port {port.get('id')}: {names[0]} needs a mode (rx or rxtx)")
                if mode is not None and not by_mode:
                    problems.append(f"{where} port {port.get('id')}: {names[0]} takes no mode")
    return problems


@lru_cache(maxsize=1)
def catalogue():
    with open(paths.config("core", "hardware.json")) as f:
        doc = json.load(f)
    problems = check(doc)
    if problems:
        raise InvalidCatalogue("; ".join(problems))
    return doc


def audio(kind, slot=0):
    """The kind's own modem's sound card ({card, pcm, channels, control, tnc_unit}), or None.
    A CAT radio's chain is its slot's: its TNC unit and KISS port numbered from it."""
    spec = kinds().get(kind, {}).get("audio")
    if not spec or "{slot}" not in spec.get("tnc_unit", ""):
        return spec
    return dict(spec, tnc_unit=in_slot([spec["tnc_unit"]], slot)[0], kiss=spec["kiss"] + slot)


def kinds():
    return catalogue()["kinds"]


def usb_interfaces(kind):
    """{port id: USB interface} for the ports of a kind that are each one tty of its own."""
    return {p["id"]: p["usb_interface"] for p in kinds()[kind].get("ports", []) if "usb_interface" in p}


def services():
    return catalogue()["services"]


def owes(kind, model=None):
    """What a device of this kind still needs before it works: an antenna, a radio."""
    spec = kinds()[kind]
    family = spec.get("models", {}).get(model, {}).get("family", spec["family"]) if model else spec["family"]
    return catalogue()["families"][family]["owes"]


def route_for(kind, port, held, service):
    """The route that connecting service to a port means, given the route the
    port holds now (a list of services, or None): with what it holds when the
    two make a shared route the port offers (the gateway joining Pat on one
    radio), else the service on its own. None when the port offers neither."""
    offered = [names for p, names, _ in routes(kind) if p == port]
    if held and service not in held:
        joined = set(held) | {service}
        both = next((names for names in offered if set(names) == joined), None)
        if both:
            return list(both)
    alone = next((names for names in offered if names == (service,)), None)
    if alone:
        return list(alone)
    return next((list(names) for names in offered if service in names), None)


def routes(kind):
    """[(port id, (service, ...), mode)] for every route a kind offers."""
    return [(port["id"], _route_services(r), r.get("mode"))
            for port in kinds()[kind].get("ports", []) for r in port["routes"]]


def cotenants():
    """{service: {the services one route feeds with it}} (Winlink and the RMS
    gateway); one that only shares a link (APRS on an RT-950) is no co-tenant."""
    out = {}
    for kind in kinds():
        for _, names, _ in routes(kind):
            names = [n for n in names if not links(kind, n)]
            for svc in names:
                out.setdefault(svc, set()).update(n for n in names if n != svc)
    return out


def with_port(kind, port, values=None):
    """The port whose service a route on this one needs running (IC-705: its
    audio needs CAT, the PTT), or None. values: the device's parameters; a
    port that cannot be connected with them is not needed (a DigiRig with no
    radio chosen: no CAT, Direwolf keys the DigiRig itself)."""
    other = next((p.get("with") for p in kinds().get(kind, {}).get("ports", []) if p["id"] == port), None)
    if other and values is not None and not port_ready(kind, other, values):
        return None
    return other


def shared_ports(kind, port):
    """The kind's other ports on the same wire as this one."""
    ports = kinds().get(kind, {}).get("ports", [])
    return [p["id"] for p in ports if p["id"] != port
            and (p.get("shares") == port or any(q["id"] == port and q.get("shares") == p["id"] for q in ports))]


def slotted(kind):
    """True when the kind's radio chain is numbered from a slot (a CAT radio's)."""
    return "{slot}" in (kinds().get(kind, {}).get("chain") or {}).get("ax25_port", "")


# -- services that run once per device (cat@<device>) ------------------------------------

SLOTS = 8          # radios under CAT at once; a slot's ports and units are numbered from it


def per_device(service):
    return bool(services().get(service, {}).get("per_device"))


def service_of(sid):
    """The catalogue service of a service id: "cat" of "cat@12004094"."""
    return sid.partition("@")[0]


def instance(service, device_id):
    """The id a device's connection to a service is stored under."""
    return f"{service}@{device_id}" if per_device(service) else service


def in_slot(units, slot):
    """Unit names with their slot filled in ("oasis-cat@{slot}" -> "oasis-cat@2")."""
    return [u.replace("{slot}", str(slot)) for u in units]


def every_slot(units):
    """Unit names for every slot, each once: what sudoers grants and what is watched."""
    return sorted({u.replace("{slot}", str(n)) for u in units for n in range(SLOTS)})


def chain(kind, port, slot=0):
    """What a radio service fed by this port runs first (the kind's "chain":
    the TNC, the KISS bridge, the kernel AX.25 port), the port's channel and
    the radio's CAT slot filled in: {"plugin", "units", "ax25_port", "files"},
    or None for a kind with none."""
    spec = kinds().get(kind, {}).get("chain")
    if not spec:
        return None
    channel = next((p.get("channel", 0) for p in kinds()[kind].get("ports", []) if p["id"] == port), 0)
    fill = {"channel": channel, "slot": slot}
    port_name = spec["ax25_port"].format(**fill)
    # files: what the chain reads on the host, each with the unit that reads it (DIAG shows them).
    files = {path.format(ax25_port=port_name, **fill): unit.format(**fill) for path, unit in spec.get("files", {}).items()}
    return {"plugin": spec["plugin"], "units": [u.format(**fill) for u in spec["units"]],
            "ax25_port": port_name, "files": files}


def links(kind, service):
    """{"plugin", "units"} of the kind's chain that a service which is not an
    AX.25 one runs with, or None: APRS takes the RT-950's cable from the link
    Winlink's chain begins with."""
    spec = kinds().get(kind, {}).get("chain") or {}
    units = (spec.get("links") or {}).get(service) or []
    return {"plugin": spec["plugin"], "units": list(units)} if units else None


def excludes(service):
    """The services that cannot be fed while this one is (APRS FEED or APRS)."""
    return list(services()[service].get("excludes", []))


def automatic(service):
    """True when every device plugged in that can feed the service does, with
    nothing to connect (gpsd and the GPS receivers)."""
    return bool(services()[service].get("automatic"))


def kinds_for(service):
    """The kinds that can feed a service, in catalogue order."""
    return [k for k in kinds() if any(service in names for _, names, _ in routes(k))]


def transmits(service, mode=None):
    """True when a service on a route transmits: the no-unattended-transmit rule
    reads this. A by-mode service transmits on an rxtx route only."""
    flag = services()[service]["transmits"]
    return mode == "rxtx" if flag == "by-mode" else flag
