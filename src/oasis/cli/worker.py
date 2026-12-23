"""The root worker: runs queued installer jobs. Started by oasis-installer.service
(as root) whenever oasis-installer.path sees a job file. Never run by hand on a
station; the server queues jobs through oasis.common.jobs.

It runs only from the root-owned copy (common/codecopy.py) at the tree's version,
else every job is refused (`sync_needed`); a job's user is always the one sudo
install.sh recorded, never the payload's (the operator's server writes it).
"""
import sys
import time

import oasis
from oasis.common import codecopy, jobs, paths

SYNC_NEEDED = "sync_needed: the root-owned copy is not this version; run: bash install.sh --sync"
HOLD_WAIT_S = 90                # an update's services not stopped by then: the job changes nothing


def handlers():
    # Filled in by the plugin system (install_feature / remove_feature).
    from oasis.cli import reset
    from oasis.common import features
    return {"install_feature": install_feature, "remove_feature": features.remove_job,
            "refresh_feature": features.refresh_job, "check_updates": features.check_updates_job,
            "factory_reset": reset.job}


def install_feature(payload, log, call=None, sleep=time.sleep, clock=time.monotonic):
    """An install; an update first has the reconciler stop the feature's services (the
    worker never stops them itself) and releases them when the install ends, however.
    Every hold the job set is released by the job itself."""
    from oasis.common import features
    if not payload.get("update") or payload.get("dry_run"):
        return features.install_job(payload, log)
    feature = payload.get("feature")
    others = _sharing(feature)
    held, stopped = _hold(feature, others, log, call, sleep, clock)
    if not held["ok"] or not stopped:
        return [held] if not held["ok"] else [held, *features.install_job(payload, log)]
    try:
        return [held, *features.install_job(payload, log)]
    finally:
        _release(feature, others, log, call, sleep)


def _say(log, ok, text):
    log(f"{'OK  ' if ok else 'FAIL'} {text}")       # as Context.step writes a step


def _sharing(feature):
    """The other features with an update queued (not a dry run) whose manifest shares a
    package with this one's: apt replaces it under them too. Ids checked against the graph."""
    from oasis.common import features
    try:
        known = features.nodes()
        mine = set(known.get(feature, {}).get("apt", []))
        queued = jobs.pending("install_feature")
    except Exception:                                           # the hold goes on with this feature alone
        return []
    out = set()
    for job in queued:
        try:
            p = job.get("payload") or {}
            f = p.get("feature")
            if (p.get("update") is True and not p.get("dry_run") and isinstance(f, str) and f in known
                    and f != feature and mine & set(known[f].get("apt", []))):
                out.add(f)
        except Exception:                                       # one malformed file: the next is still read
            continue
    return sorted(out)


def _hold(feature, others, log, call, sleep, clock):
    """(step, stopped): plugins.update on this feature and those sharing its package,
    polled once a second until all read down. Any error: every hold released, the install goes on."""
    from oasis.state import client
    call = call or client.call
    end = clock() + HOLD_WAIT_S
    log("stopping its services for the update")
    if others:
        log(f"also stopping {', '.join(others)}: they share a package")
    waiting = [feature, *others]
    try:
        while True:
            waiting = [f for f in waiting
                       if not call("plugins.update", {"feature": f, "on": True}, source="oasis-worker").get("down")]
            if not waiting:
                _say(log, True, "its services are stopped")
                return {"name": "its services are stopped", "ok": True}, True
            if clock() >= end:
                break
            sleep(1)
    except Exception:                                           # down, refused or a malformed reply alike
        _release(feature, others, None, call, sleep)
        text = "oasis-state does not answer: its services were NOT stopped; installing as an install would"
        _say(log, True, text)
        return {"name": text, "ok": True}, False
    text = f"its services did not stop in {HOLD_WAIT_S} s: nothing was changed"
    log(f"FAIL {text}")
    _release(feature, others, log, call, sleep)
    return {"name": text, "ok": False, "error": text}, False


def _release(feature, others, log, call, sleep):
    """plugins.update off for this feature; each neighbour first gets plugins.busy (the
    job hold: left as it is, stopped, until its own job holds it again or 15 min pass).
    Never raises, a failing log included (a hold left lapses after 3 hours). log None: nothing said."""
    from oasis.state import client
    call = call or client.call
    freed = _try(call, sleep, "plugins.update", {"feature": feature, "on": False})
    for other in others:
        _try(call, sleep, "plugins.busy", {"feature": other})
        _try(call, sleep, "plugins.update", {"feature": other, "on": False})
    if not log:
        return
    if not freed:
        line = "FAIL its hold could not be released: its services start again when the hold lapses"
    elif len(others) == 1:
        line = f"OK   its services may start again; {others[0]} waits for its own update"
    elif others:
        line = f"OK   its services may start again; {', '.join(others)} wait for their own update"
    else:
        line = "OK   its services may start again"
    try:
        log(line)
    except Exception:                                           # the install's own result comes first
        pass


def _try(call, sleep, name, args, tries=3):
    """True once the call succeeded."""
    for n in range(tries):
        try:
            call(name, args, source="oasis-worker")
            return True
        except Exception:                                           # best effort: the lapse is the net
            if n + 1 < tries:
                sleep(1)
    return False


def refusal(package_file=oasis.__file__, tree_src=None, base=codecopy.BASE, operator_file=codecopy.OPERATOR_FILE):
    """Why no job may run now, or None."""
    tree_src = tree_src or paths.install_root() / "src"
    if not codecopy.running_from_copy(package_file, base) or codecopy.sync_needed(tree_src, base):
        return SYNC_NEEDED
    if codecopy.operator(operator_file) is None:
        return SYNC_NEEDED
    return None


def guarded(handlers, why, user):
    """Every handler refused with why, or given the recorded user whatever the payload says."""
    def wrap(handler):
        def run(payload, log):
            if why:
                raise RuntimeError(why)
            return handler({**payload, "user": user}, log)
        return run
    return {kind: wrap(h) for kind, h in handlers.items()}


def main():
    why = refusal()
    results = jobs.run_pending(guarded(handlers(), why, codecopy.operator()))
    if results:
        _data_changed()
    try:
        jobs.prune()
    except OSError:
        pass                    # tidying never fails a job
    return 0 if all(r["ok"] for r in results) else 1


def _data_changed():
    """A job may have refreshed a dataset (REFRESH, the pass): the DATA card reads again."""
    from oasis.state import client
    try:
        client.call("data.changed", {}, source="oasis-worker", timeout=2.0)
    except (client.StateUnavailable, client.StateRefused):
        pass


if __name__ == "__main__":
    sys.exit(main())
