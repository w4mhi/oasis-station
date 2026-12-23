"""oasis-state's hold for a feature's update (plugins.update): the root worker asks
for it when the job starts, the reconciler stops the feature's units, the job's
worker releases it when the job ends (plugins.update off)."""
import pytest

from oasis.common import db
from oasis.state import core
from oasis.state.core import State


@pytest.fixture
def st(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    s = State(conn)
    s.start()
    yield s
    conn.close()


def test_the_call_sets_and_clears_the_hold_and_stamps_the_job_busy_now(st):
    st.call("plugins.busy", {"feature": "adsb"}, "oasis-web")
    st.busy["adsb"] -= 800                                          # queued long ago (the last of an UPDATE ALL)
    out, events = st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")
    assert out == {"feature": "adsb", "down": False} and st.updating_now("adsb")
    assert st.busy["adsb"] >= st.updating["adsb"]                   # busy from the job's start
    assert "hardware.services" in [e["topic"] for e in events]      # wakes the reconciler
    out, _ = st.call("plugins.update", {"feature": "adsb", "on": False}, "oasis-worker")
    assert out == {"feature": "adsb", "down": False} and not st.updating_now("adsb")


def test_down_only_once_the_reconciler_looked_since_the_hold_began(st):
    st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")
    since = st.updating["adsb"]
    assert st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")[0]["down"] is False
    st.update_looked("adsb", since, False)
    assert st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")[0]["down"] is False
    st.update_looked("adsb", since, True)
    assert st.updating["adsb"] == since                             # polling keeps the hold's start
    assert st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")[0]["down"] is True
    st.call("plugins.update", {"feature": "adsb", "on": False}, "oasis-worker")
    st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")
    st.update_looked("adsb", since, True)                           # a look from the hold before
    assert st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")[0]["down"] is False


def test_a_hold_left_by_a_dead_worker_lapses(st):
    st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")
    st.updating["adsb"] -= 600 + 1200 + 1800                        # apt's two steps and the installer's own work
    assert st.updating_now("adsb") and core.UPDATE_HOLD_S == 10800  # a live worker's hold never lapses
    st.updating["adsb"] -= core.UPDATE_HOLD_S + 1
    assert not st.updating_now("adsb")
    out, _ = st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")    # a new hold, a new start
    assert st.updating_now("adsb") and out["down"] is False


def test_a_jobs_record_ends_only_the_job_hold(st):
    # The record may be an earlier job's of the same feature (a refresh queued before the update).
    st.call("plugins.update", {"feature": "adsb", "on": True}, "oasis-worker")
    st.call("plugins.done", {"feature": "adsb"}, "oasis-state")
    assert st.updating_now("adsb") and "adsb" not in st.busy and "adsb" in st.fresh
