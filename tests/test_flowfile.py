"""A daemon's sample count in /run, read by its provider in oasis-detect:
fresh, stale (a hung daemon), zero, idle and missing."""
import json

from oasis.common import flowfile


def test_the_writer_counts_samples_a_second_and_says_idle(tmp_path):
    path = tmp_path / "flow.json"
    total = {"n": 0}
    w = flowfile.Writer(path, lambda: total["n"], device="00000001", nominal=1_200_000, clock=lambda: clock["t"])
    clock = {"t": 100.0}
    w.tick()                                            # the first look has no rate yet
    assert json.loads(path.read_text())["samples_per_s"] is None
    total["n"], clock["t"] = 2_400_000, 102.0
    w.tick()
    doc = json.loads(path.read_text())
    assert (doc["at"], doc["samples_per_s"], doc["device"], doc["nominal"]) == (102.0, 1_200_000, "00000001", 1_200_000)
    total["n"] = None                                   # idle: nothing is asked of the radio
    clock["t"] = 104.0
    w.tick()
    assert json.loads(path.read_text())["idle"] is True


def test_a_writer_with_no_room_in_run_never_raises(tmp_path):
    flowfile.Writer(tmp_path / "missing" / "flow.json", lambda: 0, clock=lambda: 1.0).tick()


def test_measure_fresh_stale_zero_idle_missing(tmp_path):
    path = tmp_path / "flow.json"
    assert flowfile.measure(path, now=10)["flowing"] is None                      # not running
    path.write_text(json.dumps({"at": 100, "samples_per_s": 1_200_000, "nominal": 1_200_000, "device": "d"}))
    on = flowfile.measure(path, now=105)
    assert (on["flowing"], on["device"], on["level"]) == (True, "d", 1.0)
    assert on["reading"] == {"key": "flow.msps", "vars": {"msps": 1.2}}
    assert flowfile.measure(path, now=100 + flowfile.STALE_S + 1)["flowing"] is False   # hung
    path.write_text(json.dumps({"at": 100, "samples_per_s": 0, "nominal": 1_200_000}))
    assert flowfile.measure(path, now=101)["flowing"] is False
    path.write_text(json.dumps({"at": 100, "idle": True}))
    assert flowfile.measure(path, now=101)["flowing"] is None                      # idle is nobody's silence
    path.write_text(json.dumps({"at": 100, "samples_per_s": None}))
    assert flowfile.measure(path, now=101)["flowing"] is None                      # no rate yet


def test_the_provider_publishes_on_change_and_on_a_heartbeat(tmp_path):
    sent = []
    p = flowfile.Provider("receiver.flow", tmp_path / "flow.json", lambda topic, data: sent.append((topic, data)),
                          start=False)
    p.tick(now=0)
    p.tick(now=1)
    assert len(sent) == 1 and sent[0][0] == "receiver.flow"
    p.tick(now=flowfile.HEARTBEAT_S + 1)
    assert len(sent) == 2
