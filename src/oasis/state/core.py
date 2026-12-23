"""The state service's logic, with no sockets: tested against a temporary state.db.

Inputs are detector events (published on topic hardware.detect) and calls from
other oasis processes. Outputs are events, as envelopes:

    {"seq", "at", "topic", "source", "level", "logged", "retained", "data"}

Every input returns the events it caused; the server sends them on. Some topics
are RETAINED: their latest value is kept and sent first to anyone who connects,
so a late subscriber is never behind. Some are LOGGED: written to the event
table as they happen, because they are the station's history.

Presence is live and lives here, in memory: True (present), False (absent) or
None (never looked, or the detector could not look). It is never written to
state.db (decision #5). A device row exists only because detection saw it.
"""
import json
import sqlite3
import time
from datetime import datetime, timezone

from oasis.common import db, devices, features, hardware, services
from oasis.common.sysinfo import boot_id
from oasis.common.db import transaction

LEVELS = ("info", "warning", "error")

# Calls a plugin's provider answers, and what it publishes about them, from the
# plugins' manifests (features.provided()). oasis-state forwards the calls
# (server.py) and relays the events; it holds no plugin state of its own. The
# retained ones say what is going on now (a scan, a pairing, the paired
# devices); "activity" is cleared when the provider goes; the logged ones are
# the history.
_PROVIDED = features.provided()
# oasis-safety provides safety.cancel and safety.battery_clock: without it, a call says "no provider".
PROVIDED_CALLS = _PROVIDED["calls"] | {"safety.cancel", "safety.battery_clock"}
PROVIDED_ACTIVITY = _PROVIDED["activity"]
PROVIDED_RETAINED = _PROVIDED["retained"] | PROVIDED_ACTIVITY
PROVIDED_LOGGED = _PROVIDED["logged"]
PROVIDED_TOPICS = PROVIDED_RETAINED | PROVIDED_LOGGED

# A service's flow topic (its stream measured by its plugin's provider) -> the service.
FLOW_TOPICS = {prov["flow"]: svc for svc, prov in features.service_providers().items() if prov.get("flow")}


def _flow_service(svc, data):
    """The service a flow is about: a per-device one's names its instance (cat@<device>)."""
    named = str(data.get("service") or "")
    return named if hardware.per_device(svc) and named.startswith(f"{svc}@") else svc

# oasis-safety's (safety/__main__.py): its state, retained, and its history,
# which it writes to state.db itself (synchronous=FULL, so the reason for a
# stop survives a power cut): relayed here, never stored twice.
SAFETY_RETAINED = {"safety.status", "safety.battery"}
SAFETY_LOGGED = {"safety.armed", "safety.tripped", "safety.cancelled", "safety.recovered", "safety.cleared",
                 "safety.stopped", "safety.warning", "safety.warning_over", "safety.shutdown",
                 "safety.battery_changed", "safety.battery_clock"}
SAFETY_TOPICS = SAFETY_RETAINED | SAFETY_LOGGED

# Station access (oasis-web's server/access.py): who opened Setup, wrong PINs. The level is the topic's.
ACCESS_LOGGED = {"access.unlocked": "info", "access.locked": "info", "access.pin_wrong": "warning",
                 "access.device_requested": "info", "access.device_approved": "info", "access.device_refused": "info",
                 "access.device_deleted": "info", "access.devices_deleted": "info", "access.refused": "warning"}

RETAINED = {"hardware.devices", "hardware.services", "state.clients", "state.plugins", "state.version",
            "state.updates", "system.status"} | PROVIDED_RETAINED | SAFETY_RETAINED
LOGGED = {"hardware.present", "hardware.absent", "hardware.links", "hardware.duplicate", "hardware.unknown",
          "hardware.assigned", "hardware.released", "hardware.intent", "hardware.params", "state.client",
          "state.reboot_needed", "state.reboot", "state.updates_changed", "service.start", "service.stop", "service.failed",
          "service.recovered", "service.restart"} | PROVIDED_LOGGED | SAFETY_LOGGED | set(ACCESS_LOGGED)

# The calls other processes may make, and the devices.py function behind each.
CALLS = {
    "assign": lambda conn, a: devices.assign(conn, a["device"], a["port"], a["route"]),
    "unassign": lambda conn, a: devices.unassign(conn, a["device"], a["port"]),
    "enable": lambda conn, a: devices.enable(conn, a["device"]),
    "set_params": lambda conn, a: devices.set_params(conn, a["device"], a["params"]),
    "set_label": lambda conn, a: devices.set_label(conn, a["device"], a.get("label")),
    "set_tuner": lambda conn, a: devices.set_tuner(conn, a["device"], a.get("tuner")),
    "forget": lambda conn, a: devices.forget(conn, a["device"]),
    "rename_pending": lambda conn, a: devices.rename_pending(conn, a["kind"], a["from"], a["to"]),
    "devices": lambda conn, a: devices.devices(conn),
    "set_intent": lambda conn, a: devices.set_intent(conn, a["service"], a["running"]),
}
READ_ONLY = {"devices"}


class CallError(Exception):
    """A call that is not one of CALLS, or is missing what it needs."""

    def __init__(self, code, **values):
        super().__init__(code)
        self.code = code
        self.values = values


OPERATOR = "oasis-web"           # calls from the web server are an operator's
UPDATE_HOLD_S = 10800            # a dead worker's hold lapses; longer than apt (600 + 1200 s) and any build


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")




class State:
    def __init__(self, conn):
        self.conn = conn
        self.seq = 0
        self.retained = {}
        self.look_updates = None    # set by state/updates.py: ask it to look again
        self.presence = {}          # device id -> True / False / None
        self.info = {}              # device id -> what the detector last said (tty, sound card)
        self.duplicates = {}        # (kind, identity) -> ports
        self.clients = {}           # name -> count of connections
        self.browsers = 0
        self.units = {}             # service plugin unit -> ACTIVE / STOPPED / None, from the sampler
        self.phases = {}            # service -> the reconciler's word while it is not running (paused, retrying)
        self.flows = {}             # service -> its flow topic's last data (flowing, device)
        self.busy = {}              # plugin -> when its install / remove job was queued
        self.renaming = {}          # device -> when RENAME began writing it: its services held stopped
        self.updating = {}          # feature -> when its update job began: its units held stopped
        self.update_down = {}       # feature -> the hold's start the reconciler last found every unit down for
        self.fresh = set()          # plugins whose job was just recorded: their services start afresh
        self.boot_id = boot_id()
        self.safety = {}            # oasis-safety's last safety.status: the reconciler starts nothing while it holds

    # -- envelopes ---------------------------------------------------------------

    def _event(self, topic, data, source, level="info", store=True):
        """An envelope. level says how much it matters, by consequence: info,
        warning (something stopped working, or nobody can tell), error."""
        assert level in LEVELS, level
        self.seq += 1
        # logged: whether it is history (the event table, SYSLOG's rows).
        # retained: whether it is the latest value of something live, which a
        # reader keeps and hands to anyone who asks later. Readers decide by
        # these, never by a list of topics.
        env = {"seq": self.seq, "at": _now(), "topic": topic, "source": source, "level": level,
               "logged": topic in LOGGED, "retained": topic in RETAINED, "data": data}
        if topic in RETAINED:
            self.retained[topic] = env
        if topic in LOGGED and store:
            try:
                with transaction(self.conn):
                    self.conn.execute("INSERT INTO event (at, topic, source, level, data) VALUES (?, ?, ?, ?, ?)",
                                      (env["at"], topic, source, level, json.dumps(data)))
            except sqlite3.Error as exc:            # a locked database loses the history line, never the live event
                print(f"oasis-state: {topic} not kept in the history: {exc}", flush=True)
        return env

    def start(self):
        """The retained picture at start: every known device, presence unknown;
        who is connected; which plugins are installed."""
        devices.tidy(self.conn)       # what the catalogue no longer allows (a GPS connected to gpsd)
        return [*self._hardware_events("oasis-state"), self._clients_event(), self._plugins_event("oasis-state")]

    def _plugins_event(self, source):
        """state.plugins (retained): the plugins installed on this station.
        oasis-detect loads the detection plugins among them, and restarts when
        that set changes (oasis-web calls plugins.reload once it has recorded
        an install or a removal)."""
        return self._event("state.plugins", {"installed": sorted(features.installed(self.conn))}, source)

    def _hardware_events(self, source):
        """hardware.devices and hardware.services: whatever changes one may change the other."""
        return [self._devices_event(source), self._services_event(source)]

    def _services_event(self, source):
        """hardware.services (retained): every service, what feeds it and its state (common/services.py)."""
        data = services.picture(self.conn, self.presence, set(db.installed_components(self.conn)), self.units,
                                self.phases, self.flows)
        return self._event("hardware.services", data, source)

    def _devices_event(self, source):
        rows = devices.devices(self.conn)
        for row in rows:
            row["present"] = self.presence.get(row["id"])
            row["live"] = self.info.get(row["id"], {})
        return self._event("hardware.devices", rows, source)

    def _clients_event(self):
        return self._event("state.clients", {"local": dict(self.clients), "browsers": self.browsers}, "oasis-state")

    # -- routes: what changed, by any cause ---------------------------------------

    def _feeders(self):
        return {svc: (dev, port) for svc, dev, port in
                self.conn.execute("SELECT service, device_id, port FROM assignment_service")}

    def _route_events(self, before, source):
        after = self._feeders()
        out = []
        for svc in sorted(before.keys() | after.keys()):
            old, new = before.get(svc), after.get(svc)
            if old == new:
                continue
            if old:
                out.append(self._event("hardware.released", {"service": svc, "device": old[0], "port": old[1]},
                                       source, "warning"))
            if new:
                out.append(self._event("hardware.assigned", {"service": svc, "device": new[0], "port": new[1]}, source))
        return out

    # -- the detector -----------------------------------------------------------

    def detect(self, event, source="oasis-detect"):
        """Apply one detector event (the lines oasis-detect writes)."""
        kind = event.get("event")
        before = self._feeders()
        out = []
        if kind == "snapshot":
            seen = set()
            unknown = set(event.get("unknown", []))
            for item in event.get("present", []):
                # A snapshot says nothing about a device whose presence was only
                # unknown (every boot would log every device), but a device seen
                # for the first time ever is always news (the DRAWS board came up
                # after its reboot and SYSLOG never said so, .46 2026-10-01).
                new = not self._known(item["kind"], item["identity"])
                did = devices.seen(self.conn, item["kind"], item["identity"], item.get("model"))
                seen.add(did)
                was, links = self.presence.get(did), self.info.get(did, {}).get("links")
                self.info[did] = item.get("info", {})
                if was is False or new:
                    out.append(self._present(did, source, new))
                elif was is True:
                    out += self._links(did, links, source)
                out += self._enabled(did, source)
                self.presence[did] = True
                parts = self._parts(did, self._usable(did))
                if self._usable(did):
                    seen |= parts
            for row in devices.devices(self.conn):
                if row["id"] in seen or row["kind"] in unknown:
                    continue                             # not looked for yet: as it was
                if self.presence.get(row["id"]) is True:
                    out.append(self._absent(row["id"], source))
                self.presence[row["id"]] = False
            self.duplicates = {}
        elif kind == "present":
            new = not self._known(event["kind"], event["identity"])
            did = devices.seen(self.conn, event["kind"], event["identity"], event.get("model"))
            was, links = self.presence.get(did), self.info.get(did, {}).get("links")
            self.info[did] = event.get("info", {})
            self.presence[did] = True
            self._parts(did, self._usable(did))
            # "Plugged in" is an arrival. A device already present whose links
            # changed (the Pluto's USB cable added or pulled) says that instead;
            # any other change (a new address) only updates the device.
            if was is True:
                out += self._links(did, links, source)
            else:
                out.append(self._present(did, source, new))
            out += self._enabled(did, source)
        elif kind == "absent":
            did = devices.device_id(event["kind"], event["identity"])
            known = self.conn.execute("SELECT 1 FROM device WHERE id = ?", (did,)).fetchone()
            if known and self.presence.get(did) is not False:
                self.presence[did] = False
                self._parts(did, False)
                out.append(self._absent(did, source))
        elif kind == "settled":
            # Looked for at last: a device of these kinds not reported present is absent.
            kinds = set(event.get("kinds", []))
            for row in devices.devices(self.conn):
                if row["kind"] in kinds and self.presence.get(row["id"]) is not True:
                    self.presence[row["id"]] = False
        elif kind == "duplicate":
            key = (event["kind"], event.get("identity", ""))
            self.duplicates[key] = event.get("ports", [])
            # Two devices one identity: neither is usable.
            out.append(self._event("hardware.duplicate", {"kind": key[0], "identity": key[1],
                                                         "ports": self.duplicates[key]}, source, "warning"))
        elif kind == "unknown":
            # Nobody can tell what is plugged in.
            out.append(self._event("hardware.unknown", {"source": event.get("source", ""),
                                                       "error": event.get("error", "")}, source, "warning"))
        else:
            return []
        out += self._route_events(before, source)
        out.extend(self._hardware_events(source))
        return out

    def _parts(self, did, present):
        """A board's parts are present exactly when the board is."""
        ids = {r[0] for r in self.conn.execute("SELECT id FROM device WHERE parent = ?", (did,))}
        for part in ids:
            self.presence[part] = present
        return ids

    def _who(self, did):
        """What names a device in an event: its row, and the name it gave itself
        when last seen (a Bluetooth radio's), kept for the moment it goes."""
        row = devices.device(self.conn, did)
        return {"device": did, "kind": row["kind"], "identity": row["identity"], "label": row["label"],
                "model": row["model"], "name": self.info.get(did, {}).get("name")}

    def _usable(self, did):
        """A board fitted but not enabled (its HAT EEPROM read, its driver not
        up) is present; its parts (audio, GPS) are not."""
        return self.info.get(did, {}).get("enabled") is not False

    def _enabled(self, did, source):
        """A HAT board's state (fitted / enabled), logged whenever it differs
        from what the history last said about it, or the history never said:
        enabling and removing both cross a reboot, where presence starts
        unknown, so the history is what remembers."""
        now = self.info.get(did, {}).get("enabled")
        if now is None:
            return []
        row = self.conn.execute(
            "SELECT data FROM event WHERE topic = 'hardware.present' AND data LIKE ? ORDER BY id DESC LIMIT 1",
            (f'%"device": "{did}"%',)).fetchone()
        last = (json.loads(row[0]).get("info") or {}).get("enabled") if row else None
        if last == now:
            return []
        data = dict(self._who(did), info=self.info.get(did, {}))
        if now:
            data["enabled_now"] = True
        return [self._event("hardware.present", data, source)]

    def _known(self, kind, identity):
        did = devices.device_id(kind, identity)
        return self.conn.execute("SELECT 1 FROM device WHERE id = ?", (did,)).fetchone() is not None

    def _present(self, did, source, new=False):
        data = dict(self._who(did), info=self.info.get(did, {}))
        if new:
            data["new"] = True          # first time this station has ever seen it
        return self._event("hardware.present", data, source)

    def _links(self, did, before, source):
        now = self.info.get(did, {}).get("links")
        if before is None or now is None or before == now:
            return []
        return [self._event("hardware.links", dict(self._who(did), links=now, before=before), source)]

    def _feeds(self, did):
        """The services a device (or a board through its parts) feeds."""
        return [r[0] for r in self.conn.execute(
            "SELECT service FROM assignment_service WHERE device_id = ? OR device_id IN "
            "(SELECT id FROM device WHERE parent = ?) ORDER BY service", (did, did))]

    def _absent(self, did, source):
        # A warning only when it costs something: a device that feeds a service
        # leaves that service with no device. A spare dongle unplugged is info.
        feeds = self._feeds(did)
        return self._event("hardware.absent", dict(self._who(did), feeds=feeds), source,
                           "warning" if feeds else "info")

    # -- calls --------------------------------------------------------------------

    def call(self, name, args, source):
        """(result, events). Raises CallError for an unknown call or missing
        argument, devices.DeviceError for a change the rules refuse."""
        if name == "plugins.reload":
            env = self._plugins_event(source)
            return env["data"], [env, self._services_event(source)]
        if name in ("plugins.busy", "plugins.done"):
            # An install or remove job for a plugin: busy while it runs (the
            # reconciler leaves its services alone), done once recorded (they
            # start again at once, on a fresh ladder).
            feature = str(args.get("feature") or "")
            if name == "plugins.busy":
                self.busy[feature] = time.monotonic()
            else:
                self.busy.pop(feature, None)
                self.fresh.add(feature)
            return {"feature": feature, "busy": feature in self.busy}, [self._services_event(source)]
        if name == "plugins.update":
            # The root worker, as an update job starts: the reconciler stops the feature's
            # units and starts none of them until that worker releases it (never a record:
            # it may be an earlier job's). Polled until down; the hold's start stays the first call's.
            feature = str(args.get("feature") or "")
            if not args.get("on"):
                self.updating.pop(feature, None)
            else:
                now = time.monotonic()
                self.busy[feature] = now                     # busy was stamped when queued: it may lapse first
                if not self.updating_now(feature):
                    self.updating[feature] = now
            down = self.updating_now(feature) and self.update_down.get(feature) == self.updating[feature]
            return {"feature": feature, "down": down}, [self._services_event(source)]
        if name == "device.hold":
            # RENAME writes a dongle's serial (rtl_sdr routes): the services it feeds are held
            # stopped meanwhile, and start again when released. down: none of them runs now.
            device = str(args.get("device") or "")
            if args.get("on"):
                self.renaming[device] = time.monotonic()
            else:
                self.renaming.pop(device, None)
            rows = [r for r in services.picture(self.conn, self.presence, set(db.installed_components(self.conn)),
                                                self.units) if (r.get("feeder") or {}).get("device") == device
                    and not r.get("via")]       # APRS through the SDR feed opens nothing: the feed does
            return ({"services": [r["id"] for r in rows], "down": all(r["state"] != "active" for r in rows)},
                    [self._services_event(source)])
        if name == "data.changed":
            # A dataset refreshed or tried (the pass, the worker): the DATA card reads again.
            # Neither history nor retained: the card asks oasis-web for the rows.
            env = self._event("data.changed", {}, source)
            return {}, [env]
        if name == "reboot_needed":
            # An install or removal that takes effect only after a reboot: the
            # history says so until the operator reboots (oasis never does);
            # Setup lights REBOOT while one carries this boot's id.
            env = self._event("state.reboot_needed", {"feature": str(args.get("feature") or ""), "boot": self.boot_id},
                              source, "warning")
            return env["data"], [env]
        if name == "access.event" and source == OPERATOR:
            topic, data = args.get("topic"), args.get("data")
            if topic not in ACCESS_LOGGED or not isinstance(data, dict):
                raise CallError("state.missing_argument", name="topic")
            kept = {k: (v if isinstance(v, int) else str(v)[:120]) for k, v in data.items()
                    if k in ("address", "browser", "wait_s", "name", "route", "n")}
            env = self._event(topic, kept, source, ACCESS_LOGGED[topic])
            return env["data"], [env]
        if name == "reboot_asked":
            # The operator pressed REBOOT in Setup: the last thing SYSLOG says before it goes.
            env = self._event("state.reboot", {"by": str(args.get("by") or "")}, source, "warning")
            return env["data"], [env]
        if name == "updates.look":
            # oasis-web read apt again (a Setup read): look too; the answer goes out on the bus.
            if self.look_updates:
                self.look_updates()
            return {}, []
        fn = CALLS.get(name)
        if fn is None:
            raise CallError("state.unknown_call", name=name)
        before = self._feeders()
        try:
            result = fn(self.conn, args or {})
        except KeyError as exc:
            raise CallError("state.missing_argument", name=exc.args[0]) from exc
        if name in READ_ONLY:
            for row in result:
                row["present"] = self.presence.get(row["id"])
                row["live"] = self.info.get(row["id"], {})
            return result, []
        if source == OPERATOR and (name == "assign" or (name == "set_intent" and args.get("running"))):
            # A human connected or started it: it may transmit in this boot.
            started = ([hardware.instance(s, args["device"]) for s in args["route"]] if name == "assign"
                       else [args["service"]])
            devices.mark_started(self.conn, started, self.boot_id)
        out = self._route_events(before, source)
        if name == "set_intent":
            data = {**result, **({"by": str(args["by"])[:60]} if args.get("by") else {})}    # who pressed, in SYSLOG
            out.append(self._event("hardware.intent", data, source, "info" if result.get("running") else "warning"))
        if name == "set_params":
            out.append(self._event("hardware.params", {"device": args["device"], "changed": args["params"],
                                                       "params": result}, source))
        return result, out + self._hardware_events(source)

    # -- what providers publish ------------------------------------------------------

    def accepts(self, topic):
        """Whether a client may publish this topic here: what plugins provide.
        (The bus server asks; oasis-traffic's state answers its own way.)"""
        return topic in PROVIDED_TOPICS or topic in SAFETY_TOPICS

    def relay(self, topic, data, source, level=None):
        """An event a provider published about its own work. The level is the
        provider's (it knows the consequence); anything else reads as info. A
        logged one names its own SYSLOG text: data["syslog"] is a key in the
        plugin's language file, filled from the rest of data."""
        if topic in SAFETY_TOPICS:
            return self._safety(topic, data, source, level)
        if topic in LOGGED and isinstance(data, dict) and "value" in data and self._last_value(topic) == data["value"]:
            # A provider that restarts forgets what it last logged ("GPS: no
            # fix" again after every oasis-detect restart): the history is
            # oasis-state's, so a repeat of the same value is dropped here.
            return []
        out = [self._event(topic, data, source, level if level in LEVELS else "info")]
        if topic in FLOW_TOPICS:
            data = data if isinstance(data, dict) else {}
            out += self._flow(_flow_service(FLOW_TOPICS[topic], data), data)
        return out

    def _safety(self, topic, data, source, level):
        """oasis-safety's event: already in state.db (it wrote it), so only
        relayed. A stop changed the services' intents: their picture again."""
        out = [self._event(topic, data, source, level if level in LEVELS else "info", store=False)]
        if topic == "safety.status" and isinstance(data, dict):
            self.safety = data
        if topic == "safety.stopped":
            out.append(self._services_event(source))
        return out

    def renaming_now(self, device, max_s=120):
        """True while RENAME holds this device (a hold left by a dead request lapses)."""
        since = self.renaming.get(device)
        return since is not None and time.monotonic() - since < max_s

    def updating_now(self, feature):
        """True while an update job holds this feature's units stopped (a hold left by a dead worker lapses)."""
        since = self.updating.get(feature)
        return since is not None and time.monotonic() - since < UPDATE_HOLD_S

    def update_looked(self, feature, since, down):
        """The reconciler's look at a feature held since `since`: whether every unit of it is down."""
        if down:
            self.update_down[feature] = since
        else:
            self.update_down.pop(feature, None)

    def holds(self):
        """True while safety holds the station: a countdown is running (a
        service started now would be stopped within seconds) or it stopped
        everything. The reconciler starts nothing then."""
        return self.safety.get("mode") in ("armed", "cooldown", "tripped")

    def _flow(self, svc, data):
        """A service's stream, measured: hardware.services again only when what
        it decides changed (flowing, the device opened), not on every count."""
        old = self.flows.get(svc, {})
        self.flows[svc] = data
        if (old.get("flowing"), old.get("device")) == (data.get("flowing"), data.get("device")):
            return []
        return [self._services_event("oasis-state")]

    def _last_value(self, topic):
        row = self.conn.execute("SELECT data FROM event WHERE topic = ? ORDER BY id DESC LIMIT 1", (topic,)).fetchone()
        return json.loads(row[0]).get("value") if row else None

    # -- what the reconciler says -----------------------------------------------------

    def units_seen(self, states):
        """The units' states as the reconciler read them: hardware.services
        again when one changed."""
        merged = dict(self.units, **states)
        if merged == self.units:
            return []
        self.units = merged
        return [self._services_event("oasis-state")]

    def set_phases(self, phases):
        if phases == self.phases:
            return []
        self.phases = phases
        return [self._services_event("oasis-state")]

    def service_event(self, topic, data, level="info"):
        """service.start / stop / failed / recovered / restart: the reconciler's history."""
        return [self._event(topic, data, "oasis-state", level)]

    def system_status(self, data):
        """system.status (retained): the masthead's picture, common/status.py.
        The service plugins' unit states it carries go to hardware.services
        instead, republished only when one changed."""
        data = dict(data)
        units = dict(self.units, **data.pop("service_units", {}))
        out = [self._event("system.status", data, "oasis-state")]
        if units != self.units:                     # merged as units_seen: one replacing the other's woke the reconciler
            self.units = units
            out.append(self._services_event("oasis-state"))
        return out

    # -- who is connected -------------------------------------------------------

    def client(self, name, connected):
        n = self.clients.get(name, 0) + (1 if connected else -1)
        if n > 0:
            self.clients[name] = n
        else:
            self.clients.pop(name, None)
        level = "info" if connected else "warning"
        out = [self._event("state.client", {"name": name, "connected": connected}, "oasis-state", level)]
        if not connected and name not in self.clients:
            out += self._activity_ended(name)
        if name == "oasis-detect" and not connected and name not in self.clients:
            # Nobody is looking: presence is unknown, not absent.
            for did in self.presence:
                self.presence[did] = None
            out.extend(self._hardware_events("oasis-state"))
        return out + [self._clients_event()]

    def _activity_ended(self, name):
        """A client left: the activity it published says nothing is going on
        ({}), so no page waits on a dead pairing and its flow reads unknown.
        Only its own: another plugin's activity is still true."""
        out = []
        for topic in sorted(PROVIDED_ACTIVITY):
            env = self.retained.get(topic)
            if env is not None and env["data"] and env["source"] == name:
                out.append(self._event(topic, {}, "oasis-state"))
                if topic in FLOW_TOPICS:
                    svc = FLOW_TOPICS[topic]
                    for key in [k for k in self.flows if k == svc or k.startswith(f"{svc}@")] or [svc]:
                        out += self._flow(key, {})
        return out

    def browser(self, connected):
        self.browsers += 1 if connected else -1
        return [self._clients_event()]
