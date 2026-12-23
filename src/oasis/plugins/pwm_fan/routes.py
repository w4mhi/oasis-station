"""PWM Cooling in Setup: where the fan is and its preset. A change queues a
refresh of the config.txt block, which a reboot takes in (Setup's REBOOT
lights once it has run). A pin another installed feature holds is refused."""
import getpass

from flask import Blueprint, jsonify, request

from oasis.common import db, fan_curve, features, jobs, paths
from oasis.plugins.pwm_fan import settings
from oasis.server.errors import fail

bp = Blueprint("pwm_fan", __name__)
ERRORS = {"where": "pwm_fan.error.where", "preset": "pwm_fan.error.preset", "settings": "pwm_fan.error.settings"}


def _held():
    conn = db.connect(paths.data_dir() / "state.db")
    try:
        ids = features.installed(conn) - {"pwm_fan"}
    finally:
        conn.close()
    return features.gpio_held(sorted(ids))


@bp.get("/api/pwm_fan/settings")
def read():
    held = _held()
    return jsonify({"ok": True, "settings": settings.load(), "pi5": settings.pi5(),
                    "presets": {k: [list(s) for s in v] for k, v in fan_curve.PRESETS.items()},
                    "pins": [{"pin": p, "hardware": p in fan_curve.HARDWARE_PWM, "held_by": held.get(p, [])}
                             for p in settings.PINS]})


@bp.put("/api/pwm_fan/settings")
def save():
    data = request.get_json(silent=True) or {}
    pin = data.get("where")
    if isinstance(pin, int) and not isinstance(pin, bool) and _held().get(pin):
        return fail(400, "pwm_fan.pin_held", pin=pin, by=", ".join(_held()[pin]))
    before = settings.load()
    try:
        doc = settings.save(data)
    except ValueError as exc:
        return fail(400, "pwm_fan.bad_setting", field_text=ERRORS.get(str(exc), ERRORS["settings"]))
    job = None
    if doc != before and doc["where"] is not None:
        job = jobs.submit("refresh_feature", {"feature": "pwm_fan", "user": getpass.getuser()})
    return jsonify({"ok": True, "settings": doc, "job": job})
