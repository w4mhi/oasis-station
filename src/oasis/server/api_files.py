"""The operator's files: browsing named roots, and the form store."""
from flask import Blueprint, jsonify, request, send_file

from oasis.common import paths, userfiles
from oasis.server.errors import fail, refused

bp = Blueprint("files", __name__)
FILE_LIMIT = 500


@bp.get("/api/files/browse")
def browse():
    root, rel = request.args.get("root", ""), request.args.get("path", "")
    try:
        entries = userfiles.listing(root, rel)
    except userfiles.Refused as exc:
        return refused(exc)
    except FileNotFoundError:
        return fail(404, "files.not_a_folder")
    return jsonify({"ok": True, "root": root, "path": rel.strip("/"), "entries": entries})


@bp.get("/api/files/get")
def get_file():
    try:
        path = userfiles.resolve(request.args.get("root", ""), request.args.get("path", ""))
    except userfiles.Refused as exc:
        return refused(exc)
    if not path.is_file():
        return fail(404, "not_found")
    return send_file(path, as_attachment=request.args.get("download") == "1")


@bp.post("/api/forms/save")
def save_form():
    data = request.get_json(silent=True) or {}
    try:
        saved = userfiles.save_form(data.get("kind"), data.get("filename"), data.get("content", ""))
    except userfiles.Refused as exc:
        return refused(exc)
    except OSError as exc:
        return fail(500, "files.write_failed", detail=exc)
    return jsonify({"ok": True, "saved": saved})


@bp.get("/api/forms/list")
def list_forms():
    try:
        files = userfiles.list_forms(request.args.get("kind"), request.args.get("ext"))
    except userfiles.Refused as exc:
        return refused(exc)
    shown = files[:FILE_LIMIT]
    return jsonify({"ok": True, "files": shown, "total": len(files),
                    "truncated": len(files) > len(shown)})


@bp.get("/api/forms/file")
def form_file():
    try:
        path = userfiles.form_path(request.args.get("kind"), request.args.get("name"))
    except userfiles.Refused as exc:
        return refused(exc)
    except FileNotFoundError:
        return fail(404, "not_found")
    return send_file(path, mimetype="text/plain" if path.suffix == ".csv" else "application/json")


@bp.get("/api/radio-cards/csv")
def radio_cards_csv():
    """The radio cards: the operator's own copy when there is one, otherwise the
    one shipped with oasis. An upgrade replaces the shipped copy and never the
    operator's."""
    user_copy = userfiles.root_dir("radio-cards") / "radio-cards.csv"
    path = user_copy if user_copy.is_file() else paths.web_root() / "static" / "radio-cards" / "radio-cards.csv"
    return send_file(path, mimetype="text/csv")
