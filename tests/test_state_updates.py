"""oasis-state says how many installed features have an update (state.updates),
and a change of the list is one line of history, not said again after a restart."""
from oasis.common import db
from oasis.state import jobs as state_jobs
from oasis.state import updates as state_updates
from oasis.state.core import State

ROW = {"feature": "winlink", "kind": "download", "name": "pat", "from": "1.0.0", "to": "1.0.1"}


def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    st.start()
    return conn, st


def test_the_count_is_retained_and_a_change_of_the_list_is_history(tmp_path, monkeypatch):
    conn, st = _state(tmp_path, monkeypatch)
    assert [e["topic"] for e in state_updates.events(st, [])] == ["state.updates"]        # nothing: said, no history
    got = state_updates.events(st, [ROW])
    assert [(e["topic"], e["retained"], e["logged"]) for e in got] == [
        ("state.updates", True, False), ("state.updates_changed", False, True)]
    assert got[0]["data"] == {"count": 1, "features": ["winlink"]} and got[1]["data"] == {"features": ["winlink"]}
    assert state_updates.events(st, [ROW]) == []
    again = State(conn)                                                                   # oasis-state restarted
    again.start()
    assert [e["topic"] for e in state_updates.events(again, [ROW])] == ["state.updates"]
    assert [e["topic"] for e in state_updates.events(again, [])] == ["state.updates", "state.updates_changed"]
    conn.close()


def test_a_look_is_asked_by_the_call_and_by_a_recorded_job(tmp_path, monkeypatch):
    conn, st = _state(tmp_path, monkeypatch)
    asked = []
    assert st.call("updates.look", {}, "oasis-web") == ({}, [])                           # nobody looking yet: no error
    st.look_updates = lambda: asked.append(1)
    st.call("updates.look", {}, "oasis-web")
    monkeypatch.setattr(state_jobs.features, "record_finished",
                        lambda conn, on_reboot=None, on_recorded=None: on_recorded(None) or False)
    state_jobs.record(st)                                                                 # the nightly check ended
    assert asked == [1, 1]
    conn.close()
