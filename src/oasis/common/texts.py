"""Operator-facing text in every language oasis speaks.

Each language is one file per owner:

    configuration/core/languages/<lang>.json   the core
    configuration/<id>/languages/<lang>.json   a plugin (every key starts "<id>.")
                                               or a country pack ("<cc>.")

This module is the one reader of every owner's languages/: it assembles them.

English is the reference: every key exists in English, and a key a language has
not translated yet falls back to it, so a gap reads as English, never as a bare
key. The languages oasis offers are the core files present; a plugin or pack
file for any other language is ignored.

Placeholders are {name}. A placeholder named *_text holds a key, not a value,
and is replaced by that key's text: an error says "{field_text} must be a
number" and the field's name arrives in the station's language. A plural key
has one variant per category its language uses (.one/.other in English,
.one/.few/.other in Romanian); the browser picks one with Intl.PluralRules.

The server renders what it sends (panel titles, navigation, feature names,
errors); the browser renders its own markup and messages. Both read this table.

The table is cached, and the cache is dropped when any language file changes
(checked at most every CHECK_S): a deployed translation shows on the next page
load, without restarting oasis-web.
"""
import json
import re
import time
from functools import lru_cache
from pathlib import Path

from oasis.common import paths

REFERENCE = "en"
PLACEHOLDER = re.compile(r"\{(\w+)\}")
CHECK_S = 2.0
_seen = {"at": None, "stamp": None}


def _languages_dir():
    return paths.config("core", "languages")


def _read(path):
    with open(path) as f:
        return json.load(f)


def _strip(doc):
    return {k: v for k, v in doc.items() if not k.startswith("_")}


def _stamp():
    """(path, mtime, size) for every language file: what the cache was built from."""
    files = list(_languages_dir().glob("*.json"))
    for _prefix, folder in owners():
        files.extend(folder.glob("*.json"))
    out = []
    for path in sorted(files):
        try:
            st = path.stat()
        except OSError:
            continue
        out.append((str(path), st.st_mtime_ns, st.st_size))
    return tuple(out)


def _fresh(clock=time.monotonic):
    """Drop the caches if a language file was added, removed or changed."""
    now = clock()
    if _seen["at"] is not None and now - _seen["at"] < CHECK_S:
        return
    _seen["at"] = now
    stamp = _stamp()
    if stamp != _seen["stamp"]:
        _seen["stamp"] = stamp
        _languages.cache_clear()
        _table.cache_clear()


def reload():
    """Forget every cached table now (tests, and anything that just wrote a file)."""
    _seen["at"] = None
    _seen["stamp"] = None
    _languages.cache_clear()
    _table.cache_clear()


def languages():
    """[{"code", "name", "plural"}] for every core language file, English first.
    The name is the language's own name for itself: a picker shows "Română" to
    someone who cannot read the English word for it."""
    _fresh()
    return _languages()


@lru_cache(maxsize=1)
def _languages():
    found = []
    for path in sorted(_languages_dir().glob("*.json")):
        doc = _read(path)
        found.append({"code": path.stem, "name": doc["_name"], "plural": doc["_plural"]})
    found.sort(key=lambda lang: (lang["code"] != REFERENCE, lang["code"]))
    return found


def codes():
    return [lang["code"] for lang in languages()]


def owners():
    """(prefix, languages folder) for every plugin and country pack that has
    text: configuration/<id>/languages/. The prefix is the owner: "ap_fallback", "us"."""
    base = paths.configuration_dir()
    return [(folder.name, folder / "languages") for folder in sorted(base.iterdir())
            if folder.name != "core" and (folder / "languages").is_dir()]


def own(lang):
    """{key: text} from every file in one language, without the English fallback."""
    path = _languages_dir() / f"{lang}.json"
    out = _strip(_read(path)) if path.is_file() else {}
    for _prefix, folder in owners():
        path = folder / f"{lang}.json"
        if path.is_file():
            out.update(_strip(_read(path)))
    return out


def table(lang=REFERENCE):
    """The whole table for a language: English, overlaid with the language."""
    _fresh()
    return _table(lang)


@lru_cache(maxsize=None)
def _table(lang):
    merged = own(REFERENCE)
    if lang != REFERENCE and lang in [x["code"] for x in _languages()]:
        merged.update(own(lang))
    return merged


def current():
    """The station's language, or English when there is no station yet."""
    if not paths.data_dir().is_dir():
        return REFERENCE
    from oasis.common import db          # db imports station, which imports this
    conn = db.connect()
    try:
        lang = db.station_settings(conn).get("language")
    finally:
        conn.close()
    return lang if lang in codes() else REFERENCE


def render(key, lang=None, **values):
    """A key's text with its placeholders filled, for what the server sends.
    Plurals are the browser's: no key the server renders is plural."""
    texts = table(lang or current())
    raw = texts.get(key, key)

    def fill(m):
        name = m.group(1)
        if name not in values:
            return m.group(0)
        value = values[name]
        if name.endswith("_text"):
            return texts.get(value, value)
        return str(value)
    return PLACEHOLDER.sub(fill, raw)


class CodedError(ValueError):
    """An error the operator may read: code names its message (error.<code> in
    the language files) and values fill it. str() is the English, for logs; the
    server answers in the station's language."""

    def __init__(self, code, **values):
        self.code = code
        self.values = values
        super().__init__(render(f"error.{code}", REFERENCE, **values))
