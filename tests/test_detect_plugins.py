"""How a plugin reaches oasis-detect: oasis-web records the install, oasis-state
publishes state.plugins, oasis-detect loads what is installed and exits when the
set changes (systemd starts it again with the new set)."""
import json

import pytest

from oasis.common import db, features, jobs
from oasis.hardware import plugins
from oasis.state.client import Refused
from oasis.state.core import State


class FakeWatcher:
    started = []

    def __init__(self, kinds):
        self.kinds = kinds

    def wanted(self):
        return True

    def start(self):
        FakeWatcher.started.append(self)
        return self

    def nudge(self, mac=None):
        pass


class FakeHandler:
    def __init__(self, kinds, publish, watcher):
        self.watcher, self.republished = watcher, 0

    def handle(self, call, args, source):
        return {"call": call}

    def republish(self):
        self.republished += 1


class FakePublisher:
    def __init__(self):
        self.provided = []

    def send(self, topic, data, level=None):
        return True

    def provide(self, calls):
        self.provided += calls


MANIFESTS = {
    "radio": {"id": "radio", "detect": {"net": "x:Watcher"}},
    "bt": {"id": "bt", "detect": {"bt": "x:Watcher"}, "provides": {"handler": "x:Handler", "calls": ["bt.pair"]}},
    "broken": {"id": "broken", "detect": {"z": "x:Broken"}},
}


def _entry(ref):
    if ref == "x:Broken":
        raise ImportError("no module named x")
    return {"x:Watcher": FakeWatcher, "x:Handler": FakeHandler}[ref]


def loader(sources, pub=None):
    FakeWatcher.started = []
    return plugins.Plugins({}, sources, pub, entry=_entry, manifests=lambda: MANIFESTS)


def test_only_installed_plugins_load_and_a_broken_one_is_skipped(capsys):
    sources = []
    p = loader(sources, FakePublisher())
    p.on_event({"topic": "state.plugins", "data": {"installed": ["bt", "broken", "ap_fallback"]}})
    assert p.loaded == {"bt", "broken"}
    assert len(sources) == 1                              # radio is not installed
    assert "plugin broken not loaded" in capsys.readouterr().err
    assert p.publisher.provided == ["bt.pair"] and p.handle("bt.pair", {}, "web") == {"call": "bt.pair"}
    assert p.handlers[0].watcher is sources[0] and p.handlers[0].republished == 1
    with pytest.raises(Refused):
        p.handle("radio.tune", {}, "web")


def test_the_same_set_again_changes_nothing_and_another_set_exits():
    p = loader([])
    p.on_event({"topic": "state.plugins", "data": {"installed": ["radio"]}})
    p.on_event({"topic": "state.plugins", "data": {"installed": ["radio", "ap_fallback"]}})   # not a detector
    p.on_event({"topic": "hardware.devices", "data": []})
    with pytest.raises(SystemExit):
        p.on_event({"topic": "state.plugins", "data": {"installed": ["radio", "bt"]}})


def test_the_shipped_detection_plugins():
    found = features.detection_plugins()
    assert set(found) == {"pluto", "bluetooth", "gps", "adsb", "aprs", "winlink", "rmsgw", "l76x", "cat",
                          "receiver", "satellites"}  # adsb, aprs, cat, receiver, satellites: flows; winlink: its link; rmsgw: its sessions; l76x: gpsd
    for m in found.values():
        for ref in list(m.get("detect", {}).values()) + [m.get("provides", {}).get("handler")]:
            if ref:
                assert features.entry(ref)                  # every reference imports


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    jobs.queue_dir().mkdir()
    return tmp_path


def _result(job_id, job_type, feature, ok=True):
    (jobs.queue_dir() / f"{job_id}{jobs.RESULT_SUFFIX}").write_text(json.dumps(
        {"ok": ok, "steps": [], "job": {"type": job_type, "payload": {"feature": feature}}}))


def test_finished_jobs_are_recorded_in_the_order_they_ran(station):
    conn = db.connect()
    _result("20261001T100000-aaaa", "install_feature", "bluetooth")
    _result("20261001T100100-bbbb", "remove_feature", "bluetooth")
    _result("20261001T100200-cccc", "install_feature", "pluto")
    _result("20261001T100300-dddd", "install_feature", "bluetooth", ok=False)
    assert features.record_finished(conn) is True
    assert features.installed(conn) == {"pluto"}
    assert json.loads((jobs.queue_dir() / jobs.RECORDED).read_text()) == {"through": "20261001T100300-dddd"}
    assert features.record_finished(conn) is False            # nothing new
    db.record_removed(conn, "pluto")                          # a later change by hand is not undone
    assert features.record_finished(conn) is False and features.installed(conn) == set()
    _result("20261001T100400-eeee", "install_feature", "bluetooth")
    assert features.record_finished(conn) is True and features.installed(conn) == {"bluetooth"}
    conn.close()


def test_state_publishes_the_installed_plugins_and_reloads_on_call(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    first = {e["topic"]: e for e in st.start()}
    assert first["state.plugins"]["data"] == {"installed": []}
    db.record_installed(conn, "bluetooth", "2.16.0")
    result, events = st.call("plugins.reload", {}, "oasis-web")
    assert result == {"installed": ["bluetooth"]} and events[0]["topic"] == "state.plugins"
    assert st.retained["state.plugins"]["data"] == {"installed": ["bluetooth"]}
    conn.close()


def test_a_plugins_topics_and_calls_start_with_its_id():
    # SYSLOG names a plugin's family pill by the topic's first part.
    for pid, m in features.manifests().items():
        provides = m.get("provides", {})
        for name in [n for key in ("calls", "activity", "retained", "logged") for n in provides.get(key, [])]:
            assert name.startswith(f"{pid}."), (pid, name)


def test_an_envelope_says_whether_it_is_history(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    logged = {e["topic"]: e["logged"] for e in st.start()}
    assert logged == {"hardware.devices": False, "hardware.services": False, "state.clients": False, "state.plugins": False}
    out = st.relay("bluetooth.paired", {"mac": "x", "syslog": "bluetooth.syslog.paired"}, "oasis-detect")
    assert out[0]["logged"] is True
    assert st.relay("bluetooth.bonds", [], "oasis-detect")[0]["logged"] is False
    conn.close()


def test_an_envelope_says_whether_it_is_retained(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    assert all(e["retained"] for e in st.start())
    assert st.relay("bluetooth.paired", {"mac": "x"}, "oasis-detect")[0]["retained"] is False
    conn.close()


def test_a_provider_repeating_its_last_logged_value_is_dropped(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    first = st.relay("gps.fix_changed", {"value": "none", "syslog": "gps.syslog.no_fix"}, "oasis-detect", "warning")
    again = st.relay("gps.fix_changed", {"value": "none", "syslog": "gps.syslog.no_fix"}, "oasis-detect", "warning")
    changed = st.relay("gps.fix_changed", {"value": "3d", "syslog": "gps.syslog.fix_3d"}, "oasis-detect")
    assert len(first) == 1 and again == [] and len(changed) == 1
    assert st.relay("gps.fix", {"value": "x"}, "oasis-detect") != []            # retained: not history
    conn.close()
