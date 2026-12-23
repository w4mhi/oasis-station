"""The DATA card's routes: the station's datasets and their age, and UPDATE.

  GET  /api/data            {ok, rows: [{key, name, kind, age_days | as_of, state?, error?, ...}], metered}
  POST /api/data/refresh    UPDATE: the pass now, a large one even on a metered link; {key?} one only;
                            {busy: true} when a pass is already running (it is not queued)
"""
import threading

from flask import Blueprint, jsonify, request

from oasis.common import datasets, texts
from oasis.server.api_setup import _tell

bp = Blueprint("data", __name__)
_running = threading.Lock()


@bp.get("/api/data")
def data_rows():
    metered = datasets.metered()
    rows = datasets.rows(is_metered=metered)
    for r in rows:
        r["name"] = texts.render(f"{r['feature']}.data.{r['id']}")
    return jsonify({"ok": True, "rows": rows, "metered": metered})


@bp.post("/api/data/refresh")
def data_refresh():
    key = (request.get_json(silent=True) or {}).get("key") or None
    with datasets.pass_lock() as free:
        busy = not free                                 # the timer's pass: this one would be skipped
    if busy or not _running.acquire(blocking=False):
        return jsonify({"ok": True, "busy": True})

    def work():
        try:
            datasets.run_pass(is_online=datasets.online(), is_metered=datasets.metered(), force=True, only=key,
                              log=lambda _line: None)
        finally:
            _running.release()
            _tell("data.changed")
    threading.Thread(target=work, name="data-refresh", daemon=True).start()
    return jsonify({"ok": True, "busy": False})
