"""The reconciler's decisions, apart from systemd and the clock: what each
supervised service should be doing, and what to do about the difference.
Pure, so every rule of decision 15 (CLAUDE.md) is held by a test.

What it supervises:
  - a hardware service whose plugin is installed and which is not automatic
    (gpsd takes every GPS by hotplug: its units are the gps plugin's, never
    the reconciler's);
  - a unit kept running because something installed is (Web SSH, netwatch).

Whether it should run (want), worst reason first:
  - not installed, or nothing supervises it                  -> no
  - its feature is being updated (kept-running units too)    -> no: UPDATING
  - presence unknown (oasis-detect is not looking)           -> None: freeze
  - no device connected, or the device is gone               -> no
  - the operator stopped it (STOP survives a reboot)         -> no
  - safety stopped it (only a human restarts it)             -> no
  - its device is being renamed (RENAME: seconds)            -> no: RENAMING
  - its port needs another's service (the kind's "with": the
    IC-705's audio needs CAT) and that is not running         -> no: WAITING
                                                     (unknown -> None: freeze)
  - it transmits, is not one that runs unattended (the RMS
    gateway), and no operator started it in this boot        -> no: PAUSED
  - otherwise                                                -> yes

What it does about the unit (step):
  - want and running: nothing; after FLAP_RESET_S of running the attempt
    count resets (the flap guard; with SILENT it will be continuous data)
  - want and not running: start, at once the first time; a unit that went
    down on its own is confirmed over CONFIRM_TICKS first, then retried at
    LADDER_S after the first failure, then every SLOW_RETRY_S, for ever
    (escalation stops, the alarm does not)
  - not want and running: stop
  - unit state unknown: nothing, and the ladder is neither advanced nor reset
  - running but SILENT (its flow says no data): confirmed like a failure,
    then restarted on the same ladder; an unknown flow freezes it
"""
from dataclasses import dataclass, field

CONFIRM_TICKS = 3
LADDER_S = (0, 120, 360, 840)
SLOW_RETRY_S = 1800
FLAP_RESET_S = 600

UP = {"active", "activating", "reloading"}
DOWN = {"inactive", "failed", "deactivating"}


@dataclass
class Ladder:
    attempts: int = 0
    first_failure_at: float = None
    next_at: float = None
    last_try_at: float = None
    up_since: float = None
    was_up: bool = False        # it ran in this episode of wanting it: a stop now is a failure
    down_ticks: int = 0
    failed: bool = False        # it failed in this climb: only then is ten minutes up a recovery


@dataclass
class Want:
    run: object                 # True, False, or None (unknown: freeze)
    why: str                    # running, not_installed, updating, no_device, stopped, safety, renaming, waiting, paused, unknown
    units: list = field(default_factory=list)


def want(svc, *, boot_id, safety_stopped=()):
    """Whether a supervised service should run. svc: a hardware.services row
    plus "supervised", "started_boot" and "unattended"."""
    if not svc.get("supervised"):
        return Want(False, "not_installed")
    units = list(svc.get("units") or [])
    if svc.get("updating"):
        return Want(False, "updating", units)
    if svc.get("base"):
        return Want(True, "running", units)
    if svc.get("runs_alone"):
        # Runs with or without a device (GrayWolf: APRS-IS and its own web UI).
        if not svc.get("running", True):
            return Want(False, "stopped", units)
        if svc["id"] in safety_stopped:
            return Want(False, "safety", units)
        return _waiting(svc, units) or Want(True, "running", units)
    feeder = svc.get("feeder")
    if feeder is None:
        return Want(False, "no_device", units)
    if svc.get("present") is None:
        return Want(None, "unknown", units)
    if svc.get("present") is False:
        return Want(False, "no_device", units)
    if not svc.get("running", True):
        return Want(False, "stopped", units)
    if svc["id"] in safety_stopped:
        return Want(False, "safety", units)
    if svc.get("renaming"):
        return Want(False, "renaming", units)
    waiting = _waiting(svc, units)
    if waiting:
        return waiting
    # Fed through the SDR feed (APRS from a dongle) it only receives: nothing to wait for.
    if (svc.get("transmits") is True and not svc.get("via") and not svc.get("unattended")
            and svc.get("started_boot") != boot_id):
        return Want(False, "paused", units)
    return Want(True, "running", units)


def _waiting(svc, units):
    """Its port needs another's service running (the kind's "with"): a Want
    when that is not running, or not known yet; None when nothing is needed."""
    needs = svc.get("needs")
    if not needs or needs.get("up"):
        return None
    return Want(None, "unknown", units) if needs.get("up") is None else Want(False, "waiting", units)


def step(now, wanted, actual, ladder, data=True):
    """(action, why, ladder): action is "start", "restart", "stop" or None.
    actual is the first unit's ActiveState, or None when systemd could not be
    asked. data: whether the service's stream carries anything (its flow):
    True, False (SILENT), or None (nobody can tell: the ladder freezes);
    True for a service with no flow to measure."""
    if actual is None or wanted.run is None:
        return None, "unknown", ladder
    if wanted.run and actual in UP and data is None:
        ladder.was_up = True
        return None, "unknown", ladder
    if wanted.run and actual in UP and data is False:
        # Running and carrying nothing (rtl_fm and dump1090 hang, they do not
        # crash): a failure like any other, confirmed first, then the ladder.
        ladder.up_since, ladder.was_up = None, True
        if ladder.attempts == 0:
            ladder.down_ticks += 1
            if ladder.down_ticks < CONFIRM_TICKS:
                return None, "confirming_silent", ladder
        if ladder.next_at is not None and now < ladder.next_at:
            return None, "waiting", ladder
        ladder.failed = True
        _climb(ladder, now)
        return "restart", "silent", ladder
    if wanted.run:
        if actual in UP:
            if ladder.up_since is None:
                ladder.up_since = now
            ladder.was_up, ladder.down_ticks = True, 0
            if ladder.attempts and now - ladder.up_since >= FLAP_RESET_S:
                failed = ladder.failed
                ladder.attempts, ladder.first_failure_at, ladder.next_at, ladder.failed = 0, None, None, False
                return None, "recovered" if failed else None, ladder
            return None, None, ladder
        ladder.up_since = None
        if ladder.was_up and ladder.attempts == 0:
            # It went down on its own: make sure before acting.
            ladder.down_ticks += 1
            if ladder.down_ticks < CONFIRM_TICKS:
                return None, "confirming", ladder
        if ladder.next_at is not None and now < ladder.next_at:
            return None, "waiting", ladder
        ladder.failed = ladder.failed or ladder.was_up or ladder.attempts > 0
        _climb(ladder, now)
        return "start", "retry" if ladder.attempts > 1 else "start", ladder
    fresh = Ladder()
    if actual in UP:
        return "stop", wanted.why, fresh
    return None, None, fresh


def _climb(ladder, now):
    """One more attempt, and when the next may come: 0, 2, 6, 14 minutes after
    the first failure, then every SLOW_RETRY_S."""
    if ladder.first_failure_at is None and ladder.attempts:
        ladder.first_failure_at = ladder.last_try_at or now
    ladder.attempts += 1
    ladder.last_try_at = now
    if ladder.attempts == 1:
        ladder.next_at = now + LADDER_S[1]
    else:
        base = ladder.first_failure_at or now
        n = ladder.attempts
        ladder.next_at = base + LADDER_S[n] if n < len(LADDER_S) else now + SLOW_RETRY_S


def phase(wanted, actual, ladder, now):
    """What STATION says beyond ACTIVE/STOPPED: paused, waiting, renaming, updating,
    starting, retrying (with seconds to the next try), or None."""
    if wanted.run is False and wanted.why in ("paused", "waiting", "renaming", "updating"):
        return {"phase": wanted.why}
    if wanted.run and actual not in UP and ladder.attempts:
        if ladder.attempts > 1 or (ladder.last_try_at is not None and now - ladder.last_try_at > 30):
            wait = None if ladder.next_at is None else max(0, round(ladder.next_at - now))
            return {"phase": "retrying", "attempts": ladder.attempts, "next_s": wait}
        return {"phase": "starting"}
    return None
