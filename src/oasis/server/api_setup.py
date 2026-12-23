"""Setup: the features a station is offered, choosing them, and job progress.

Choosing a feature records the operator's INTENT (feature_selection) and queues
a root job. The job's result is recorded in the per-host installed ledger by
this process: the root worker never writes state.db. Every finished job is
recorded, in the order it ran, on any Setup read and when oasis-web starts
(features.record_finished), so a tab closed mid-install loses nothing. When the
ledger changes, oasis-state is told (plugins.reload), and oasis-detect restarts
if a plugin that detects hardware came or went.
"""
import getpass
import json
import subprocess
import sys
import time

from flask import Blueprint, jsonify, request

from oasis.common import codecopy, db, features, graph, hardware, jobs, paths, portable, privileges, sysinfo, texts, updates
from oasis.server.api_station import _no_data, _open
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("setup", __name__)


def record_finished(conn):
    """Record finished jobs; when the installed set changed, tell oasis-state.
    oasis-state not running is not this request's failure: it reads the
    ledger itself when it starts."""
    reboots, recorded = [], []
    if features.record_finished(conn, on_reboot=reboots.append, on_recorded=recorded.append):
        _tell("plugins.reload")
    for feature in reboots:
        _tell("reboot_needed", {"feature": feature})
    for feature in dict.fromkeys(f for f in recorded if f):
        _tell("plugins.done", {"feature": feature})     # the reconciler looks after it again, afresh
    if recorded:
        _updates["at"] = None                           # a job ended: apt is read again


def refresh_stale(conn):
    """Queue a refresh for each installed plugin whose root-owned files
    (helpers, units, drop-ins) an older version wrote; once each, while one
    is queued. A deploy or an update never touches those files, and a stale
    helper copy stopped ADS-B on .46 (2026-10-02)."""
    if sys.platform != "linux" or sync_needed():
        return []                       # the worker would refuse it: queued after the sync
    queued = {(j.get("payload") or {}).get("feature") for j in jobs.pending("refresh_feature")}
    return [jobs.submit("refresh_feature", {"feature": f, "user": getpass.getuser()})
            for f in features.stale(conn) if f not in queued]


def install_requirements(conn):
    """Queue the install of what an installed feature needs and lacks (a
    station that had it before it needed anything): once each, and only where
    one feature can provide it (a choice is the operator's, in Setup)."""
    if sys.platform != "linux":
        return []
    have = features.installed(conn)
    queued = {(j.get("payload") or {}).get("feature") for j in jobs.pending("install_feature")}
    missing = []
    for fid in sorted(have):
        plan = graph.plan_install(fid, have)
        missing += [r for r in plan["order"] if r != fid and r not in missing and r not in queued]
    out = []
    for req in missing:
        db.select_feature(conn, req, True, pulled=True)
        out.append(jobs.submit("install_feature", {"feature": req, "user": getpass.getuser()}))
    return out


def adopt_options(conn):
    """An installed plugin's option whose service is already connected on this
    station is recorded installed and chosen (APRS's FEED, an option since
    2.69): what works keeps working. Recorded as "adopted", not this version,
    so the refresh that follows writes its files as this version does."""
    have = features.installed(conn)
    assigned = {r[0] for r in conn.execute("SELECT service FROM assignment_service")}
    adopted = []
    for oid, o in sorted(features.options().items()):
        if o["parent"] in have and oid not in have and assigned & set(o.get("services", [])):
            db.record_installed(conn, oid, "adopted")
            db.select_feature(conn, oid, True)
            adopted.append(oid)
    return adopted


def _tell(call, args=None):
    try:
        client.call(call, args)
    except (client.StateUnavailable, client.StateRefused):
        pass


_updates = {"at": None, "packages": []}
UPDATES_TTL_S = 60


def update_rows(conn):
    """Every update an installed feature could take (common/updates.py). The pins
    are read each time; apt's answer is kept a minute, and oasis-state is told
    to look when it is read again (an `apt update` by hand shows on the next read)."""
    if sys.platform != "linux" or portable.on():
        return []
    now = time.monotonic()
    at = _updates["at"]                 # once: another request thread may reset it
    if at is None or now - at > UPDATES_TTL_S:
        _updates.update(at=now, packages=updates.packages(features.installed(conn)))
        _tell("updates.look")
    return updates.pins(conn) + _updates["packages"]


def _need_text(need):
    """A need as the operator reads it: its provider, or the choice."""
    return " / ".join(texts.render(f"{p}.title") for p in graph.providers(need))


def _titles(ids):
    return [texts.render(f"{f}.title") for f in ids]


def _caution(node):
    return texts.render(f"{node['id']}.caution") if node.get("caution") else None


def _feature_rows(conn):
    country = db.station_settings(conn).get("country")
    selected = set(db.selected_features(conn))
    installed = features.installed(conn)
    pulled = set(db.pulled_features(conn))
    rows = []
    nodes = features.nodes()
    found_rows = update_rows(conn)
    found = updates.by_feature(found_rows)

    def facts(fid):
        """What a row shows beside its switch: who needs it, what its settings lack."""
        here = fid in installed
        return {"installed": here, "selected": fid in selected, "pulled": fid in pulled,
                "used_by": _titles(graph.dependents(fid, installed)) if here else [],
                "missing": [texts.render(k) for k in features.missing_settings(fid)] if here else [],
                "updates": [{k: u[k] for k in ("kind", "name", "from", "to")} for u in found.get(fid, [])] if here else [],
                "update_with": _titles(updates.together(fid, found_rows)) if here and fid in found else [],
                "update_stops_own": updates.stops_own(fid),
                "update_interrupts": _titles(updates.interrupts(fid, installed)) if here else []}

    for m in features.offered(country):
        available = not m.get("linux_only") or sys.platform == "linux"
        rows.append({
            "id": m["id"], "title": texts.render(f"{m['id']}.title"),
            "summary": texts.render(f"{m['id']}.summary"), "caution": _caution(m), "kind": m["kind"], "group": m["group"],
            "reboot": bool(m.get("reboot")), **facts(m["id"]), "conflicts": sorted(graph.conflicts(m["id"])),
            "capabilities": m.get("capabilities", []),
            "available": available,
            # Its settings, mounted by the page once installed: under its row, or a section of its own.
            "setup": f"{features.base_url(m['id'])}/setup" if m.get("setup") and m["id"] in installed else None,
            "setup_place": "section" if m.get("setup") == "section" else "row",
            "unavailable_reason": None if available else texts.render("setup.needs_linux"),
            "needs": [_need_text(n) for n in graph.needs(m["id"]) if n != m.get("parent")],
            # Its options (finer nodes, installed on their own): FEED under APRS.
            "options": [{"id": o, "title": texts.render(f"{o}.title"), "summary": texts.render(f"{o}.summary"),
                         "caution": _caution(nodes[o]), **facts(o), "available": available, "reboot": False,
                         "needs": [_need_text(n) for n in graph.needs(o) if n != m["id"]]}
                        for o in graph.options_of(m["id"])],
        })
    # Planned hardware with no plugin yet: dim, FUTURE RELEASE, no switch; a hidden one not at all.
    rows += [{"id": f["id"], "title": texts.render(f"setup.future.{f['id']}.title"),
              "summary": texts.render(f"setup.future.{f['id']}.summary"), "caution": None, "kind": "future", "group": f["group"],
              "future": True, "reboot": bool(f.get("reboot")), "installed": False, "selected": False, "pulled": False,
              "used_by": [], "missing": [], "updates": [], "update_with": [], "update_stops_own": False,
              "update_interrupts": [], "available": False, "setup": None, "setup_place": "row",
              "unavailable_reason": None, "needs": [], "options": [], "conflicts": f.get("conflicts", [])}
             for f in features.future() if not f.get("hidden")]
    return rows


def reboot_pending(conn):
    """The features waiting for a reboot: a state.reboot_needed event from this
    boot (oasis-state stamps the boot id). Older events say nothing: a reboot
    since has finished them."""
    boot, known, out = sysinfo.boot_id(), features.nodes(), []
    for (raw,) in conn.execute("SELECT data FROM event WHERE topic = 'state.reboot_needed' ORDER BY id DESC LIMIT 100"):
        d = json.loads(raw)
        if d.get("boot") == boot and d.get("feature") in known and d["feature"] not in out:
            out.append(d["feature"])
    return _named(reversed(out))


def sync_needed():
    """The root worker's copy is not this tree's version (common/codecopy.py): it would
    refuse every job, so none is queued until bash install.sh --sync."""
    return sys.platform == "linux" and codecopy.sync_needed(paths.install_root() / "src")


@bp.get("/api/setup/features")
def list_features():
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        record_finished(conn)
        return jsonify({"ok": True, "features": _feature_rows(conn), "reboot": reboot_pending(conn),
                        "busy": bool(jobs.pending()), "sync": sync_needed()})
    finally:
        conn.close()


def _check(data):
    """(feature, selected, None) or (None, None, the refusal)."""
    feature, selected = data.get("feature"), data.get("selected")
    if not isinstance(selected, bool):
        return None, None, fail(400, "setup.selected_not_bool")
    try:
        m = features.manifest(feature)
    except features.UnknownFeature:
        return None, None, fail(400, "setup.unknown_feature", name=feature)
    if m.get("linux_only") and sys.platform != "linux":
        return None, None, fail(409, "setup.feature_needs_linux", feature_text=f"{feature}.title")
    return feature, selected, None


def _plan(conn, feature, selected, choices):
    """What a change does, from the graph: {install, remove, choose, refused_by}."""
    have = features.installed(conn)
    if selected:
        p = graph.plan_install(feature, have - {feature}, choices)
        return {"install": p["order"], "remove": [], "choose": p["choose"], "refused_by": []}
    p = graph.plan_remove(feature, have, db.pulled_features(conn))
    return {"install": [], "remove": p["remove"], "choose": [], "refused_by": p["refused_by"]}


def _named(ids):
    return [{"id": f, "title": texts.render(f"{f}.title")} for f in ids]


def _why_text(why):
    if "for" in why:
        return texts.render("setup.queue.for", feature_text=f"{why['for']}.title")
    if "with" in why:
        return texts.render("setup.queue.with", feature_text=f"{why['with']}.title")
    return texts.render("setup.queue.unneeded")


def _queue_args(data):
    """(install, remove, choices) from the page's switches, or None when malformed."""
    install, remove, choices = data.get("install", []), data.get("remove", []), data.get("choices") or {}
    ok_list = lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)     # noqa: E731
    if not (ok_list(install) and ok_list(remove) and isinstance(choices, dict)):
        return None
    known = features.nodes()
    return [f for f in install if f in known], [f for f in remove if f in known], choices


def _pins_taken(install, staying):
    """Boards to install on a pin a feature's setting holds (a fan set on GPIO 12, then
    the DRAWS, whose PTT it is): [{"feature", "with", "pin"}]. The setting moves first."""
    held = features.gpio_set(sorted(set(staying) | set(install)))
    return [{"feature": fid, "with": other, "pin": pin} for fid in install
            for pin in sorted(set(features.gpio_held([fid])) & set(held)) for other in held[pin] if other != fid]


def _pin_refusal(taken):
    c = taken[0]
    return fail(409, "setup.pin_taken", feature_text=f"{c['feature']}.title", pin=c["pin"], with_text=f"{c['with']}.title")


def _queue_plan(conn, install, remove, choices):
    have = features.installed(conn)
    p = graph.plan_queue(install, remove, have, db.pulled_features(conn), choices)
    p["pins"] = _pins_taken(p["install"], have - set(p["remove"]))
    nodes = features.nodes()
    item = lambda f: {"id": f, "title": texts.render(f"{f}.title"), "reboot": bool(nodes[f].get("reboot")),   # noqa: E731
                      "why": _why_text(p["why"][f]) if f in p["why"] else None}
    return p, {"remove": [item(f) for f in p["remove"]], "install": [item(f) for f in p["install"]],
               "choose": [{"need": c["need"], "for": c["for"], "providers": _named(c["providers"])} for c in p["choose"]],
               "refused": [{"id": r["feature"], "title": texts.render(f"{r['feature']}.title"), "by": _titles(r["by"])}
                           for r in p["refused"]],
               "conflicts": [{"id": c["feature"], "title": texts.render(f"{c['feature']}.title"), "with": _titles(c["with"])}
                             for c in p["conflicts"]],
               "pins": [{"id": c["feature"], "title": texts.render(f"{c['feature']}.title"), "pin": c["pin"],
                         "with": texts.render(f"{c['with']}.title")} for c in p["pins"]]}


def _unnamed(conn):
    """No callsign or no grid yet: features are installed for a station that says who and where
    it is (the maintainer, 2026-10-24: .28 installed before its grid, SATELLITES had no position)."""
    v = db.station_settings(conn)
    return not (v.get("callsign") or "").strip() or not (v.get("grid") or "").strip()


@bp.post("/api/setup/queue")
def queue_plan():
    """The queue the switches make, before anything runs: removals first, then
    installs with what they need; a choice between providers, or a removal
    something still needs."""
    args = _queue_args(request.get_json(silent=True) or {})
    if args is None:
        return fail(400, "setup.bad_queue")
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        _, shown = _queue_plan(conn, *args)
        shown["unnamed"] = _unnamed(conn)
    finally:
        conn.close()
    return jsonify({"ok": True, **shown})


@bp.post("/api/setup/queue/run")
def queue_run():
    """Run the queue: one job per step, removals first, in the plan's order
    (the worker runs jobs in the order queued)."""
    args = _queue_args(request.get_json(silent=True) or {})
    if args is None:
        return fail(400, "setup.bad_queue")
    if sys.platform != "linux":
        return fail(409, "setup.queue_needs_linux")
    if sync_needed():
        return fail(409, "setup.sync_needed")
    install = args[0]
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        if install and _unnamed(conn):
            return fail(409, "setup.no_station")
        p, _ = _queue_plan(conn, *args)
        if p["choose"]:
            c = p["choose"][0]
            return fail(409, "setup.choose", feature_text=f"{c['for']}.title", need=c["need"],
                        options=", ".join(_titles(c["providers"])))
        if p["conflicts"]:
            c = p["conflicts"][0]
            return fail(409, "setup.conflict", feature_text=f"{c['feature']}.title", names=", ".join(_titles(c["with"])))
        if p["pins"]:
            return _pin_refusal(p["pins"])
        if p["refused"]:
            r = p["refused"][0]
            return fail(409, "setup.still_required", feature_text=f"{r['feature']}.title", by=", ".join(_titles(r["by"])))
        for fid in p["remove"]:
            db.select_feature(conn, fid, False)
        for fid in p["install"]:
            db.select_feature(conn, fid, True, pulled=fid not in install)
    finally:
        conn.close()
    steps = [("remove_feature", f) for f in p["remove"]] + [("install_feature", f) for f in p["install"]]
    out = []
    for job_type, fid in steps:
        out.append({"job": jobs.submit(job_type, {"feature": fid, "user": getpass.getuser()}), "feature": fid,
                    "action": "remove" if job_type == "remove_feature" else "install"})
        _tell("plugins.busy", {"feature": fid})
    return jsonify({"ok": True, "jobs": out})


def update_order(fid):
    """The order one update's jobs run in: the features shipping a radio chain, then the other
    plugins, then options, each by id (a chain shipper handed back waits seconds, not a job)."""
    ships = bool(features.nodes().get(fid, {}).get("chain_units"))
    return (not ships, "." in fid, fid)


@bp.post("/api/setup/update")
def update_features():
    """UPDATE: the chosen features' own install jobs again, with update (the root
    worker upgrades their declared packages, then installs what the manifest
    pins). {"features": [ids]} or {"all": true}; a feature sharing an outdated
    package with a chosen one is queued with it."""
    data = request.get_json(silent=True) or {}
    asked = data.get("features")
    if data.get("all") is not True and not (isinstance(asked, list) and asked and all(isinstance(f, str) for f in asked)):
        return fail(400, "setup.bad_update")
    if sys.platform != "linux":
        return fail(409, "setup.queue_needs_linux")
    if sync_needed():
        return fail(409, "setup.sync_needed")
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        record_finished(conn)
        rows = update_rows(conn)
    finally:
        conn.close()
    found = updates.by_feature(rows)
    todo = []
    for fid in (sorted(found) if data.get("all") is True else [f for f in asked if f in found]):
        todo += [f for f in [fid, *updates.together(fid, rows)] if f not in todo]
    # Any queued job names it, a remove above all (an update would reinstall it); a refresh undoes nothing.
    queued = {(j.get("payload") or {}).get("feature") for j in jobs.pending() if j.get("type") != "refresh_feature"}
    todo = sorted((f for f in todo if f not in queued), key=update_order)
    if not todo:
        return fail(409, "setup.update_none")
    out = []
    for fid in todo:
        out.append({"job": jobs.submit("install_feature", {"feature": fid, "user": getpass.getuser(), "update": True}),
                    "feature": fid, "action": "update", "title": texts.render(f"{fid}.title")})
        _tell("plugins.busy", {"feature": fid})
    return jsonify({"ok": True, "jobs": out})


@bp.get("/api/updates")
def updates_count():
    """How many installed features have an update: for a page that holds no stream (js/updates-mark.js)."""
    conn = _open()
    if conn is None:
        return jsonify({"ok": True, "count": 0})
    try:
        return jsonify({"ok": True, "count": len(updates.by_feature(update_rows(conn)))})
    finally:
        conn.close()


@bp.post("/api/setup/reboot")
def reboot():
    """REBOOT, the operator's press (oasis never reboots on its own): refused
    while a job is queued, logged in SYSLOG before it goes."""
    if (request.get_json(silent=True) or {}).get("confirm") is not True:
        return fail(400, "setup.reboot_unconfirmed")
    if sys.platform != "linux":
        return fail(409, "setup.reboot_not_here")
    if jobs.pending():
        return fail(409, "setup.reboot_busy")
    cmd = privileges.system_command("reboot")
    _tell("reboot_asked", {"by": getpass.getuser()})
    try:
        r = subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return fail(500, "setup.reboot_failed", detail=str(exc))
    if r.returncode != 0:
        return fail(500, "setup.reboot_failed", detail=(r.stderr or r.stdout).strip()[:200])
    return jsonify({"ok": True})


@bp.post("/api/setup/factory-reset")
def factory_reset():
    """FACTORY RESET, from Setup's DANGER card: confirmed by typing the station's
    callsign (RESET when it has none), with or without a backup kept on the
    station; refused while a job is queued. The root worker does the rest
    (cli/reset.py), the reboot scheduled before anything is removed."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("backup"), bool):
        return fail(400, "setup.reset_backup_not_bool")
    if sys.platform != "linux":
        return fail(409, "setup.reset_not_here")
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        word = (db.station_settings(conn).get("callsign") or "").strip().upper() or "RESET"
    finally:
        conn.close()
    if str(data.get("confirm") or "").strip().upper() != word:
        return fail(400, "setup.reset_unconfirmed", word=word)
    if jobs.pending():
        return fail(409, "setup.reboot_busy")
    job = jobs.submit("factory_reset", {"user": getpass.getuser(), "backup": data["backup"]})
    return jsonify({"ok": True, "job": job})


@bp.get("/api/setup/hardware")
def supported_hardware():
    """What this station can run: each service a feature runs, with the kinds
    of hardware that can serve it (hardware.json's routes read the other way;
    a board's parts count as the board), every kind a person plugs in with the
    feature that brings it, and the devices oasis-state knows now (the page then
    follows hardware.devices)."""
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        installed = features.installed(conn)
    finally:
        conn.close()
    doc = hardware.catalogue()
    kinds = {k: spec for k, spec in doc["kinds"].items() if not spec.get("part_of")}
    serves = {}
    together = hardware.cotenants()
    for kind, spec in doc["kinds"].items():
        owner = spec.get("part_of") or kind
        for port in spec.get("ports", []):
            for route in port.get("routes", []):
                svcs = route["service"] if isinstance(route["service"], list) else [route["service"]]
                for svc in svcs:
                    serves.setdefault(svc, [])
                    if owner in kinds and owner not in serves[svc]:
                        serves[svc].append(owner)
    providers = features.service_providers()
    services = [{"id": svc, "title": texts.render(f"hardware.service.{svc}"), "feature": providers[svc]["plugin"],
                 "installed": providers[svc]["plugin"] in installed, "kinds": serves[svc],
                 "cotenants": sorted(together.get(svc, ()))}
                for svc in doc["services"] if svc in providers and serves.get(svc)]
    out = [{"kind": kind, "title": texts.render(f"hardware.{kind}"), "feature": spec.get("plugin"),
            "feature_installed": spec.get("plugin") is None or spec.get("plugin") in installed}
           for kind, spec in kinds.items()]
    # The devices now, so the card is right from the first moment (a fresh
    # station's first sightings came before the page's stream did, .31,
    # 2026-10-09); hardware.devices keeps it current. None: oasis-state did not answer.
    try:
        devices = [{"kind": r["kind"], "present": r.get("present"), "label": r.get("label")}
                   for r in client.call("devices", {})]
    except (client.StateUnavailable, client.StateRefused):
        devices = None
    return jsonify({"ok": True, "hardware": out, "services": services, "devices": devices})


@bp.post("/api/setup/plan")
def plan_change():
    """What choosing or removing a feature would do, before anything runs: what
    else it installs or removes, the choice it needs, or why it cannot."""
    data = request.get_json(silent=True) or {}
    feature, selected, refusal = _check(data)
    if refusal:
        return refusal
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        p = _plan(conn, feature, selected, data.get("choices"))
    finally:
        conn.close()
    return jsonify({"ok": True, "feature": feature, "selected": selected,
                    "install": _named(p["install"]), "remove": _named(p["remove"]),
                    "refused_by": _named(p["refused_by"]),
                    "choose": [{"need": c["need"], "for": c["for"], "providers": _named(c["providers"])}
                               for c in p["choose"]]})


@bp.post("/api/setup/features")
def choose_feature():
    """Run the plan /api/setup/plan showed: its installs in order (what is
    needed first, recorded as pulled), or its removals (the feature first)."""
    data = request.get_json(silent=True) or {}
    feature, selected, refusal = _check(data)
    if refusal:
        return refusal
    conn = _open()
    if conn is None:
        return _no_data()
    try:
        p = _plan(conn, feature, selected, data.get("choices"))
        if p["choose"]:
            c = p["choose"][0]
            return fail(409, "setup.choose", feature_text=f"{feature}.title", need=c["need"],
                        options=", ".join(texts.render(f"{f}.title") for f in c["providers"]))
        if p["refused_by"]:
            return fail(409, "setup.still_required", feature_text=f"{feature}.title",
                        by=", ".join(texts.render(f"{d}.title") for d in p["refused_by"]))
        taken = _pins_taken(p["install"], features.installed(conn))
        if taken:
            return _pin_refusal(taken)
        todo = p["install"] or p["remove"] or [feature]
        for fid in todo:
            db.select_feature(conn, fid, selected, pulled=selected and fid != feature)
    finally:
        conn.close()
    job_type = "install_feature" if selected else "remove_feature"
    job_ids = []
    for fid in todo:                               # in the plan's order: jobs run in the order queued
        job_ids.append(jobs.submit(job_type, {"feature": fid, "user": getpass.getuser()}))
        # The job stops and deletes what the reconciler supervises (a reinstall
        # removes the configure helper): it leaves the plugin alone until it is done.
        _tell("plugins.busy", {"feature": fid})
    return jsonify({"ok": True, "job": job_ids[-1], "jobs": job_ids})


@bp.get("/api/setup/jobs/<job_id>")
def job_status(job_id):
    st = jobs.status(job_id)
    if st is None:
        return fail(404, "setup.unknown_job")
    if st["state"] == "done":
        conn = _open()
        if conn is not None:
            try:
                record_finished(conn)
            finally:
                conn.close()
    return jsonify({"ok": True, **st})
