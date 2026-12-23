"""The web server: pages from web/ and the JSON API.

web/ is the ONLY directory served. Nothing else in the package, and nothing in
data/, is reachable by URL; old oasis served its whole repo tree, which put
/configuration/station.json on the LAN.

Every state-changing API request must carry `X-OASIS-Request: 1`. oasis serves
an unauthenticated API on the LAN by design, and a browser will not let a
cross-origin page set a custom header without a CORS preflight, which this
server never grants; so the header is what stops a hostile page from driving
the station. It is enforced here, for every route, rather than by a per-route
decorator: old oasis used a decorator, and every mutating route added after the
original pass shipped without it.
"""
import posixpath
import socket
from urllib.parse import quote

from flask import Flask, g, jsonify, redirect, request, send_from_directory

from oasis import __version__
from oasis.common import features, handbook, layout, paths, portable, texts, units, version
from oasis.server import (access, api_access, api_announcements, api_band_plan, api_data, api_diag, api_diag_station, api_events, api_files, api_hardware,
                          api_maps, api_netlog, api_safety, api_setup, api_station, api_status, api_wifi)
from oasis.server.errors import fail

OASIS_REQUEST_HEADER = "X-OASIS-Request"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

# Inline script is forbidden everywhere (no on*= handlers, no <script> bodies).
# Inline STYLE is still allowed: the ported pages use it, and the rule decided
# for oasis is about script.
def _plugin_streams():
    """The ports a shipped plugin's page reads a stream from directly (manifest
    "connect_ports": the receiver's spectrum and audio on 8090, the traffic
    bus on 8088). Without one
    here the browser blocks the stream, with no error on the page."""
    ports = sorted({int(port) for m in features.manifests().values() for port in m.get("connect_ports", [])})
    return "".join(f" http://*:{port} https://*:{port}" for port in ports)


def _plugin_frames():
    """The ports a shipped plugin's panel frames (manifest "frame_ports": Pat's UI on 8082)."""
    ports = sorted({int(port) for m in features.manifests().values() for port in m.get("frame_ports", [])})
    return "".join(f" http://*:{port} https://*:{port}" for port in ports)


CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    # MapLibre runs its workers from a blob: URL it builds and decodes images through blob: URLs.
    "img-src 'self' data: blob:",
    "worker-src 'self' blob:",
    # oasis-state's event stream: same host, its own port (decision #7).
    "connect-src 'self' http://*:8087 https://*:8087" + _plugin_streams(),     # the traffic bus: its plugin's 8088
    # Printing a filled form (ICS) loads the PDF the page built into an
    # off-screen frame: a blob: URL this page made. Without this the frame is
    # refused and Print does nothing (measured on the ICS pages, 2026-10-01).
    "frame-src 'self' blob:"
    # The Web SSH page frames ttyd: same host, its own port.
    f" http://*:{units.WEBSSH_PORT} https://*:{units.WEBSSH_PORT}"
    " http://*:8080 https://*:8080"             # GrayWolf's web UI, framed the same way
    + _plugin_frames(),
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'self'",
])

REVALIDATE_TYPES = ("text/html", "text/javascript", "application/javascript", "text/css")


def create_app():
    app = Flask(__name__, static_folder=None)
    # Definitions are ordered on purpose (station fields, panels, navigation);
    # Flask sorts JSON keys by default and would silently reorder them.
    app.json.sort_keys = False
    web_root = paths.web_root()

    @app.before_request
    def _require_oasis_header():
        if (request.method in MUTATING and request.path.startswith("/api/")
                and request.headers.get(OASIS_REQUEST_HEADER) != "1"):
            return fail(403, "forbidden")
        return None

    @app.after_request
    def _headers(resp):
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        elif resp.mimetype in REVALIDATE_TYPES:
            # Revalidate on every load: a new release must never run against a
            # cached copy of old JS. On a LAN the 304 costs nothing.
            resp.headers["Cache-Control"] = "no-cache"
        # Pat's pages (the winlink plugin's PAT_WEB_DEV_ADDR hook) are Pat's, at Pat's origin.
        if resp.mimetype == "text/html" and not request.path.startswith("/winlink/patui/"):
            resp.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.get("/api/version")
    def api_version():
        # version: this process's; disk: what a page loaded now would run (js/version-mark.js).
        return jsonify({"ok": True, "version": __version__, "disk": version.on_disk(), "hostname": socket.gethostname()})

    @app.get("/api/texts")
    def api_texts():
        # ?lang=: another shipped language's table (the voice reads its own language).
        asked = request.args.get("lang")
        lang = asked if asked in texts.codes() else texts.current()
        plural = next(x["plural"] for x in texts.languages() if x["code"] == lang)
        return jsonify({"ok": True, "lang": lang, "plural": plural, "texts": texts.table(lang)})

    @app.get("/api/layout")
    def api_layout():
        return jsonify({"ok": True, **layout.document()})

    @app.get("/api/handbook")
    def api_handbook():
        # The handbook's sidebar: core's pages and the installed features' (common/handbook.py).
        return jsonify({"ok": True, **handbook.document()})

    app.register_blueprint(api_station.bp)
    app.register_blueprint(api_netlog.bp)
    app.register_blueprint(api_files.bp)
    app.register_blueprint(api_setup.bp)
    app.register_blueprint(api_status.bp)
    app.register_blueprint(api_events.bp)
    app.register_blueprint(api_hardware.bp)
    app.register_blueprint(api_safety.bp)
    app.register_blueprint(api_band_plan.bp)
    app.register_blueprint(api_wifi.bp)
    app.register_blueprint(api_maps.bp)
    app.register_blueprint(api_data.bp)
    app.register_blueprint(api_diag.bp)
    app.register_blueprint(api_diag_station.bp)
    app.register_blueprint(api_announcements.bp)
    app.register_blueprint(api_access.bp)
    _register_plugins(app)
    if not portable.on():                  # a station's jobs and its data's moves; portable has neither
        _record_finished_jobs()
        _move_old_overlays(app)

    @app.get("/favicon.ico")
    def favicon():
        # Browsers ask for it on every page; it answered 404 in every console.
        return send_from_directory(web_root, "favicon.svg", mimetype="image/svg+xml")

    @app.get("/")
    def index():
        return send_from_directory(web_root, "index.html")

    @app.get("/setup")
    @app.get("/setup/")
    def setup_page():
        # Setup is a panel of the dashboard (2.206); old links and ?open=<feature> land there.
        feature = request.args.get("open")
        return redirect("/?panel=setup" + (f"&open={quote(feature)}" if feature else ""))

    @app.get("/<path:path>")
    def web_file(path):
        # A folder URL serves its index.html, the same rule the navigation uses
        # to decide a page exists. send_from_directory refuses any path that
        # escapes web_root.
        if path.endswith("/"):
            path += "index.html"
        return send_from_directory(web_root, path)

    @app.get("/plugins/<plugin>/", defaults={"path": ""})
    @app.get("/plugins/<plugin>/<path:path>")
    @app.get("/countries/<plugin>/", defaults={"path": ""}, endpoint="country_file")
    @app.get("/countries/<plugin>/<path:path>", endpoint="country_file")
    def plugin_file(plugin, path):
        """A plugin's own web files (plugins/<id>/web/), served only while the
        plugin is installed on this station, but for its handbook pages (the
        whole handbook is readable everywhere). A folder URL serves its
        index.html, as web_file does for core pages."""
        if plugin not in features.manifests():
            return "not found", 404
        if plugin not in features.installed_now() and not posixpath.normpath(path).startswith("handbook/"):
            return "not found", 404
        if not request.path.startswith(features.base_url(plugin) + "/"):
            return "not found", 404             # a plugin at /countries/ or a pack at /plugins/
        if path == "" or path.endswith("/"):
            path += "index.html"
        return send_from_directory(features.folder(plugin) / "web", path)

    @app.errorhandler(404)
    def _not_found(_err):
        if request.path.startswith("/api/"):
            return fail(404, "not_found")
        return "not found", 404

    return app


def _record_finished_jobs():
    """Jobs that finished while no page was reading them, recorded now."""
    conn = api_station._open()
    if conn is None:
        return
    try:
        api_setup.record_finished(conn)
        if api_setup.adopt_options(conn):      # an option already in use: oasis-state reads it again
            api_setup._tell("plugins.reload")
        api_setup.install_requirements(conn)   # a plugin installed before it required anything
        api_setup.refresh_stale(conn)          # an update: the plugins' root-owned files, rewritten
    finally:
        conn.close()


def _move_old_overlays(app):
    """The map overlays' old folder, emptied into their user-file area once."""
    from oasis.common import maps
    try:
        moved, kept = maps.move_old_overlays()
    except OSError as exc:
        app.logger.warning("map overlays not moved to data/user/overlays: %s", exc)
        return
    if moved:
        app.logger.warning("map overlays moved to data/user/overlays: %s", ", ".join(moved))
    if kept:
        app.logger.warning("map overlays left in data/maps/overlays (a file of that name is in data/user/overlays): %s",
                           ", ".join(kept))


def _register_plugins(app):
    """Register every plugin's routes; each answers only while its plugin is
    installed. Registering them all at start means installing a plugin from
    Setup needs no server restart."""
    owner = {}
    for plugin_id, m in features.manifests().items():
        if m.get("routes"):
            bp = features.entry(m["routes"])
            owner[bp.name] = plugin_id
            app.register_blueprint(bp)

    @app.before_request
    def _plugin_installed():
        plugin_id = owner.get(request.blueprint)
        if plugin_id and plugin_id not in features.installed_now():
            return fail(404, "plugin_not_installed", plugin_text=f"{plugin_id}.title")
        return None

    @app.before_request
    def _access():
        # Station access (server/access.py): a write's level, then who may.
        if request.url_rule is None or not request.path.startswith("/api/"):
            return None
        lvl = access.level(request.method, request.url_rule.rule, owner.get(request.blueprint))
        g.access_device = None                      # who pressed: the approved device's name, for the routes' events
        if lvl == access.APPROVED:
            g.access_device = access.device_of(request.cookies.get(access.DEVICE_COOKIE), request.remote_addr)
        why = access.allowed(lvl, request.remote_addr, request.cookies.get(access.COOKIE), device=g.access_device)
        if why == access.NO_PIN:
            return fail(403, "access.no_pin")
        if why == access.NEEDS_PIN:
            return fail(401, "access.needs_pin")         # js/access.js asks for the PIN on this code
        if why == access.NEEDS_DEVICE:
            api_access.refused()
            return fail(403, "access.needs_device")      # js/access.js offers REQUEST ACCESS on this code
        return None
