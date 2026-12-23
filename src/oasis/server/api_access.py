"""Station access in oasis-web (server/access.py has the rules):

  GET  /api/access          {pin_set, master, here}: whether a PIN exists, whether
                            this browser holds a master session, whether it is the
                            station's own screen
  POST /api/access/unlock   {pin}: oasis-pin checks it; ok opens a master session
                            (a cookie); wrong, a wait, unset or an error say so
  POST /api/access/lock     ends this browser's session
  POST /api/access/request  {name}: this device asks to transmit; a 4-digit code to show
                            the master, the request's secret in a cookie
  GET  /api/access/requests          (master) the requests waiting and the approved devices
  POST /api/access/requests/<id>/approve|refuse   (master)
  DELETE /api/access/devices[/<id>]  (master) one device, or all (after a drill)

Each unlock, lock, wrong PIN, request, answer, deletion and refused transmit is
an event (SYSLOG)."""
import sqlite3

from flask import Blueprint, jsonify, request

from oasis.common import station_access, station_pin
from oasis.server import access
from oasis.server.errors import fail
from oasis.state import client

bp = Blueprint("access", __name__)


def _who():
    return {"address": request.remote_addr or "", "browser": (request.user_agent.string or "")[:120]}


def _event(topic, **data):
    try:
        client.call("access.event", {"topic": topic, "data": {**_who(), **data}})
    except (client.StateUnavailable, client.Refused):
        pass                                    # the history is best effort; the lock is not


def refused():
    """A transmit refused for want of an approved device (the gate in app.py)."""
    _event("access.refused", route=f"{request.method} {request.path}")


def _db():
    return station_access.connect()


@bp.get("/api/access")
def status():
    secret = request.cookies.get(access.DEVICE_COOKIE)
    device = mine = None
    if secret:
        try:
            conn = _db()
            try:
                dev = station_access.device(conn, secret)
                device = {"name": dev["name"]} if dev else None
                mine = None if dev else station_access.request_of(conn, secret)
            finally:
                conn.close()
        except sqlite3.Error:
            pass
    return jsonify({"ok": True, "pin_set": station_pin.is_set(),
                    "master": access.SESSIONS.valid(request.cookies.get(access.COOKIE), touch=False),
                    "here": access.loopback(request.remote_addr), "device": device, "request": mine})


@bp.post("/api/access/request")
def ask():
    name = station_access.clean_name((request.get_json(silent=True) or {}).get("name"))
    if not name:
        return fail(400, "access.no_name")
    conn = _db()
    try:
        secret = request.cookies.get(access.DEVICE_COOKIE)
        if station_access.device(conn, secret):
            return jsonify({"ok": True, "approved": True})
        got = station_access.ask(conn, name, request.remote_addr, request.user_agent.string, secret)
    finally:
        conn.close()
    if got is None:
        return fail(429, "access.too_many_requests")
    secret, code = got
    _event("access.device_requested", name=name)
    resp = jsonify({"ok": True, "code": code})
    resp.set_cookie(access.DEVICE_COOKIE, secret, max_age=access.DEVICE_MAX_S, httponly=True, samesite="Strict", path="/")
    return resp


@bp.get("/api/access/requests")
def requests_list():
    conn = _db()
    try:
        return jsonify({"ok": True, "requests": station_access.pending(conn), "devices": station_access.devices(conn)})
    finally:
        conn.close()


@bp.post("/api/access/requests/<int:rid>/<answer>")
def answer(rid, answer):
    if answer not in ("approve", "refuse"):
        return fail(404, "not_found")
    conn = _db()
    try:
        got = station_access.decide(conn, rid, answer == "approve")
    finally:
        conn.close()
    if got is None:
        return fail(404, "access.no_request")
    _event("access.device_approved" if answer == "approve" else "access.device_refused", name=got["name"])
    return jsonify({"ok": True, **got})


@bp.delete("/api/access/devices/<int:did>")
def delete_one(did):
    conn = _db()
    try:
        name = station_access.delete(conn, did)
    finally:
        conn.close()
    if name is None:
        return fail(404, "access.no_device")
    _event("access.device_deleted", name=name)
    return jsonify({"ok": True})


@bp.delete("/api/access/devices")
def delete_all():
    conn = _db()
    try:
        n = station_access.delete(conn)
    finally:
        conn.close()
    _event("access.devices_deleted", n=n)
    return jsonify({"ok": True, "deleted": n})


@bp.post("/api/access/unlock")
def unlock():
    pin = str((request.get_json(silent=True) or {}).get("pin") or "").strip()
    if not station_pin.is_set():
        return fail(409, "access.unset")
    if not station_pin.valid(pin):
        return fail(400, "access.bad_pin", min=station_pin.MIN_LEN, max=station_pin.MAX_LEN)
    word, wait = access.check_pin(pin)
    if word == "ok":
        token = access.SESSIONS.new()
        _event("access.unlocked")
        resp = jsonify({"ok": True, "master": True, "idle_s": access.IDLE_S})
        resp.set_cookie(access.COOKIE, token, max_age=access.MAX_S, httponly=True, samesite="Strict", path="/")
        return resp
    if word == "wrong":
        _event("access.pin_wrong", wait_s=wait)
        return fail(401, "access.wrong_pin") if not wait else fail(429, "access.wait", s=wait)
    if word == "wait":
        return fail(429, "access.wait", s=wait)
    if word == "unset":
        return fail(409, "access.unset")
    return fail(503, "access.check_failed")


@bp.post("/api/access/lock")
def lock():
    token = request.cookies.get(access.COOKIE)
    if token and access.SESSIONS.valid(token, touch=False):
        _event("access.locked")
    access.SESSIONS.end(token)
    resp = jsonify({"ok": True, "master": False})
    resp.delete_cookie(access.COOKIE, path="/")
    return resp
