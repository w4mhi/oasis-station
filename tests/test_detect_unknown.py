"""A device nobody has looked for yet is unknown, never absent: the Pluto read
absent at every oasis-detect or oasis-state start, until its first probe
answered a second later, and the reconciler stopped RADIO for it (.46,
2026-10-02)."""
from oasis.common import db, devices
from oasis.hardware import watch
from oasis.plugins.bluetooth import detect as bt
from oasis.plugins.pluto import detect as pluto
from oasis.state.core import State


class Source:
    method = "network"

    def __init__(self):
        self.seen, self.unknown = [], {"pluto"}

    def sightings(self):
        return self.seen

    def unknown_kinds(self):
        return set(self.unknown)


def test_the_snapshot_names_what_is_not_looked_for_yet_and_settles_it_later(monkeypatch):
    monkeypatch.setattr(watch, "scan_once", lambda sys_root, extra: watch.match.match([], [], extra=extra))
    tracker, src = watch.Tracker(), Source()
    (snap,) = watch.step(tracker, "/sys", [src])
    assert snap["event"] == "snapshot" and snap["unknown"] == ["pluto"]
    src.unknown = set()                                       # the probe answered: not there
    assert watch.step(tracker, "/sys", [src]) == [{"event": "settled", "kinds": ["pluto"]}]
    assert watch.step(tracker, "/sys", [src]) == []           # once


def test_oasis_state_leaves_an_unlooked_kind_as_it_was(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    st.start()
    p = devices.seen(conn, "pluto")
    st.detect({"event": "snapshot", "present": [], "unknown": ["pluto"]})
    assert st.presence.get(p) is None                         # unknown: the reconciler waits, stops nothing
    st.detect({"event": "present", "kind": "pluto", "identity": None, "info": {}})
    assert st.presence[p] is True
    st.detect({"event": "snapshot", "present": [], "unknown": ["pluto"]})   # a detector restart
    assert st.presence[p] is True                             # still running RADIO
    st.presence[p] = None
    st.detect({"event": "settled", "kinds": ["pluto"]})
    assert st.presence[p] is False
    conn.close()


def test_the_pluto_watcher_is_unknown_until_it_answers_yes_or_no():
    kinds = {"pluto": {"detect": {"network": {"host": "pluto.local", "port": 30431}}}}
    answers = iter([(None, {}), (False, {})])
    w = pluto.Watcher(kinds, probe_fn=lambda host, port: next(answers))
    assert w.unknown_kinds() == {"pluto"}
    w.probe_all()                                             # no answer in time: still unknown
    assert w.unknown_kinds() == {"pluto"}
    w.probe_all()                                             # refused: known, absent
    assert w.unknown_kinds() == set()


def test_bluetooth_is_unknown_until_its_first_full_look_and_says_so_when_done():
    kinds = {"bt-kiss": {"detect": {"bluetooth": {}}}}
    w = bt.Watcher(kinds, run=lambda argv, **k: "")
    w._paired = lambda now: []                                # nothing paired
    assert w.unknown_kinds() == {"bt-kiss"}
    w.probe_all()
    assert w.unknown_kinds() == set()
    import os
    assert os.read(w.rfd, 16) == b"!"                         # the detector is woken to settle it
