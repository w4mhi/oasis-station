"""The reconciler's rules (decision 15), with no systemd and no clock: what a
service should be doing, and the retry ladder."""
from oasis.common import reconcile
from oasis.common.reconcile import Ladder, step, want

BOOT = "boot-1"
ADSB = {"id": "adsb", "supervised": True, "units": ["dump1090-fa.service"], "feeder": {"device": "rtl", "port": "rx"},
        "present": True, "running": True, "transmits": False}


def svc(**kw):
    return dict(ADSB, **kw)


def test_what_should_run():
    assert want(svc(), boot_id=BOOT).run is True
    assert want(svc(supervised=False), boot_id=BOOT).why == "not_installed"
    assert want(svc(feeder=None), boot_id=BOOT).why == "no_device"
    assert want(svc(present=False), boot_id=BOOT).why == "no_device"
    assert want(svc(present=None), boot_id=BOOT).run is None             # nobody is looking: freeze
    assert want(svc(running=False), boot_id=BOOT).why == "stopped"
    assert want(svc(), boot_id=BOOT, safety_stopped={"adsb"}).why == "safety"
    assert want({"id": "webssh", "supervised": True, "base": True, "units": ["oasis-webssh.service"]},
                boot_id=BOOT).run is True


def test_a_port_that_needs_another_service_waits_for_it():
    # Winlink on the IC-705's audio: it keys the radio through CAT.
    wl = svc(id="winlink", transmits=True, started_boot=BOOT, needs={"service": "cat", "up": False})
    assert (want(wl, boot_id=BOOT).run, want(wl, boot_id=BOOT).why) == (False, "waiting")
    assert want(dict(wl, needs={"service": "cat", "up": None}), boot_id=BOOT).run is None
    assert want(dict(wl, needs={"service": "cat", "up": True}), boot_id=BOOT).run is True
    # Pat runs alone over telnet; on the radio it waits all the same.
    assert want(dict(wl, runs_alone=True), boot_id=BOOT).why == "waiting"
    # Stopped by the operator is said first.
    assert want(dict(wl, running=False), boot_id=BOOT).why == "stopped"
    assert reconcile.phase(want(wl, boot_id=BOOT), "inactive", Ladder(), 0) == {"phase": "waiting"}


def test_a_dongle_being_renamed_holds_its_services_for_the_write():
    assert (want(svc(renaming=True), boot_id=BOOT).run, want(svc(renaming=True), boot_id=BOOT).why) == (False, "renaming")
    assert want(svc(renaming=True, running=False), boot_id=BOOT).why == "stopped"     # the operator's STOP first
    assert reconcile.phase(want(svc(renaming=True), boot_id=BOOT), "inactive", Ladder(), 0) == {"phase": "renaming"}


def test_a_feature_being_updated_holds_its_services_and_what_it_keeps_running_stopped():
    assert (want(svc(updating=True), boot_id=BOOT).run, want(svc(updating=True), boot_id=BOOT).why) == (False, "updating")
    base = {"id": "receiver.dmr", "supervised": True, "base": True, "units": ["oasis-dmr.service"], "updating": True}
    assert (want(base, boot_id=BOOT).run, want(base, boot_id=BOOT).why) == (False, "updating")
    assert want(svc(updating=True, running=False), boot_id=BOOT).why == "updating"
    assert want(svc(updating=True, supervised=False), boot_id=BOOT).why == "not_installed"
    assert reconcile.phase(want(svc(updating=True), boot_id=BOOT), "inactive", Ladder(), 0) == {"phase": "updating"}
    action, why, _ = step(0, want(svc(updating=True), boot_id=BOOT), "active", Ladder())
    assert (action, why) == ("stop", "updating")


def test_a_transmitting_service_waits_for_an_operator_after_a_reboot():
    aprs = svc(id="aprs", transmits=True)
    assert want(aprs, boot_id=BOOT).why == "paused"                      # never started by a human this boot
    assert want(dict(aprs, started_boot=BOOT), boot_id=BOOT).run is True
    assert want(dict(aprs, started_boot="boot-0"), boot_id=BOOT).why == "paused"   # the boot before
    assert want(svc(id="winlink-gw", transmits=True, unattended=True), boot_id=BOOT).run is True
    assert want(dict(aprs, via="feed"), boot_id=BOOT).run is True       # fed by the SDR feed: receives only


def test_a_first_start_is_at_once_and_a_running_unit_is_left_alone():
    action, why, lad = step(0, want(svc(), boot_id=BOOT), "inactive", Ladder())
    assert (action, why, lad.attempts) == ("start", "start", 1)
    action, why, lad = step(5, want(svc(), boot_id=BOOT), "active", lad)
    assert action is None and lad.was_up


def test_a_unit_that_dies_is_confirmed_then_climbs_the_ladder():
    w = want(svc(), boot_id=BOOT)
    lad = Ladder(was_up=True, up_since=0)
    t = 1000
    # confirmed over 3 looks before anything is done
    for n in range(reconcile.CONFIRM_TICKS - 1):
        action, why, lad = step(t + 5 * n, w, "failed", lad)
        assert (action, why) == (None, "confirming")
    times = []
    now = t + 5 * (reconcile.CONFIRM_TICKS - 1)
    while now < t + 3 * 3600:
        action, why, lad = step(now, w, "failed", lad)
        if action == "start":
            times.append(now)
        now += 5
    starts = [round((x - times[0]) / 60) for x in times]
    assert starts[:5] == [0, 2, 6, 14, 44]            # 0, 2, 6, 14 minutes, then every 30
    assert starts[5] - starts[4] == 30


def test_ten_minutes_up_resets_the_attempts():
    w = want(svc(), boot_id=BOOT)
    lad = Ladder(attempts=3, first_failure_at=0, next_at=840, last_try_at=360, failed=True)
    _, _, lad = step(400, w, "active", lad)
    _, why, lad = step(400 + reconcile.FLAP_RESET_S - 1, w, "active", lad)
    assert why is None and lad.attempts == 3
    _, why, lad = step(400 + reconcile.FLAP_RESET_S, w, "active", lad)
    assert why == "recovered" and lad.attempts == 0


def test_ten_minutes_after_a_plain_first_start_is_not_a_recovery():
    w = want(svc(), boot_id=BOOT)
    _, _, lad = step(0, w, "inactive", Ladder())
    step(5, w, "active", lad)
    _, why, lad = step(5 + reconcile.FLAP_RESET_S, w, "active", lad)
    assert why is None and lad.attempts == 0
    # It dies later and comes back: that one is.
    for n in range(reconcile.CONFIRM_TICKS):
        action, _, lad = step(2000 + 5 * n, w, "failed", lad)
    assert action == "start"
    step(2020, w, "active", lad)
    assert step(2020 + reconcile.FLAP_RESET_S, w, "active", lad)[1] == "recovered"


def test_an_unknown_reading_freezes_the_ladder():
    lad = Ladder(attempts=2, first_failure_at=0, next_at=360, last_try_at=120)
    action, why, after = step(9999, want(svc(), boot_id=BOOT), None, lad)
    assert (action, why) == (None, "unknown") and after.attempts == 2 and after.next_at == 360


def test_what_should_not_run_is_stopped_and_its_ladder_cleared():
    action, why, lad = step(0, want(svc(running=False), boot_id=BOOT), "active", Ladder(attempts=4))
    assert (action, why, lad.attempts) == ("stop", "stopped", 0)
    assert step(0, want(svc(running=False), boot_id=BOOT), "inactive", Ladder())[0] is None


def test_station_hears_paused_starting_and_retrying():
    aprs = want(svc(id="aprs", transmits=True), boot_id=BOOT)
    assert reconcile.phase(aprs, "inactive", Ladder(), 0) == {"phase": "paused"}
    w = want(svc(), boot_id=BOOT)
    assert reconcile.phase(w, "activating", Ladder(attempts=1, last_try_at=0), 2) is None
    assert reconcile.phase(w, "inactive", Ladder(attempts=1, last_try_at=0), 2) == {"phase": "starting"}
    assert reconcile.phase(w, "failed", Ladder(attempts=2, last_try_at=0, next_at=360), 60) == {
        "phase": "retrying", "attempts": 2, "next_s": 300}
