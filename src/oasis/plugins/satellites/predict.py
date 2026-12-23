"""Orbits for the station: where each satellite is, where it is seen from
here, and when it passes. SGP4 (python3-sgp4, its C core) for the position;
the rest is plain Python, no numpy: about 100 satellites a day ahead cost
4 s on a Pi 5 and 14 s on a Pi 4 (2026-10-25; Debian's sgp4 has no C core
there, and the frames below are most of it).

Frames: SGP4 gives TEME; turned by GMST (IAU 1982, UT1 taken as UTC) into
Earth-fixed, then WGS84 geodetic for the subpoint and east-north-up for the
look angles. Polar motion and the equation of the equinoxes are left out:
metres, against a footprint of thousands of kilometres.
"""
import math

from sgp4.api import WGS72, Satrec

EARTH_A_KM = 6378.137
EARTH_F = 1 / 298.257223563
EARTH_E2 = EARTH_F * (2 - EARTH_F)
SCAN_S = 30          # the pass search's step: a LEO pass lasts minutes
STEP_FINE_S = 1      # AOS, LOS and the highest point, to the second
CLEAR_STEP_S = 10    # the search for when a pass clears the floor
DAY_S = 86400.0


def satrec(entry):
    """The propagator for a roster entry (its l1, l2)."""
    return Satrec.twoline2rv(entry["l1"], entry["l2"], WGS72)


def jday(t):
    """Julian date of epoch seconds, as sgp4 takes it: (whole part, fraction)."""
    jd = t / DAY_S + 2440587.5
    whole = math.floor(jd - 0.5) + 0.5
    return whole, jd - whole


def gmst(t):
    """Greenwich mean sidereal time, radians (IAU 1982)."""
    jd = t / DAY_S + 2440587.5
    tu = (jd - 2451545.0) / 36525.0
    sec = 67310.54841 + (876600.0 * 3600 + 8640184.812866) * tu + 0.093104 * tu * tu - 6.2e-6 * tu ** 3
    return math.radians((sec % 86400.0) / 240.0) % (2 * math.pi)


def teme(sat, t):
    """TEME position, km, or None when SGP4 refuses (a decayed orbit)."""
    e, r, _ = sat.sgp4(*jday(t))
    return None if e else r


def ecef(sat, t):
    r = teme(sat, t)
    if r is None:
        return None
    g = gmst(t)
    c, s = math.cos(g), math.sin(g)
    return (c * r[0] + s * r[1], -s * r[0] + c * r[1], r[2])


def geodetic(x, y, z):
    """(lat°, lon°, alt km) of an Earth-fixed point, WGS84 (Bowring, 3 passes)."""
    lon = math.atan2(y, x)
    p = math.hypot(x, y)
    lat = math.atan2(z, p * (1 - EARTH_E2))
    for _ in range(3):
        n = EARTH_A_KM / math.sqrt(1 - EARTH_E2 * math.sin(lat) ** 2)
        lat = math.atan2(z + EARTH_E2 * n * math.sin(lat), p)
    alt = p * math.cos(lat) + z * math.sin(lat) - EARTH_A_KM * math.sqrt(1 - EARTH_E2 * math.sin(lat) ** 2)
    return math.degrees(lat), math.degrees(lon), alt


def site(lat, lon, alt_km=0.0):
    """The station: its Earth-fixed position and its east-north-up axes."""
    la, lo = math.radians(lat), math.radians(lon)
    n = EARTH_A_KM / math.sqrt(1 - EARTH_E2 * math.sin(la) ** 2)
    pos = ((n + alt_km) * math.cos(la) * math.cos(lo), (n + alt_km) * math.cos(la) * math.sin(lo),
           (n * (1 - EARTH_E2) + alt_km) * math.sin(la))
    east = (-math.sin(lo), math.cos(lo), 0.0)
    north = (-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la))
    up = (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))
    return {"pos": pos, "enu": (east, north, up)}


def look(station, p):
    """(az°, el°, range km) of an Earth-fixed point seen from the station."""
    d = (p[0] - station["pos"][0], p[1] - station["pos"][1], p[2] - station["pos"][2])
    e, n, u = (sum(a * b for a, b in zip(axis, d)) for axis in station["enu"])
    rng = math.sqrt(e * e + n * n + u * u)
    return math.degrees(math.atan2(e, n)) % 360.0, math.degrees(math.asin(u / rng)), rng


def elevation(sat, station, t):
    p = ecef(sat, t)
    return -90.0 if p is None else look(station, p)[1]


def state(sat, station, t):
    """[lat, lon, alt km, az, el, range km] at t, or None."""
    p = ecef(sat, t)
    if p is None:
        return None
    lat, lon, alt = geodetic(*p)
    az, el, rng = look(station, p)
    return [round(lat, 4), round(lon, 4), round(alt, 1), round(az, 1), round(el, 2), round(rng, 1)]


def _cross(sat, station, lo, hi, min_el, rising):
    """The second the elevation crosses min_el between lo and hi (bisection)."""
    while hi - lo > STEP_FINE_S:
        mid = (lo + hi) / 2
        above = elevation(sat, station, mid) >= min_el
        if above == rising:
            hi = mid
        else:
            lo = mid
    return round(hi if rising else lo)


def _highest(sat, station, aos, los):
    """(t, el) of the highest point between AOS and LOS (golden-section)."""
    g = (math.sqrt(5) - 1) / 2
    a, b = float(aos), float(los)
    while b - a > STEP_FINE_S:
        c, d = b - g * (b - a), a + g * (b - a)
        if elevation(sat, station, c) > elevation(sat, station, d):
            b = d
        else:
            a = c
    t = round((a + b) / 2)
    return t, elevation(sat, station, t)


def passes(sat, station, start, hours, min_el, horizon=0.0, floor=None):
    """The passes whose LOS is after start, within hours, and that clear the
    floor somewhere: [{aos, los, max_t, max_el, max_az, aos_az, los_az,
    clear_aos, clear_los}] (epoch seconds, degrees). AOS and LOS are where it
    crosses the horizon (old oasis's, Skyfield's); the floor (floor(az): the
    skyline or the operator's minimum, the higher; min_el everywhere without
    a mask) chooses which passes are listed and when each is clear of it.
    One already under way is found by looking back half an hour."""
    found, _ = extend(sat, station, cursor(start), start + hours * 3600, min_el, horizon, floor)
    return [p for p in found if p["los"] > start]


def cursor(start):
    """Where a search for the passes after start begins: half an hour back (a
    pass under way), on the epoch's SCAN_S grid, so a search extended later
    steps on the very seconds of one begun then and finds the same passes."""
    return {"t": (math.floor(start) - 30 * 60) // SCAN_S * SCAN_S, "el": None, "aos": None}


def extend(sat, station, at, end, min_el, horizon=0.0, floor=None):
    """The search from cursor at on to end: (the passes whose LOS it reaches
    that clear the floor, the cursor to go on from). Searching to a, then from
    there to b, finds what one search to b finds (the daemon's refresh)."""
    floor = floor or (lambda az: min_el)
    out = []
    t, prev, aos = at["t"], at["el"], at["aos"]
    if prev is None:
        prev = elevation(sat, station, t)
    while t < end:
        nxt = t + SCAN_S
        el = elevation(sat, station, nxt)
        if aos is None and prev < horizon <= el:
            aos = _cross(sat, station, t, nxt, horizon, True)
        elif aos is not None and el < horizon <= prev:
            los = _cross(sat, station, t, nxt, horizon, False)
            clear = _clear(sat, station, aos, los, floor)
            if clear:
                out.append({**_describe(sat, station, aos, los), "clear_aos": clear[0], "clear_los": clear[1]})
            aos = None
        prev, t = el, nxt
    return out, {"t": t, "el": prev, "aos": aos}


def _describe(sat, station, aos, los):
    max_t, max_el = _highest(sat, station, aos, los)
    az = lambda when: round(look(station, ecef(sat, when))[0], 1)   # noqa: E731
    return {"aos": aos, "los": los, "max_t": max_t, "max_el": round(max_el, 1),
            "max_az": az(max_t), "aos_az": az(aos), "los_az": az(los)}


def _over(sat, station, t, floor):
    """How far above the floor it stands at t, degrees (negative: hidden)."""
    p = ecef(sat, t)
    if p is None:
        return -90.0
    az, el, _ = look(station, p)
    return el - floor(az)


def _clear(sat, station, aos, los, floor, step=CLEAR_STEP_S):
    """(first, last) second the pass stands above the floor, or None."""
    ts = list(range(aos, los, step)) + [los]
    above = [_over(sat, station, t, floor) >= 0 for t in ts]
    if not any(above):
        return None
    i, j = above.index(True), len(above) - 1 - above[::-1].index(True)

    def edge(lo, hi, rising):
        while hi - lo > STEP_FINE_S:
            mid = (lo + hi) / 2
            if (_over(sat, station, mid, floor) >= 0) == rising:
                hi = mid
            else:
                lo = mid
        return round(hi if rising else lo)
    first = ts[i] if i == 0 else edge(ts[i - 1], ts[i], True)
    last = ts[j] if j == len(ts) - 1 else edge(ts[j], ts[j + 1], False)
    return first, last


def period_s(sat):
    """One orbit, seconds (no_kozai: radians per minute)."""
    return 2 * math.pi / sat.no_kozai * 60.0


def track(sat, t, step=SCAN_S):
    """The ground track one orbit back and one ahead: {past, next}, [lat, lon]."""
    span = period_s(sat)
    def points(a, b):
        out = []
        x = a
        while x <= b:
            p = ecef(sat, x)
            if p is not None:
                lat, lon, _ = geodetic(*p)
                out.append([round(lat, 3), round(lon, 3)])
            x += step
        return out
    return {"past": points(t - span, t), "next": points(t, t + span)}


def sky(sat, station, aos, los, step=10):
    """[t, az, el] from AOS to LOS: the pass on the sky plot."""
    out, t = [], aos
    while t <= los:
        p = ecef(sat, t)
        if p is not None:
            az, el, _ = look(station, p)
            out.append([t, round(az, 1), round(el, 1)])
        t += step
    return out
