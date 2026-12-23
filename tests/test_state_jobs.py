"""oasis-state records the root worker's finished jobs as they land, so a
refresh nobody watched still reaches the ledger and the reconciler."""
import json

from oasis import __version__
from oasis.common import db, jobs
from oasis.state import jobs as state_jobs
from oasis.state.core import State


def _finished(q, job_id, job_type, feature, ok=True):
    q.mkdir(parents=True, exist_ok=True)
    (q / f"{job_id}{jobs.RESULT_SUFFIX}").write_text(json.dumps(
        {"ok": ok, "steps": [], "job": {"type": job_type, "payload": {"feature": feature, "user": "oasis"}}}))


def test_finished_jobs_are_recorded_with_their_events_once(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    st.start()
    db.record_installed(conn, "aprs", "2.40.0")
    q = jobs.queue_dir()
    _finished(q, "20261002T220000-aaaa", "install_feature", "adsb")
    _finished(q, "20261002T220001-bbbb", "refresh_feature", "aprs")
    st.busy["adsb"] = 1.0
    topics = [e["topic"] for e in state_jobs.record(st)]
    ledger = db.installed_components(conn)
    assert ledger["adsb"] == __version__ and ledger["aprs"] == __version__
    assert "state.plugins" in topics                         # the installed set changed
    assert "adsb" not in st.busy and {"adsb", "aprs"} <= st.fresh   # their services start afresh
    assert state_jobs.record(st) == []                       # once
    conn.close()


def test_the_watch_exists_before_the_first_look(tmp_path, monkeypatch):
    # The audit, 2026-10-08 (finding 3): a result landing between the first look
    # and the watch waited for the next result. The watch comes first now.
    import asyncio
    import os
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    order = []
    r, w = os.pipe()

    def fake_watch(directory):
        order.append("watch")
        return r
    monkeypatch.setattr(state_jobs, "_inotify", fake_watch)
    monkeypatch.setattr(state_jobs, "record", lambda st: order.append("look") or [])

    async def go():
        task = asyncio.create_task(state_jobs.watch(object(), lambda events: None))
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())
    os.close(w)
    assert order == ["watch", "look"]
