"""The RT-950's one control in OASIS: RETUNE, after its frequency was changed on
the radio itself (its checklist in STATION). It keys nothing."""
from flask import Blueprint, jsonify

from oasis.plugins.ax25 import rig
from oasis.server.errors import fail

bp = Blueprint("ax25", __name__)


@bp.post("/api/ax25/radio/retune")
def retune():
    if rig.ask("\\oasis_retune") != "RPRT 0":
        return fail(409, "ax25.no_radio")
    return jsonify({"ok": True})
