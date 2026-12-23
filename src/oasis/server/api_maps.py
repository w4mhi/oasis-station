"""The station's offline maps (common/maps.py).

  GET /api/maps                                 every source's archives, with their kind
  GET /api/maps/<source>/<name>.pmtiles         one archive, byte ranges (206)
  GET /api/maps/overlays                        the operator's GeoJSON overlays (data/user/overlays/)
  GET /api/maps/overlays/<name>.geojson         one overlay
  GET /api/maps/layers                          what installed plugins draw (manifest "map_layers")
  PUT /api/maps/station/<name>.pmtiles[?replace=1]
                                                an archive uploaded from the browser into data/maps/
  GET /vendor/fonts/<font>/<lo>-<hi>.pbf        a glyph range: the vendored file, else an empty
                                                range for a font the station has (never a 404)

No path parameter: a map is a source and a name, looked up among that source's files.
"""
import os
import tempfile
import time
from pathlib import Path

from flask import Blueprint, Response, jsonify, request, send_file, send_from_directory

from oasis.common import layout, maps, paths
from oasis.server.errors import fail

bp = Blueprint("maps", __name__)
CHUNK = 1 << 20
SPARE = 256 << 20       # an upload leaves this much of the disk free
STALE_PART_S = 3600     # a partial upload this old was cut off (a power cut): swept


@bp.get("/api/maps")
def listing():
    return jsonify({"ok": True, "maps": maps.listing()})


@bp.get("/api/maps/layers")
def layer_listing():
    return jsonify({"ok": True, "layers": layout.map_layers()})


@bp.get("/api/maps/overlays")
def overlay_listing():
    return jsonify({"ok": True, "overlays": maps.overlays()})


@bp.get("/api/maps/overlays/<name>.geojson")
def overlay(name):
    path = maps.overlay(name)
    if path is None:
        return fail(404, "maps.no_overlay")
    return send_file(path, mimetype="application/geo+json", conditional=True)


@bp.get("/api/maps/<source>/<name>.pmtiles")
def archive(source, name):
    if source not in maps.SOURCES:
        return fail(404, "maps.unknown_source")
    if not maps.NAME.match(name):
        return fail(404, "maps.bad_name")
    path = maps.resolve(source, name)
    if path is None:
        return fail(404, "maps.not_found")
    # pmtiles.js reads the archive in byte ranges; conditional=True answers them with 206.
    return send_file(path, mimetype="application/octet-stream", conditional=True)


@bp.put("/api/maps/<source>/<name>.pmtiles")
def upload(source, name):
    """The body is the archive itself, streamed to disk (never through /tmp, which is RAM
    on Pi OS); kept only when whole and a PMTiles archive."""
    if source != "station":
        return fail(405, "maps.read_only")
    if not maps.NAME.match(name) or name.startswith("."):
        return fail(400, "maps.bad_name")
    length = request.content_length
    if not length:
        return fail(411, "maps.length_required")
    base = maps.folder("station")
    dest = base / f"{name}{maps.EXT}"
    if dest.exists() and request.args.get("replace") != "1":
        return fail(409, "maps.exists")
    if length + SPARE > maps.free_bytes("station"):
        return fail(507, "maps.no_space")
    _sweep_parts(base)
    # Its own partial file per upload, beside the map (the rename stays atomic):
    # two uploads of one name never share one (the audit, 2026-10-08).
    fd, part = tempfile.mkstemp(dir=base, prefix=f".{name}.", suffix=".part")
    part = Path(part)
    got = 0
    try:
        with os.fdopen(fd, "wb") as f:
            while True:
                chunk = request.stream.read(CHUNK)
                if not chunk:
                    break
                got += len(chunk)
                if got > length:
                    break
                f.write(chunk)
        if got != length:
            return fail(400, "maps.incomplete")
        if maps.describe(part)["kind"] == "unreadable":
            return fail(400, "maps.not_pmtiles")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return jsonify({"ok": True, "map": next((m for m in maps.listing()
                                             if m["source"] == "station" and m["name"] == name), None)})


def _sweep_parts(base, now=None):
    """Delete partial uploads older than an hour: what a power cut left behind."""
    now = time.time() if now is None else now
    for old in base.glob(".*.part"):
        try:
            if now - old.stat().st_mtime > STALE_PART_S:
                old.unlink()
        except OSError:
            pass


@bp.get("/vendor/fonts/<stack>/<int:lo>-<int:hi>.pbf")
def glyphs(stack, lo, hi):
    fonts = paths.web_root() / "vendor" / "fonts"
    shipped = {p.name for p in fonts.iterdir() if p.is_dir()}
    if lo % 256 or hi != lo + 255 or hi > 0xFFFF or stack not in shipped:
        return fail(404, "not_found")
    name = f"{lo}-{hi}.pbf"
    if (fonts / stack / name).is_file():
        return send_from_directory(fonts / stack, name, mimetype="application/x-protobuf")
    return Response(maps.empty_glyphs(stack, f"{lo}-{hi}"), mimetype="application/x-protobuf")

