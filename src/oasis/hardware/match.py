"""Match what /sys shows against the catalogue's detect rules.

A sighting is one device of one kind: (kind, identity) plus what the services
will need to reach it (its USB socket, its tty, its sound card). A device
claimed by a usb_tree kind (the Digirig's chips) is never matched again on its
own. Two devices of one kind with the same identity (two RTL-SDRs on the
factory serial 00000001) are reported as a duplicate and neither is sighted:
neither can be told apart until one is given its own serial. A device whose
kind is keyed on its serial but reports none is a duplicate of nothing and is
reported the same way, with no identity.
"""
from dataclasses import dataclass, field

from oasis.common import hardware


@dataclass
class Sighting:
    kind: str
    identity: object
    info: dict = field(default_factory=dict)

    @property
    def key(self):
        return (self.kind, self.identity)


@dataclass
class Duplicate:
    kind: str
    identity: str
    ports: list


def _ident(spec, dev):
    if spec["identity"] == "fixed":
        return None
    if spec["identity"] == "usb.port":
        return dev.port
    return dev.serial or None


def _tty_and_card(devs, card_by_port, info):
    for d in devs:
        if d.nets and "net" not in info:
            info["net"] = d.nets[0]
        if d.ttys and "tty" not in info:
            info["tty"] = d.ttys[0]
        card = card_by_port.get(d.port)
        if card and "alsa_card" not in info:
            info["alsa_card"], info["alsa_index"] = card.id, card.index
    return info


def _uri(spec):
    host = spec.get("detect", {}).get("network", {}).get("host")
    return {"uri": f"ip:{host}"} if host else {}


# The methods that are a cable: a kind reachable two of these ways (a Pluto on
# USB and Ethernet) lists the ones it is on as links.
CABLES = {"usb", "usb_tree", "network"}


def match(usb, cards, kinds=None, extra=(), hat=None):
    """(sightings, duplicates) for one scan. extra is [(kind, identity, info,
    method)] from the polled sources (the plugins' watchers: plugins/pluto/detect.py, plugins/bluetooth/detect.py).
    hat is the fitted HAT's ID EEPROM (scan.hat())."""
    kinds = kinds if kinds is not None else hardware.kinds()
    claimed = set()
    raw = []
    card_by_port = {c.usb_port: c for c in cards if c.usb_port}

    # A device that is several chips behind its own hub: all of them, or nothing.
    for kind, spec in kinds.items():
        tree = spec.get("detect", {}).get("usb_tree")
        if not tree:
            continue
        for hub in usb:
            if [hub.vid, hub.pid] != tree["hub"]:
                continue
            kids = [d for d in usb if d.parent == hub.port]
            roles = {}
            for role, ident in tree["children"].items():
                hits = [d for d in kids if [d.vid, d.pid] in hardware.usb_ids(ident)]
                if len(hits) == 1:
                    roles[role] = hits[0]
            if len(roles) != len(tree["children"]):
                continue
            info = _tty_and_card(roles.values(), card_by_port, {"usb_port": hub.port})
            raw.append((kind, _ident(spec, roles[spec["identity_from"]]), info, "usb"))
            claimed |= {hub.port} | {d.port for d in roles.values()}

    for kind, spec in kinds.items():
        ids = spec.get("detect", {}).get("usb")
        if not ids:
            continue
        for d in usb:
            if d.port not in claimed and [d.vid, d.pid] in ids:
                info = _tty_and_card([d], card_by_port, dict({"usb_port": d.port}, **_uri(spec)))
                raw.append((kind, _ident(spec, d), info, "usb"))

    for kind, spec in kinds.items():
        rule = spec.get("detect", {}).get("alsa")
        if not rule:
            continue
        for c in cards:
            if c.id in rule.get("ids", []) or (rule.get("contains") and rule["contains"] in c.id.lower()):
                raw.append((kind, None, {"alsa_card": c.id, "alsa_index": c.index}, "alsa"))
                break           # a fixed kind is one per station

    # A HAT by its ID EEPROM: fitted, whether or not its overlay is loaded.
    for kind, spec in kinds.items():
        rule = spec.get("detect", {}).get("hat")
        if rule and hat and all(hat.get(k) == v for k, v in rule.items()):
            raw.append((kind, None, {"hat": hat["product"]}, "hat"))

    for kind, ident, info, method in extra:
        if kind in kinds:
            raw.append((kind, ident, dict(info), method))

    # One device reached two ways (a Pluto on eth0 and on USB) is one sighting,
    # its links listed (the cables it is on: "ethernet", "usb"); two devices
    # found by the SAME method are a duplicate.
    grouped = {}
    for kind, ident, info, method in raw:
        grouped.setdefault((kind, ident), {}).setdefault(method, []).append(info)
    sightings, duplicates = [], []
    for (kind, ident), by_method in grouped.items():
        keyed = kinds[kind]["identity"] != "fixed"
        infos = [i for found in by_method.values() for i in found]
        if (keyed and ident is None) or any(len(found) > 1 for found in by_method.values()):
            duplicates.append(Duplicate(kind, ident or "", [i.get("usb_port", "") for i in infos]))
            continue
        info, links = {}, set()
        for method, found in by_method.items():
            for i in found:
                links |= set(i.get("links", ["usb"] if method == "usb" else []))
                info.update(i)
        if "hat" in by_method:
            # Its EEPROM says it is fitted; only its driver (the sound card,
            # the UART) says it is up. Fitted alone: present, not enabled.
            info["enabled"] = len(by_method) > 1
        elif len(set(kinds[kind].get("detect", {})) & CABLES) > 1:
            info["links"] = sorted(links)
        sightings.append(Sighting(kind, ident, info))
    return sightings, duplicates
