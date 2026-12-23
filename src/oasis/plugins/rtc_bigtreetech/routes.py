"""The rtc_bigtreetech plugin's route in oasis-web: the panel's clock, read only.

  GET /api/rtc_bigtreetech/status   {present, name, valid, rtc, offset_s}
"""
from flask import Blueprint, jsonify

from oasis.plugins.rtc_bigtreetech import clock

bp = Blueprint("rtc_bigtreetech", __name__)


@bp.get("/api/rtc_bigtreetech/status")
def status():
    return jsonify({"ok": True, **clock.read()})
