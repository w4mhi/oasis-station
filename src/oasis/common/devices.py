"""Devices and assignments: the station's hardware, as rows in state.db.

A row exists only because detection saw the device (there is no declaring a
device by hand). Presence is live and lives in memory, never here: a device
that is unplugged keeps its row and its assignment, and a replug finds both.

The two rules that must never break are the schema's, not this module's:

- assignment (device_id, port) is the primary key: a port takes one route.
- assignment_service (service) is the primary key: a service has one feeder.
  A per-device service (CAT) is stored once per device, as cat@<device>,
  each in a slot (0..7) its ports and units are numbered from.

A route names one service, or two co-tenants that share a port (Winlink and the
RMS gateway); it is stored as their names joined by "+". Whether a route exists
for a kind and port is the catalogue's to say (common/hardware.py), so it is
checked here before anything is written.
"""
import json
import math
import re
from datetime import datetime, timezone

from oasis.common import hardware, texts
from oasis.common.db import transaction

LABEL_MAX = 64


class DeviceError(texts.CodedError):
    """A change the catalogue or the device's state does not allow."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def route_key(services):
    return "+".join(services)


def _route_services(key):
    return tuple(key.split("+"))


# -- reading ------------------------------------------------------------------

def _row(conn, device_id):
    row = conn.execute(
        "SELECT id, kind, identity, model, parent, label, params, enabled, disabled_reason, "
        "first_seen_at, last_seen_at, tuner FROM device WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        raise DeviceError("hardware.unknown_device", name=device_id)
    keys = ("id", "kind", "identity", "model", "parent", "label", "params", "enabled",
            "disabled_reason", "first_seen_at", "last_seen_at", "tuner")
    doc = dict(zip(keys, row))
    stored = json.loads(doc["params"])
    doc["params"] = params(doc["kind"], stored)
    # Which were set, not defaulted: a setting the operator never chose is not his.
    doc["params_set"] = sorted(k for k in stored if k in doc["params"])
    doc["enabled"] = bool(doc["enabled"])
    # What a labelled choice or a named text says: part of the device's name.
    schema = hardware.kinds()[doc["kind"]].get("params", {})
    doc["names"] = [schema[k]["labels"][v] if v in schema.get(k, {}).get("labels", {}) else v
                    for k, v in doc["params"].items()
                    if v in schema.get(k, {}).get("labels", {}) or (schema.get(k, {}).get("named") and v)]
    return doc


def params(kind, stored):
    """A device's parameters: the catalogue's defaults, overlaid with what was
    set. A parameter the catalogue no longer defines is dropped, not served."""
    schema = hardware.kinds()[kind].get("params", {})
    values = {name: spec["default"] for name, spec in schema.items() if "default" in spec}
    values.update({k: v for k, v in stored.items() if k in schema})
    return values


def device(conn, device_id):
    """One device with its assignments: {..., "assignments": {port: [service, ...]}}."""
    doc = _row(conn, device_id)
    doc["assignments"] = {port: list(_route_services(route)) for port, route in conn.execute(
        "SELECT port, route FROM assignment WHERE device_id = ? ORDER BY port", (device_id,))}
    return doc


def devices(conn):
    ids = [r[0] for r in conn.execute("SELECT id FROM device ORDER BY kind, id")]
    return [device(conn, i) for i in ids]


def feeder(conn, service):
    """(device_id, port) feeding a service (a per-device one by its instance id), or None."""
    return conn.execute("SELECT device_id, port FROM assignment_service WHERE service = ?",
                        (service,)).fetchone()


def slot_of(conn, device_id):
    """The device's slot (its CAT's, or its radio chain's with no CAT), or None:
    what its radio chain and CAT ports are numbered from."""
    row = conn.execute("SELECT slot FROM assignment_service WHERE device_id = ? AND slot IS NOT NULL",
                       (device_id,)).fetchone()
    return row[0] if row else None


# -- detection ----------------------------------------------------------------

def device_id(kind, identity):
    spec = hardware.kinds()[kind]
    if spec["identity"] == "fixed":
        return kind
    field = spec["identity"].rsplit(".", 1)[-1]
    value = re.sub(r"[^A-Za-z0-9]+", "-", identity).strip("-")
    return spec["id"].replace("{" + field + "}", value)


def seen(conn, kind, identity=None, model=None):
    """Detection saw a device: create its row the first time, note the sighting
    every time, and return its id. A board brings its parts with it.

    A kind that others give way to (a DRAWS GPS over a USB GPS) displaces them
    the first time it is seen enabled: they are disabled, saying why, and
    their routes move to it."""
    spec = hardware.kinds()[kind]
    if spec.get("part_of"):
        raise DeviceError("hardware.part_seen_alone", name=kind)
    if (spec["identity"] == "fixed") != (identity is None):
        raise DeviceError("hardware.bad_identity", name=kind)
    now = _now()
    with transaction(conn):
        ids = [_upsert(conn, kind, identity, model, None, now)]
        for part in spec.get("parts", []):
            ids.append(_upsert(conn, part, None, None, ids[0], now))
        for device_id in ids:
            _displace_for(conn, device_id, now)
    return ids[0]


def _upsert(conn, kind, identity, model, parent, now):
    did = device_id(kind, identity)
    if parent is None and identity is not None and _row_or_none(conn, did) is None:
        old = conn.execute("SELECT id FROM device WHERE kind = ? AND renamed_to = ?", (kind, identity)).fetchone()
        if old:
            _carry(conn, old[0], did, identity)
    conn.execute(
        "INSERT INTO device (id, kind, identity, model, parent, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at, "
        "model = COALESCE(excluded.model, device.model)",
        (did, kind, identity, model, parent, now, now))
    return did


def _row_or_none(conn, device_id):
    return conn.execute("SELECT id FROM device WHERE id = ?", (device_id,)).fetchone()


def _carry(conn, src, dst, identity):
    """A renamed device's first sighting under its new identity: its row,
    connections, settings and label move to the new id (the old one is gone)."""
    conn.execute("PRAGMA defer_foreign_keys = ON")
    conn.execute("INSERT INTO device (id, kind, identity, model, parent, label, params, enabled, disabled_reason, "
                 "first_seen_at, last_seen_at, tuner) SELECT ?, kind, ?, model, parent, label, params, enabled, "
                 "disabled_reason, first_seen_at, last_seen_at, tuner FROM device WHERE id = ?", (dst, identity, src))
    for table in ("assignment", "assignment_service"):
        conn.execute(f"UPDATE {table} SET device_id = ? WHERE device_id = ?", (dst, src))
    for table in ("assignment_service", "service_intent"):      # a per-device service's id names its device
        conn.execute(f"UPDATE {table} SET service = substr(service, 1, instr(service, '@')) || ? "
                     "WHERE instr(service, '@') > 0 AND substr(service, instr(service, '@') + 1) = ?", (dst, src))
    conn.execute("UPDATE device SET parent = ? WHERE parent = ?", (dst, src))
    conn.execute("DELETE FROM device WHERE id = ?", (src,))


def _displace_for(conn, device_id, now):
    me = _row(conn, device_id)
    if not me["enabled"]:
        return
    for other in conn.execute("SELECT id, kind FROM device WHERE enabled = 1 AND id != ?",
                              (device_id,)).fetchall():
        if me["kind"] in hardware.kinds()[other[1]].get("displaced_by", []):
            conn.execute("UPDATE device SET enabled = 0, disabled_reason = ? WHERE id = ?",
                         (f"displaced:{device_id}", other[0]))
            _move_routes(conn, other[0], device_id, now)


def _move_routes(conn, src, dst, now):
    """Move every route src holds that dst can take, port for port by route."""
    dst_routes = hardware.routes(_row(conn, dst)["kind"])
    for port, route in conn.execute("SELECT port, route FROM assignment WHERE device_id = ?",
                                    (src,)).fetchall():
        target = next((p for p, names, _ in dst_routes if route_key(names) == route), None)
        _release(conn, src, port)
        if target is not None:
            _write_route(conn, dst, target, route, now)


# -- changes the operator makes ------------------------------------------------

def assign(conn, device_id, port, services):
    """Put a device's port on a route. A port's previous route is replaced, and
    a service another device was feeding moves here: the reply names what was
    released, so the caller can say so."""
    services = tuple(services) if not isinstance(services, str) else (services,)
    me = _row(conn, device_id)
    if not me["enabled"]:
        raise DeviceError("hardware.device_disabled", name=device_id)
    for svc in services:
        if svc in hardware.services() and hardware.automatic(svc):
            raise DeviceError("hardware.automatic_service", name=svc)
    offered = {(p, names) for p, names, _ in hardware.routes(me["kind"])}
    if (port, services) not in offered:
        raise DeviceError("hardware.no_such_route", name=device_id, port=port, route=route_key(services))
    if not hardware.port_ready(me["kind"], port, me["params"]):
        req = next(p["requires"] for p in hardware.kinds()[me["kind"]]["ports"] if p["id"] == port)
        editor = hardware.kinds()[me["kind"]]["params"][req].get("editor")
        if editor:                                  # a radio's CAT: RADIO's SETUP sets it and connects the port
            raise DeviceError("hardware.port_needs_setup", port=port, panel_text=f"layout.panel.{editor}")
        raise DeviceError("hardware.port_needs_setting", port=port, setting_text=f"hardware.{me['kind']}.{req}")
    released = []
    with transaction(conn):
        # A service another device feeds moves here, and a service this one
        # excludes (APRS FEED or APRS, never both) loses its feeder.
        for svc in [*services, *(x for s in services for x in hardware.excludes(s))]:
            held = feeder(conn, hardware.instance(svc, device_id))
            if held and tuple(held) != (device_id, port):
                released.append({"device": held[0], "port": held[1]})
                _release(conn, *held)
        held = {p for (p,) in conn.execute("SELECT port FROM assignment WHERE device_id = ?", (device_id,))}
        for other in hardware.shared_ports(me["kind"], port):      # the same wire: one or the other
            if other in held:
                released.append({"device": device_id, "port": other})
                _release(conn, device_id, other)
        _release(conn, device_id, port)
        _write_route(conn, device_id, port, route_key(services), _now())
        for svc in services:                       # connect = run
            _write_intent(conn, hardware.instance(svc, device_id), True)
    return released


def unassign(conn, device_id, port):
    _row(conn, device_id)
    with transaction(conn):
        _release(conn, device_id, port)


def _release(conn, device_id, port):
    conn.execute("DELETE FROM assignment WHERE device_id = ? AND port = ?", (device_id, port))


def _write_route(conn, device_id, port, route, now):
    conn.execute("INSERT INTO assignment (device_id, port, route, assigned_at) VALUES (?, ?, ?, ?)",
                 (device_id, port, route, now))
    kind = _row(conn, device_id)["kind"]
    for svc in _route_services(route):
        slot = _free_slot(conn, device_id, svc) if hardware.per_device(svc) or hardware.slotted(kind) else None
        conn.execute("INSERT INTO assignment_service (service, device_id, port, slot) VALUES (?, ?, ?, ?)",
                     (hardware.instance(svc, device_id), device_id, port, slot))


def _free_slot(conn, device_id, service):
    """The device's slot: the one it already holds (its CAT and its radio
    chain share it), else the lowest no other device holds."""
    mine = slot_of(conn, device_id)
    if mine is not None:
        return mine
    taken = {s for (s,) in conn.execute("SELECT slot FROM assignment_service WHERE device_id != ? AND slot IS NOT NULL",
                                        (device_id,))}
    slot = next((n for n in range(hardware.SLOTS) if n not in taken), None)
    if slot is None:
        raise DeviceError("hardware.no_free_slot", name=service, count=hardware.SLOTS)
    return slot


def tidy(conn):
    """What the catalogue no longer allows, undone at oasis-state's start: a
    connection to a service that is now automatic (GPS to gpsd), and a device
    disabled as displaced by a kind its own no longer gives way to (a USB GPS
    beside the DRAWS GPS: both feed the clock now), a radio chain's
    connection made before chains held a slot of their own, and a connection on
    a port whose required setting is back at its default (a DigiRig's CAT from
    before RADIO SETUP, its old radio setting gone), and a connection on a route
    its kind no longer offers (a Bluetooth TNC on APRS, now APRS RADIO's).
    Returns the ids touched."""
    touched = set()
    with transaction(conn):
        for svc, device_id, kind in conn.execute("SELECT s.service, s.device_id, d.kind FROM assignment_service s"
                                                 " JOIN device d ON d.id = s.device_id WHERE s.slot IS NULL").fetchall():
            if kind in hardware.kinds() and hardware.slotted(kind):
                conn.execute("UPDATE assignment_service SET slot = ? WHERE service = ?",
                             (_free_slot(conn, device_id, svc), svc))
                touched.add(device_id)
        for device_id, port, route in conn.execute("SELECT device_id, port, route FROM assignment").fetchall():
            if any(s in hardware.services() and hardware.automatic(s) for s in _route_services(route)):
                _release(conn, device_id, port)
                touched.add(device_id)
                continue
            kind = conn.execute("SELECT kind FROM device WHERE id = ?", (device_id,)).fetchone()[0]
            if kind not in hardware.kinds():
                continue
            offered = {(p, names) for p, names, _ in hardware.routes(kind)}
            if (port, _route_services(route)) not in offered \
                    or not hardware.port_ready(kind, port, _row(conn, device_id)["params"]):
                _release(conn, device_id, port)
                touched.add(device_id)
        for device_id, kind, reason in conn.execute(
                "SELECT id, kind, disabled_reason FROM device WHERE disabled_reason LIKE 'displaced:%'").fetchall():
            winner = conn.execute("SELECT kind FROM device WHERE id = ?", (reason.split(":", 1)[1],)).fetchone()
            if kind not in hardware.kinds() or not winner or winner[0] not in hardware.kinds()[kind].get("displaced_by", []):
                conn.execute("UPDATE device SET enabled = 1, disabled_reason = NULL WHERE id = ?", (device_id,))
                touched.add(device_id)
    return sorted(touched)


def intents(conn):
    """{service: running} for every service the operator started or stopped.
    A service with no row reads as running."""
    return {svc: bool(on) for svc, on in conn.execute("SELECT service, running FROM service_intent")}


def set_intent(conn, service, running):
    """START or STOP: kept across a reboot, acted on by the reconciler. A
    per-device service is started and stopped per device (cat@<device>)."""
    base = hardware.service_of(service)
    if base not in hardware.services() or (service != base and not hardware.per_device(base)):
        raise DeviceError("hardware.unknown_service", name=service)
    with transaction(conn):
        _write_intent(conn, service, bool(running))
    return {"service": service, "running": bool(running)}


def started_boots(conn):
    """{service: boot id} of the boot in which an operator last started it."""
    return {svc: boot for svc, boot in conn.execute(
        "SELECT service, started_boot FROM service_intent WHERE started_boot IS NOT NULL")}


def mark_started(conn, services, boot_id):
    """An operator connected or started these: they may transmit in this boot."""
    with transaction(conn):
        for svc in services:
            _write_intent(conn, svc, True)
            conn.execute("UPDATE service_intent SET started_boot = ? WHERE service = ?", (boot_id, svc))


def _write_intent(conn, service, running):
    conn.execute("INSERT INTO service_intent (service, running, changed_at) VALUES (?, ?, ?) "
                 "ON CONFLICT(service) DO UPDATE SET running = excluded.running, changed_at = excluded.changed_at",
                 (service, int(running), _now()))


def enable(conn, device_id):
    """Re-enable a displaced or disabled device. Routes it gave up to the device
    that displaced it come back with it, and that device is displaced in turn."""
    me = _row(conn, device_id)
    if me["enabled"]:
        return
    reason = me["disabled_reason"] or ""
    now = _now()
    with transaction(conn):
        conn.execute("UPDATE device SET enabled = 1, disabled_reason = NULL WHERE id = ?", (device_id,))
        if reason.startswith("displaced:"):
            winner = reason.split(":", 1)[1]
            if conn.execute("SELECT 1 FROM device WHERE id = ?", (winner,)).fetchone():
                conn.execute("UPDATE device SET enabled = 0, disabled_reason = ? WHERE id = ?",
                             (f"displaced:{device_id}", winner))
                _move_routes(conn, winner, device_id, now)


def set_params(conn, device_id, changes):
    """Validate every change against the kind's schema; write all or none."""
    me = _row(conn, device_id)
    schema = hardware.kinds()[me["kind"]].get("params", {})
    stored = json.loads(conn.execute("SELECT params FROM device WHERE id = ?", (device_id,)).fetchone()[0])
    for name, value in changes.items():
        spec = schema.get(name)
        if spec is None:
            raise DeviceError("hardware.unknown_param", name=name)
        stored[name] = _checked(name, spec, value)
    values = params(me["kind"], stored)
    with transaction(conn):
        conn.execute("UPDATE device SET params = ? WHERE id = ?", (json.dumps(stored), device_id))
        for (port,) in conn.execute("SELECT port FROM assignment WHERE device_id = ?", (device_id,)).fetchall():
            if not hardware.port_ready(me["kind"], port, values):     # its radio set back to none: CAT goes
                _release(conn, device_id, port)
    return values


def _checked(name, spec, value):
    kind = spec["type"]
    ok = {"int": isinstance(value, int) and not isinstance(value, bool),
          "number": isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
          "bool": isinstance(value, bool),
          "string": isinstance(value, str), "choice": isinstance(value, str)}[kind]
    if not ok:
        raise DeviceError("hardware.bad_param", name=name)
    if "choices" in spec and value not in spec["choices"]:
        raise DeviceError("hardware.bad_param", name=name)
    if ("min" in spec and value < spec["min"]) or ("max" in spec and value > spec["max"]):
        raise DeviceError("hardware.bad_param", name=name)
    if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
        raise DeviceError("hardware.bad_param", name=name)
    return value


def set_label(conn, device_id, label):
    """The operator's own name for a device; empty clears it."""
    _row(conn, device_id)
    label = (label or "").strip()
    if len(label) > LABEL_MAX:
        raise DeviceError("hardware.label_too_long", max=LABEL_MAX)
    with transaction(conn):
        conn.execute("UPDATE device SET label = ? WHERE id = ?", (label or None, device_id))


TUNER_MAX = 60


def set_tuner(conn, device_id, tuner):
    """The tuner chip librtlsdr reported for an RTL-SDR (BENCH reads it): shown as read; empty clears it."""
    _row(conn, device_id)
    tuner = (tuner or "").strip()[:TUNER_MAX]
    with transaction(conn):
        conn.execute("UPDATE device SET tuner = ? WHERE id = ?", (tuner or None, device_id))


def rename_pending(conn, kind, old_identity, new_identity):
    """The device answering as old_identity will answer as new_identity after a
    replug (BENCH wrote its EEPROM serial): marked, so its first sighting under
    the new one carries everything over. The id marked, or None when no device
    has that identity (a duplicate serial is no device: nothing to carry)."""
    row = conn.execute("SELECT id FROM device WHERE kind = ? AND identity = ?", (kind, old_identity)).fetchone()
    if row is None:
        return None
    with transaction(conn):
        conn.execute("UPDATE device SET renamed_to = ? WHERE id = ?", (new_identity, row[0]))
    return row[0]


def forget(conn, device_id):
    """Remove a device and everything it held. Its parts go with it."""
    _row(conn, device_id)
    with transaction(conn):
        conn.execute("DELETE FROM device WHERE id = ?", (device_id,))
