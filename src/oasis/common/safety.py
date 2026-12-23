"""The safety service's decisions (decided 2026-09-30), with no threads, no
sockets and no systemctl: oasis-safety (safety/__main__.py) reads the
hardware, drives this every tick, and acts on what it returns.

Ported from old oasis's guardian (common/guardian.py), which measured why a
reading must be held before anything arms: one sample over a limit armed it
118 times a day on .46, and never once came close to firing. Spikes (a decode
finishing, a page rendering) are not overload; a box in real trouble is still
in trouble nine seconds later.

Two tiers:

  soft   temperature, CPU, memory, disk: held for confirm_ticks readings,
         then a countdown_s countdown an operator may cancel, then every
         service stops. A cancel holds for rewarn_s only: still over, the
         countdown starts again, so an operator who stops cancelling gets the
         stop (decided 2026-09-30; old oasis held a cancel until recovery).
  hard   the thermal ceiling: every service stops at once; nothing cancels it.

Warnings (disk filling, undervoltage) are events, never a stop.

After a stop only a human starts services again: oasis-safety sets their
intents to stopped, and the reconciler never undoes an intent.
"""
import json
from pathlib import Path

from oasis.common import paths, sysinfo
from oasis.common.db import transaction

IDLE, ARMED, COOLDOWN, TRIPPED = "idle", "armed", "cooldown", "tripped"
METRICS = ("temp_c", "cpu_pct", "mem_pct", "disk_pct")
DISK_CLEAR_BELOW = 2          # a disk warning clears this far under its limit: no flapping at the edge


def defaults_path():
    return paths.config("core", "safety.json")


def defaults(path=None):
    """{key: value} from configuration/core/safety.json, flattened ("soft.temp_c")."""
    raw = json.loads(Path(path or defaults_path()).read_text())
    out = {}
    for k, v in raw.items():
        if isinstance(v, dict):
            out.update({f"{k}.{m}": float(x) for m, x in v.items() if not m.startswith("_")})
        elif isinstance(v, (int, float)) and k != "schema":
            out[k] = float(v)
    return out


def seed(conn, path=None):
    """Copy the defaults into state.db; a value already there is kept."""
    with transaction(conn):
        for k, v in defaults(path).items():
            conn.execute("INSERT OR IGNORE INTO safety_threshold (key, value) VALUES (?, ?)", (k, v))


def thresholds(conn):
    """The thresholds as oasis-safety uses them, from state.db."""
    flat = dict(conn.execute("SELECT key, value FROM safety_threshold"))
    out = {"soft": {}, "hard": {}, "warn": {}}
    for k, v in flat.items():
        tier, _, metric = k.partition(".")
        if metric and tier in out:
            out[tier][metric] = v
        else:
            out[k] = v
    return out


def over(stats, limits):
    """The first metric at or over its limit, or None. A reading that could
    not be taken (None) never trips anything."""
    for key in METRICS:
        value, limit = stats.get(key), limits.get(key)
        if value is not None and limit is not None and value >= limit:
            return key
    return None


def idle(streak=0):
    # The streak lives on idle: arming is the decision being held back, so the
    # count has to survive the idle ticks before the arm.
    return {"mode": IDLE, "reason": None, "deadline": None, "until": None, "hard": False, "streak": streak}


def evaluate(stats, cfg, state, now):
    """(new state, fire): one tick. fire means: stop every service now."""
    mode = state.get("mode", IDLE)
    hard = over(stats, cfg["hard"])
    if hard and mode != TRIPPED:
        return {"mode": TRIPPED, "reason": hard, "deadline": None, "until": None, "hard": True, "streak": 0}, True
    soft = over(stats, cfg["soft"])
    if mode == TRIPPED:
        if not soft and not hard:
            return idle(), False                    # the hazard passed; the services stay stopped
        return state, False
    if mode == ARMED:
        if not soft:
            return idle(), False                    # recovered before the countdown ran out
        if now >= state["deadline"]:
            return dict(state, mode=TRIPPED, deadline=None), True
        return state, False
    if mode == COOLDOWN:
        if not soft:
            return idle(), False
        if now >= state["until"]:                    # still over: warn again
            return dict(state, mode=ARMED, reason=soft, deadline=now + cfg["countdown_s"], until=None), False
        return state, False
    # Idle. A run that breaks starts again from zero: three spikes in a minute
    # are three spikes, not one emergency.
    if not soft:
        return idle(), False
    streak = state.get("streak", 0) + 1
    if streak >= cfg["confirm_ticks"]:
        return {"mode": ARMED, "reason": soft, "deadline": now + cfg["countdown_s"], "until": None,
                "hard": False, "streak": 0}, False
    return idle(streak), False


def cancel(state, cfg, now):
    """(new state, cancelled). Only a countdown can be cancelled; it holds for
    rewarn_s, then evaluate() warns again if the hazard is still there."""
    if state.get("mode") != ARMED:
        return state, False
    return dict(state, mode=COOLDOWN, deadline=None, until=now + cfg["rewarn_s"]), True


def edges(before, after, fired, stats, now):
    """[(topic, data, level)]: what changed, once per change, never per tick.
    A countdown has three endings (it fired, it was cancelled, the load went
    back down) and a stop has an end too; old oasis logged only some of them,
    and an operator reading later could not tell those stories apart."""
    was, now_mode = before.get("mode"), after.get("mode")
    reason = after.get("reason") or before.get("reason")
    value = stats.get(reason) if reason else None
    if fired:
        return [("safety.tripped", {"reason": reason, "value": value, "hard": after.get("hard", False)}, "error")]
    if now_mode == ARMED and was != ARMED:
        return [("safety.armed", {"reason": reason, "value": value, "seconds": round(after["deadline"] - now),
                                  "again": was == COOLDOWN}, "warning")]
    if now_mode == IDLE and was in (ARMED, COOLDOWN):
        return [("safety.recovered", {"reason": reason}, "info")]
    if now_mode == IDLE and was == TRIPPED:
        # A marker, not a release: the services stay stopped until a human starts them.
        return [("safety.cleared", {"reason": reason}, "info")]
    return []


def warnings(cfg, stats, active):
    """(still active, [(topic, data, level)]): disk filling and undervoltage,
    each said once when it starts and once when it ends."""
    now_on = set()
    limit = cfg["warn"].get("disk_pct")
    disk = stats.get("disk_pct")
    if limit is not None and disk is not None:
        if disk >= limit or ("disk_pct" in active and disk >= limit - DISK_CLEAR_BELOW):
            now_on.add("disk_pct")
    if stats.get("under_voltage"):
        now_on.add("under_voltage")
    out = [("safety.warning", {"reason": w, "value": stats.get(w) if w != "under_voltage" else None}, "warning")
           for w in sorted(now_on - active)]
    out += [("safety.warning_over", {"reason": w}, "info") for w in sorted(active - now_on)]
    return now_on, out


class Readings:
    """The hardware, read directly (decision 8): /proc and /sys, and
    vcgencmd for undervoltage every THROTTLE_EVERY ticks (a subprocess every
    3 s is not free on a Pi)."""

    THROTTLE_EVERY = 10

    def __init__(self, disk_path=None):
        self.prev = None
        self.ticks = 0
        self.under_voltage = None
        self.disk_path = str(disk_path or paths.data_dir())

    def read(self):
        cur = sysinfo.parse_cpu_times(sysinfo._read(sysinfo.PROC / "stat"))
        cpu, _ = sysinfo.cpu_percent(self.prev, cur)
        self.prev = cur
        mem = sysinfo.parse_meminfo(sysinfo._read(sysinfo.PROC / "meminfo"))
        disk = sysinfo.disk(self.disk_path)
        if self.ticks % self.THROTTLE_EVERY == 0:
            t = sysinfo.throttle()
            self.under_voltage = t["now"]["under_voltage"] if t else None
        self.ticks += 1
        return {"temp_c": sysinfo.temperature_c(), "cpu_pct": cpu, "mem_pct": mem and mem["pct"],
                "disk_pct": disk and disk["pct"], "under_voltage": self.under_voltage}
