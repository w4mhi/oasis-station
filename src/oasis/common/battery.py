"""The station's battery, as oasis-safety judges it (decided 2026-10-19): pure,
no threads, no sockets. A battery plugin's reader (manifest "safety") says
each reading; oasis-safety drives this every tick and acts on what it returns.

Two thresholds, each held HOLD_S before anything happens (a transmitter's
sag lasts seconds):

  critical  the guardian's countdown (COUNTDOWN_S), which an operator may
            cancel; a cancel holds rewarn_s, then it warns again. At zero:
            a clean poweroff.
  floor     a poweroff nobody cancels.

A reading that cannot be had (the sensor silent, the reader gone) freezes
everything: an unknown is never low, never critical, and never clears a
countdown either. The thresholds come with each reading (the plugin's
settings: chemistry, LOW, CRITICAL, floor)."""

IDLE, ARMED, COOLDOWN, TRIPPED = "idle", "armed", "cooldown", "tripped"
HOLD_S = 60
COUNTDOWN_S = 60
SILENT_S = 60           # set up and unheard this long: NO SIGNAL
HYST_V = 0.1            # a word is left only this far past its line: no flapping on it
SWAP_S = 120            # silent this long, then heard: a new battery (a Bluetooth gap is shorter)
START_MAX_S = 60 * 86400  # a start the operator sets: within the last 60 days, never ahead
REASON, FLOOR = "battery", "battery_floor"


def idle():
    return {"mode": IDLE, "reason": None, "deadline": None, "until": None, "hard": False,
            "critical_since": None, "floor_since": None}


def word(volts, b, prev=None):
    """good, charging, low or critical; None with no reading. prev, the word
    shown before: a worse word comes at once, a better one only HYST_V past the
    line (.46, 2026-10-28: 150 SYSLOG lines in an hour at 12.79/12.80 V on LOW)."""
    if volts is None:
        return None
    if volts >= b["charging"] or (prev == "charging" and volts >= b["charging"] - HYST_V):
        return "charging"
    if volts < b["critical"] or (prev == "critical" and volts < b["critical"] + HYST_V):
        return "critical"
    if volts < b["low"] or (prev in ("low", "critical") and volts < b["low"] + HYST_V):
        return "low"
    return "good"


def clock(since, last_heard, heard):
    """(since, why): when this battery came on. why: "first" (no start kept), "swap"
    (heard again after SWAP_S of silence: the battery was replaced), or None."""
    if since is None:
        return heard, "first"
    if last_heard is not None and heard - last_heard >= SWAP_S:
        return heard, "swap"
    return since, None


def level(volts, b):
    """0..1 between the chemistry's empty and full: the lamps."""
    if volts is None:
        return None
    return max(0.0, min(1.0, (volts - b["empty"]) / (b["full"] - b["empty"])))


def _since(prev, below, now):
    return (prev if prev is not None else now) if below else None


def evaluate(volts, b, state, now):
    """(new state, fire): one tick. fire: power the station off now."""
    if volts is None or not b:
        return state, False                          # an unknown reading freezes
    s = dict(state)
    s["floor_since"] = _since(s.get("floor_since"), volts < b["floor"], now)
    s["critical_since"] = _since(s.get("critical_since"), volts < b["critical"], now)
    if s["mode"] == TRIPPED:
        return s, False                              # the poweroff is under way
    if s["floor_since"] is not None and now - s["floor_since"] >= HOLD_S:
        return dict(s, mode=TRIPPED, reason=FLOOR, deadline=None, until=None, hard=True), True
    below = s["critical_since"] is not None
    if s["mode"] == ARMED:
        if not below:
            return dict(idle(), floor_since=s["floor_since"]), False
        if now >= s["deadline"]:
            return dict(s, mode=TRIPPED, deadline=None), True
        return s, False
    if s["mode"] == COOLDOWN:
        if not below:
            return dict(idle(), floor_since=s["floor_since"]), False
        if now >= s["until"]:
            return dict(s, mode=ARMED, deadline=now + COUNTDOWN_S, until=None), False
        return s, False
    if below and now - s["critical_since"] >= HOLD_S:
        return dict(s, mode=ARMED, reason=REASON, deadline=now + COUNTDOWN_S, until=None, hard=False), False
    return s, False


def cancel(state, rewarn_s, now):
    """(new state, cancelled): only CRITICAL's countdown; the floor is never cancelled."""
    if state.get("mode") != ARMED or state.get("reason") != REASON:
        return state, False
    return dict(state, mode=COOLDOWN, deadline=None, until=now + rewarn_s), True


def view(installed, last, heard_at, started_at, now, prev=None, since=None):
    """safety.battery's data: what System Health draws. last: the reader's
    last line (a reading, {"setup": false} or {"error": ...}); prev: the word
    shown before (word()'s hysteresis). Only the word: evaluate() acts on volts.
    since: when this battery came on (clock()), for the time on it."""
    if not installed:
        return {"state": "none"}
    last = last or {}
    if last.get("setup") is False:
        return {"state": "unset"}
    reading = heard_at is not None and now - heard_at < SILENT_S and "volts" in last
    if not reading:
        silent = now - (heard_at if heard_at is not None else started_at) >= SILENT_S
        out = {"state": "no_signal" if silent else "starting", "key_error": last.get("error") == "key"}
        if "volts" in last:                          # the last known, for the drawer
            out.update(volts=last["volts"], temp_c=last.get("temp_c"), battery=last.get("battery"))
        return out
    b = last.get("battery") or {}
    return {"state": word(last["volts"], b, prev), "volts": last["volts"], "temp_c": last.get("temp_c"),
            "rssi": last.get("rssi"), "model": last.get("model"), "level": level(last["volts"], b), "battery": b,
            "heard": heard_at, "since": since}


def changed(before, after):
    """[(topic, data, level)]: a state worth SYSLOG, once per change. The first
    reading after a start is not news; a fall to LOW or CRITICAL, NO SIGNAL,
    and the way back are."""
    was, now = (before or {}).get("state"), (after or {}).get("state")
    if was == now or now in (None, "none", "unset", "starting"):
        return []
    if was in (None, "none", "unset", "starting") and now in ("good", "charging"):
        return []
    level = {"critical": "error", "low": "warning", "no_signal": "warning"}.get(now, "info")
    return [("safety.battery_changed", {"state": now, "from": was, "volts": after.get("volts")}, level)]
