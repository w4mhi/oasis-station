"""Maidenhead grid locators <-> latitude/longitude.

The same arithmetic as web/js/maidenhead.js, so a position derived on the
server and one drawn in the browser agree. A locator names a square, so its
position is the square's CENTRE: a 4-character grid is good to roughly
+/-0.5 deg latitude and +/-1 deg longitude (tens of kilometres), a 6-character
one to a few kilometres.
"""
import re

_GRID = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$")


def grid_to_latlon(grid):
    """(lat, lon) at the centre of the square or subsquare, or None if invalid."""
    g = (grid or "").strip().upper()
    if not _GRID.match(g):
        return None
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) >= 6:
        lon += (ord(g[4]) - 65) * (2 / 24) + (1 / 24)
        lat += (ord(g[5]) - 65) * (1 / 24) + (0.5 / 24)
    else:
        lon += 1
        lat += 0.5
    return round(lat, 4), round(lon, 4)


def latlon_to_grid(lat, lon, precision=6):
    """The locator for a position, or None if it is out of range."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    if precision not in (4, 6, 8):
        precision = 6
    lon += 180.0
    lat += 90.0
    out = [chr(int(lon / 20) + 65), chr(int(lat / 10) + 65)]
    lon %= 20
    lat %= 10
    out += [str(int(lon / 2)), str(int(lat))]
    lon %= 2
    lat %= 1
    if precision >= 6:
        out += [chr(int(lon / (2 / 24)) + 97), chr(int(lat / (1 / 24)) + 97)]
        lon %= 2 / 24
        lat %= 1 / 24
    if precision >= 8:
        out += [str(int(lon / (2 / 240))), str(int(lat / (1 / 240)))]
    return "".join(out[:precision])
