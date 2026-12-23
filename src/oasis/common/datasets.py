"""The station's datasets and their refresh (decided 2026-10-07, old oasis's
policy): what the DATA card shows and what the pass (cli/refresh.py, a timer
every 30 minutes) brings up to date.

A feature or an option declares its own in its manifest, "data": [{"id",
"kind", "max_age_days", "size", "status", "refresh"}]; core names none of them.

  kind     auto     the station refreshes it: past max_age_days, while the
                    internet is up; a "large" one waits while the link is
                    metered (a phone hotspot) and the card offers UPDATE
           user     the operator's own upload (RepeaterBook): its age, never refreshed
           shipped  comes with OASIS (a band plan): its source's date, never refreshed
  status   "module:function" -> {"present", "updated_at" (epoch)} ({"as_of": "YYYY-MM-DD"}
           for shipped)
  refresh  "job": the feature's install job again, with refresh (the root worker);
           or "module:function": run here, as the operator; True when it worked

A failed refresh keeps the old data; a dataset that failed waits 30 minutes,
then twice as long after each failure, at most a day. What each attempt did is
kept in data/refresh.json. Its name on the card is the feature's text
`<feature>.data.<id>`.
"""
import contextlib
import fcntl
import getpass
import importlib
import json
import os
import subprocess
import tempfile
import time

from oasis.common import features, jobs, paths

KINDS = ("auto", "user", "shipped")
SIZES = ("small", "large")
FRESH, STALE, DEFERRED, MISSING = "fresh", "stale", "deferred", "missing"
BACKOFF_FIRST_S = 1800
BACKOFF_MAX_S = 86400
NM_TIMEOUT_S = 10


def declared(installed=None):
    """[{feature, id, key, kind, ...}] of every installed feature's datasets
    (an option's too), in the features' order."""
    installed = features.installed_now() if installed is None else installed
    out = []
    for fid, m in features.nodes().items():
        if fid not in installed:
            continue
        for d in m.get("data", []):
            out.append({**d, "feature": fid, "key": f"{fid}.{d['id']}"})
    return out


def check(entry):
    """Problems with one manifest "data" entry ([] when it is sound)."""
    errs = []
    if entry.get("kind") not in KINDS:
        errs.append("kind")
    if entry.get("kind") == "auto":
        if not isinstance(entry.get("max_age_days"), (int, float)) or entry["max_age_days"] <= 0:
            errs.append("max_age_days")
        if entry.get("size") not in SIZES:
            errs.append("size")
        if not (entry.get("refresh") == "job" or ":" in str(entry.get("refresh") or "")):
            errs.append("refresh")
    if ":" not in str(entry.get("status") or ""):
        errs.append("status")
    return errs


def _resolve(spec):
    module, _, name = spec.partition(":")
    return getattr(importlib.import_module(module), name)


def status_of(entry):
    try:
        return _resolve(entry["status"])() or {}
    except Exception as exc:          # a broken status must not take the card down
        return {"present": False, "error": f"{type(exc).__name__}: {exc}"}


# -- the rules (pure) ------------------------------------------------------------

def age_days(updated_at, now):
    """Days since it was updated; never negative (a clock set back); None when never."""
    return None if updated_at is None else max(0.0, (now - updated_at) / 86400.0)


def verdict(age, max_age, size, metered):
    """FRESH, STALE, DEFERRED (a large one held back on a metered link) or MISSING."""
    if age is not None and age < max_age:
        return FRESH
    if size == "large" and metered is not False:
        return DEFERRED               # metered, or no way to tell: never 160 MB by surprise
    return MISSING if age is None else STALE


def backoff_s(failures):
    if failures <= 0:
        return 0
    return min(BACKOFF_MAX_S, BACKOFF_FIRST_S * 2 ** (failures - 1))


def waiting(rec, now):
    """True while a dataset that failed waits before the next try."""
    failures = int(rec.get("failures") or 0)
    return bool(failures) and now - float(rec.get("last_attempt") or 0) < backoff_s(failures)


# -- the record of attempts -------------------------------------------------------

def state_path():
    return paths.data_dir() / "refresh.json"


def load_state(path=None):
    try:
        with open(path or state_path(), encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state, path=None):
    path = os.fspath(path or state_path())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".refresh.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, path)


def settle(rec, job_status=jobs.status):
    """A refresh job queued by an earlier pass: its result, once the worker wrote it."""
    jid = rec.get("job")
    if not jid:
        return
    st = job_status(jid)
    if st is None:
        rec.pop("job", None)    # gone (pruned, or a restore without the queue): queue another when due
        return
    if st.get("state") != "done":
        return
    rec.pop("job", None)
    if (st.get("result") or {}).get("ok"):
        rec.update(failures=0, error=None, last_success=rec.get("last_attempt"))
    else:
        rec["failures"] = int(rec.get("failures") or 0) + 1
        rec["error"] = (st.get("result") or {}).get("error") or "the refresh job failed"


@contextlib.contextmanager
def pass_lock(path=None):
    """True to the one pass that holds it, False to any other (the timer and
    UPDATE are separate processes): skip, never queue (old oasis's rule; two
    passes queued the same 160 MB download twice and overwrote each other's
    record, the audit's finding 4, 2026-10-08)."""
    path = os.fspath(path or paths.data_dir() / "refresh.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _queued(feature, pending=jobs.pending):
    """True when an install job for the feature is already waiting for the worker."""
    return any((j.get("payload") or {}).get("feature") == feature for j in pending("install_feature"))


# -- the link ---------------------------------------------------------------------

def _run(argv):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=NM_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def online(run=_run):
    """True / False / None: NetworkManager's own connectivity (full is online), never probed."""
    out = run(["nmcli", "-t", "-f", "CONNECTIVITY", "general"])
    if out is None:
        return None
    return out.strip().lower() == "full"


def metered(run=_run):
    """True / False / None for the device the default route leaves by.
    NetworkManager's "no" and "no (guessed)" are unmetered; anything else is
    metered; no answer is None (and a large download then waits)."""
    route = run(["ip", "-o", "route", "show", "default"]) or ""
    parts = route.split()
    if "dev" not in parts:
        return None
    dev = parts[parts.index("dev") + 1]
    out = run(["nmcli", "-t", "-f", "GENERAL.METERED", "device", "show", dev])
    if out is None:
        return None
    value = out.strip().split(":", 1)[-1].strip().lower()
    return not value.startswith("no")


# -- the pass ---------------------------------------------------------------------

def rows(now=None, is_metered=None, entries=None, state=None):
    """What the DATA card shows: every declared dataset with its state."""
    now = time.time() if now is None else now
    state = load_state() if state is None else state
    out = []
    for e in declared() if entries is None else entries:
        st = status_of(e)
        rec = state.get(e["key"], {})
        row = {"key": e["key"], "feature": e["feature"], "id": e["id"], "kind": e["kind"]}
        if e["kind"] == "shipped":
            row["as_of"] = st.get("as_of")
        else:
            row["age_days"] = age_days(st.get("updated_at") if st.get("present") else None, now)
        if e["kind"] == "auto":
            row["state"] = verdict(row["age_days"], e["max_age_days"], e["size"], is_metered)
            row["error"] = rec.get("error")
            row["waiting"] = waiting(rec, now)
            row["busy"] = bool(rec.get("job"))
        out.append(row)
    return out


def run_pass(now=None, *, is_online, is_metered, force=False, only=None, entries=None, state=None,
             submit=jobs.submit, job_status=jobs.status, pending=jobs.pending, user=None, log=print):
    """Bring what is old up to date. force (UPDATE): even a large one on a
    metered link, and without waiting out a failure. only: one key. Returns
    the attempts made ([{key, how, ok?}]), or None when another pass holds
    the lock (it is skipped, never queued)."""
    with pass_lock() as mine:
        if not mine:
            log("another pass is running: skipped")
            return None
        return _run_pass(now, is_online, is_metered, force, only, entries, state, submit, job_status, pending, user, log)


def _run_pass(now, is_online, is_metered, force, only, entries, state, submit, job_status, pending, user, log):
    now = time.time() if now is None else now
    state = load_state() if state is None else state
    attempts = []
    for e in declared() if entries is None else entries:
        if e["kind"] != "auto" or (only and e["key"] != only):
            continue
        rec = state.setdefault(e["key"], {})
        settle(rec, job_status)
        if rec.get("job"):
            continue                                     # one already queued
        st = status_of(e)
        v = verdict(age_days(st.get("updated_at") if st.get("present") else None, now), e["max_age_days"], e["size"],
                    False if force else is_metered)
        if v == FRESH and not (force and only):
            continue
        # UPDATE tries when the link cannot be read; the timer only when it is up.
        if v == DEFERRED or is_online is False or (is_online is None and not force) or (waiting(rec, now) and not force):
            continue
        rec["last_attempt"] = now
        if e["refresh"] == "job":
            if _queued(e["feature"], pending):
                continue                                 # the worker has one for it already (REFRESH in Setup)
            rec["job"] = submit("install_feature", {"feature": e["feature"], "user": user or getpass.getuser(),
                                                    "refresh": True})
            attempts.append({"key": e["key"], "how": "job"})
            log(f"{e['key']}: refresh queued ({rec['job']})")
            continue
        try:
            ok = bool(_resolve(e["refresh"])())
            err = None if ok else "the refresh reported a failure"
        except Exception as exc:
            ok, err = False, f"{type(exc).__name__}: {exc}"
        if ok:
            rec.update(failures=0, error=None, last_success=now)
        else:
            rec.update(failures=int(rec.get("failures") or 0) + 1, error=err)
        attempts.append({"key": e["key"], "how": "here", "ok": ok})
        log(f"{e['key']}: {'refreshed' if ok else err}")
    save_state(state)
    return attempts
