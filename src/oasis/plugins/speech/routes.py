"""The speech plugin's routes in oasis-web.

  GET  /api/speech/say?text=&kind=  audio/wav (HEAD warms the cache); 400 for
                                    text it will not say, 503 when it cannot
  GET  /api/speech/status           the voice and the cache, every key always
  GET  /api/speech/settings         {quiet_from, quiet_to}
  PUT  /api/speech/settings         change either

No POST for speech: a GET is cacheable, and the text is short and checked.
"""
from flask import Blueprint, jsonify, request, send_file

from oasis.common import paths
from oasis.plugins.speech import settings, synth
from oasis.server.errors import fail

bp = Blueprint("speech", __name__)


def _settings_path():
    return paths.data_dir() / "speech" / settings.FILE


@bp.route("/api/speech/say", methods=["GET", "HEAD"])
def say():
    text, kind = request.args.get("text", ""), request.args.get("kind")
    try:
        wav = synth.synthesize(text, kind)
    except synth.Refused as e:
        return fail(e.status, e.code, max=synth.MAX_TEXT_CHARS)
    # An explicit ETag: the default one carries the mtime, which every hit touches.
    return send_file(wav, mimetype="audio/wav", conditional=True, etag=wav.stem, max_age=86400)


@bp.get("/api/speech/status")
def status():
    return jsonify({"ok": True, **synth.status()})


@bp.get("/api/speech/settings")
def settings_get():
    return jsonify({"ok": True, **settings.load(_settings_path())})


@bp.put("/api/speech/settings")
def settings_put():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return fail(400, "speech.bad_settings")
    try:
        saved = settings.save({**settings.load(_settings_path()), **body}, _settings_path())
    except ValueError:
        return fail(400, "speech.bad_settings")
    return jsonify({"ok": True, **saved})
