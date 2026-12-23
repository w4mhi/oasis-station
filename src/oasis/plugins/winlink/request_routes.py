"""INFO BY MAIL's routes (requests.py, catalog.py), on routes.py's blueprint:
each request's state read from Pat's folders, GET and CANCEL in Pat's
outbox, APPLY of a reply, the catalog for CHOOSE. Nothing here dials: the
operator's CONNECT in Pat sends. Stdlib only."""
import contextlib
import json
import sqlite3
import urllib.parse
from datetime import datetime, timezone

from flask import jsonify, request

from oasis.common import db, features
from oasis.plugins.winlink import catalog, map_data, requests, routes
from oasis.server.errors import fail

bp = routes.bp
SENT_LOOKED_AT = 12                     # our newest sent requests read with their bodies
MAX_CHOSEN = 40                         # IDs in one CHOOSE request


def _now():
    return datetime.now(timezone.utc)


def _folder(box):
    code, text = routes._pat(f"/api/mailbox/{box}")
    if code != 200:
        return None
    try:
        found = json.loads(text)
    except ValueError:
        return None
    return found if isinstance(found, list) else None


def _message(box, mid):
    code, text = routes._pat(f"/api/mailbox/{box}/{urllib.parse.quote(mid, safe='')}")
    if code != 200:
        return None
    try:
        msg = json.loads(text)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


def _outgoing(msg):
    return requests.is_to(msg, requests.INQUIRY) or requests.is_to(msg, requests.SAILDOCS)


def _picture():
    """(outbox, our out with bodies, our newest sent with bodies, inbox), or None while Pat is down."""
    out, sent, inbox = _folder("out"), _folder("sent"), _folder("in")
    if out is None or sent is None or inbox is None:
        return None
    outs = [m for m in (_message("out", x["MID"]) for x in out if _outgoing(x)) if m]
    ours = [x for x in sent if _outgoing(x)][:SENT_LOOKED_AT]           # Pat lists the newest first
    sents = [m for m in (_message("sent", x["MID"]) for x in ours) if m]
    return out, outs, sents, inbox


def _consumer(rid):
    """The function an installed feature's manifest names for this request's reply, or None."""
    if requests.REQUESTS[rid]["apply"] != "plugin":
        return None
    try:
        installed = features.installed_now()
        found = features.manifests()
    except (OSError, ValueError):
        return None
    for fid in sorted(installed):
        ref = (found.get(fid) or {}).get("winlink_inquiry", {}).get(rid)
        if ref:
            return ref
    return None


def _rows(pic):
    out, outs, sents, inbox = pic
    applied, now = requests.ledger()["applied"], _now()
    rows = []
    for rid in requests.ORDER:
        kind = requests.REQUESTS[rid]["apply"]
        can = bool(_consumer(rid)) if kind == "plugin" else bool(kind)
        row = {"id": rid, "size": requests.REQUESTS[rid]["size"], "apply": rid if can else None,
               **requests.state_of(rid, outs, sents, inbox, applied, now, can_apply=can)}
        if row["state"] == "failed":
            row["reason"] = requests.alert_reason((_message("in", row["alert"]) or {}).get("Body"))
        rows.append(row)
    return rows


def _catalog_summary():
    doc = catalog.load()
    return {"items": len(doc["items"]), "modified": doc.get("modified"), "received": doc.get("received")} if doc else None


@bp.get("/api/winlink/requests")
def requests_state():
    pic = _picture()
    if pic is None:
        return jsonify({"ok": True, "pat": False, "rows": [], "outbox": None, "catalog": _catalog_summary()})
    return jsonify({"ok": True, "pat": True, "rows": _rows(pic), "outbox": len(pic[0]),
                    "catalog": _catalog_summary()})


def _queue(to, subject, body):
    payload, ctype = requests.message(to, subject, body, _now())
    code, text = routes._pat("/api/mailbox/out", "POST", payload, {"Content-Type": ctype})
    if code is None:
        return fail(503, "winlink.pat_down")
    if not 200 <= code < 300:
        return fail(502, "winlink.refused", detail=text.strip()[:200])
    return None


def _position():
    try:
        with contextlib.closing(db.connect_readonly()) as conn:
            s = db.station_settings(conn)
    except (sqlite3.Error, OSError):
        return None
    lat, lon = s.get("latitude"), s.get("longitude")
    return (lat, lon) if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) else None


def _row(rid):
    if rid not in requests.REQUESTS:
        return None, fail(404, "winlink.request_unknown")
    pic = _picture()
    if pic is None:
        return None, fail(503, "winlink.pat_down")
    return next(r for r in _rows(pic) if r["id"] == rid), None


@bp.post("/api/winlink/requests/<rid>/get")
def request_get(rid):
    """The request into Pat's outbox (NEARBY: the station's position report first)."""
    row, err = _row(rid)
    if err:
        return err
    if row["state"] == "queued":
        return fail(409, "winlink.request_queued")
    if row["next_at"]:
        return fail(429, "winlink.request_too_soon", hours=requests.REQUESTS[rid]["every_h"])
    req = requests.REQUESTS[rid]
    if req.get("position"):
        pos = _position()
        if pos is None:
            return fail(400, "winlink.no_position")
        body = json.dumps(requests.position(pos[0], pos[1], _now())).encode()
        code, text = routes._pat("/api/posreport", "POST", body, {"Content-Type": "application/json"})
        if code is None:
            return fail(503, "winlink.pat_down")
        if not 200 <= code < 300:
            return fail(502, "winlink.refused", detail=text.strip()[:200])
    return _queue(req["to"], req["subject"], requests.body_of(rid)) or jsonify({"ok": True})


@bp.post("/api/winlink/requests/<rid>/cancel")
def request_cancel(rid):
    """Out of Pat's outbox again: nothing has gone on the air."""
    row, err = _row(rid)
    if err:
        return err
    mids = list(row["queued"])
    if requests.REQUESTS[rid].get("position"):
        mids += [m["MID"] for m in (_folder("out") or []) if requests.is_position_report(m)]
    for mid in mids:
        code, _ = routes._pat(f"/api/mailbox/out/{urllib.parse.quote(mid, safe='')}", "DELETE")
        if code is None:
            return fail(503, "winlink.pat_down")
    return jsonify({"ok": True, "removed": len(mids)})


def _attachment(mid, name):
    code, text = routes._pat(f"/api/mailbox/in/{urllib.parse.quote(mid, safe='')}/{urllib.parse.quote(name, safe='')}")
    return text if code == 200 else None


@bp.get("/api/winlink/requests/<rid>/reply")
def request_reply(rid):
    """The reply APPLY works on, for the browser to read (SOLAR: HAMQSL's XML)."""
    row, err = _row(rid)
    if err:
        return err
    if row["state"] != "reply" or rid != "solar":
        return fail(409, "winlink.no_reply")
    msg = _message("in", row["reply"]) or {}
    mark = requests.REQUESTS[rid]["mark"]
    name = next((f.get("Name") for f in (msg.get("Files") or []) if str(f.get("Name") or "").lower() == mark), None)
    xml = _attachment(row["reply"], name) if name else None
    if not xml:
        return fail(502, "winlink.reply_unreadable")
    return jsonify({"ok": True, "mid": row["reply"], "xml": xml})


@bp.post("/api/winlink/requests/<rid>/apply")
def request_apply(rid):
    """The operator's APPLY: the catalog and NEARBY read here, KEPS handed to the
    feature that declares it; the solar report already saved by the browser (its
    history is per browser), recorded here."""
    row, err = _row(rid)
    if err:
        return err
    if row["state"] != "reply":
        return fail(409, "winlink.no_reply")
    msg = _message("in", row["reply"]) or {}
    result = None
    if rid == "catalog":
        doc = catalog.parse(msg.get("Body") or "")
        if not doc["items"]:
            return fail(502, "winlink.reply_unreadable")
        catalog.save(doc, (requests.when(msg) or _now()).isoformat())
        result = {"items": len(doc["items"])}
    elif rid == "nearby":
        doc = map_data.parse(msg.get("Body") or "")
        if not doc["asker"]:
            return fail(502, "winlink.reply_unreadable")
        map_data.save_nearby(doc, (requests.when(msg) or _now()).isoformat())
        shown = map_data.nearby(_now())
        result = {"stations": len(doc["stations"]), "recent": len(shown["features"]) if shown else 0}
    elif _consumer(rid):
        try:
            result = features.entry(_consumer(rid))(msg.get("Body") or "")
        except ValueError:
            return fail(502, "winlink.reply_unreadable")
    requests.record_applied(rid, row["reply"], _now())
    return jsonify({"ok": True, "result": result})


@bp.get("/api/winlink/catalog")
def catalog_items():
    doc = catalog.load()
    return jsonify({"ok": True, "catalog": doc})


@bp.post("/api/winlink/catalog/request")
def catalog_request():
    """CHOOSE: the ticked IDs in one REQUEST; only IDs the catalog kept lists."""
    ids = (request.get_json(silent=True) or {}).get("ids")
    known = {i["id"] for i in (catalog.load() or {}).get("items", [])}
    if not isinstance(ids, list) or not ids or len(ids) > MAX_CHOSEN or any(i not in known for i in ids):
        return fail(400, "winlink.bad_items")
    return _queue(requests.INQUIRY, "REQUEST", requests.inquiry_body(ids)) or jsonify({"ok": True})


@bp.get("/api/winlink/map/gateways")
def map_gateways():
    """The RMS gateways for the traffic map, from Pat's list."""
    doc = map_data.gateways()
    return jsonify(doc) if doc else fail(404, "winlink.no_rmslist")


@bp.get("/api/winlink/map/nearby")
def map_nearby():
    """The applied NEARBY reply's recent users for the traffic map."""
    doc = map_data.nearby(_now())
    return jsonify(doc) if doc else fail(404, "winlink.no_nearby")
