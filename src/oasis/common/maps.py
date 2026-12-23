"""The station's offline maps: PMTiles archives in three places (decided 2026-10-06,
USB and upload 2026-10-07).

- graywolf: GrayWolf's downloaded regions, its own layout (world.pmtiles,
  country/<cc>.pmtiles, state/<name>.pmtiles). World-readable on disk;
  GrayWolf's tile API needs a login and is not used.
- station: data/maps/, copied in or uploaded (PUT, api_maps.py).
- usb: a mounted drive under /media or /mnt: its top folder and one folder
  down, so a stick is never walked.

Overlays are the operator's own GeoJSON (zones, areas) in data/user/overlays/ (a
user-file area since 2026-10-09; data/maps/overlays/ moves there once, at start),
drawn over whichever map is shown; named like a map, never by a path.

A map is named by its source and a name ("state.washington"), never by a path:
a name is looked up among the files a source has, so no request builds a path.
Each archive's header and metadata say what it is: the base style draws
OpenMapTiles only, so any other schema is "other" and a page can say so
instead of drawing a blank map.
"""
import json
import os
import re
import shutil
import struct
import zlib
from pathlib import Path

from oasis.common import paths

GRAYWOLF_DIR_ENV = "OASIS_GRAYWOLF_TILES"
GRAYWOLF_DIR = "/var/lib/graywolf/tiles"
USB_ROOTS_ENV = "OASIS_USB_ROOTS"           # os.pathsep-separated, in place of the mounts (tests)
USB_UNDER = ("/media/", "/mnt/")
SOURCES = ("graywolf", "station", "usb")
NAME = re.compile(r"^[A-Za-z0-9._-]+$")
UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")
EXT = ".pmtiles"
OVERLAY_EXT = ".geojson"
# GrayWolf's folders, most detailed first; its top folder (the world) last.
GROUP_RANK = {"state": 0, "country": 1}

HEADER_LEN = 127
MAGIC = b"PMTiles"
METADATA_LIMIT = 4 << 20        # compressed or not: more is not a map, and never read
COMPRESSION_NONE, COMPRESSION_GZIP = 1, 2
TILE_MVT = 1
# The layers the base style draws from; Protomaps names them earth/roads/places.
OMT_LAYERS = frozenset({"water", "transportation", "place", "boundary"})


def folder(source):
    """The station's own folders; a USB drive is wherever it is mounted (usb_roots)."""
    if source == "graywolf":
        return Path(os.environ.get(GRAYWOLF_DIR_ENV, GRAYWOLF_DIR))
    if source == "station":
        return paths.data_dir() / "maps"
    raise KeyError(source)


def usb_roots():
    """The mounted drives under /media and /mnt (/proc/mounts writes a space as \\040)."""
    if USB_ROOTS_ENV in os.environ:
        return [Path(p) for p in os.environ[USB_ROOTS_ENV].split(os.pathsep) if p]
    try:
        lines = Path("/proc/mounts").read_text().splitlines()
    except OSError:
        return []
    targets = {line.split()[1].replace("\\040", " ") for line in lines if len(line.split()) > 1}
    return sorted(Path(t) for t in targets if t.startswith(USB_UNDER))


def _archives(base):
    """(group, file) for every archive in base and one folder down; group "" for base itself."""
    out = []
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return out
    for e in entries:
        try:
            if e.is_file() and e.name.endswith(EXT):
                out.append(("", e))
            elif e.is_dir() and not e.name.startswith("."):
                out.extend((e.name, f) for f in sorted(e.glob(f"*{EXT}")) if f.is_file())
        except OSError:
            continue
    return out


def _inside(path, base):
    """The file is in base or one folder down, after following any link."""
    try:
        real, root = path.resolve(), base.resolve()
    except OSError:
        return False
    return real.parent == root or real.parent.parent == root


def files(source):
    """[(name, path, group)] of a source, in menu order; a name that cannot be written in a URL is left out."""
    if source == "usb":
        bases = [(UNSAFE.sub("_", r.name) or "usb", r, r.name) for r in usb_roots()]
    elif source in SOURCES:
        bases = [("", folder(source), "")]
    else:
        return []
    out, taken = [], set()
    for prefix, base, label in bases:
        for group, path in _archives(base):
            stem = path.name[:-len(EXT)]
            if source == "station" and group:
                continue                    # data/maps holds its maps at the top
            parts = [prefix, UNSAFE.sub("_", group) if group else "", stem]
            name = ".".join(p for p in parts if p)
            if not NAME.match(name) or name in taken or not _inside(path, base):
                continue
            taken.add(name)
            out.append((name, path, group if source == "graywolf" else label))
    if source == "graywolf":
        out.sort(key=lambda x: (GROUP_RANK.get(x[2], 2) if x[2] else 3, x[0]))
    return out


def resolve(source, name):
    """The archive a source calls name, or None."""
    if source not in SOURCES or not NAME.match(name or ""):
        return None
    return next((path for n, path, _g in files(source) if n == name), None)


def listing():
    """Every readable map in every source, each with what its header says."""
    out = []
    for source in SOURCES:
        for name, path, group in files(source):
            try:
                size = path.stat().st_size
            except OSError:
                continue
            out.append({"source": source, "name": name, "label": path.name[:-len(EXT)], "group": group,
                        "size": size, "url": f"/api/maps/{source}/{name}{EXT}", **describe(path)})
    return out


def overlays_dir():
    """The overlays' folder: the user-file area "overlays"."""
    return paths.data_dir() / "user" / "overlays"


def move_old_overlays():
    """Overlays from where they lived before 2026-10-09 (data/maps/overlays/) into
    their area, once: never over a file there; the old folder removed when empty.
    (moved, kept) names."""
    old, new = folder("station") / "overlays", overlays_dir()
    moved, kept = [], []
    try:
        entries = sorted(p for p in old.iterdir() if p.is_file() and not p.is_symlink())
    except OSError:
        return moved, kept
    for path in entries:
        if (new / path.name).exists():
            kept.append(path.name)
            continue
        new.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(new / path.name))
        moved.append(path.name)
    try:
        old.rmdir()
    except OSError:
        pass                                      # something is still there: left as it is
    return moved, kept


def overlay_files():
    """[(name, path)] of the overlays' folder, by name; a link out of it or a name
    that cannot be written in a URL is left out."""
    base = overlays_dir()
    try:
        entries = sorted(base.glob(f"*{OVERLAY_EXT}"))
    except OSError:
        return []
    out = []
    for path in entries:
        name = path.name[:-len(OVERLAY_EXT)]
        try:
            ok = path.is_file() and path.resolve().parent == base.resolve()
        except OSError:
            ok = False
        if ok and NAME.match(name) and not name.startswith("."):
            out.append((name, path))
    return out


def overlay(name):
    """The overlay called name, or None."""
    if not NAME.match(name or ""):
        return None
    return next((path for n, path in overlay_files() if n == name), None)


def overlays():
    return [{"name": n, "size": path.stat().st_size, "url": f"/api/maps/overlays/{n}{OVERLAY_EXT}"}
            for n, path in overlay_files()]


def free_bytes(source="station"):
    base = folder(source)
    base.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(base).free


def describe(path):
    """kind ("omt", "other" or "unreadable") and, when readable, bounds, center and zooms."""
    try:
        with open(path, "rb") as f:
            header = parse_header(f.read(HEADER_LEN))
            f.seek(header["metadata_offset"])
            raw = f.read(header["metadata_length"])
        metadata = parse_metadata(raw, header["internal_compression"])
        layers = {layer.get("id") for layer in metadata.get("vector_layers") or [] if isinstance(layer, dict)}
    except (OSError, ValueError, TypeError, EOFError, zlib.error):
        return {"kind": "unreadable"}
    kind = "omt" if header["tile_type"] == TILE_MVT and OMT_LAYERS <= layers else "other"
    return {"kind": kind, "bounds": header["bounds"], "center": header["center"],
            "minzoom": header["minzoom"], "maxzoom": header["maxzoom"]}


def parse_header(data):
    """The PMTiles v3 header: 127 bytes, little-endian, positions in 1e-7 degrees."""
    if len(data) < HEADER_LEN or data[:7] != MAGIC or data[7] != 3:
        raise ValueError("not a PMTiles v3 archive")
    offset, length = struct.unpack_from("<QQ", data, 24)
    if length > METADATA_LIMIT:
        raise ValueError("metadata too large")
    compression, _tile_compression, tile_type, minzoom, maxzoom = struct.unpack_from("<5B", data, 97)
    w, s, e, n = (v / 1e7 for v in struct.unpack_from("<4i", data, 102))
    center_zoom = data[118]
    lon, lat = (v / 1e7 for v in struct.unpack_from("<2i", data, 119))
    return {"metadata_offset": offset, "metadata_length": length, "internal_compression": compression,
            "tile_type": tile_type, "minzoom": minzoom, "maxzoom": maxzoom,
            "bounds": [w, s, e, n], "center": [lon, lat, center_zoom]}


def parse_metadata(raw, compression):
    """The JSON metadata section; gzip and none are the compressions the stdlib reads."""
    if compression == COMPRESSION_GZIP:
        inflate = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = inflate.decompress(raw, METADATA_LIMIT)
        if inflate.unconsumed_tail:
            raise ValueError("metadata too large")
    elif compression != COMPRESSION_NONE:
        raise ValueError(f"metadata compression {compression}")
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError("metadata is not an object")
    return doc


def _pb(field, data):
    """One length-delimited protobuf field."""
    out, n = bytearray([field << 3 | 2]), len(data)
    while n >= 0x80:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out) + data


def empty_glyphs(stack, glyph_range):
    """A glyph range with no glyphs, as openmaptiles/fonts ships for a range its font
    lacks. MapLibre drops a whole tile when a label needs a range it cannot load, so a
    range the station does not ship is answered with this, never a 404."""
    return _pb(1, _pb(1, stack.encode()) + _pb(2, glyph_range.encode()))
