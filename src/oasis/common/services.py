"""The hardware services as STATION shows them: which plugin runs each one,
what feeds it, whether the operator wants it running, and whether it runs.

Built by oasis-state (it holds presence, the assignments and the units' last
states from the sampler) and published as the retained hardware.services.
One state word per service, worst first:

  not_installed   no installed plugin runs it
  no_device       nothing connected, or what is connected is gone (the
                  connection is kept: it starts again when the device is back)
  stopped         the operator stopped it, or its unit is not running
  active          its first unit runs
  unknown         its unit has not been asked yet (the first seconds)
  waiting         (the reconciler's) its port needs another port's service
                  running, and it is not (Winlink on the IC-705's audio: CAT)

A unit that runs with nothing connected is active all the same: gpsd takes any
GPS by hotplug, connected in STATION or not, and calling it NO DEVICE would be
the drawing disagreeing with the station.

An automatic service (gpsd) has no feeder to connect: every enabled device
that can feed it does, listed in feeders with its presence. Its state is its
unit's, or no_device when none of them is here.

A service another flows into (APRS, which the SDR feed flows into) is fed
through it when it has no feeder of its own: GrayWolf takes the SDR feed.

A per-device service (CAT) has a doc per device connected (id cat@<device>,
"of" its catalogue service, its slot and its units numbered from it), or one
doc under its own id reading no_device (a placeholder: nothing to supervise).
"""
from oasis.common import devices, features, hardware
from oasis.common import units as units_mod


def _feeders(conn):
    return {svc: (dev, port) for svc, dev, port in
            conn.execute("SELECT service, device_id, port FROM assignment_service")}


def _slots(conn):
    return {svc: slot for svc, slot in
            conn.execute("SELECT service, slot FROM assignment_service WHERE slot IS NOT NULL")}


def picture(conn, presence, installed, units, phases=None, flows=None):
    """[service doc] in catalogue order. presence: {device id: True/False/None};
    installed: the ledger's ids; units: {unit: "ACTIVE"/"STOPPED"/None};
    phases: the reconciler's word on a service that is not running
    (common/reconcile.phase: paused, starting, retrying)."""
    phases, flows = phases or {}, flows or {}
    catalogue = hardware.services()
    providers = features.service_providers()
    feeders, slots, intents = _feeders(conn), _slots(conn), devices.intents(conn)
    rows = conn.execute("SELECT id, kind FROM device WHERE enabled = 1 ORDER BY kind, id").fetchall()
    out = []
    for svc, spec in catalogue.items():
        if spec.get("automatic"):
            out.append(_automatic(svc, spec, providers.get(svc), rows, presence, installed, units))
            continue
        if not spec.get("per_device"):
            out.append(_doc(conn, svc, svc, None, spec, providers, catalogue, feeders, slots, intents, rows,
                            presence, installed, units, phases, flows))
            continue
        mine = sorted((sid for sid in feeders if hardware.service_of(sid) == svc), key=lambda s: slots.get(s, 0))
        for sid in mine or [svc]:
            out.append(_doc(conn, sid, svc, slots.get(sid, 0), spec, providers, catalogue, feeders, slots, intents,
                            rows, presence, installed, units, phases, flows))
    return out


def _doc(conn, sid, svc, slot, spec, providers, catalogue, feeders, slots, intents, rows, presence, installed,
         units, phases, flows):
    """One service's doc. A per-device service's instance: sid cat@<device>,
    slot its number; its placeholder: sid the service itself, slot 0."""
    prov = providers.get(svc)
    if prov and slot is not None:
        prov = dict(prov, units=hardware.in_slot(prov["units"], slot))
    is_installed = bool(prov) and prov["plugin"] in installed
    feeder, via = feeders.get(sid), None
    if feeder is None and slot is None:
        via = next((o for o, s in catalogue.items() if s.get("into") == svc and o in feeders), None)
        feeder = feeders.get(via) if via else None
    present = presence.get(feeder[0]) if feeder else None
    running = intents.get(sid, True)
    main = prov["units"][0] if prov and prov["units"] else None
    unit = units.get(main) if is_installed and main else None
    placeholder = slot is not None and sid == svc
    if not is_installed:
        state = "not_installed"
    elif placeholder:
        state = "no_device"
    elif unit == "ACTIVE" and running:
        state = "active"
    elif (feeder is None or present is False) and not spec.get("runs_alone"):
        state = "no_device"
    elif not running:
        state = "stopped"
    elif unit is None:
        state = "unknown"
    else:
        state = "stopped"
    extra = phases.get(sid)
    if extra and state != "active":
        state = extra["phase"]
    flow = flows.get(sid) or {}
    if state == "active" and flow.get("flowing") is False:
        state = "silent"                # running, the stream measures nothing (decision 13)
    # The device the service opened is the one connected: the check that
    # counts is the running process, never the config file (old oasis:
    # assigned in the console while dump1090-fa had opened index 0).
    mismatch = False
    if flow.get("device") and feeder:
        row = conn.execute("SELECT identity FROM device WHERE id = ?", (feeder[0],)).fetchone()
        mismatch = bool(row and row[0] and row[0] != flow["device"])
    # A service that talks AX.25 over a radio (manifest "chain": Winlink) runs the
    # feeding port's chain with it, while the plugin that ships the chain is installed.
    runs = hardware.in_slot(spec.get("runs", []), slot) if slot is not None else list(spec.get("runs", []))
    units_run = list(prov["units"]) if prov else runs
    chain = None
    if prov and prov.get("chain") and feeder:
        kind = next((k for did, k in rows if did == feeder[0]), None)
        slot_here = next((slots[s] for s, f in feeders.items() if f[0] == feeder[0] and s in slots), 0)
        chain = hardware.chain(kind, feeder[1], slot_here) if kind else None
        if chain and chain["plugin"] in installed:
            units_run = units_run + chain["units"]
        else:
            chain = None
    links = None
    if prov and not chain and feeder and not via:
        links = hardware.links(next((k for did, k in rows if did == feeder[0]), None), svc)
        links = links if links and links["plugin"] in installed else None
        units_run = units_run + (links["units"] if links else [])
    return {
        "id": sid, "of": svc, "slot": slot, "placeholder": placeholder,
        "state": state, "installed": is_installed, "running": running, "phase": extra, "automatic": False,
        "chain": chain, "links": links,
        "needs": _needs(conn, feeder, rows, feeders, slots, providers, installed, units) if feeder and not via else None,
        "flowing": flow.get("flowing"), "mismatch": mismatch,
        "flow_topic": prov.get("flow") if prov else None,     # its meter: pages subscribe to it
        "feeder": {"device": feeder[0], "port": feeder[1]} if feeder else None, "via": via,
        "present": present, "transmits": spec["transmits"],
        "connect_inside": bool(spec.get("connect_inside")), "into": spec.get("into"),
        "excludes": list(spec.get("excludes", [])), "unattended": bool(spec.get("unattended")),
        "runs_alone": bool(spec.get("runs_alone")), "inside_note": spec.get("inside_note"),
        "plugin": prov["plugin"] if prov else None,
        # What it runs: the plugin's own word once there is a plugin, the
        # catalogue's until then (drawn dotted while not installed).
        "units": units_run,
        "page": (prov["page"] if prov else None) or bool(spec.get("page")),
        "panel": (prov.get("panel") if prov else None) or spec.get("panel"),
    }


def _needs(conn, feeder, rows, feeders, slots, providers, installed, units):
    """{"service", "up"} when the feeding port needs another port's service
    (the kind's "with", unless the device's settings leave that port unused):
    up True while that service runs from the same device, False when it does
    not, None when its unit is not known yet."""
    kind = next((k for did, k in rows if did == feeder[0]), None)
    other = hardware.with_port(kind, feeder[1], devices.device(conn, feeder[0])["params"]) if kind else None
    if not other:
        return None
    names = next((n for port, n, _ in hardware.routes(kind) if port == other), ())
    need = names[0] if names else None
    if need is None:
        return None
    need = hardware.instance(need, feeder[0])          # a per-device service: this device's own
    prov = providers.get(hardware.service_of(need))
    main = prov["units"][0] if prov and prov["units"] and prov["plugin"] in installed else None
    if main is not None and need in slots:
        main = hardware.in_slot([main], slots[need])[0]
    if feeders.get(need) != (feeder[0], other) or main is None:
        return {"service": need, "up": False}
    unit = units.get(main)
    return {"service": need, "up": None if unit is None else unit == "ACTIVE"}


def _automatic(svc, spec, prov, rows, presence, installed, units):
    is_installed = bool(prov) and prov["plugin"] in installed
    fed = [{"device": did, "port": port, "present": presence.get(did)}
           for did, kind in rows for port, names, _ in hardware.routes(kind) if svc in names]
    main = prov["units"][0] if prov and prov["units"] else None
    unit = units.get(main) if is_installed and main else None
    if not is_installed:
        state = "not_installed"
    elif unit == "ACTIVE":
        state = "active"
    elif not any(f["present"] is not False for f in fed):
        state = "no_device"
    else:
        state = "unknown" if unit is None else "stopped"
    return {
        "id": svc, "state": state, "installed": is_installed, "running": True, "automatic": True,
        "feeder": None, "feeders": fed, "via": None, "present": None, "transmits": spec["transmits"],
        "connect_inside": False, "into": None, "excludes": [],
        "plugin": prov["plugin"] if prov else None,
        "units": prov["units"] if prov else list(spec.get("runs", [])),
        "page": (prov["page"] if prov else None) or bool(spec.get("page")),
    }


def unit_name(unit):
    return unit if "." in unit else f"{unit}.service"


def units_to_watch(installed):
    """The systemd units of installed service plugins: the sampler asks these."""
    return sorted({u for p in features.service_providers().values() if p["plugin"] in installed
                   for u in hardware.every_slot(p["units"])})


def kept_running(installed):
    """[(id, [units])] that run because something installed is, with no device
    and nothing to connect: Web SSH (core), a plugin's keep_running units
    (netwatch), an option's (receiver.dmr). The reconciler supervises them like services."""
    out = []
    if "webssh" in installed:
        out.append(("webssh", [unit_name(units_mod.WEBSSH)]))
    for pid, m in features.nodes().items():
        if pid in installed and m.get("keep_running"):
            out.append((pid, [unit_name(u) for u in m["keep_running"]]))
    return out
