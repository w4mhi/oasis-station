"""SURVEY's routes in oasis-web (operator domain): the record and its changes.

  GET  /api/survey?since=<seq>   {survey: {id, created}, events: [...], seq, now}: the current
                                 survey's events after seq (all with no since); now, the station's
                                 time, which the page's clocks follow
  POST /api/survey/event         {kind, ...}: one press, checked and appended (store.clean)
  POST /api/survey/new           a new, empty survey; the old one stays in survey.db
  GET  /api/survey/templates     the saved setups: [{file, name, saved, objectives, teams}]
  POST /api/survey/templates     {name, objectives, teams: [{name, plan}], plan}: kept by name
  POST /api/survey/templates/load {file}: a new survey made of that setup

Every change is published as survey.changed {survey, seq} (retained): every open SURVEY page,
the EOC's screen too, fetches what is new at once. Nothing polls.
"""
import time

from flask import Blueprint, jsonify, request

from oasis.plugins.survey import store
from oasis.server.errors import fail, refused
from oasis.state import client

bp = Blueprint("survey", __name__)


def _changed(survey, seq):
    client.publish("survey.changed", {"survey": survey, "seq": seq})


@bp.get("/api/survey")
def survey_get():
    try:
        since = int(request.args.get("since", 0))
    except ValueError:
        since = 0
    conn = store.connect()
    try:
        cur = store.current(conn)
        return jsonify({"ok": True, "survey": cur, "events": store.events(conn, cur["id"], since),
                        "seq": store.last_seq(conn, cur["id"]), "now": time.time()})
    finally:
        conn.close()


@bp.post("/api/survey/event")
def survey_event():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return fail(400, "survey.bad_kind")
    conn = store.connect()
    try:
        cur = store.current(conn)
        try:
            event = store.append(conn, cur["id"], body)
        except store.Refused as exc:
            return refused(exc, 409)
    finally:
        conn.close()
    _changed(cur["id"], event["seq"])
    return jsonify({"ok": True, "survey": cur, "event": event})


@bp.get("/api/survey/templates")
def templates_get():
    return jsonify({"ok": True, "templates": store.list_templates()})


@bp.post("/api/survey/templates")
def templates_save():
    body = request.get_json(silent=True)
    try:
        saved = store.save_template(body if isinstance(body, dict) else {})
    except store.Refused as exc:
        return refused(exc)
    return jsonify({"ok": True, "template": saved})


@bp.post("/api/survey/templates/load")
def templates_load():
    body = request.get_json(silent=True) or {}
    conn = store.connect()
    try:
        try:
            cur = store.load_template(conn, body.get("file", ""))
        except store.Refused as exc:
            return refused(exc, 404 if exc.code == "survey.no_template" else 400)
        seq = store.last_seq(conn, cur["id"])
    finally:
        conn.close()
    _changed(cur["id"], seq)
    return jsonify({"ok": True, "survey": cur})


@bp.post("/api/survey/new")
def survey_new():
    conn = store.connect()
    try:
        cur = store.new_survey(conn)
    finally:
        conn.close()
    _changed(cur["id"], 0)
    return jsonify({"ok": True, "survey": cur})
