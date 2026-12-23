"""The station's datasets and their refresh (common/datasets.py): the rules,
the backoff, the pass against fakes, and every feature's declarations."""
import pytest

from oasis.common import datasets as D
from oasis.common import features

DAY = 86400.0
NOW = 1_800_000_000.0


def test_every_declared_dataset_is_sound():
    seen = set()
    for fid, m in features.nodes().items():                     # options too (receiver.dmr)
        for e in m.get("data", []):
            assert D.check(e) == [], (fid, e)
            key = f"{fid}.{e['id']}"
            assert key not in seen
            seen.add(key)
            D._resolve(e["status"])
            if e["kind"] == "auto" and e["refresh"] != "job":
                D._resolve(e["refresh"])
    assert {"satellites.roster", "us.fcc", "us.repeaterbook", "us.band_plan", "ro.band_plan", "winlink.rmslist",
            "receiver.dmr.dmr_ids"} <= seen


def test_the_rules():
    assert D.age_days(None, NOW) is None
    assert D.age_days(NOW + 100, NOW) == 0.0                     # a clock set back is never negative age
    assert D.verdict(1.0, 3, "small", True) == D.FRESH
    assert D.verdict(4.0, 3, "small", True) == D.STALE
    assert D.verdict(None, 3, "small", False) == D.MISSING
    assert D.verdict(20.0, 14, "large", True) == D.DEFERRED       # a hotspot: never 160 MB by surprise
    assert D.verdict(20.0, 14, "large", None) == D.DEFERRED       # cannot tell: the same
    assert D.verdict(20.0, 14, "large", False) == D.STALE


def test_a_failure_waits_longer_each_time_and_at_most_a_day():
    assert [D.backoff_s(n) for n in (0, 1, 2, 3, 10)] == [0, 1800, 3600, 7200, 86400]
    assert D.waiting({"failures": 1, "last_attempt": NOW - 600}, NOW)
    assert not D.waiting({"failures": 1, "last_attempt": NOW - 2000}, NOW)
    assert not D.waiting({}, NOW)


class World:
    """Datasets with ages, a job queue and a function refresh."""

    def __init__(self):
        self.ages = {"sat.roster": 4 * DAY, "us.fcc": 20 * DAY, "wl.rms": 40 * DAY}
        self.jobs, self.results, self.fn_ok, self.fn_calls = [], {}, True, 0

    def status(self, key):
        return lambda: {"present": True, "updated_at": NOW - self.ages[key]}

    def entries(self):
        return [
            {"feature": "sat", "id": "roster", "key": "sat.roster", "kind": "auto", "max_age_days": 3, "size": "small",
             "status": "x:x", "refresh": "job"},
            {"feature": "us", "id": "fcc", "key": "us.fcc", "kind": "auto", "max_age_days": 14, "size": "large",
             "status": "x:x", "refresh": "job"},
            {"feature": "wl", "id": "rms", "key": "wl.rms", "kind": "auto", "max_age_days": 30, "size": "small",
             "status": "x:x", "refresh": "x:fn"},
            {"feature": "us", "id": "rb", "key": "us.rb", "kind": "user", "status": "x:x"},
        ]

    def submit(self, kind, payload):
        self.jobs.append(payload["feature"])
        return f"j{len(self.jobs)}"

    def job_status(self, jid):
        return self.results.get(jid, {"state": "queued"})

    def refresh(self):
        self.fn_calls += 1
        if self.fn_ok:
            self.ages["wl.rms"] = 0.0                    # a new list: its age is its time
        return self.fn_ok


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    w = World()

    def resolve(spec):
        if spec == "x:fn":
            return w.refresh
        raise AssertionError(spec)
    monkeypatch.setattr(D, "_resolve", resolve)
    monkeypatch.setattr(D, "status_of", lambda e: {"present": True, "updated_at": NOW - w.ages[e["key"]]}
                        if e["key"] in w.ages else {"present": True, "updated_at": NOW - DAY})
    return w


def run(w, **kw):
    kw.setdefault("is_online", True)
    kw.setdefault("is_metered", False)
    kw.setdefault("pending", lambda kind: [])
    return D.run_pass(NOW, entries=w.entries(), submit=w.submit, job_status=w.job_status, user="op",
                      log=lambda _l: None, **kw)


def test_online_and_unmetered_everything_old_is_refreshed(world):
    out = run(world)
    assert world.jobs == ["sat", "us"] and world.fn_calls == 1
    assert [a["key"] for a in out] == ["sat.roster", "us.fcc", "wl.rms"]
    again = run(world)                                   # the jobs are still queued: not twice
    assert world.jobs == ["sat", "us"] and [a["key"] for a in again] == []


def test_metered_the_large_one_waits_and_update_takes_it(world):
    run(world, is_metered=True)
    assert world.jobs == ["sat"]
    run(world, is_metered=True, force=True, only="us.fcc")
    assert world.jobs == ["sat", "us"]


def test_offline_nothing_and_update_tries_when_the_link_cannot_be_read(world):
    assert run(world, is_online=False) == [] and run(world, is_online=None) == []
    out = run(world, is_online=None, force=True)
    assert [a["key"] for a in out] == ["sat.roster", "us.fcc", "wl.rms"]


def test_a_failed_job_backs_off_and_a_good_one_clears(world):
    run(world)
    world.results["j1"] = {"state": "done", "result": {"ok": False, "error": "SatNOGS answered 503"}}
    state = D.load_state()
    run(world, state=state)                              # settled: failed, and waiting 30 minutes
    rec = state["sat.roster"]
    assert rec["failures"] == 1 and rec["error"] == "SatNOGS answered 503" and "job" not in rec
    assert world.jobs.count("sat") == 1
    run(world, state=state, force=True, only="sat.roster")   # UPDATE does not wait it out
    assert world.jobs.count("sat") == 2
    world.results["j3"] = {"state": "done", "result": {"ok": True}}
    run(world, state=state)
    assert state["sat.roster"]["failures"] == 0 and state["sat.roster"]["error"] is None


def test_a_failed_function_refresh_is_kept_with_its_reason(world):
    world.fn_ok = False
    run(world)
    assert D.load_state()["wl.rms"]["failures"] == 1


def test_the_rows_say_what_each_is(world):
    rows = D.rows(NOW, is_metered=True, entries=world.entries(), state={"wl.rms": {"error": "x", "failures": 1,
                                                                                   "last_attempt": NOW - 60}})
    by = {r["key"]: r for r in rows}
    assert by["sat.roster"]["state"] == D.STALE and by["us.fcc"]["state"] == D.DEFERRED
    assert by["wl.rms"]["error"] == "x" and by["wl.rms"]["waiting"] is True
    assert by["us.rb"]["kind"] == "user" and "state" not in by["us.rb"] and by["us.rb"]["age_days"] == 1.0


def test_the_link_from_networkmanager():
    answers = {("nmcli", "-t", "-f", "CONNECTIVITY", "general"): "full\n",
               ("ip", "-o", "route", "show", "default"): "default via 192.0.2.1 dev wlan0 proto dhcp\n",
               ("nmcli", "-t", "-f", "GENERAL.METERED", "device", "show", "wlan0"): "GENERAL.METERED:no (guessed)\n"}
    run = lambda argv: answers.get(tuple(argv))          # noqa: E731
    assert D.online(run) is True and D.metered(run) is False
    answers[("nmcli", "-t", "-f", "GENERAL.METERED", "device", "show", "wlan0")] = "GENERAL.METERED:yes\n"
    assert D.metered(run) is True
    answers[("nmcli", "-t", "-f", "CONNECTIVITY", "general")] = "limited\n"
    assert D.online(run) is False
    assert D.online(lambda argv: None) is None and D.metered(lambda argv: None) is None


def test_a_second_pass_is_skipped_never_queued(world):
    # The audit, 2026-10-08 (finding 4): the timer and UPDATE are two processes.
    with D.pass_lock() as mine:
        assert mine
        assert run(world) is None and world.jobs == []
        with D.pass_lock() as other:
            assert other is False
    assert run(world) and world.jobs == ["sat", "us"]


def test_a_job_already_waiting_for_the_worker_is_not_queued_again(world):
    waiting_jobs = [{"type": "install_feature", "payload": {"feature": "us", "refresh": True}}]
    run(world, pending=lambda kind: waiting_jobs)
    assert world.jobs == ["sat"]


def test_a_job_whose_result_is_gone_stops_being_waited_for(world):
    # Pruned from the queue, or a restore that does not carry it: unknown, so queued again when due.
    run(world)
    world.job_status = lambda jid: None
    state = D.load_state()
    run(world, state=state)
    assert world.jobs.count("sat") == 2 and state["sat.roster"]["job"] == "j3"
