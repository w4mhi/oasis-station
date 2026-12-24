"""The reconciler (decision 15): the only thing that starts, stops or restarts
services. It runs inside oasis-state, which holds what it compares (the
connections, START/STOP, presence, what is installed), and acts on the
difference with `sudo systemctl`, granted unit by unit (privileges.py).

The decisions are common/reconcile.py's; this is the part that touches the
world:

  - it learns that a unit changed from systemd's own journal: PID 1 writes a
    line, with the unit's name, for every start, stop and failure. (Listening
    on D-Bus would need root: BecomeMonitor is refused to the operator, .46
    2026-10-02.) A slow look every IDLE_S catches anything missed;
  - it reads every supervised unit's state in one `systemctl show`;
  - while something is pending (starting, confirming a failure, a retry due)
    it looks again every TICK_S;
  - before starting a service it runs the plugin's configure helper, if the
    plugin has one, with the device that feeds it (a dongle's serial);
  - services sharing a radio chain (Winlink and the RMS gateway on one port)
    bring it up once per look and before their own units, and a restart of the
    chain restarts the others on it: they were bound to the port that went;
  - every action and failure is an event: SYSLOG's history and STATION's words.
"""
import asyncio
import dataclasses
import hashlib
import json
import shutil
import subprocess
import time

from oasis.common import db, devices, features, hardware, jsonfile, paths, privileges, reconcile, services

TICK_S = 5
IDLE_S = 60
BUSY_MAX_S = 900          # a job never recorded (its worker died) stops holding after this
SYSTEMCTL = "/usr/bin/systemctl"


class Systemd:
    """systemctl, through sudo for changes. Off systemd every state is None
    (unknown), and the reconciler does nothing."""

    def states(self, units):
        if not units or shutil.which("systemctl") is None:
            return {u: None for u in units}
        try:
            r = subprocess.run(["systemctl", "show", "-p", "Id", "-p", "ActiveState", "--", *units],
                               capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return {u: None for u in units}
        out, unit = {}, None
        for line in r.stdout.splitlines():
            key, _, value = line.partition("=")
            if key == "Id":
                unit = value
            elif key == "ActiveState" and unit:
                out[unit] = value
        return {u: out.get(u) for u in units}

    def stopping(self):
        """True while the machine shuts down or reboots: systemd stops every unit then."""
        if shutil.which("systemctl") is None:
            return False
        try:
            r = subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return False
        return r.stdout.strip() == "stopping"

    def act(self, action, unit):
        try:
            r = subprocess.run(["sudo", "-n", SYSTEMCTL, action, unit], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return False, str(exc)
        return r.returncode == 0, (r.stderr or r.stdout).strip()

    def helper(self, name, args):
        try:
            r = subprocess.run(["sudo", "-n", str(privileges.helper_path(name)), *args],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError, privileges.NotAllowed) as exc:
            return False, str(exc)
        return r.returncode == 0, (r.stderr or r.stdout).strip()


class Reconciler:
    def __init__(self, state, broadcast, system=None, clock=time.monotonic):
        self.state, self.broadcast = state, broadcast
        self.system = system or Systemd()
        self.clock = clock
        self.ladders = {}           # service id -> reconcile.Ladder
        self.seen = {}              # service id -> (wanted, up) at the last look
        self.dipped = {}            # service id -> "unit" or "silent": what its last unconfirmed failure was
        self.settings = {}          # service id -> its feeding device's settings when last started
        self.ran = {}               # service id -> the units it was last started with
        self.wake = None
        self.pending = False
        self.watched = set()
        self.items, self.fresh_chain, self.acted = [], set(), set()

    # -- what it supervises ----------------------------------------------------------

    def supervised(self, updating=frozenset()):
        """[service doc + supervised, base, started_boot] for everything it looks after.
        updating: the features whose update holds their units stopped."""
        conn = self.state.conn
        installed = set(db.installed_components(conn))
        boots = devices.started_boots(conn)
        out = []
        for svc in services.picture(conn, self.state.presence, installed, self.state.units):
            if svc["automatic"] or not svc["installed"] or svc.get("placeholder"):
                continue                            # a per-device service with no device runs nothing
            feeder = svc.get("feeder") or {}
            out.append(dict(svc, supervised=True, base=False, started_boot=boots.get(svc["id"]),
                            renaming=bool(feeder) and self.state.renaming_now(feeder.get("device")),
                            updating=bool(_features(svc) & updating),
                            units=[services.unit_name(u) for u in svc["units"]], raw_units=svc["units"]))
        nodes = features.nodes()
        for sid, units in services.kept_running(installed):
            # Held while its own plugin's or option's job runs (core's Web SSH has none).
            # Its own key: a plugin may run a service of its own name (satellites).
            plugins = [sid] if sid in nodes else []
            out.append({"id": sid, "key": f"keep:{sid}", "supervised": True, "base": True, "units": units,
                        "raw_units": units, "plugins": plugins, "updating": bool(set(plugins) & updating)})
        return out

    @staticmethod
    def _actual(item, states):
        """The state the decision reads. A service: its first unit, which decides
        whether it runs (gpsd before chrony). Something kept running: up only
        when every unit is; the traffic bus was up while its sources were
        dead, and the pair read as running for 20 minutes (.46, 2026-10-02)."""
        if not item["units"]:
            return None
        if not item["base"] and not item.get("chain") and not item.get("links"):
            return states.get(item["units"][0])     # a radio chain counts too: Pat up, direwolf dead, is down
        found = [states.get(u) for u in item["units"]]
        if any(s is None for s in found):
            return None
        return next((s for s in found if s not in reconcile.UP), found[0])

    def _held(self, item):
        """True while an install or remove job for one of its plugins runs."""
        plugins = item.get("plugins") or ([item["plugin"]] if item.get("plugin") else [])
        now = time.monotonic()
        for pid in plugins:
            since = self.state.busy.get(pid)
            if since is not None and now - since < BUSY_MAX_S:
                return True
        return False

    # -- for DIAG --------------------------------------------------------------------

    def facts(self):
        """What it decides on, for every service and everything kept running:
        DIAG reads these with the units' states (common/diag.py)."""
        conn, now = self.state.conn, self.clock()
        installed = set(db.installed_components(conn))
        boots = devices.started_boots(conn)
        providers, nodes = features.service_providers(), features.nodes()
        out = []
        for svc in services.picture(conn, self.state.presence, installed, self.state.units, self.state.phases,
                                    self.state.flows):
            sid, prov, chain = svc["id"], providers.get(svc.get("of") or svc["id"]) or {}, svc.get("chain") or {}
            units = [services.unit_name(u) for u in svc["units"]]
            item = dict(svc, base=False, units=units)
            helper = (self._helper_args(item) if svc["installed"] and not svc["automatic"] and not svc.get("placeholder")
                      else None)
            slot = svc.get("slot") or 0
            files = {path.replace("{slot}", str(slot)): units[0] for path in prov.get("files") or [] if units}
            files.update({path: services.unit_name(u) for path, u in (chain.get("files") or {}).items()})
            out.append({
                "key": sid, "id": sid, "base": False, "automatic": svc["automatic"], "installed": svc["installed"],
                "plugin": svc.get("plugin"), "state": svc["state"], "feeder": svc.get("feeder"),
                "feeders": svc.get("feeders"), "via": svc.get("via"), "present": svc.get("present"),
                "running": svc.get("running", True), "runs_alone": bool(svc.get("runs_alone")),
                "transmits": svc.get("transmits"), "unattended": bool(svc.get("unattended")),
                "started": boots.get(sid) == self.state.boot_id, "units": units,
                "chain": bool(chain), "chain_units": [services.unit_name(u) for u in chain.get("units") or []],
                "needs": svc.get("needs"),
                "measures": bool(prov.get("flow")), "flowing": svc.get("flowing"),
                "busy": self._held(item), "holds": self.state.holds(), "ladder": self._ladder(sid, now),
                "helper": {"name": helper[0], "args": helper[1]} if helper else None,
                "settings": prov.get("settings"), "files": files,
                "printer": prov.get("print") if svc["installed"] and not svc.get("placeholder") else None,
                "journal": [services.unit_name(u) for u in prov.get("journal") or []],
            })
        for sid, units in services.kept_running(installed):
            key = f"keep:{sid}"
            item = {"plugins": [sid] if sid in nodes else []}
            out.append({"key": key, "id": sid, "base": True, "automatic": False, "installed": True,
                        "plugin": sid if sid in nodes else None, "units": units, "chain": False, "chain_units": [],
                        "busy": self._held(item), "holds": self.state.holds(), "ladder": self._ladder(key, now),
                        "helper": None, "settings": None, "files": {}})
        return out

    def _ladder(self, key, now):
        ladder = self.ladders.get(key)
        if ladder is None or not (ladder.attempts or ladder.down_ticks):
            return None
        return {"attempts": ladder.attempts, "confirming": ladder.attempts == 0,
                "next_s": None if ladder.next_at is None else max(0, round(ladder.next_at - now))}

    # -- one look --------------------------------------------------------------------
    # systemctl runs in a worker thread (a start can take a minute; oasis-state's
    # event loop must not stop for it); state.db is touched on the loop only.

    async def tick(self):
        """Look once and act; returns the events to broadcast."""
        now = self.clock()
        holding = {f: since for f, since in self.state.updating.items() if self.state.updating_now(f)}
        items = self.supervised(set(holding))
        self.items, self.fresh_chain, self.acted = items, set(), set()
        units = sorted({u for item in items for u in item["units"]})
        self.watched = set(units)
        retired = [u for u in features.retired_units() if u not in self.watched]
        orphans = [u for u in features.slot_units() if u not in self.watched]
        states = await asyncio.to_thread(self.system.states, units + retired + orphans)
        # A unit a plugin renamed (CAT's one radio became one per slot, 2.231): stopped
        # if still running, as nothing else would; it holds what its successor needs.
        # A slot's unit no service owns now (a radio set back to none: its CAT kept
        # the port beside Direwolf, .46 2026-10-19): stopped, chain first.
        for unit in retired + orphans:
            if states.get(unit) in reconcile.UP:
                await asyncio.to_thread(self.system.act, "stop", unit)
        current = {item.get("key", item["id"]) for item in items}
        for key in [k for k in self.ran if k not in current]:
            self.ran.pop(key)                       # gone from the picture: its units are the orphans above
        events = self.state.units_seen({raw: _word(states.get(u)) for item in items
                                        for raw, u in zip(item["raw_units"], item["units"])})
        # Going down for a reboot: a unit systemd stops has not failed, and a start would be refused.
        # Asked after the states were read, so whatever the shutdown stopped is seen with it.
        if (any(reconcile.want(item, boot_id=self.state.boot_id).run and self._actual(item, states) not in reconcile.UP
                for item in items) and await asyncio.to_thread(self.system.stopping)):
            self.pending = False
            return events
        phases, pending, touched = {}, False, set()
        # Units an item not updating still runs on (a co-tenant's shared chain): another's stop or update leaves them.
        keep = {u for item in items if not item["updating"] and reconcile.want(item, boot_id=self.state.boot_id).run
                for u in item["units"]}
        fresh, self.state.fresh = self.state.fresh, set()
        for item in items:
            sid = item["id"]
            key = item.get("key", sid)              # the records below; sid names it in events
            if self._held(item) and not item["updating"]:
                continue                            # its job is stopping and replacing it: not a failure
            plugins = item.get("plugins") or ([item["plugin"]] if item.get("plugin") else [])
            if fresh & set(plugins):
                self.ladders[key] = reconcile.Ladder()     # just installed again: start at once
                self.seen.pop(key, None)
            ladder = self.ladders.setdefault(key, reconcile.Ladder())
            wanted = reconcile.want(item, boot_id=self.state.boot_id)
            actual = self._actual(item, states)
            before_down = ladder.down_ticks
            data = True
            if not item["base"] and features.service_providers().get(item.get("of") or sid, {}).get("flow"):
                data = (self.state.flows.get(sid) or {}).get("flowing")
            kept = dataclasses.replace(ladder)
            action, why, ladder = reconcile.step(now, wanted, actual, ladder, data)
            # The device's settings changed under a running service (its gain
            # in STATION): configured again and restarted, or it never sees them.
            settings = self._settings(item)
            if action is None and wanted.run and actual in reconcile.UP and settings is not None:
                if self.settings.get(key, settings) != settings:
                    action, why = "restart", "settings"
            # Moved to another port while running (Winlink, DRAWS left to right): the
            # old chain stops and every unit restarts; a start leaves a running Pat
            # dialling the old port (.46, 2026-10-07).
            gone = []
            if key not in self.ran and actual in reconcile.UP:
                self.ran[key] = item["units"]       # found running (oasis-state restarted)
            if wanted.run and self.ran.get(key) not in (None, item["units"]):
                others = {u for other in items if other is not item for u in other["units"]}
                gone = [u for u in self.ran[key] if u not in item["units"] and u not in others]
                action, why, ladder = "restart", "settings", kept
            elif action == "stop" and self.ran.get(key):
                # Its chain went with its device: stopped after it (.46, 2026-10-08, drw0's
                # kissattach left running, then restarted with the TNC and failed).
                others = {u for other in items if other is not item for u in other["units"]}
                gone = [u for u in self.ran[key] if u not in item["units"] and u not in others]
            if settings is not None and (action in ("start", "restart") or key not in self.settings):
                self.settings[key] = settings
            if action in ("start", "restart") and self.state.holds():
                # Safety holds the station (a countdown, or it stopped
                # everything): nothing starts, and the ladder stays as it was:
                # an attempt that never happened is not counted.
                action, why, ladder = None, "safety", kept
            self.ladders[key] = ladder
            # A failure is reported once confirmed: a restart from outside (by hand,
            # after a deploy) is caught mid-stop and was a false warning (.46, 2026-10-22).
            if before_down == reconcile.CONFIRM_TICKS - 1 and ladder.down_ticks == reconcile.CONFIRM_TICKS:
                events += self.state.service_event("service.failed", {"service": sid, "base": item["base"],
                                                                      "unit": item["units"][0],
                                                                      "state": "silent" if why == "silent" else actual},
                                                    "warning")
            elif before_down and not ladder.down_ticks and not ladder.attempts and actual in reconcile.UP and data is not False:
                if self.dipped.get(key) == "unit":
                    events += self.state.service_event("service.restart", {"service": sid, "base": item["base"],
                                                                           "unit": item["units"][0]})
            if why in ("confirming", "confirming_silent") and before_down == 0:
                self.dipped[key] = "silent" if why == "confirming_silent" else "unit"
            if why == "recovered":
                events += self.state.service_event("service.recovered", {"service": sid, "base": item["base"]})
            # A service that ran, or was wanted, and now is neither: its stop is
            # history whoever did it. dump1090-fa exits by itself a second before
            # its dongle's absence arrives, and SYSLOG said nothing (.46, 2026-10-02).
            was_wanted, was_up = self.seen.get(key, (False, False))
            up = actual in reconcile.UP
            if (was_wanted or was_up) and wanted.run is False and not up and action is None and not item["base"]:
                by = "safety" if self.state.safety.get("mode") == "tripped" else "itself" if was_up else "never_started"
                events += self.state.service_event("service.stop", {"service": sid, "base": False,
                                                                    "why": "safety" if by == "safety" else wanted.why,
                                                                    "by": by}, "warning")
            if actual is not None and wanted.run is not None:
                self.seen[key] = (bool(wanted.run), (up or action in ("start", "restart")) and action != "stop")
            if gone and action != "stop":
                await asyncio.to_thread(self._units, "stop", list(reversed(gone)))
            if key in self.acted and action in ("start", "restart"):
                action = None                       # restarted with a co-tenant this look
            if action or gone:
                touched.add(key)
            if action in ("start", "restart"):
                self.ran[key] = item["units"]
                self.acted.add(key)
            elif action == "stop":
                self.ran.pop(key, None)
            if action == "start":
                events += await self._start(item, ladder, why)
            elif action == "restart":
                events += await self._restart(item, ladder, why)
            elif action == "stop":
                events += await self._stop(item, why, keep)
                if gone:
                    await asyncio.to_thread(self._units, "stop", list(reversed(gone)))
            phase = reconcile.phase(wanted, actual, ladder, now)
            if phase and not item["base"]:
                phases[sid] = phase
            pending = pending or why in ("confirming", "confirming_silent", "waiting", "start", "retry", "silent") or bool(
                wanted.run and actual not in reconcile.UP)
        self.pending = pending
        self._looked_updating(holding, items, states, touched, keep)
        return events + self.state.set_phases(phases)

    def _looked_updating(self, holding, items, states, touched, kept):
        """For each feature held for its update: down when this look acted on none of its
        items and read every unit of them stopped, but those kept for an item not updating."""
        for feature, since in holding.items():
            mine = [item for item in items if feature in _features(item)]
            down = not any(item.get("key", item["id"]) in touched for item in mine) and all(
                states.get(u) in ("inactive", "failed") for item in mine for u in item["units"] if u not in kept)
            self.state.update_looked(feature, since, down)

    async def _start(self, item, ladder, why):
        sid = item["id"]
        helper = self._helper_args(item)
        if helper:
            ok, err = await asyncio.to_thread(self.system.helper, *helper)
            if not ok:
                return self.state.service_event("service.failed", {"service": sid, "base": item["base"],
                                                                   "unit": item["units"][0], "error": err or "configure failed"},
                                                    "error")
        # A chain's units may be half up (Pat running, the new port's chain not):
        # restart starts the stopped ones and gives the running ones the new config.
        action = "restart" if item.get("chain") else "start"
        failed, chain = await asyncio.to_thread(self._act, item, action, True)
        data = {"service": sid, "base": item["base"], "attempt": ladder.attempts, "why": why}
        if failed:
            data["error"] = "; ".join(failed)
        events = self.state.service_event("service.start", data, "warning" if failed or why == "retry" else "info")
        return events + (await self._cotenants(item) if chain else [])

    async def _restart(self, item, ladder, why="silent"):
        """Configured again, then restarted: a silent service (a retry), or one
        whose device's settings changed."""
        helper = self._helper_args(item)
        if helper:
            ok, err = await asyncio.to_thread(self.system.helper, *helper)
            if not ok:
                return self.state.service_event("service.failed", {"service": item["id"], "base": item["base"],
                                                                   "unit": item["units"][0], "error": err}, "error")
        failed, chain = await asyncio.to_thread(self._act, item, "restart")
        data = {"service": item["id"], "base": item["base"], "attempt": ladder.attempts, "why": why}
        if failed:
            data["error"] = "; ".join(failed)
        events = self.state.service_event("service.start", data, "warning" if failed or why == "silent" else "info")
        return events + (await self._cotenants(item) if chain else [])

    @staticmethod
    def _chain_units(item):
        return {services.unit_name(u) for u in ((item.get("chain") or {}).get("units") or [])}

    def _act(self, item, action, first_failure=False):
        """(failed, chain restarted). A chain service: the chain first (ax25d
        binds its port at start), at most once per look, so two services on one
        port never cut each other's; then its own units."""
        chain = self._chain_units(item)
        if not chain:
            return self._units(action, item["units"], first_failure), False
        again = [u for u in item["units"] if u in chain and u not in self.fresh_chain]
        self.fresh_chain.update(again)
        failed = self._units(action, again, first_failure) if again else []
        if failed and first_failure:
            return failed, bool(again)
        return failed + self._units(action, [u for u in item["units"] if u not in chain], first_failure), bool(again)

    async def _cotenants(self, item):
        """The other running services on the chain this one just restarted:
        configured again and their own units restarted."""
        chain = self._chain_units(item)
        others = [o for o in self.items if o is not item and o.get("chain") and o["id"] not in self.acted
                  and not o.get("updating") and chain & set(o["units"])]
        if not others:
            return []
        states = await asyncio.to_thread(self.system.states, sorted({u for o in others for u in o["units"]}))
        events = []
        for other in others:
            if self._actual(other, states) not in reconcile.UP:
                continue
            self.acted.add(other["id"])
            helper = self._helper_args(other)
            if helper:
                ok, err = await asyncio.to_thread(self.system.helper, *helper)
                if not ok:
                    events += self.state.service_event("service.failed", {"service": other["id"], "base": False,
                                                                          "unit": other["units"][0], "error": err}, "error")
                    continue
            own = [u for u in other["units"] if u not in self._chain_units(other)]
            failed = await asyncio.to_thread(self._units, "restart", own)
            data = {"service": other["id"], "base": False, "why": "cotenant"}
            if failed:
                data["error"] = "; ".join(failed)
            events += self.state.service_event("service.start", data, "warning" if failed else "info")
        return events

    async def _stop(self, item, why, keep=()):
        failed = await asyncio.to_thread(self._units, "stop", [u for u in reversed(item["units"]) if u not in keep])
        data = {"service": item["id"], "base": item["base"], "why": why}
        if failed:
            data["error"] = "; ".join(failed)
        return self.state.service_event("service.stop", data, "warning")      # every stop, whoever asked

    def _units(self, action, units, first_failure=False):
        """Act on each unit in order; a start stops at the first that fails."""
        failed = []
        for unit in units:
            ok, err = self.system.act(action, unit)
            if not ok:
                failed.append(f"{unit}: {err}")
                if action == "start" or first_failure:
                    break
        return failed

    def _settings(self, item):
        """What the service is configured from (JSON): the feeding device's
        settings, or for one that runs alone its manifest's "settings" (a
        data/ file and station keys); None when there is nothing."""
        if item.get("base"):
            return None                             # kept running: nothing configures it
        if not item.get("feeder"):
            return self._own_settings(item)
        if not self._helper_args(item):
            return None
        row = devices.device(self.state.conn, item["feeder"]["device"])
        params = hardware.restart_params(row["kind"], row["params"])     # a live one (RX gain) restarts nothing
        if item.get("chain"):                       # Winlink on a radio: its own settings count too (the callsign)
            return json.dumps([row["id"], params, item["feeder"]["port"], self._own_settings(item)], sort_keys=True)
        return json.dumps([row["id"], params], sort_keys=True)

    def _own_settings(self, item):
        spec = (features.service_providers().get(item.get("of") or item["id"]) or {}).get("settings")
        if not spec:
            return None
        try:
            text = (paths.data_dir() / spec["file"]).read_text(encoding="utf-8")
        except OSError:
            text = None
        station = db.station_settings(self.state.conn)
        return json.dumps([hashlib.sha256(text.encode()).hexdigest() if text is not None else None,
                           {k: station.get(k) for k in spec.get("station", [])}], sort_keys=True)

    def _helper_args(self, item):
        """(helper, args) for the plugin's configure helper with the device that
        feeds the service (a dongle's serial), or None when there is none."""
        # From the declaring manifest: an option's (aprs.feed) lists its services by name only.
        prov = features.service_providers().get(item.get("of") or item["id"]) or {}
        helper = prov.get("configure")
        if not helper or not item.get("feeder"):
            return None
        row = devices.device(self.state.conn, item["feeder"]["device"])
        # The station's settings too: the APRS feed tunes the station's APRS frequency.
        args = ["--device", row["id"], "--identity", row["identity"] or "",
                "--port", item["feeder"]["port"], "--params", json.dumps(row["params"]),
                "--station", json.dumps(db.station_settings(self.state.conn))]
        if prov.get("args"):                        # the plugin's own arguments for this device (cat: its model)
            args += features.entry(prov["args"])(dict(row))
        if item.get("slot") is not None:            # a per-device service: its ports and files are its slot's
            args += ["--slot", str(item["slot"])]
        if item.get("chain"):                       # the radio chain it runs (ax25-configure's axports line)
            args += ["--chain", json.dumps({k: v for k, v in item["chain"].items() if k != "files"})]
            call = self._port_callsign(item)
            if call:
                args += ["--callsign", call]
            args += ["--ports", ",".join(self._ports_in_use(item))]
        return helper, args

    def _ports_in_use(self, item):
        """The AX.25 ports of this service and of every other one started:
        axports keeps only theirs (libax25 skips a second port with the same
        callsign, .46 2026-10-08)."""
        ports = {item["chain"].get("ax25_port")}
        for other in self.items:
            if other is not item and other.get("chain") and other["id"] in self.ran:
                ports.add(other["chain"].get("ax25_port"))
        return sorted(p for p in ports if p)

    def _port_callsign(self, item):
        """The callsign a service on this item's port declares (manifest
        "ax25_callsign": the RMS gateway's), or None: the station's then."""
        feeder = item.get("feeder")
        if not feeder:
            return None
        for other in self.items:
            spec = (features.service_providers().get(other["id"]) or {}).get("ax25_callsign")
            if not spec or other.get("feeder") != feeder:
                continue
            doc = jsonfile.read_json(str(paths.data_dir() / spec["file"]), default={})
            value = doc.get(spec["key"]) if isinstance(doc, dict) else None
            if isinstance(value, str) and value.strip():
                return value.strip().upper()
        return None

    # -- the loop --------------------------------------------------------------------

    def poke(self):
        """Something it compares changed (a connection, START/STOP, presence)."""
        if self.wake is not None:
            self.wake.set()

    async def run(self):
        self.wake = asyncio.Event()
        journal = asyncio.ensure_future(self._follow_journal())
        try:
            await self._loop()
        finally:
            journal.cancel()

    async def _loop(self):
        while True:
            self.wake.clear()
            try:
                self.broadcast(await self.tick())
            except Exception as exc:                 # a failed look is skipped, never fatal
                print(f"oasis-state: reconciler: {exc!r}", flush=True)
            try:
                await asyncio.wait_for(self.wake.wait(), TICK_S if self.pending else IDLE_S)
            except asyncio.TimeoutError:
                pass

    async def _follow_journal(self):
        """Wake on PID 1's journal line about a supervised unit."""
        if shutil.which("journalctl") is None:
            return
        while True:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "journalctl", "-f", "-n", "0", "-o", "json", "_PID=1",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    try:
                        unit = json.loads(line).get("UNIT")
                    except ValueError:
                        continue
                    if unit in self.watched:
                        self.poke()
            except OSError as exc:
                print(f"oasis-state: reconciler: journal: {exc!r}", flush=True)
            await asyncio.sleep(IDLE_S)


def _features(item):
    """The features an item belongs to: its plugin, its plugins, the plugin shipping its chain or its link."""
    found = {item.get("plugin"), (item.get("chain") or {}).get("plugin"), (item.get("links") or {}).get("plugin"), *(item.get("plugins") or [])}
    return found - {None}


def _word(active_state):
    """systemd's ActiveState as the masthead's word (status.unit_state)."""
    if active_state is None:
        return None
    return "ACTIVE" if active_state == "active" else "STOPPED"
