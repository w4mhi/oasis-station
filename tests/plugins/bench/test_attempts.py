from oasis.plugins.bench import attempts
from oasis.plugins.radio.direwolf import Dcd, Level, Packet

P = Packet("N0CALL-9", "APRS", "WIDE1-1", "!3500.00N/08000.00W>")


def run(blocks, events):
    """blocks: (t, level, snr) as the pump wrote them; events: (t, ev) as read."""
    a = attempts.Attempts(lambda t0, t1: [(lv, s) for t, lv, s in blocks if t0 <= t <= t1])
    closed = [a.feed(t, ev) for t, ev in events]
    return a, [c for c in closed if c]


def steady(t0, t1, snr, level=40):
    return [(t0 + i / 10, level, snr) for i in range(int(round((t1 - t0) * 10)) + 1)]


def test_a_decoded_frame_with_most_decoders():
    a, (e,) = run(steady(10, 10.6, 12), [(10.0, Dcd(True)), (10.5, Level(54, 14, 14, 7, 9)), (10.5, P), (10.6, Dcd(False))])
    assert (e["id"], e["result"], e["why"], e["src"], e["path"], e["ms"], e["decoders"], e["of"], e["snr"]) == \
        (1, "decoded", "bench.why.decoded", "N0CALL-9", "WIDE1-1", 600, 7, 9, 12)
    assert a.list()[0]["id"] == 1


def test_one_or_two_decoders_is_marginal():
    _, (e,) = run(steady(10, 10.6, 9), [(10.0, Dcd(True)), (10.5, Level(69, 4, 5, 1, 9)), (10.5, P), (10.6, Dcd(False))])
    assert e["why"] == "bench.why.marginal"


def test_a_short_dcd_is_noise():
    _, (e,) = run(steady(10, 10.1, 9), [(10.0, Dcd(True)), (10.05, Dcd(False))])
    assert (e["result"], e["why"], e["vars"]) == ("failed", "bench.why.noise", {"ms": 50})


def test_full_scale_is_clipped():
    _, (e,) = run(steady(10, 10.6, 9, level=100), [(10.0, Dcd(True)), (10.6, Dcd(False))])
    assert e["why"] == "bench.why.clipped"


def test_the_snr_bands():
    for snr, why in ((3, "bench.why.low_snr"), (9, "bench.why.noisy"), (15, "bench.why.clean_failed")):
        _, (e,) = run(steady(10, 10.8, snr), [(10.0, Dcd(True)), (10.8, Dcd(False))])
        assert (e["why"], e["vars"]["snr"]) == (why, snr)


def test_the_quiet_edges_are_not_a_fade():
    blocks = [(10.0, 40, 0.0)] + steady(10.1, 10.8, 9)[:-1] + [(10.8, 40, 0.0)]
    _, (e,) = run(blocks, [(10.0, Dcd(True)), (10.8, Dcd(False))])
    assert e["why"] == "bench.why.noisy"


def test_a_falling_snr_faded_and_a_rising_one_jumped():
    fall = steady(10, 10.4, 14) + steady(10.5, 11.2, 4)
    _, (e,) = run(fall, [(10.0, Dcd(True)), (11.2, Dcd(False))])
    assert e["why"] == "bench.why.faded" and e["vars"] == {"start": 14, "end": 4}
    rise = steady(10, 10.4, 4) + steady(10.5, 11.2, 14)
    _, (e,) = run(rise, [(10.0, Dcd(True)), (11.2, Dcd(False))])
    assert e["why"] == "bench.why.jumped"


def test_no_snr_is_said_plainly():
    _, (e,) = run(steady(10, 10.6, None), [(10.0, Dcd(True)), (10.6, Dcd(False))])
    assert (e["why"], e["snr"]) == ("bench.why.unread", None)


def test_the_open_attempt_has_an_id_and_two_packets_are_one_attempt():
    a = attempts.Attempts(lambda t0, t1: [])
    a.feed(10.0, Dcd(True))
    assert a.open_id == 1
    a.feed(10.5, P)
    a.feed(11.0, P)
    e = a.feed(11.2, Dcd(False))
    assert e["packets"] == 2 and a.open_id is None


def test_a_packet_outside_dcd_and_an_off_without_on_are_ignored():
    a, closed = run([], [(9.0, Dcd(False)), (9.5, P)])
    assert a.list() == [] and closed == []


def test_the_summary_and_reset():
    a, _ = run(steady(10, 12, 9), [(10.0, Dcd(True)), (10.05, Dcd(False)), (11.0, Dcd(True)), (11.6, Dcd(False))])
    assert a.summary() == {"bench.why.noise": 1, "bench.why.noisy": 1}
    a.reset()
    assert a.list() == [] and a.summary() == {} and a.open_id is None


def test_it_keeps_the_last_thirty():
    a, _ = run([], [ev for i in range(40) for ev in ((i, Dcd(True)), (i + 0.05, Dcd(False)))])
    assert len(a.list()) == 30 and a.list()[0]["at"] == 39
