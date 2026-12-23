"""DIAG's API: why each service is or is not running, and the evidence.

The reconciler's facts come from oasis-state (its `diag` call); the units'
states, the journal and the host files are read here, as the operator, with no
new privilege: a file the operator cannot read is said to be unreadable.
Passwords, secrets and tokens are masked before anything leaves (common/diag.py).

  GET /api/diag                      every service and core process: its gates,
                                     verdict, retry ladder and units
  GET /api/diag/<key>                what OASIS handed it, and its host files
  GET /api/diag/<key>/journal        its units' lines and OASIS's events between
                                     them (?unit=, ?since=start|boot)
  GET /api/diag/<key>/file/<n>       one host file's text
"""
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from flask import Blueprint, jsonify, request

from oasis.common import db, diag, jsonfile, paths, privileges, sysinfo
from oasis.server.api_station import _open
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("diag", __name__)

SHOW = ("Id", "LoadState", "ActiveState", "SubState", "Result", "ExecMainStatus", "StateChangeTimestamp",
        "ExecMainStartTimestamp", "FragmentPath", "DropInPaths", "NeedDaemonReload")
JOURNAL_LINES = 600
EVENTS = 100
FILE_MAX = 64 * 1024
START_LEAD_S = 60
STAMP = re.compile(r"@(\d+)")


def _run(argv, timeout=10):
    """(stdout, stderr), or (None, why) when the tool is not there or did not answer."""
    if shutil.which(argv[0]) is None:
        return None, f"{argv[0]}: not found"
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    return r.stdout, r.stderr


def _stamp(value):
    m = STAMP.search(value or "")
    return int(m.group(1)) if m and int(m.group(1)) else None


def show(names):
    """{unit: its systemd properties}; {} for a unit systemd could not be asked about."""
    out = {u: {} for u in names}
    if not names:
        return out
    text, _ = _run(["systemctl", "show", "--timestamp=unix", *(f"-p{p}" for p in SHOW), "--", *names])
    for block in (text or "").split("\n\n"):
        props = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if props.get("Id") in out:
            out[props["Id"]] = props
    return out


def _unit(name, props, chain):
    loaded = props.get("LoadState") == "loaded"
    return {"unit": name, "chain": chain, "active": props.get("ActiveState") if props else None,
            "sub": props.get("SubState"), "result": props.get("Result"), "status": props.get("ExecMainStatus"),
            "since": _stamp(props.get("StateChangeTimestamp")), "missing": bool(props) and not loaded}


def _stopped(conn, sid):
    """{"by": operator / safety, "at"} for a service whose intent is stopped, else None.
    Safety writes the same intent the operator's STOP does: the later event says who."""
    row = conn.execute("SELECT running, changed_at FROM service_intent WHERE service = ?", (sid,)).fetchone()
    if not row or row[0]:
        return None
    last = {}
    for topic in ("hardware.intent", "safety.stopped"):
        for eid, data in conn.execute("SELECT id, data FROM event WHERE topic = ? ORDER BY id DESC LIMIT 50", (topic,)):
            doc = json.loads(data)
            if doc.get("service") == sid or sid in (doc.get("services") or []):
                last[topic] = eid
                break
    by = "safety" if last.get("safety.stopped", 0) > last.get("hardware.intent", 0) else "operator"
    return {"by": by, "at": row[1]}


def facts():
    """The reconciler's facts and core's own rows. Without oasis-state only core's:
    its row then says it is down."""
    try:
        rows = client.call("diag", {})
    except (client.StateUnavailable, client.StateRefused):
        rows = []
    return rows + diag.core_rows()


def _row(fact, shown, conn):
    if conn is not None and not fact.get("base") and not fact.get("running", True):
        stopped = _stopped(conn, fact["id"])
        fact = dict(fact, stopped=stopped, stopped_by=(stopped or {}).get("by"))
    read = diag.explain(fact, {u: (shown.get(u) or {}).get("ActiveState") for u in fact["units"]})
    chain = set(fact.get("chain_units") or [])
    order = [u for u in fact["units"] if u in chain] + [u for u in fact["units"] if u not in chain]
    keep = ("key", "id", "base", "core", "automatic", "plugin", "state", "feeder", "feeders", "via", "ladder", "stopped")
    return dict({k: fact.get(k) for k in keep}, **read,
                units=[_unit(u, shown.get(u) or {}, u in chain) for u in order])


def _find(key):
    return next((f for f in facts() if f["key"] == key), None)


@bp.get("/api/diag")
def rows():
    found = facts()
    shown = show(sorted({u for f in found for u in f["units"]}))
    conn = _open()
    try:
        return jsonify({"ok": True, "boot": _boot(), "rows": [_row(f, shown, conn) for f in found]})
    finally:
        if conn is not None:
            conn.close()


# -- settings ----------------------------------------------------------------------------

def _pairs(doc):
    """[[key, text]] of a settings document, one level deep, secrets masked."""
    out = []
    for key, value in diag.mask_value("", doc).items():
        if isinstance(value, (dict, list)):
            value = json.dumps(value, sort_keys=True)
        out.append([str(key), "" if value is None else str(value)])
    return out


def handed(fact):
    """What OASIS handed the service, as sections: {"title" or "name", "rows"}."""
    out = []
    helper = fact.get("helper")
    args = {}
    if helper:
        flags = helper["args"]
        args = {flags[i][2:]: flags[i + 1] for i in range(0, len(flags) - 1, 2)}
    feeder = fact.get("feeder")
    if feeder:
        rows = [["device", feeder["device"]], ["port", feeder["port"]]]
        if args.get("identity"):
            rows.append(["identity", args["identity"]])
        out.append({"title": "device", "rows": rows})
    if helper:
        rows = []
        for key in ("params", "chain"):
            try:
                doc = json.loads(args.get(key) or "{}")
            except ValueError:
                doc = {}
            rows += _pairs(doc if isinstance(doc, dict) else {})
        rows += [[k, args[k]] for k in ("callsign", "ports") if args.get(k)]
        out.append({"name": helper["name"], "rows": rows})
    spec = fact.get("settings")
    if spec:
        doc = jsonfile.read_json(str(paths.data_dir() / spec["file"]), default={})
        out.append({"name": f"data/{spec['file']}", "rows": _pairs(doc if isinstance(doc, dict) else {})})
    try:
        station = json.loads(args.get("station") or "{}")
    except ValueError:
        station = {}
    if spec and spec.get("station") and not station:
        conn = _open()
        if conn is not None:
            try:
                every = db.station_settings(conn)
            finally:
                conn.close()
            station = {k: every.get(k) for k in spec["station"]}
    if station:
        out.append({"title": "station", "rows": _pairs(station)})
    return out


def _stat(path):
    """(mtime, owner, readable) of a host file; mtime None when it is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None, None, False
    try:
        owner = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        owner = str(st.st_uid)
    return st.st_mtime, owner, os.access(path, os.R_OK)


def would_write(fact):
    """What OASIS would write at the next start: {"files": {path: text}},
    {"refused": why}, or None when nothing can be asked. The configure helper's
    root-owned copy is the one that runs, so it is the one asked (`--print`, as
    the operator, writes nothing; a copy laid down before it could say is not);
    a manifest's printer module says an operator file (Pat's config)."""
    files, asked = {}, False
    for argv in filter(None, (_helper_argv(fact.get("helper")), _printer_argv(fact.get("printer")))):
        asked = True
        out, err = _run(argv)
        try:
            said = json.loads(out or "")["files"]
        except (ValueError, KeyError, TypeError):
            return {"refused": (err or "").strip()[:300]}
        files.update({str(k): str(v) for k, v in said.items()})
    return {"files": files} if asked else None


def _helper_argv(helper):
    if not helper:
        return None
    try:
        copy = privileges.helper_path(helper["name"])
        if "--print" not in copy.read_text(errors="replace"):
            return None                 # an older copy ignores the flag and would write
    except (privileges.NotAllowed, OSError):
        return None
    return [str(copy), *helper["args"], "--print"]


def _printer_argv(module):
    return [sys.executable, "-m", module, "--print"] if module else None


def _read(path):
    """(text, cut) of a host file, or (None, False) when it cannot be read."""
    try:
        with open(path, "rb") as f:
            raw = f.read(FILE_MAX + 1)
    except OSError:
        return None, False
    return raw[:FILE_MAX].decode("utf-8", "replace"), len(raw) > FILE_MAX


def host_files(fact, shown, would=None):
    """[{path, unit, state, mtime, owner, generated}]: the files the service
    declares, then each unit's own file and drop-ins. generated: same / differs
    against what OASIS would write (would: would_write()'s files), else None."""
    out = []
    wanted = (would or {}).get("files") or {}
    for path, unit in (fact.get("files") or {}).items():
        full = str(Path(path).expanduser())
        mtime, owner, readable = _stat(full)
        started = _stamp((shown.get(unit) or {}).get("ExecMainStartTimestamp"))
        generated = None
        if full in wanted and mtime is not None and readable:
            text, cut = _read(full)
            if text is not None and not cut:
                generated = "differs" if diag.differs(text, wanted[full]) else "same"
        out.append({"path": full, "unit": unit, "mtime": mtime, "owner": owner, "generated": generated,
                    "state": diag.file_state(mtime, readable, started)})
    for unit in fact["units"]:
        props = shown.get(unit) or {}
        again = props.get("NeedDaemonReload") == "yes"
        for full in [props.get("FragmentPath"), *(props.get("DropInPaths") or "").split()]:
            if not full:
                continue
            mtime, owner, readable = _stat(full)
            out.append({"path": full, "unit": unit, "unit_file": True, "mtime": mtime, "owner": owner,
                        "state": diag.file_state(mtime, readable, None, unit_file=True, reload_needed=again)})
    return out


@bp.get("/api/diag/<key>/file/<int:n>")
def one_file(key, n):
    fact = _find(key)
    if fact is None:
        return fail(404, "diag.unknown", name=key)
    would = would_write(fact)
    files = host_files(fact, show(fact["units"]), would)
    if not 0 <= n < len(files):
        return fail(404, "diag.unknown", name=key)
    entry = files[n]
    lines, cut, marked = [], False, None
    if entry["state"] not in ("missing", "unreadable"):
        text, cut = _read(entry["path"])
        if text is None:
            entry["state"], text = "unreadable", ""
        lines = [diag.mask_line(ln) for ln in text.splitlines()]
        if entry.get("generated") == "differs":
            marked = diag.against(text, would["files"][entry["path"]])
    return jsonify({"ok": True, "file": entry, "lines": lines, "cut": cut, "diff": marked})


@bp.get("/api/diag/<key>")
def detail(key):
    fact = _find(key)
    if fact is None:
        return fail(404, "diag.unknown", name=key)
    would = would_write(fact)
    return jsonify({"ok": True, "handed": handed(fact), "files": host_files(fact, show(fact["units"]), would),
                    "refused": (would or {}).get("refused")})


# -- the journal ---------------------------------------------------------------------------

def _boot():
    """When this boot started (unix time), or None off Linux."""
    up = sysinfo.uptime_s()
    return None if up is None else time.time() - up


def journal(names):
    """([line], restricted): this boot's lines about the units, oldest first.
    restricted: the operator may not read the system's journal."""
    argv = ["journalctl", "--no-pager", "-o", "json", "-b", "-n", str(JOURNAL_LINES)]
    for unit in names:
        argv += ["-u", unit]
    text, err = _run(argv, timeout=15)
    lines = []
    for raw in (text or "").splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        line = diag.journal_line(entry, names)
        if line:
            lines.append(line)
    return lines, "not seeing messages from other users" in (err or "")


def _events(fact, since):
    """OASIS's own events about the service, oldest first: the reconciler's,
    the operator's START and STOP, safety's, its device coming and going."""
    conn = _open()
    if conn is None or fact.get("core"):
        return []
    sid, base = fact["id"], bool(fact.get("base"))
    device = (fact.get("feeder") or {}).get("device")
    out = []
    try:
        for at, topic, source, level, data in conn.execute(
                "SELECT at, topic, source, level, data FROM event WHERE topic LIKE 'service.%' OR topic LIKE 'safety.%' "
                "OR topic IN ('hardware.intent', 'hardware.present', 'hardware.absent') ORDER BY id DESC LIMIT 2000"):
            doc = json.loads(data)
            family = topic.split(".", 1)[0]
            if family == "service":
                mine = doc.get("service") == sid and bool(doc.get("base")) == base
            elif family == "safety":
                mine = not base and topic != "safety.status"
            elif topic == "hardware.intent":
                mine = not base and doc.get("service") == sid
            else:
                mine = device is not None and doc.get("device") == device
            if not mine:
                continue
            try:
                t = datetime.fromisoformat(at).timestamp()
            except ValueError:
                continue
            if since is not None and t < since:
                break
            out.append({"t": t, "at": at, "topic": topic, "source": source, "level": level, "logged": True, "data": doc})
            if len(out) >= EVENTS:
                break
    finally:
        conn.close()
    return out[::-1]


@bp.get("/api/diag/<key>/journal")
def read_journal(key):
    fact = _find(key)
    if fact is None:
        return fail(404, "diag.unknown", name=key)
    names = fact["units"] + (fact.get("journal") or [])
    unit = request.args.get("unit")
    if unit:
        if unit not in names:
            return fail(404, "diag.unknown", name=unit)
        names = [unit]
    lines, restricted = journal(names)
    since, shown = _boot(), show(fact["units"])
    if request.args.get("since") != "boot":
        started = {u: _stamp((shown.get(u) or {}).get("ExecMainStartTimestamp")) for u in names}
        lines = diag.since_start(lines, started)
        known = [t for t in started.values() if t is not None]
        # What OASIS did just before counts: a start runs the configure helper and the chain first.
        since = min(known) - START_LEAD_S if known else since
    down = next((u["unit"] for u in _row(fact, shown, None)["units"]
                 if u["active"] not in ("active", "activating", "reloading", None)), None)
    first = diag.first_error(lines, down) if down else None
    return jsonify({"ok": True, "lines": lines, "first": first, "events": _events(fact, since),
                    "restricted": restricted, "available": shutil.which("journalctl") is not None})
