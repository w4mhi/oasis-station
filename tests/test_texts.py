"""The language files and their users agree.

- Every key used is defined in English; every English key is used.
- A translation has only keys English has, with the same placeholders and,
  for .html keys, the same tags. A language marked _complete has every key.
- Plugin and country-pack files hold only their own keys.
- No operator-facing word is written into a UI page or its code: it comes
  from a key. Documents (the handbook, the quick references, the repeater
  guide) are whole pages and are translated as pages, not keys.
"""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from oasis.common import announcements, handbook, hardware, layout, paths, station, texts

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"
WEB = SRC / "web"
DOCUMENTS = (WEB / "static" / "handbook", WEB / "static" / "quick-ref", WEB / "static" / "repeater-guide",
             # The US pack is English throughout: none of its pages is translated.
             SRC / "countries" / "us" / "web")
# Third-party libraries, byte for byte as upstream ships them: not ours to key.
# MapLibre's control words reach it as a locale (js/map/engine.js).
VENDOR = WEB / "vendor"
PLACEHOLDER = re.compile(r"\{(\w+)\}")
TAG = re.compile(r"<(/?[a-zA-Z][\w-]*)")
CEDILLA = re.compile("[şţŞŢ]")

# Words that are the same in every language: names, symbols and abbreviations.
# Anything else written into a UI page is a missed key.
INVARIANT = {
    "OASIS", "GPS", "CPU", "RAM", "UTC", "RST", "HDOP", "N0CALL", "MHz", "kHz", "GHz", "Ah", "Wh",
    "Wi-Fi", "APRS", "ADS-B", "WINLINK", "SAT", "NWR", "RX", "ICS-309", "dBFS",
}


def _words(text):
    """The words in a piece of text that would need translating: not names or
    symbols in INVARIANT, not model numbers (RG-8X, ICS-309), not ${...}."""
    text = re.sub(r"\$\{[^}]*\}", " ", text)
    tokens = re.findall(r"[A-Za-z0-9][\w'-]*", text)
    return [w for w in tokens if re.search(r"[A-Za-z]{2}", w) and not re.search(r"\d", w) and w not in INVARIANT]


def _is_document(path):
    """A document, or a feature's handbook page (<feature>/web/handbook/)."""
    return any(d in path.parents for d in DOCUMENTS) or ("web", "handbook") in zip(path.parts, path.parts[1:])


def _files(*suffixes):
    for path in SRC.rglob("*"):
        if path.suffix in suffixes and "__pycache__" not in path.parts and VENDOR not in path.parents:
            yield path


def _ui_files(*suffixes):
    return [p for p in _files(*suffixes) if not _is_document(p)]


def _strip_comments(text, suffix):
    # A key named in a comment is documentation, not a use.
    if suffix == ".html":
        return re.sub(r"<!--.*?-->", "", text, flags=re.S)
    if suffix == ".py":
        return re.sub(r"(^|\s)#[^\n]*", r"\1", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(^|\s)//[^\n]*", r"\1", text)


# ── What the code uses ────────────────────────────────────────────────────────

ATTR = re.compile(r'data-(?:placeholder|title|text|html|aria-label)="([^"]+)"')
JS_CALL = re.compile(r"""\bt\(\s*['"`]([a-z0-9_.-]+)['"`]""")
PY_RENDER = re.compile(r"""\brender\(\s*f?["']([a-z0-9_.]+)["']""")
PY_CODE = re.compile(r"""(?:\b(?:fail\([^"'\n]*?,|Refused\(|InvalidSetting\(|DeviceError\(|CallError\()|["']code["']:)\s*["']([a-z0-9_.]+)["']""")
QUOTED = re.compile(r"""['"`]([a-z0-9_-]+(?:\.[a-z0-9_-]+)+)['"`]""")


def _plural_base(key, table):
    base, _, form = key.rpartition(".")
    return base if form in ("zero", "one", "two", "few", "many", "other") and f"{base}.other" in table else None


def _defined(key, table):
    return key in table or f"{key}.other" in table


def used_keys():
    """{key: where} for every key a page, a script or the server names."""
    found = {}
    for path in _files(".html", ".js"):
        text = _strip_comments(path.read_text(), path.suffix)
        for key in ATTR.findall(text) + JS_CALL.findall(text):
            found.setdefault(key, path.relative_to(SRC))
    for path in _files(".py"):
        text = _strip_comments(path.read_text(), ".py")
        for key in PY_RENDER.findall(text):
            found.setdefault(key, path.relative_to(SRC))
        for code in PY_CODE.findall(text):
            found.setdefault(f"error.{code}", path.relative_to(SRC))
    return found


def implied_keys():
    """Keys the definitions imply rather than the code naming them."""
    keys = set()
    doc = layout.definition()
    keys |= {f"layout.panel.{p['id']}{part}" for p in doc["panels"] for part in ("", ".label", ".meta")}
    keys |= {f"layout.group.{g['id']}" for g in doc["groups"]}
    keys |= {f"layout.group.{g['id']}.{k['id']}{part}" for g in doc["groups"] for k in g.get("links", []) for part in ("", ".meta")}
    for sec in doc["nav"]:
        keys.add(f"layout.nav.{sec['key']}")
        for item in sec["items"]:
            keys |= {f"layout.nav.{sec['key']}.{item['id']}", f"layout.nav.{sec['key']}.{item['id']}.meta"}
    keys |= {f"layout.service.{c['id']}" for c in doc["service_cards"]}
    # The handbook's sidebar: its groups and every page's title (common/handbook.py).
    from oasis.common import features as _features
    keys |= {f"handbook.group.{g}" for g in handbook.definition()["groups"]}
    keys |= {e["key"] for e in handbook.entries(set(_features.manifests()))}
    for key, spec in station.template()["fields"].items():
        keys.add(f"station.field.{key}")
        if spec["type"] == "choice" and "choices" in spec:
            keys |= {f"station.{key}.{c}" for c in spec["choices"]}
    keys |= {f"hardware.service.{s}" for s in hardware.services()}
    # RDS's programme types, Europe's and North America's (RBDS), 0..31 by the standard (receiver/rds.js).
    keys |= {f"receiver.rds.pty.{table}.{n}" for table in ("rds", "rbds") for n in range(32)}
    # A message is named by its owner's announcements.json (common/announcements.py).
    for path in paths.configuration_dir().glob(f"*/{announcements.FILE}"):
        keys |= {row["say"] for row in announcements.own(path.parent.name)}
        keys |= {f"{path.parent.name}.announce.{row['id']}" for row in announcements.own(path.parent.name)}   # Setup's name for it
    keys |= {spec["inside_note"] for spec in hardware.services().values() if spec.get("inside_note")}
    for kind, spec in hardware.kinds().items():
        keys.add(f"hardware.{kind}")
        # A setting another panel edits (editor: RADIO's SETUP) is never named by STATION.
        keys |= {f"hardware.{kind}.{p}" for p, ps in spec.get("params", {}).items() if not ps.get("editor")}
        keys |= {f"hardware.{kind}.model.{m}" for m in spec.get("models", {})}
        if len(spec.get("ports", [])) > 1:
            keys |= {f"hardware.{kind}.port.{p['id']}" for p in spec["ports"]}
    from oasis.common import features
    for f in features.future():                             # planned hardware: Setup names it
        keys |= {f"setup.future.{f['id']}.title", f"setup.future.{f['id']}.summary"}
    for m in features.manifests().values():                 # a file area named after its feature (files.js names it)
        keys |= {f"{root}.files.root" for root in m.get("roots", []) if root == m["id"]}
    for prefix, _folder in texts.owners():
        if prefix in features.manifests():                  # a plugin or a country pack: Setup names it
            keys |= {f"{prefix}.title", f"{prefix}.summary"}
    for fid, m in features.manifests().items():             # its datasets: the DATA card names them
        keys |= {f"{fid}.data.{d['id']}" for d in m.get("data", [])}
    for fid, m in features.manifests().items():             # what it says aloud: SOUND's drawer names it
        keys |= {f"{fid}.speak.{s['kind']}" for s in m.get("speaks", []) if s["kind"] != "bell"}
        keys |= {f"{fid}.speak.{s['kind']}.kiosk" for s in m.get("speaks", []) if s.get("kiosk_text")}
    for oid, o in features.options().items():               # an option: Setup names it too, and its datasets
        keys |= {f"{oid}.title", f"{oid}.summary"} | {f"{oid}.data.{d['id']}" for d in o.get("data", [])}
    for nid, n in features.nodes().items():                 # "caution": Setup shows its text before install
        keys |= {f"{nid}.caution"} if n.get("caution") else set()
    return keys


def literal_keys(table):
    """Quoted strings in scripts and server code that are keys: a table of keys
    passed to t() or to a *_text placeholder later."""
    found = set()
    for path in _files(".js", ".py"):
        found |= {k for k in QUOTED.findall(_strip_comments(path.read_text(), path.suffix)) if _defined(k, table)}
    return found


def test_every_used_key_is_defined():
    table = texts.table("en")
    missing = {k: str(p) for k, p in used_keys().items() if not _defined(k, table)}
    missing |= {k: "implied by a definition" for k in implied_keys() if not _defined(k, table)}
    assert not missing, missing


def test_every_defined_key_is_used():
    table = texts.table("en")
    used = set(used_keys()) | implied_keys() | literal_keys(table)
    unused = [k for k in table if k not in used and _plural_base(k, table) not in used]
    assert not unused, unused


def test_markup_names_html_keys_only_through_data_html():
    for path in _ui_files(".html", ".js"):
        text = _strip_comments(path.read_text(), path.suffix)
        for key in re.findall(r'data-html="([^"]+)"', text):
            assert key.endswith(".html"), f"{path.relative_to(SRC)}: data-html names {key}"
        for key in re.findall(r'data-(?:text|title|placeholder|aria-label)="([^"]+)"', text):
            assert not key.endswith(".html"), f"{path.relative_to(SRC)}: {key} is markup, use data-html"


# ── The language files ────────────────────────────────────────────────────────

def _files_for(lang):
    """(owner prefix or None, path) for every file of one language."""
    out = [(None, SRC / "configuration" / "core" / "languages" / f"{lang}.json")]
    out += [(prefix, folder / f"{lang}.json") for prefix, folder in texts.owners()
            if (folder / f"{lang}.json").is_file()]
    return out


def _meta(lang):
    return json.loads((SRC / "configuration" / "core" / "languages" / f"{lang}.json").read_text())


def test_english_is_the_reference_and_first():
    langs = texts.languages()
    assert langs[0]["code"] == "en"
    assert {"en", "ro"} <= {lang["code"] for lang in langs}
    for lang in langs:
        assert lang["name"] and "other" in lang["plural"], lang


def test_each_owner_holds_only_its_own_keys():
    prefixes = [p for p, _ in texts.owners()]
    for lang in texts.codes():
        for owner, path in _files_for(lang):
            for key in texts._strip(json.loads(path.read_text())):
                if owner is None:
                    assert not any(key.startswith((f"{p}.", f"error.{p}.")) for p in prefixes), (path.name, key)
                else:
                    assert key.startswith((f"{owner}.", f"error.{owner}.")), (str(path), key)


def test_translations_have_only_english_keys():
    en = texts.own("en")
    for lang in texts.codes():
        if lang == "en":
            continue
        forms = _meta(lang)["_plural"]
        for key in texts.own(lang):
            base = key.rpartition(".")[0]
            plural = key.rpartition(".")[2] in forms and f"{base}.other" in en
            assert key in en or plural, (lang, key)


def test_translations_keep_the_placeholders():
    en = texts.own("en")
    for lang in texts.codes():
        if lang == "en":
            continue
        for key, value in texts.own(lang).items():
            mine = set(PLACEHOLDER.findall(value))
            if key in en and not key.endswith((".one", ".few", ".many", ".two", ".zero")):
                assert mine == set(PLACEHOLDER.findall(en[key])), (lang, key)
            else:   # a plural form may spell its number out, never add a new one
                base = key.rpartition(".")[0]
                assert mine <= set(PLACEHOLDER.findall(en[f"{base}.other"])), (lang, key)


def test_html_keys_keep_their_tags_and_others_have_none():
    # A message the voice says (".say.") keeps its sound tags too: <morse>, <chime/>,
    # <pause/> (tests/test_announcements.py holds which).
    en = texts.own("en")
    for lang in texts.codes():
        for key, value in texts.own(lang).items():
            if key.endswith(".html") or ".say." in key:
                base = en.get(key, en.get(f"{key.rpartition('.')[0]}.other"))        # a plural form another language adds
                assert TAG.findall(value) == TAG.findall(base), (lang, key)
            elif not key.endswith(".placeholder"):
                # No markup: a "<" opening a tag. A bare "<10" is words (MONITOR's legend).
                assert not TAG.search(value), (lang, key)


def test_complete_languages_have_every_key():
    en = texts.own("en")
    for lang in texts.codes():
        meta = _meta(lang)
        if lang == "en" or not meta.get("_complete"):
            continue
        mine = texts.own(lang)
        missing = []
        # A country pack that ships no file in this language is not translated
        # by design (the US pack: English only); everything else must be.
        from oasis.common import features
        untranslated = tuple(f"{prefix}." for prefix, folder in texts.owners()
                             if features.manifest(prefix).get("kind") == "country" and not (folder / f"{lang}.json").is_file())
        for key in en:
            if key.startswith(untranslated) or key.startswith(tuple("error." + p for p in untranslated)):
                continue
            base, _, form = key.rpartition(".")
            if form in ("one", "other") and f"{base}.other" in en:
                missing += [f"{base}.{f}" for f in meta["_plural"] if f"{base}.{f}" not in mine]
            elif key not in mine:
                missing.append(key)
        assert not missing, (lang, sorted(set(missing)))


def test_plural_keys_come_in_every_form_their_language_uses():
    for lang in texts.codes():
        forms = _meta(lang)["_plural"]
        mine = texts.own(lang)
        bases = {k.rpartition(".")[0] for k in mine if k.rpartition(".")[2] in forms and k.endswith(".other")}
        for base in bases:
            for form in forms:
                assert f"{base}.{form}" in mine, (lang, base, form)


def test_romanian_uses_comma_below_letters():
    for key, value in texts.own("ro").items():
        assert not CEDILLA.search(value), key


def test_romanian_addresses_the_operator_informally():
    # His choice, 2026-12-23: "Introdu", "Elimini…?", "fișierele tale".
    formal = re.compile(r"\b(?:dumneavoastră|dvs|sunteți|puteți|aveți|vedeți|vă|alegeți|apăsați|introduceți|scrieți|deschideți"
                        r"|porniți|puneți|verificați|setați|ștergeți|conectați-\w+|faceți|atingeți|încercați|căutați)\b", re.I)
    found = [k for _, f in _files_for("ro") for k, v in json.loads(f.read_text()).items() if formal.search(str(v))]
    assert found == []


def test_no_real_people_as_examples():
    # A callsign-shaped example is N0CALL. The two real ones are the author's
    # signature and a formula's source, both credits rather than examples.
    allowed = {"N0CALL", "W4MHI", "K4SWL"}
    for lang in texts.codes():
        for key, value in texts.own(lang).items():
            for call in re.findall(r"\b[A-Z]{1,2}[0-9][A-Z]{1,3}\b", value):
                assert call in allowed, (lang, key, call)


# ── No words outside the language files ──────────────────────────────────────

class _TextFinder(HTMLParser):
    """Text nodes and labelling attributes that are not filled from a key."""

    SKIP = {"script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        keyed = "data-text" in a or "data-html" in a
        for name in ("title", "placeholder", "aria-label", "alt"):
            if a.get(name) and _words(a[name]):
                self.found.append(f'{name}="{a[name]}"')
        if tag not in ("br", "hr", "input", "img", "meta", "link"):
            self.stack.append((tag, keyed))

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        if any(tag in self.SKIP or keyed for tag, keyed in self.stack):
            return
        if _words(data):
            self.found.append(data.strip()[:60])


def test_no_words_written_into_ui_markup():
    problems = []
    for path in _ui_files(".html"):
        finder = _TextFinder()
        finder.feed(path.read_text())
        problems += [f"{path.relative_to(SRC)}: {x}" for x in finder.found]
    assert not problems, "\n".join(problems)


# In code: words between tags in a markup string, and words handed straight to
# what the operator reads.
JS_MARKUP_WORDS = re.compile(r">\s*([A-Za-z][A-Za-z' -]*[a-z])\s*<")
# The pages' own helpers count too: text(id, s), say(id, s), message(s), setStatus(s).
JS_DIRECT = re.compile(
    r"""(?:textContent\s*=|title\s*[:=]|label\s*:|placeholder\s*[:=]"""
    r"""|\b(?:toast|confirm|prompt|alert|showToast|message|setStatus)\(|\b(?:text|say)\(\s*[^,()]+,)"""
    r"""\s*['"`]([^'"`]*[A-Za-z]{3}[^'"`]*)['"`]""")


def test_no_words_written_into_ui_code():
    problems = []
    for path in _ui_files(".js"):
        text = _strip_comments(path.read_text(), ".js")
        for n, line in enumerate(text.splitlines(), 1):
            for words in JS_MARKUP_WORDS.findall(line):
                if _words(words):
                    problems.append(f"{path.relative_to(SRC)}:{n} >{words}<")
            for value in JS_DIRECT.findall(line):
                if "${" in value or re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+)+", value):
                    continue
                if _words(value):
                    problems.append(f"{path.relative_to(SRC)}:{n} {value[:60]}")
    assert not problems, "\n".join(problems)


def test_a_changed_language_file_is_read_again(tmp_path, monkeypatch):
    # A deployed translation shows without restarting oasis-web.
    (tmp_path / "en.json").write_text('{"_name": "English", "_plural": ["one", "other"], "a": "old"}')
    monkeypatch.setattr(texts, "_languages_dir", lambda: tmp_path)
    monkeypatch.setattr(texts, "owners", lambda: [])
    texts.reload()
    try:
        assert texts.table("en")["a"] == "old"
        (tmp_path / "en.json").write_text('{"_name": "English", "_plural": ["one", "other"], "a": "newer"}')
        assert texts.table("en")["a"] == "old"            # within CHECK_S: not looked at
        texts._seen["at"] -= texts.CHECK_S
        assert texts.table("en")["a"] == "newer"
    finally:
        monkeypatch.undo()
        texts.reload()
