"""The L76X's setting in Setup: whether its 1PPS is wired to GPIO 4. Saving
it queues a refresh of the plugin's root-owned files (the config.txt block),
which a reboot takes into effect: Setup's REBOOT lights once it has run."""
import getpass

from flask import Blueprint, jsonify, request

from oasis.common import jobs
from oasis.plugins.l76x import detect, settings
from oasis.server.errors import fail

bp = Blueprint("l76x", __name__)


@bp.get("/api/l76x/settings")
def read():
    return jsonify({"ok": True, "settings": settings.load(), "tty": detect.node()})


@bp.put("/api/l76x/settings")
def save():
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("pps"), bool):
        return fail(400, "l76x.pps_not_bool")
    before = settings.load()["pps"]
    now = settings.save(data["pps"])
    job = None
    if now["pps"] != before:
        job = jobs.submit("refresh_feature", {"feature": "l76x", "user": getpass.getuser()})
    return jsonify({"ok": True, "settings": now, "job": job})
