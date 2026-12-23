"""The station's horizon mask: how high the terrain stands in each direction,
from elevation data, so a pass is judged against the real skyline and not a
flat horizon. Bare earth only: trees and buildings are not in the data.

Data: AWS Terrain Tiles (terrarium PNGs, about 30 m in the US), fetched once
and kept in data/satellites/terrain/; a rebuild needs no network when the
tiles are there. Stdlib only: the PNG is decoded here (8-bit RGB, the only
kind the tiles are).

The mask: every STEP_DEG of azimuth, the highest elevation angle any ground
point reaches out to MAX_KM, with the Earth's curve and standard refraction
(4/3 Earth) taken off. Nearer than NEAR_M is left out: at a few dozen metres
one DEM pixel's error is several degrees.

data/satellites/horizon.json, written by oasis-web (routes.py), read by the
predictor and the satellites page.
"""
import json
import math
import os
import struct
import tempfile
import time
import urllib.request
import zlib

FILE = "horizon.json"
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
SOURCE = "AWS Terrain Tiles (terrarium; USGS 3DEP, SRTM and others)"
STEP_DEG = 2
MAX_KM = 100.0
NEAR_M = 150.0
GROWTH = 1.03                 # each sample this much further than the last
ANTENNA_M = 2.0               # above the ground the station stands on
EARTH_M = 6371000.0
REFRACTION_K = 4.0 / 3.0
STALE_M = 200.0               # the station moved further: the mask is for elsewhere
# (zoom, out to metres): finer near, coarser far (z12 ~26 m a pixel at 47 N, z9 ~210 m).
BANDS = ((12, 6000.0), (10, 25000.0), (9, MAX_KM * 1000.0))


# ── The PNG ──────────────────────────────────────────────────────────────────

def decode_png(data):
    """(width, height, rows) of an 8-bit RGB PNG, rows as bytes of r, g, b."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, head = 8, [], None
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + n
    if not head:
        raise ValueError("no IHDR")
    w, h, depth, colour, _, _, interlace = head
    if depth != 8 or colour != 2 or interlace:
        raise ValueError("not 8-bit RGB")
    raw = zlib.decompress(b"".join(idat))
    stride, bpp = w * 3, 3
    rows, prev = [], bytearray(stride)
    for y in range(h):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        if kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif kind == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, prev))
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind != 0:
            raise ValueError(f"filter {kind}")
        rows.append(bytes(line))
        prev = line
    return w, h, rows


def terrarium(r, g, b):
    """Metres above sea level from a terrarium pixel."""
    return r * 256 + g + b / 256 - 32768


# ── Tiles ────────────────────────────────────────────────────────────────────

def tile_xy(lat, lon, z):
    """The point's position in tile units at zoom z (Web Mercator): (x, y) floats."""
    n = 2 ** z
    la = math.radians(max(-85.05, min(85.05, lat)))
    return (lon + 180.0) / 360.0 * n, (1 - math.asinh(math.tan(la)) / math.pi) / 2 * n


def tiles_for(lat, lon):
    """Every (z, x, y) the mask reads: the tiles round the station each band reaches."""
    out = []
    for z, reach in BANDS:
        d_deg = math.degrees(reach / EARTH_M)
        x0, y1 = tile_xy(lat - d_deg, lon - d_deg / max(0.05, math.cos(math.radians(lat))), z)
        x1, y0 = tile_xy(lat + d_deg, lon + d_deg / max(0.05, math.cos(math.radians(lat))), z)
        n = 2 ** z
        for x in range(int(x0), int(x1) + 1):
            for y in range(max(0, int(y0)), min(n - 1, int(y1)) + 1):
                out.append((z, x % n, y))
    return out


def fetch_tile(cache_dir, z, x, y, timeout=30):
    """A tile's PNG bytes: from the cache, else downloaded and kept."""
    path = os.path.join(cache_dir, str(z), str(x), f"{y}.png")
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        pass
    req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={"User-Agent": "OASIS station"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return data


class Terrain:
    """Ground height anywhere the fetched tiles cover; get() returns a tile's PNG bytes."""

    def __init__(self, get):
        self.get = get
        self.tiles = {}

    def height(self, lat, lon, z):
        x, y = tile_xy(lat, lon, z)
        n = 2 ** z
        key = (z, int(x) % n, int(y))
        rows = self.tiles.get(key)
        if rows is None:
            _, _, rows = decode_png(self.get(*key))
            self.tiles[key] = rows
        px, py = min(255, int((x % 1) * 256)), min(255, int((y % 1) * 256))
        r, g, b = rows[py][px * 3:px * 3 + 3]
        return terrarium(r, g, b)


# ── The mask ─────────────────────────────────────────────────────────────────

def destination(lat, lon, d_m, az_deg):
    """The point d_m away along azimuth az_deg (a sphere: metres at these distances)."""
    d = d_m / EARTH_M
    p1, l1, b = math.radians(lat), math.radians(lon), math.radians(az_deg)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), (math.degrees(l2) + 540) % 360 - 180


def angle(rise_m, d_m):
    """Elevation angle, degrees, of ground rise_m above the eye d_m away, the curve and refraction taken off."""
    drop = d_m * d_m / (2 * REFRACTION_K * EARTH_M)
    return math.degrees(math.atan2(rise_m - drop, d_m))


def distances():
    out, d = [], NEAR_M
    while d <= MAX_KM * 1000.0:
        out.append(d)
        d = max(d * GROWTH, d + 30.0)
    return out


def zoom_for(d_m):
    return next(z for z, reach in BANDS if d_m <= reach)


def build(lat, lon, terrain, progress=None):
    """The mask for a station at (lat, lon): {lat, lon, ground_m, step, mask, dist_km, ...}."""
    ground = terrain.height(lat, lon, BANDS[0][0])
    eye = ground + ANTENNA_M
    mask, where = [], []
    steps = distances()
    for i, az in enumerate(range(0, 360, STEP_DEG)):
        best, at = -90.0, 0.0
        for d in steps:
            plat, plon = destination(lat, lon, d, az)
            a = angle(terrain.height(plat, plon, zoom_for(d)) - eye, d)
            if a > best:
                best, at = a, d
        mask.append(round(best, 1))
        where.append(round(at / 1000.0, 1))
        if progress:
            progress(i + 1, 360 // STEP_DEG)
    return {"lat": lat, "lon": lon, "ground_m": round(ground, 1), "antenna_m": ANTENNA_M, "step": STEP_DEG,
            "mask": mask, "dist_km": where, "max_km": MAX_KM, "source": SOURCE,
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def at(doc, az):
    """The skyline's elevation at azimuth az (degrees), between the samples; 0 without a mask."""
    if not doc or not doc.get("mask"):
        return 0.0
    m, step = doc["mask"], doc["step"]
    k = (az % 360.0) / step
    i = int(k)
    a, b = m[i % len(m)], m[(i + 1) % len(m)]
    return a + (b - a) * (k - i)


def floor(doc, az, min_el):
    """What a pass must clear in that direction: the skyline or the minimum elevation, the higher."""
    return max(min_el, at(doc, az))


def moved(doc, lat, lon):
    """Whether the station is now somewhere else than the mask was built for."""
    d = math.radians(lat - doc["lat"]), math.radians(lon - doc["lon"])
    x = d[1] * math.cos(math.radians((lat + doc["lat"]) / 2))
    return EARTH_M * math.hypot(d[0], x) > STALE_M


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if isinstance(doc.get("mask"), list) and doc.get("step") and len(doc["mask"]) == 360 // doc["step"]:
            return doc
    except (OSError, ValueError, AttributeError, TypeError, ZeroDivisionError):
        pass
    return None


def save(doc, path):
    path = os.fspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".horizon.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(tmp, path)
    return doc
