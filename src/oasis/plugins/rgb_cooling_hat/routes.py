"""The RGB Cooling HAT's settings in Setup: the fan's on and off temperatures
and what the LEDs show. The daemon reads the file again when it changes: no
restart."""
from flask import Blueprint, jsonify, request

from oasis.plugins.rgb_cooling_hat import settings
from oasis.server.errors import fail

bp = Blueprint("rgb_cooling_hat", __name__)
ERRORS = {"fan_on": "rgb_cooling_hat.error.fan_on", "fan_off": "rgb_cooling_hat.error.fan_off",
          "leds": "rgb_cooling_hat.error.leds", "settings": "rgb_cooling_hat.error.settings"}


@bp.get("/api/rgb_cooling_hat/settings")
def read():
    return jsonify({"ok": True, "settings": settings.load(), "leds": list(settings.LEDS),
                    "limits": list(settings.LIMITS)})


@bp.put("/api/rgb_cooling_hat/settings")
def save():
    try:
        doc = settings.save(request.get_json(silent=True) or {})
    except ValueError as exc:
        return fail(400, "rgb_cooling_hat.bad_setting", field_text=ERRORS.get(str(exc), ERRORS["settings"]))
    return jsonify({"ok": True, "settings": doc})
