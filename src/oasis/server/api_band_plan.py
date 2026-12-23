"""The band plan RADIO's strip and the Lookup band-plan pages draw.

  GET /api/band-plan    the station's plan: its country pack's (common/band_plan.py)

Core, not the receiver's: the band-plan pages are a reference that works with
no receiver installed. A band plan is regulation, so the station's comes from
its country pack and nothing on the station loads another (decided 2026-10-02).
"""
from flask import Blueprint, jsonify

from oasis.common import band_plan as BP
from oasis.server.errors import fail

bp = Blueprint("band_plan", __name__)


@bp.get("/api/band-plan")
def plan():
    plan_id = BP.station_plan_id()
    if plan_id is None:
        return fail(404, "band_plan.none")
    doc = BP.load_plan(plan_id)
    if doc is None:
        return fail(404, "band_plan.unknown_plan", id=plan_id)
    return jsonify({"ok": True, "plan": doc})
