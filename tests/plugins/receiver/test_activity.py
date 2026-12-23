"""ACTIVITY (receiver/activity.py): whoever transmits anywhere in the window."""
import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.receiver import activity as A  # noqa: E402

N, CENTER, SPAN = 4096, 145_000_000, 2_400_000


def spectrum(*signals, floor=-100.0, seed=1):
    """A window of noise with (hz, bw_hz, over_db) signals standing on it."""
    rng = np.random.default_rng(seed)
    spec = floor + rng.normal(0.0, 1.0, N)
    hz = CENTER - SPAN / 2 + np.arange(N) * (SPAN / N)
    for f, bw, over in signals:
        spec[np.abs(hz - f) <= bw / 2] = floor + over
    return spec


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def feed_seconds(act, clock, spec, seconds, per_second=10):
    for _ in range(seconds):
        for _ in range(per_second):
            act.feed(spec, CENTER, SPAN, 0)
        clock.t += 1.0


def test_a_station_off_the_list_is_found_at_its_centre():
    found = A.runs(spectrum((145_512_500, 12_500, 25)), CENTER, SPAN, 3.0)
    assert len(found) == 1
    hz, bw, db = found[0]
    assert abs(hz - 145_512_500) <= A.SNAP_HZ
    assert 12_500 <= bw <= 25_000
    assert db > 20


def test_the_lo_leak_and_the_edges_are_never_signals():
    spec = spectrum((CENTER + 15_000, 4_000, 30), (CENTER - SPAN / 2 + 10_000, 12_500, 30),
                    (CENTER + SPAN / 2 - 10_000, 12_500, 30))
    assert A.runs(spec, CENTER, SPAN, 3.0) == []


def test_a_hump_of_interference_or_a_burst_is_not_a_channel():
    spec = spectrum((145_400_000, 40_000, 10), (146_000_000, 220_000, 40))
    assert A.runs(spec, CENTER, SPAN, 6.0) == []


def test_a_strong_station_keeps_its_place_whatever_its_skirts():
    [(hz, bw, db)] = A.runs(spectrum((145_512_500, 12_500, 40)), CENTER, SPAN, 6.0)
    assert abs(hz - 145_512_500) <= A.SNAP_HZ and bw <= A.MAX_BW_HZ


def test_noise_alone_finds_nothing():
    assert A.runs(spectrum(), CENTER, SPAN, 3.0) == []


def test_transmissions_are_counted_and_a_pause_ends_one():
    clock = Clock()
    act = A.Activity(clock=clock)
    on, off = spectrum((145_300_000, 12_500, 20)), spectrum()
    feed_seconds(act, clock, on, 5)
    feed_seconds(act, clock, off, A.GAP_S + 1)
    feed_seconds(act, clock, on, 4)
    feed_seconds(act, clock, off, 1)
    [s] = act.list()
    assert s["tx"] == 2
    assert s["on_s"] == 9
    assert s["peak_db"] >= 15
    assert s["known"] is False and s["steady"] is False


def test_a_memory_is_known():
    clock = Clock()
    act = A.Activity(clock=clock)
    act.set_known([145_300_000])
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 20)), 3)
    assert act.list()[0]["known"] is True


def test_a_carrier_that_never_stops_is_steady():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_700_000, 12_500, 20)), 120, per_second=2)
    [s] = act.list()
    assert s["steady"] is True and s["tx"] == 1


def test_a_spike_shorter_than_half_a_second_is_not_heard_and_goes():
    clock = Clock()
    act = A.Activity(clock=clock)
    for i in range(10):
        act.feed(spectrum((145_100_000, 12_500, 20)) if i == 0 else spectrum(), CENTER, SPAN, 0)
    clock.t += 1.0
    feed_seconds(act, clock, spectrum(), A.NEVER_S + 1)
    assert act.list() == []
    assert act._signals == {}


def test_the_squelch_raises_the_gate():
    weak = spectrum((145_300_000, 12_500, 8))
    assert A.runs(weak, CENTER, SPAN, 3.0)
    assert A.runs(weak, CENTER, SPAN, 10.0) == []


def test_a_weak_peak_under_six_db_is_never_logged_even_with_the_squelch_open():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 5)), 3)
    assert act.list() == []


def test_clear_forgets_every_signal_and_the_second_under_way():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_512_500, 12_500, 25)), 3)
    for _ in range(5):                               # half a second under way, not yet counted
        act.feed(spectrum((145_512_500, 12_500, 25)), CENTER, SPAN, 0)
    assert act.list()
    act.clear()
    assert act.list() == []
    clock.t += 1.0
    feed_seconds(act, clock, spectrum(), 1)          # the cleared second never comes back
    assert act.list() == []


def test_new_is_one_transmission_heard_lately():
    clock = Clock()
    act = A.Activity(clock=clock)
    on, off = spectrum((145_300_000, 12_500, 20)), spectrum()
    feed_seconds(act, clock, on, 3)
    assert act.list()[0]["new"] is True
    feed_seconds(act, clock, off, A.GAP_S + 1)
    feed_seconds(act, clock, on, 2)
    assert act.list()[0]["new"] is False          # a second transmission ends it


def test_new_ages_out_while_unheard():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 20)), 3)
    clock.t += A.NEW_S
    assert act.list()[0]["new"] is False


def test_a_memory_is_never_new():
    clock = Clock()
    act = A.Activity(clock=clock)
    act.set_known([145_300_000])
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 20)), 3)
    assert act.list()[0]["new"] is False


def test_a_wide_weak_hump_is_never_a_station_but_a_wide_strong_one_still_is():
    assert A.runs(spectrum((145_400_000, 25_000, 9)), CENTER, SPAN, 6.0) == []
    assert A.runs(spectrum((145_400_000, 20_000, 20)), CENTER, SPAN, 6.0)


def test_one_weak_second_is_faint_and_never_new():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 8)), 1)
    feed_seconds(act, clock, spectrum(), 1)                                   # a second counts once the next begins
    [s] = act.list()
    assert s["faint"] is True and s["new"] is False


def test_a_weak_signal_that_holds_two_seconds_is_a_station():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 8)), A.HOLD_S)
    feed_seconds(act, clock, spectrum(), 1)
    [s] = act.list()
    assert s["faint"] is False and s["new"] is True


def test_one_strong_second_is_a_station():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 15)), 1)
    feed_seconds(act, clock, spectrum(), 1)
    assert act.list()[0]["faint"] is False


def test_weak_seconds_scattered_never_add_up_to_a_station():
    clock = Clock()
    act = A.Activity(clock=clock)
    on, off = spectrum((145_300_000, 12_500, 8)), spectrum()
    for _ in range(4):
        feed_seconds(act, clock, on, 1)
        feed_seconds(act, clock, off, A.GAP_S + 1)
    [s] = act.list()
    assert s["tx"] == 4 and s["faint"] is True


def test_a_faint_skirt_beside_a_station_is_not_listed_and_the_faint_come_last():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 20)), 3)
    feed_seconds(act, clock, spectrum((145_309_000, 6_000, 8)), 1)           # the station's wandering skirt
    feed_seconds(act, clock, spectrum((145_800_000, 12_500, 8)), 1)           # faint, on its own
    feed_seconds(act, clock, spectrum(), 1)
    rows = act.list()
    assert [r["hz"] for r in rows] == [145_300_000, 145_800_000]
    assert [r["faint"] for r in rows] == [False, True]


def test_a_kept_line_is_listed_unheard_never_forgotten_and_keeps_its_frequency():
    clock = Clock()
    act = A.Activity(clock=clock)
    act.set_choices([145_300_000], [145_600_000])
    rows = {r["hz"]: r for r in act.list()}
    assert rows[145_300_000]["kept"] and rows[145_300_000]["ago_s"] is None and not rows[145_300_000]["on_air"]
    assert rows[145_600_000]["ignored"]
    feed_seconds(act, clock, spectrum((145_302_500, 12_500, 20)), 3)      # heard a little off: still that line
    feed_seconds(act, clock, spectrum(), 1)
    [kept] = [r for r in act.list() if r["kept"]]
    assert kept["hz"] == 145_300_000 and kept["tx"] == 1 and kept["new"] is False
    clock.t += A.KEEP_S + 10
    feed_seconds(act, clock, spectrum(), 1)
    assert {r["hz"] for r in act.list()} == {145_300_000, 145_600_000}


def test_clear_keeps_the_kept_and_the_ignored():
    clock = Clock()
    act = A.Activity(clock=clock)
    act.set_choices([145_300_000], [])
    feed_seconds(act, clock, spectrum((145_300_000, 12_500, 20), (145_800_000, 12_500, 20)), 3)
    act.clear()
    assert [r["hz"] for r in act.list()] == [145_300_000]


def test_a_steady_carrier_is_never_new():
    clock = Clock()
    act = A.Activity(clock=clock)
    feed_seconds(act, clock, spectrum((145_700_000, 12_500, 20)), 120, per_second=2)
    [s] = act.list()
    assert s["steady"] is True and s["new"] is False
