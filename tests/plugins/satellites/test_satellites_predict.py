"""The predictor's maths (plugins/satellites/predict.py): frames, look angles,
passes. Needs sgp4 (python3-sgp4 on a station, the dev extra here)."""
import calendar
import math

import pytest

pytest.importorskip("sgp4")
from oasis.plugins.satellites import predict  # noqa: E402

ISS = {"l1": "1 25544U 98067A   08264.51782528 -.00002182  00000-0 -11606-4 0  2927",
       "l2": "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.72125391563537"}
EPOCH = calendar.timegm((2008, 9, 20, 12, 25, 40))


def test_sidereal_time_at_j2000():
    # 2000-01-01 12:00 UT: GMST 280.46061837 degrees.
    assert math.degrees(predict.gmst(calendar.timegm((2000, 1, 1, 12, 0, 0)))) == pytest.approx(280.46061837, abs=1e-5)


def test_the_julian_date_splits_as_sgp4_takes_it():
    whole, frac = predict.jday(EPOCH)
    assert whole % 1 == 0.5 and 0 <= frac < 1 and whole + frac == pytest.approx(2454730.0178241, abs=1e-6)


def test_a_point_on_the_ground_comes_back_where_it_was():
    for lat, lon, alt in ((41.71, -72.73, 0.1), (-33.9, 151.2, 0.0), (89.5, 10.0, 0.0), (0.0, 179.9, 2.0)):
        x, y, z = predict.site(lat, lon, alt)["pos"]
        back = predict.geodetic(x, y, z)
        assert back == pytest.approx((lat, lon, alt), abs=1e-6)


def test_straight_up_is_ninety_degrees_at_the_altitude():
    home = predict.site(45.0, 25.0)
    above = predict.site(45.0, 25.0, 500.0)["pos"]
    az, el, rng = predict.look(home, above)
    assert el == pytest.approx(90.0, abs=1e-6) and rng == pytest.approx(500.0, abs=1e-6)
    north = predict.site(46.0, 25.0, 500.0)["pos"]
    east = predict.site(45.0, 26.0, 500.0)["pos"]
    az_n = predict.look(home, north)[0]
    assert min(az_n, 360 - az_n) == pytest.approx(0.0, abs=1.0)
    assert predict.look(home, east)[0] == pytest.approx(90.0, abs=1.0)


def test_the_iss_stays_within_its_inclination_and_height():
    # Geodetic latitude runs up to ~0.2 degrees over the (geocentric) inclination.
    sat = predict.satrec(ISS)
    home = predict.site(41.71, -72.73)
    for k in range(0, 6000, 300):
        lat, lon, alt, az, el, rng = predict.state(sat, home, EPOCH + k)
        assert abs(lat) <= 51.9 and -180 <= lon <= 180 and 330 < alt < 380
        assert 0 <= az < 360 and -90 <= el <= 90
    assert predict.period_s(sat) == pytest.approx(86400 / 15.72125391563537, rel=1e-3)


def test_a_pass_rises_over_the_horizon_peaks_over_the_floor_and_sets():
    sat = predict.satrec(ISS)
    home = predict.site(41.71, -72.73)
    found = predict.passes(sat, home, EPOCH, 24, 10.0)
    assert 2 <= len(found) <= 8
    for p in found:
        assert p["aos"] < p["max_t"] < p["los"] and 60 < p["los"] - p["aos"] < 20 * 60
        # AOS and LOS at the horizon (old oasis's, Skyfield's); the floor picks the passes.
        assert predict.elevation(sat, home, p["aos"] - 2) < 0.0 <= predict.elevation(sat, home, p["aos"] + 1)
        assert predict.elevation(sat, home, p["los"] + 2) < 0.0
        assert p["max_el"] >= 10.0
        for dt in (-20, 20):
            assert predict.elevation(sat, home, p["max_t"] + dt) <= p["max_el"] + 0.05
        assert p["max_el"] == pytest.approx(predict.elevation(sat, home, p["max_t"]), abs=0.1)
    # A higher floor keeps only the higher passes, the same passes.
    high = predict.passes(sat, home, EPOCH, 24, 30.0)
    assert all(p["max_el"] >= 30.0 for p in high) and {p["aos"] for p in high} <= {p["aos"] for p in found}


def test_a_pass_is_clear_while_it_stands_over_the_floor():
    sat = predict.satrec(ISS)
    home = predict.site(41.71, -72.73)
    for p in predict.passes(sat, home, EPOCH, 24, 10.0):
        assert p["aos"] < p["clear_aos"] < p["max_t"] < p["clear_los"] < p["los"]
        assert predict.elevation(sat, home, p["clear_aos"]) == pytest.approx(10.0, abs=0.2)
        assert predict.elevation(sat, home, p["clear_los"]) == pytest.approx(10.0, abs=0.2)
    # A skyline: a ridge of 25 degrees to the east, open elsewhere; the minimum elevation 2.
    ridge = lambda az: 25.0 if 45 <= az <= 135 else 2.0      # noqa: E731
    masked = predict.passes(sat, home, EPOCH, 24, 2.0, floor=ridge)
    for p in masked:
        for t in (p["clear_aos"], p["clear_los"]):
            az, el, _ = predict.look(home, predict.ecef(sat, t))
            assert el == pytest.approx(ridge(az), abs=0.3) or min((az - 45) % 90, (45 - az) % 90) < 2      # on the floor, or at the ridge's edge
    # Behind the ridge everywhere: nothing is listed.
    assert predict.passes(sat, home, EPOCH, 24, 2.0, floor=lambda az: 89.0) == []


def test_a_pass_under_way_is_kept():
    sat = predict.satrec(ISS)
    home = predict.site(41.71, -72.73)
    first = predict.passes(sat, home, EPOCH, 24, 10.0)[0]
    mid = (first["aos"] + first["los"]) // 2
    again = predict.passes(sat, home, mid, 1, 10.0)
    assert again and again[0]["aos"] == pytest.approx(first["aos"], abs=2)


def test_the_track_is_one_orbit_each_side_and_the_sky_path_spans_the_pass():
    sat = predict.satrec(ISS)
    tr = predict.track(sat, EPOCH)
    n = round(predict.period_s(sat) / predict.SCAN_S)
    assert abs(len(tr["past"]) - n) <= 1 and abs(len(tr["next"]) - n) <= 1
    home = predict.site(41.71, -72.73)
    p = predict.passes(sat, home, EPOCH, 24, 10.0)[0]
    path = predict.sky(sat, home, p["aos"], p["los"])
    assert path[0][0] == p["aos"] and path[-1][0] <= p["los"] and max(e for _, _, e in path) <= p["max_el"] + 0.1


# -- a search extended: what the daemon's refresh relies on (2026-10-25) ----------------------
# AO-7 (12.5 orbits a day, passes to ~25 min) and a polar weather satellite, with their epoch.
AO7 = {"l1": "1 07530U 74089B   26296.87017571 -.00000026  00000+0  12870-3 0  9993",
       "l2": "2 07530 101.9895 311.4539 0011996 245.3178 237.0980 12.53700212376640"}
POLAR = {"l1": "1 40069U 14037A   26296.88756950  .00000030  00000+0  32942-4 0  9993",
         "l2": "2 40069  98.5302 268.1792 0006496  32.2011 327.9562 14.21493272637608"}
EPOCH26 = calendar.timegm((2026, 10, 23, 21, 0, 7))
CASES = [(ISS, EPOCH), (AO7, EPOCH26), (POLAR, EPOCH26)]


def ridge(az):
    """A skyline: a ridge to the north-east, the minimum elsewhere."""
    return 25.0 if 20 <= az <= 80 else 10.0


@pytest.mark.parametrize("entry,start", CASES)
@pytest.mark.parametrize("floor", [None, ridge])
def test_a_search_extended_in_pieces_finds_what_one_search_finds(entry, start, floor):
    sat, home = predict.satrec(entry), predict.site(41.71, -72.73)
    end = start + 30 * 3600
    whole, last = predict.extend(sat, home, predict.cursor(start), end, 10.0, floor=floor)
    # Pieces of every size: shorter than a step, ending inside a pass, hours long.
    sizes = [1, 7, 29, 31, 600, 600, 37 * 60, 5, 3 * 3600, 600, 90, 10 * 3600]
    at, found, t, k = predict.cursor(start), [], start, 0
    while at["t"] < end:
        t = min(end, t + sizes[k % len(sizes)])
        more, at = predict.extend(sat, home, at, t, 10.0, floor=floor)
        found += more
        k += 1
    assert whole and found == whole and at == last
    inside = [p for p in whole if any(p["aos"] < c < p["los"] for c in range(start, end, 600))]
    assert inside                                         # some refreshes fell inside a pass: kept whole across


@pytest.mark.parametrize("entry,start", CASES)
@pytest.mark.parametrize("every", [600, 5, 37 * 60, 3 * 3600 + 11])
def test_a_day_kept_up_is_the_day_computed_now(entry, start, every):
    """The daemon's way (__main__.Sky.day): a day, then every refresh the time it
    lacks, the passes over dropped; at each refresh it equals a day computed then."""
    sat, home, hours = predict.satrec(entry), predict.site(41.71, -72.73), 24.25
    now = start
    kept, at = predict.extend(sat, home, predict.cursor(now), now + hours * 3600, 10.0, floor=ridge)
    kept = [p for p in kept if p["los"] > now]
    for _ in range(12 if every < 3600 else 8):
        now += every
        more, at = predict.extend(sat, home, at, now + hours * 3600, 10.0, floor=ridge)
        kept = [p for p in kept + more if p["los"] > now]
        assert kept and kept == predict.passes(sat, home, now, hours, 10.0, floor=ridge)


def test_the_search_steps_on_the_epochs_grid():
    for start in (EPOCH, EPOCH + 1, EPOCH + 29, EPOCH26 + 0.5):
        c = predict.cursor(start)
        assert c["t"] % predict.SCAN_S == 0 and start - 30 * 60 - predict.SCAN_S < c["t"] <= start - 30 * 60
