"""DIAG's STATION view: what is not about one service.

  GET  /api/diag/station     the disk now, the last VERIFY, the last STORAGE
                             read, the saved reports
  POST /api/diag/verify      the tree against MANIFEST.json, the grants against
                             privileges.json (`sudo -l`, as the operator)
  POST /api/diag/storage     what uses the disk
  POST /api/diag/report      save the evidence as a file: {"parts": [...]}
  GET  /api/diag/host        the machine, read now (common/host.py): HOST's view

VERIFY and STORAGE run on a press (hashing the tree and walking the disk take
seconds on a Pi); what they found is kept in data/diag/ so the bar still says
it after a restart. Nothing here needs a privilege the operator lacks: what
cannot be read is said to be so.
"""
import socket
import time
from datetime import datetime
from pathlib import Path

from flask import Blueprint, jsonify, request

from oasis.common import codecopy, diag, features, host, jobs, jsonfile, paths, privileges, station_check, sysinfo, userfiles, version
from oasis.server import api_diag, diag_report
from oasis.server.errors import fail

bp = Blueprint("diag_station", __name__)

REPORTS = "reports"
PARTS = ("services", "journals", "events", "settings", "verify", "storage", "host")
FOUND_MAX = 200                 # findings sent of each kind; the counts are whole
SMALL = 1024 * 1024              # a folder of data/ under this is settings: they are one row together
OASIS_OWN = {"src", ".venv", ".git"}        # with the tree's top-level files: OASIS itself


def _kept(name):
    return paths.data_dir() / "diag" / f"{name}.json"


def _last(name):
    """What the last run found, or None when it was never run."""
    return jsonfile.read_json(str(_kept(name))) or None


def _keep(name, doc):
    if paths.data_dir().is_dir():
        jsonfile.write_json(str(_kept(name)), doc, mode=0o644)
    return doc


# -- VERIFY ------------------------------------------------------------------------------

def _helpers():
    """{name: (source, copy)}: every helper a grant names, its source in the tree
    when its feature is installed here (core's always), else None."""
    package, installed = Path(str(paths.package_files())), features.installed_now()
    mine = set(privileges.declared()["helpers"])
    for pid, m in features.manifests().items():
        if pid in installed:
            mine.update(m.get("helpers", {}))
    return {name: (package / spec["source"] if name in mine else None, privileges.helper_path(name))
            for name, spec in privileges.all_helpers().items()}


def grants():
    """{"available", "units", "helpers", "missing": [command], "older": [path]}."""
    d = privileges.declared()
    listing, _ = api_diag._run(["sudo", "-n", "-l"])
    listing = listing or None
    units = {u: [f"{privileges.SYSTEMCTL} {a} {u}" for a in d["unit_actions"]] for u in privileges.all_units()}
    system = [f"{privileges.SYSTEMCTL} {a}" for a in d.get("system_actions", [])]
    helpers = _helpers()
    missing = station_check.not_granted(listing, [c for cmds in units.values() for c in cmds] + system
                                        + [str(copy) for _, copy in helpers.values()])
    gone, older = set(missing), []
    for name, (source, copy) in sorted(helpers.items()):
        if source is None:
            continue
        try:
            if not station_check.same_copy(source.read_text(errors="replace"), copy.read_text(errors="replace")):
                older.append(str(copy))
        except OSError:
            older.append(str(copy))
    # The code the root installer worker runs (common/codecopy.py): its files against the tree's.
    code = codecopy.compare(paths.install_root() / "src")
    code = [str(codecopy.CURRENT)] if code is None else code
    return {"available": listing is not None,
            "units": sum(1 for cmds in units.values() if not gone & set(cmds)),
            "helpers": sum(1 for _, copy in helpers.values() if str(copy) not in gone),
            "missing": missing[:FOUND_MAX], "missing_n": len(missing), "older": older,
            "code": code[:FOUND_MAX], "code_n": len(code)}


def verify():
    started = time.time()
    tree = station_check.tree(paths.install_root())
    counts = {k: len(tree[k]) for k in ("missing", "altered", "extra")}
    tree.update({k: tree[k][:FOUND_MAX] for k in counts}, counts=counts)
    return {"at": started, "version": version.on_disk(), "tree": tree, "grants": grants(),
            "took_s": round(time.time() - started, 1)}


# -- STORAGE -----------------------------------------------------------------------------

def _row(rid, path, shown, **extra):
    size, partial = station_check.du(path)
    return dict({"id": rid, "path": shown, "size": size, "partial": partial}, **extra)


def storage():
    """{"at", "disk", "own": [row], "beside": [row]}: the station's data/, then
    what sits beside it. A row a feature declares (manifest `storage`) is its
    own, with its budget, and is taken out of its folder's."""
    data, root = paths.data_dir(), paths.install_root()
    manifests, installed = features.manifests(), features.installed_now()
    own, taken = [], {}
    for pid in sorted(installed & manifests.keys()):
        for entry in manifests[pid].get("storage", []):
            row = _row(f"{pid}.{entry['id']}", data / entry["path"], f"data/{entry['path']}",
                       plugin=pid, part=entry["id"], budget=entry.get("budget_bytes"))
            own.append(row)
            top = entry["path"].split("/", 1)[0]
            taken[top] = taken.get(top, 0) + row["size"]
    groups = {}
    for child in sorted(data.iterdir()) if data.is_dir() else []:
        groups.setdefault(station_check.stem(child.name), []).append(child)
    for name, members in groups.items():
        if name in ("diag", "refresh.json", "refresh.lock"):
            continue                                    # a few bytes of the station's own bookkeeping
        sizes = [station_check.du(m) for m in members]
        base = name[:-3] if name.endswith(".db") else name          # traffic.db is the traffic plugin's
        own.append({"id": name, "path": f"data/{name}", "size": max(0, sum(s for s, _ in sizes) - taken.get(name, 0)),
                    "partial": any(p for _, p in sizes), "plugin": base if base in manifests else None,
                    "part": "db" if base != name and base in manifests else None})
    beside = []
    for pid in sorted(installed & manifests.keys()):
        for entry in manifests[pid].get("backup", []):
            full = Path(entry["path"]).expanduser()
            beside.append(_row(f"{pid}.{entry['id']}", full, entry["path"], plugin=pid, part=entry["id"]))
    oasis, old = 0, []
    for child in sorted(root.iterdir()):
        if child.name == "data":
            continue
        if child.name in OASIS_OWN or not child.is_dir():
            oasis += station_check.du(child)[0]
        elif child.name.startswith("data.old-"):
            old.append(child)
        else:
            beside.append(_row(child.name, child, f"{root.name}/{child.name}"))
    if old:
        sizes = [station_check.du(c) for c in old]
        beside.append({"id": "data.old", "path": f"{root.name}/data.old-*", "n": len(old),
                       "size": sum(s for s, _ in sizes), "partial": any(p for _, p in sizes)})
    beside.append({"id": "oasis", "path": f"{root.name}/src", "size": oasis, "partial": False})
    disk = sysinfo.disk(str(data if data.is_dir() else root))
    if disk:
        known = sum(r["size"] for r in own + beside)
        beside.append({"id": "rest", "path": "", "size": max(0, disk["used"] - known), "partial": False})
    own = [r for r in own if r["size"] or r.get("budget")]
    small = [r for r in own if r["size"] < SMALL and not r.get("budget")]
    if len(small) > 1:
        own = [r for r in own if r not in small]
        own.append({"id": "small", "path": "data/", "n": len(small), "size": sum(r["size"] for r in small),
                    "partial": any(r["partial"] for r in small)})
    for rows in (own, beside):
        rows.sort(key=lambda r: (r["id"] in ("rest", "small"), -r["size"]))
        largest = max([r["size"] for r in rows if r["id"] != "rest"], default=0)
        for r in rows:
            r["lamps"] = station_check.lamps(r["size"], r.get("budget") or max(largest, r["size"]))
    return {"at": time.time(), "disk": disk, "own": own, "beside": [r for r in beside if r["size"]]}


# -- reports -----------------------------------------------------------------------------

def _reports_dir():
    return userfiles.user_dir() / REPORTS


def reports():
    """[{name, size, mtime}], newest first."""
    out = []
    folder = _reports_dir()
    for path in folder.iterdir() if folder.is_dir() else []:
        if path.is_file() and path.name.startswith("oasis-report-") and path.suffix == ".txt":
            st = path.stat()
            out.append({"name": path.name, "size": st.st_size, "mtime": st.st_mtime})
    return sorted(out, key=lambda r: r["name"], reverse=True)


# -- routes ------------------------------------------------------------------------------

def _state():
    data = paths.data_dir()
    disk = sysinfo.disk(str(data if data.is_dir() else paths.install_root()))
    return {"ok": True, "disk": disk, "limits": diag_report.disk_limits(),
            "verify": _last("verify"),
            "storage": _last("storage"),
            "reports": reports(), "parts": list(PARTS)}


@bp.get("/api/diag/station")
def state():
    return jsonify(_state())


@bp.post("/api/diag/verify")
def run_verify():
    _keep("verify", verify())
    return jsonify(_state())


@bp.post("/api/diag/storage")
def run_storage():
    _keep("storage", storage())
    return jsonify(_state())


@bp.get("/api/diag/installs")
def installs():
    """DIAG's INSTALLS: the installer's jobs of the last days (Setup's, install.sh's, the
    nightly refresh's), newest first. Read only."""
    return jsonify({"ok": True, "jobs": jobs.recent()})


@bp.get("/api/diag/installs/<job_id>")
def install_log(job_id):
    """One job's log, every line masked as DIAG's reports are (a settings job may say a password)."""
    found = jobs.status(job_id)
    if found is None:
        return fail(404, "diag.no_job")
    return jsonify({"ok": True, "state": found["state"],
                    "log": "\n".join(diag.mask_line(line) for line in found.get("log", "").splitlines())})


@bp.get("/api/diag/host")
def read_host():
    return jsonify(dict(host.read(), ok=True))


@bp.post("/api/diag/report")
def save_report():
    if not paths.data_dir().is_dir():
        return fail(409, "diag.no_data")
    body = request.get_json(silent=True) or {}
    parts = [p for p in PARTS if p in (body.get("parts") or PARTS)]
    now = datetime.now()
    text = diag_report.build(parts, {
        "at": now, "host": socket.gethostname(), "version": version.on_disk(),
        "verify": _last("verify"),
        "storage": _last("storage"),
        "machine": host.read() if "host" in parts else None})
    folder = _reports_dir()
    folder.mkdir(parents=True, exist_ok=True)
    name = f"oasis-report-{now.strftime('%Y-%m-%d-%H%M%S')}.txt"       # no ":" (FAT/exFAT)
    tmp = folder / f".{name}.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(folder / name)
    return jsonify(dict(_state(), saved=name))
