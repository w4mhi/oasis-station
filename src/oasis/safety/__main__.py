"""oasis-safety: the station's safety service (decided 2026-09-30).

    python -m oasis.safety [--state PATH]

A process of its own that can override everything. It depends on neither
oasis-state nor the reconciler (decision 8): it reads the hardware itself
(/proc, /sys, vcgencmd), decides (common/safety.py), and when it must, it
stops the services itself, through the same sudo grant the reconciler uses.
It is one of the two units with Restart=always: nothing in oasis may be what
restarts it.

What it does when a soft limit is held (temperature, CPU, memory, disk), or
the hard ceiling is reached: see common/safety.py. On a stop it first sets
every installed service's intent to stopped (state.db), so neither the
reconciler nor a reboot starts them again: only a human does, with START.
Then it stops their units.

Its events go to state.db at once, written here with synchronous=FULL: the
reason for a stop must survive the power cut that may follow it (the Pi OS
journal lives in RAM). It also publishes them to oasis-state, which relays
them live without storing them again, and its state as the retained
safety.status. It never waits on oasis-state: a publish while oasis-state is
away is dropped, and the status is said again on reconnect.

It provides two calls, safety.cancel (an operator's CANCEL, through
oasis-web) and safety.battery_clock (the battery clock back to 0, the PIN's). Any operator may cancel until ATTENDED log in exists (decided
2026-10-02); then it becomes a logged-in operator's only.

The battery (decided 2026-10-19): while a plugin with a battery reader is
installed (the victron plugin), it runs that reader as its child
(safety/reader.py), judges each reading (common/battery.py: CRITICAL a
cancellable countdown, the floor a hard one, each held a minute) and powers
the station off cleanly when one runs out. What the battery reads is the
retained safety.battery, for System Health, with how long this battery has
been on (kept in data/battery-clock.json: a replaced battery, or the PIN, restarts it).
"""
import argparse
import json
import select
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from oasis.common import battery, db, devices, features, hardware, jsonfile, paths, privileges, safety, services
from oasis.common.db import transaction
from oasis.safety.reader import Reader
from oasis.state import client

NAME = "oasis-safety"
SYSTEMCTL = "/usr/bin/systemctl"


CLOCK_FILE = "battery-clock.json"


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stoppable(conn):
    """{service: [units]} of every installed plugin's services, never an
    automatic one (gpsd belongs to hotplug). What runs because something is
    installed (Web SSH, netwatch, the traffic bus) is not stopped: it is how
    an operator reaches the station, and it carries no load."""
    installed = set(db.installed_components(conn))
    out = {}
    for svc, p in sorted(features.service_providers().items()):
        if p["plugin"] not in installed or hardware.automatic(svc) or not p["units"]:
            continue
        if not hardware.per_device(svc):
            out[svc] = [services.unit_name(u) for u in p["units"]]
            continue
        # One per radio (cat@<device>), each its slot's units: every one stops and stays stopped.
        for sid, slot in conn.execute("SELECT service, slot FROM assignment_service WHERE service LIKE ? AND slot IS NOT NULL",
                                      (f"{svc}@%",)):
            out[sid] = [services.unit_name(u) for u in hardware.in_slot(p["units"], slot)]
    return out


def poweroff():
    """A clean shutdown, through the grant REBOOT uses (privileges.json system_actions)."""
    try:
        r = subprocess.run(["sudo", "-n", *privileges.system_command("poweroff")], capture_output=True, text=True,
                           timeout=30)
    except (OSError, subprocess.SubprocessError, privileges.NotAllowed) as exc:
        return str(exc)
    return None if r.returncode == 0 else (r.stderr or r.stdout).strip() or f"exit {r.returncode}"


def stop_unit(unit):
    try:
        r = subprocess.run(["sudo", "-n", SYSTEMCTL, "stop", unit], capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{unit}: {exc}"
    return None if r.returncode == 0 else f"{unit}: {(r.stderr or r.stdout).strip()}"


class Safety:
    def __init__(self, conn, publisher, readings=None, stop=stop_unit, clock=time.time, reader=None,
                 power_off=poweroff):
        self.conn = conn
        self.pub = publisher
        self.readings = readings or safety.Readings()
        self.stop_unit = stop
        self.clock = clock
        self.cfg = safety.thresholds(conn)
        self.state = safety.idle()
        self.stats = {}
        self.warned = set()
        self.said = None             # the last status published
        # The battery: its reader, its judge's state, what it last said.
        self.reader = reader or Reader()
        self.power_off = power_off
        self.battery = battery.idle()
        self.battery_line = None     # the reader's last line
        self.heard_at = None         # when its last reading came
        self.battery_since = None    # when the reader was first wanted
        self.battery_view = None     # the last safety.battery published
        self.clock_path = paths.data_dir() / CLOCK_FILE
        self.battery_on = jsonfile.read_json(self.clock_path).get("since")   # when this battery came on

    # -- events -------------------------------------------------------------------

    def event(self, topic, data, level):
        """Written here first (the reason must survive a power cut), then said."""
        with transaction(self.conn):
            self.conn.execute("INSERT INTO event (at, topic, source, level, data) VALUES (?, ?, ?, ?, ?)",
                              (_now_iso(), topic, NAME, level, json.dumps(data)))
        self.pub.send(topic, data, level)

    def active(self):
        """The state the station reports: the battery's when it is the graver (or as grave)."""
        rank = {safety.IDLE: 0, safety.COOLDOWN: 1, safety.ARMED: 2, safety.TRIPPED: 3}
        b = self.battery
        if b["mode"] != battery.IDLE and rank[b["mode"]] >= rank[self.state["mode"]]:
            return b
        return self.state

    def status(self, force=False):
        """safety.status (retained): what it is doing now. Said when it
        changes; the browser counts a countdown down by itself."""
        now = self.clock()
        s = self.active()
        data = {"mode": s["mode"], "reason": s["reason"], "hard": s["hard"],
                "seconds_left": max(0, round(s["deadline"] - now)) if s.get("deadline") else None,
                "value": self.stats.get(s["reason"]) if s["reason"] else None,
                "warnings": sorted(self.warned)}
        shape = (s["mode"], s["reason"], s.get("deadline"), s.get("until"), tuple(sorted(self.warned)))
        if force or shape != self.said:
            if self.pub.send("safety.status", data):
                self.said = shape
            elif force:
                self.said = None

    # -- one tick -----------------------------------------------------------------

    def tick(self):
        now = self.clock()
        self.stats = self.readings.read()
        self.tick_battery(now)
        before = self.state
        self.state, fire = safety.evaluate(self.stats, self.cfg, before, now)
        for topic, data, level in safety.edges(before, self.state, fire, self.stats, now):
            self.event(topic, data, level)
        self.warned, out = safety.warnings(self.cfg, self.stats, self.warned)
        for topic, data, level in out:
            self.event(topic, data, level)
        if fire:
            self.status()                            # first: the reconciler holds before the units go down
            self.stop_all()
        self.status()

    def tick_battery(self, now):
        """The battery's reader, its readings judged, safety.battery said when it
        changes, and the poweroff when a countdown runs out or the floor holds."""
        installed = set(db.installed_components(self.conn))
        feature, module = features.battery_reader(installed)
        self.reader.want(module)
        if module is None:
            self.battery_line, self.heard_at, self.battery_since = None, None, None
        elif self.battery_since is None:
            self.battery_since = now
        for line in self.reader.drain():
            self.battery_line = line
            if "volts" in line:
                since, why = battery.clock(self.battery_on, self.heard_at, now)
                if why:
                    self.set_battery_on(since, why)
                self.heard_at = now
        view = battery.view(module is not None, self.battery_line, self.heard_at, self.battery_since or now, now,
                            (self.battery_view or {}).get("state"), self.battery_on)
        if feature:
            view["feature"] = feature                # where System Health's SETTINGS opens Setup
        volts = view.get("volts") if view["state"] in ("good", "charging", "low", "critical") else None
        self.stats.update(battery=volts, battery_floor=volts)
        before = self.battery
        self.battery, fire = battery.evaluate(volts, view.get("battery"), before, now)
        for topic, data, level in [*safety.edges(before, self.battery, fire, self.stats, now),
                                   *battery.changed(self.battery_view, view)]:
            self.event(topic, data, level)
        if view != self.battery_view and self.pub.send("safety.battery", view):
            self.battery_view = view
        if fire:
            self.status()                            # first: every page shows it is going down
            self.shutdown()

    def shutdown(self):
        """The battery ran out: a clean poweroff. The reason is in state.db first."""
        data = {"reason": self.battery.get("reason"), "value": self.stats.get("battery")}
        self.event("safety.shutdown", data, "error")
        error = self.power_off()
        if error:
            self.event("safety.shutdown", dict(data, error=error), "error")

    def stop_all(self):
        """Every service: intent stopped first (nothing starts them again but
        a human), then their units, each service's in reverse order."""
        targets = stoppable(self.conn)
        for svc in targets:
            try:
                devices.set_intent(self.conn, svc, False)
            except devices.DeviceError:
                pass                                 # not in the catalogue any more: its units still stop

        def stop(units):
            return [e for e in (self.stop_unit(u) for u in reversed(units)) if e]

        with ThreadPoolExecutor(max_workers=4) as pool:
            failed = [e for errs in pool.map(stop, targets.values()) for e in errs]
        data = {"services": sorted(targets), "reason": self.state.get("reason")}
        if failed:
            data["error"] = "; ".join(failed)
        self.event("safety.stopped", data, "error")

    # -- the operator's cancel ------------------------------------------------------

    def set_battery_on(self, since, why, by=None):
        """The battery clock restarted: kept on disk, logged."""
        self.battery_on = since
        try:
            jsonfile.write_json(self.clock_path, {"since": since})
        except OSError as exc:                       # never fatal: the clock is a convenience
            print(f"{NAME}: battery clock not kept: {exc}", flush=True)
        self.event("safety.battery_clock", {"why": why, "since": since, **({"by": by} if by else {})}, "info")

    def request(self, call, args, source):
        if call == "safety.battery_clock":
            if self.battery_on is None:
                raise client.Refused("safety.no_battery_clock")
            # since: when the operator says this battery came on (a swap the station missed); else now.
            since, now = (args or {}).get("since"), self.clock()
            if since is not None and (isinstance(since, bool) or not isinstance(since, (int, float))
                                      or not now - battery.START_MAX_S <= since <= now + 60):
                raise client.Refused("safety.bad_battery_start")
            self.set_battery_on(now if since is None else float(since), "operator" if since is None else "set", source)
            self.battery_view = None                 # said again at the next tick, with the new start
            return {"since": self.battery_on}
        if call != "safety.cancel":
            raise client.Refused("state.unknown_call", name=call)
        if self.battery["mode"] == battery.ARMED:     # the battery's countdown is the one on screen
            self.battery, cancelled = battery.cancel(self.battery, self.cfg["rewarn_s"], self.clock())
            if not cancelled:
                raise client.Refused("safety.nothing_to_cancel")   # the floor: never cancelled
            self.event("safety.cancelled", {"reason": self.battery["reason"], "by": source,
                                            "seconds": round(self.cfg["rewarn_s"])}, "warning")
            self.status()
            return {"mode": self.battery["mode"]}
        self.state, cancelled = safety.cancel(self.state, self.cfg, self.clock())
        if not cancelled:
            raise client.Refused("safety.nothing_to_cancel")
        self.event("safety.cancelled", {"reason": self.state["reason"], "by": source,
                                        "seconds": round(self.cfg["rewarn_s"])}, "warning")
        self.status()
        return {"mode": self.state["mode"]}

    # -- the loop -----------------------------------------------------------------

    def run(self):
        tick_s = self.cfg.get("tick_s", 3)
        next_tick = time.monotonic()
        while True:
            if self.pub.due() and self.pub.connect():
                self.status(force=True)              # oasis-state may have restarted: say it again
            now = time.monotonic()
            if now >= next_tick:
                try:
                    self.tick()
                except Exception as exc:              # a failed tick is skipped, never fatal
                    print(f"{NAME}: tick failed: {exc!r}", flush=True)
                next_tick = now + tick_s
            timeout = max(0.05, next_tick - time.monotonic())
            if self.pub.connected:
                if select.select([self.pub.sock], [], [], timeout)[0]:
                    self.pub.read()
            else:
                time.sleep(min(timeout, max(0.05, self.pub.wait())))


def main(argv=None):
    ap = argparse.ArgumentParser(prog=NAME, description=__doc__.split("\n\n")[0])
    ap.add_argument("--state", default=None, help="oasis-state's socket")
    a = ap.parse_args(argv)
    conn = db.connect()
    conn.execute("PRAGMA synchronous=FULL")
    safety.seed(conn)
    pub = client.Publisher(NAME, path=a.state, provides=["safety.cancel", "safety.battery_clock"])
    s = Safety(conn, pub)
    pub.on_request = s.request
    print(f"{NAME}: watching (soft {s.cfg['soft']}, hard {s.cfg['hard']})", flush=True)
    try:
        s.run()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
