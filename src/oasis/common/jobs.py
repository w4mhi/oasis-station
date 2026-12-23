"""The installer queue: how the web server asks root to do something.

The server runs as the operator and cannot install anything. It writes a job
file into data/installer-queue/; a systemd .path unit sees it and starts the
root worker (oasis.cli.worker), which runs the job and writes a result file next
to it. The server reads the result back. Nothing is executed that
privileges.json does not declare, and a failed job reports why, never silently.

Files for job <id>:
    <id>.job.json     {"id", "type", "payload", "queued_at"}   written by the server
    <id>.log          the job's own progress lines                written by the worker
    <id>.result.json  {"ok", "error"?, "steps": [...]}          written by the worker
    recorded.json     {"through": <id>}: the last job oasis-state recorded in the ledger

A result and its log are removed by the worker once recorded and a week old
(prune): the ledger keeps what they did.
"""
import json
import os
import secrets
import tempfile
import time
import traceback
from datetime import datetime, timezone

from oasis.common import paths, privileges

JOB_SUFFIX = ".job.json"
RESULT_SUFFIX = ".result.json"
RECORDED = "recorded.json"
KEEP_S = 7 * 86400          # time enough for Setup, the refresh pass and a restore to read a result


def queue_dir():
    return paths.data_dir() / "installer-queue"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# The worker writes here as root and the operator owns the folder: never through a link
# planted in it (O_NOFOLLOW, and mkstemp's temp name, which nobody could have made first).


def _write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def _append(path, line):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "a") as f:
        f.write(line)


def _read(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd) as f:
        return f.read()


def submit(job_type, payload):
    """Queue a job and return its id. Refuses a job type that is not declared."""
    privileges.check_job(job_type)
    q = queue_dir()
    q.mkdir(parents=True, exist_ok=True)
    # Microseconds: jobs run in name order, and a plugin's requirements are
    # queued in the same second as the plugin.
    job_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f") + "-" + secrets.token_hex(4)
    _write_atomic(q / f"{job_id}{JOB_SUFFIX}",
                  {"id": job_id, "type": job_type, "payload": payload, "queued_at": _now()})
    return job_id


def pending(job_type=None):
    """The jobs queued and not yet run, oldest first."""
    q = queue_dir()
    if not q.is_dir():
        return []
    out = []
    for path in sorted(q.glob(f"*{JOB_SUFFIX}")):
        try:
            job = json.loads(_read(path))          # never through a link, as run_one reads it
        except (OSError, ValueError):
            continue
        if job_type is None or job.get("type") == job_type:
            out.append(job)
    return out


def status(job_id):
    """{"state": "queued"|"done", "result"?: {...}, "log": "..."}, or None if unknown."""
    if not job_id.replace("-", "").replace("T", "").isalnum():
        return None
    q = queue_dir()
    result = q / f"{job_id}{RESULT_SUFFIX}"
    log = q / f"{job_id}.log"
    log_text = log.read_text() if log.exists() else ""
    if result.exists():
        return {"state": "done", "result": json.loads(result.read_text()), "log": log_text}
    if (q / f"{job_id}{JOB_SUFFIX}").exists():
        return {"state": "queued", "log": log_text}
    return None


def recent(limit=100):
    """The jobs the queue still holds (results kept KEEP_S), newest first: {id, state,
    type, feature, ok, error, finished_at}. DIAG's INSTALLS view reads it."""
    q = queue_dir()
    try:
        names = sorted((p.name for p in q.iterdir()), reverse=True)
    except OSError:
        return []
    out = []
    for name in names:
        if name.endswith(RESULT_SUFFIX):
            job_id, state = name[:-len(RESULT_SUFFIX)], "done"
        elif name.endswith(JOB_SUFFIX):
            job_id, state = name[:-len(JOB_SUFFIX)], "queued"
        else:
            continue
        try:
            doc = json.loads((q / name).read_text())
        except (OSError, ValueError):
            continue
        job = doc.get("job", {}) if state == "done" else doc
        payload = job.get("payload") or {}
        out.append({"id": job_id, "state": state, "type": job.get("type"), "feature": payload.get("feature"),
                    "ok": doc.get("ok") if state == "done" else None,
                    "error": str(doc.get("error") or "").split("\n")[0][:300] if state == "done" else "",
                    "finished_at": doc.get("finished_at")})
        if len(out) >= limit:
            break
    return out


def run_one(job_path, handlers):
    """Run one job file with the handler for its type; always leave a result.

    handlers: {job_type: callable(payload, log) -> list of step dicts}. A handler
    reports each step; an exception becomes ok: false with the reason. The job
    file is removed after its result is written, so a crash mid-job leaves the
    job queued rather than lost.
    """
    job_id = job_path.name[:-len(JOB_SUFFIX)]
    result_path = job_path.with_name(f"{job_id}{RESULT_SUFFIX}")
    log_path = job_path.with_name(f"{job_id}.log")

    def log(line):
        try:
            _append(log_path, line.rstrip("\n") + "\n")
        except OSError:
            pass                    # a link planted at the log's name: the line is lost, the job goes on

    job = {}
    try:
        job = json.loads(_read(job_path))
        privileges.check_job(job["type"])
        handler = handlers.get(job["type"])
        if handler is None:
            raise privileges.NotAllowed(f"no handler for job type {job['type']!r}")
        steps = handler(job.get("payload") or {}, log)
        ok = all(s.get("ok", True) for s in steps)
        result = {"ok": ok, "steps": steps}
        if not ok:
            failed = next(s for s in steps if not s.get("ok", True))
            result["error"] = failed.get("error") or f"step {failed.get('name')} failed"
    except Exception as exc:   # every failure must reach the result file
        log(traceback.format_exc())
        result = {"ok": False, "error": str(exc) or exc.__class__.__name__, "steps": []}
    # The result carries the job, so whoever reads it can act on it even after
    # a server restart lost track of what it had queued.
    result["job"] = {"type": job.get("type"), "payload": job.get("payload") or {}}
    result["finished_at"] = _now()
    _write_atomic(result_path, result)
    job_path.unlink(missing_ok=True)
    return result


def run_pending(handlers):
    """Run every queued job, oldest first. Returns the results."""
    q = queue_dir()
    if not q.is_dir():
        return []
    return [run_one(p, handlers) for p in sorted(q.glob(f"*{JOB_SUFFIX}"))]


def prune(now=None):
    """Remove the results and logs of jobs recorded and older than KEEP_S.
    Never one not yet recorded (the ledger would lose it), never a queued job."""
    q = queue_dir()
    try:
        through = json.loads((q / RECORDED).read_text()).get("through", "")
    except (OSError, ValueError):
        return 0
    cutoff = (time.time() if now is None else now) - KEEP_S
    gone = 0
    for path in list(q.glob(f"*{RESULT_SUFFIX}")) + list(q.glob("*.log")):
        job_id = path.name[:-len(RESULT_SUFFIX)] if path.name.endswith(RESULT_SUFFIX) else path.name[:-len(".log")]
        if not through or job_id > through or (q / f"{job_id}{JOB_SUFFIX}").exists():
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                gone += 1
        except OSError:
            pass
    return gone
