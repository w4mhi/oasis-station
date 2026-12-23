"""What the station says aloud, for Setup (Speech): every installed speaker's
announcements as the station says them, and the operator's changes.

  GET    /api/announcements                 {ok, rows: [{id, owner, on, say, fields, sample, <x>_s, text?,
                                            changed, shipped}]}
  PUT    /api/announcements/<owner>/<id>    change one: {<x>_s?, text?}
  DELETE /api/announcements/<owner>/<id>    back to what ships

A page uses a change from its next reload (/api/layout carries them).
"""
from flask import Blueprint, jsonify, request

from oasis.common import announcements, layout
from oasis.server.errors import fail

bp = Blueprint("announcements", __name__)


def _owners():
    return list(dict.fromkeys(s["plugin"] for s in layout.speakers()))


@bp.get("/api/announcements")
def rows():
    return jsonify({"ok": True, "rows": announcements.assembled(_owners(), shipped=True)})


def _write(owner, rid, change):
    if owner not in _owners():
        return fail(404, "announcement.unknown")
    try:
        row = announcements.save(owner, rid, change)
    except announcements.Invalid as exc:
        code = str(exc)
        if code == "id":
            return fail(404, "announcement.unknown")
        if code == "text":
            return fail(400, "announcement.text")
        if code == "text_fields":
            return fail(400, "announcement.text_fields")
        if code == "text_tags":
            return fail(400, "announcement.text_tags")
        return fail(400, "announcement.value", what=code)
    return jsonify({"ok": True, "row": dict(row, id=f"{owner}.{rid}", owner=owner)})


@bp.put("/api/announcements/<owner>/<rid>")
def change(owner, rid):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return fail(400, "bad_request")
    return _write(owner, rid, body)


@bp.delete("/api/announcements/<owner>/<rid>")
def reset(owner, rid):
    return _write(owner, rid, None)
