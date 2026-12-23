"""The battery in Setup (settings.py, reader.py).

  GET  /api/victron/settings   the settings, never the key: {sensor, key_set, chemistry, low, critical, floor, ...}
  PUT  /api/victron/settings   store them; an empty key keeps the stored one
  POST /api/victron/discover   the Victron devices heard in DISCOVER_S seconds
  POST /api/victron/test       the configured sensor read once: {result: ok | wrong_key | not_heard | ...}

DISCOVER and TEST run the reader once on the system Python (Bluetooth needs
python3-bleak, which the web server's venv has not), a request of a few
seconds on a press."""
from flask import Blueprint, jsonify, request

from oasis.plugins.victron import reader, settings
from oasis.server.errors import fail

bp = Blueprint("victron", __name__)
DISCOVER_S = 8
TEST_S = 10
FIELDS = {"sensor": "victron.field.sensor", "key": "victron.field.key", "chemistry": "victron.field.chemistry",
          "volts": "victron.field.volts", "order": "victron.field.order"}


@bp.get("/api/victron/settings")
def read():
    return jsonify({"ok": True, **settings.view()})


@bp.put("/api/victron/settings")
def save():
    try:
        doc = settings.save(request.get_json(silent=True) or {})
    except ValueError as exc:
        return fail(400, "victron.bad_setting", field_text=FIELDS.get(str(exc), FIELDS["volts"]))
    return jsonify({"ok": True, **doc})


@bp.post("/api/victron/discover")
def discover():
    out = reader.run_once("--discover", str(DISCOVER_S), timeout=DISCOVER_S + 20)
    if "error" in out:
        return fail(503, "victron.no_bluetooth", detail=out.get("detail", ""))
    return jsonify({"ok": True, "devices": out.get("devices", [])})


@bp.post("/api/victron/test")
def test():
    out = reader.run_once("--test", str(TEST_S), timeout=TEST_S + 20)
    if "error" in out:
        return fail(503, "victron.no_bluetooth", detail=out.get("detail", ""))
    return jsonify({"ok": True, **out})
