"""The EP-0152's settings in Setup. The LEDs' mode the daemon picks up by
itself; a change of the fan's preset queues a refresh of the config.txt
block, which a reboot takes in (Setup's REBOOT lights once it has run)."""
import getpass

from flask import Blueprint, jsonify, request

from oasis.common import fan_curve, jobs
from oasis.plugins.ep0152 import settings
from oasis.server.errors import fail

bp = Blueprint("ep0152", __name__)
ERRORS = {"preset": "ep0152.error.preset", "leds": "ep0152.error.leds", "settings": "ep0152.error.settings"}


@bp.get("/api/ep0152/settings")
def read():
    return jsonify({"ok": True, "settings": settings.load(), "leds": list(settings.LEDS),
                    "presets": {k: [list(s) for s in v] for k, v in fan_curve.PRESETS.items()}})


@bp.put("/api/ep0152/settings")
def save():
    before = settings.load()
    try:
        doc = settings.save(request.get_json(silent=True) or {})
    except ValueError as exc:
        return fail(400, "ep0152.bad_setting", field_text=ERRORS.get(str(exc), ERRORS["settings"]))
    job = None
    if doc["preset"] != before["preset"]:
        job = jobs.submit("refresh_feature", {"feature": "ep0152", "user": getpass.getuser()})
    return jsonify({"ok": True, "settings": doc, "job": job})
