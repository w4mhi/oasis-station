"""The handbook is kept correct (specs/2026-10-21-handbook-spec.md, section 3):
its words are the screen's, its links resolve, every screen has a page and
every page a place, its pictures have their legends, its examples are generic.
Pages not written yet are stubs (stub: true and main data-stub), listed here."""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from oasis.common import features, graph, handbook, layout, texts

SRC = Path(__file__).resolve().parent.parent / "src" / "oasis"
WEB = SRC / "web"
HEADINGS = ["for", "see", "words", "howto", "trouble", "settings", "know"]     # the seven, in order
IMAGES = (".jpg", ".jpeg", ".webp")
FEATURE_IMAGES, ALL_IMAGES = 2 * 1024 * 1024, 15 * 1024 * 1024
# Examples a page may use: never a real station or square (the spec's writing rules).
GENERIC_CALLS = {"N0CALL", "N0ABC", "N0XYZ", "K0ABC"}
GENERIC_GRIDS = {"FN31", "AA00"}
CALL = re.compile(r"\b[AKNW][A-Z]?[0-9][A-Z]{1,3}\b")
GRID = re.compile(r"\b[A-R]{2}[0-9]{2}(?:[a-x]{2})?\b")


def every():
    return handbook.entries(set(features.manifests()))


def file_of(url):
    """A handbook URL's file in the tree (core's or a feature's web/), or None."""
    path = url.split("#")[0].split("?")[0]
    for kind in ("/plugins/", "/countries/"):
        if path.startswith(kind):
            fid, _, rest = path[len(kind):].partition("/")
            return (SRC / kind.strip("/") / fid / "web" / rest) if fid in features.manifests() else None
    return WEB / path.lstrip("/")


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.ui, self.h2, self.imgs = set(), [], [], [], []
        self.markers, self.legend, self.stub = {}, {}, False
        self.text, self._ui, self._skip = [], None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag == "main" and a.get("data-stub") == "true":
            self.stub = True
        if tag == "h2":
            self.h2.append(a.get("id"))
        if tag == "img":
            self.imgs.append(a)
        if "ui" in (a.get("class") or "").split() and a.get("data-key"):
            self._ui = [a["data-key"], ""]
        if "mk" in (a.get("class") or "").split() and a.get("data-n"):
            self.markers.setdefault(self._fig, set()).add(a["data-n"])
        if tag == "figure":
            self._fig = a.get("data-legend")
        if tag == "ol" and "legend" in (a.get("class") or "").split():
            self._legend = a.get("id")
        if tag == "li" and a.get("data-n") and getattr(self, "_legend", None):
            self.legend.setdefault(self._legend, set()).add(a["data-n"])
        if tag in ("script", "style", "title"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "b" and self._ui:
            self.ui.append(tuple(self._ui))
            self._ui = None
        if tag == "ol":
            self._legend = None
        if tag in ("script", "style", "title"):
            self._skip -= 1

    def handle_data(self, data):
        if self._ui:
            self._ui[1] += data
        if not self._skip:
            self.text.append(data)

    _fig = None


def read(path):
    p = Page()
    p.feed(path.read_text())
    return p


def test_every_page_listed_is_there_and_says_whether_it_is_a_stub():
    for e in every():
        path = file_of(e["url"])
        assert path and path.is_file(), e
        assert read(path).stub == e["stub"], f"{e['url']}: stub {e['stub']} in its listing, the page says otherwise"


def test_the_stubs_still_to_write():
    stubs = sorted(e["url"] for e in every() if e["stub"])
    print(f"\n{len(stubs)} handbook pages not written yet:\n  " + "\n  ".join(stubs))
    assert all(e["group"] in handbook.definition()["groups"] for e in every())


def test_a_page_has_the_seven_headings_in_their_order_or_fewer():
    for e in every():
        ids = [i for i in read(file_of(e["url"])).h2]
        if e["group"] == "guides":                  # a guide is steps across screens: its own sections, each named
            assert (e["stub"] or ids) and None not in ids and len(set(ids)) == len(ids), f"{e['url']}: headings {ids}"
            continue
        assert ids == [h for h in HEADINGS if h in ids] and None not in ids, f"{e['url']}: headings {ids}"


def test_every_screen_has_help_and_every_help_lands():
    doc = layout.definition()
    brought = {pid for m in features.manifests().values() for pid in m.get("panels", [])}
    for p in doc["panels"]:
        has_code = p.get("page") or (WEB / "panels" / p["id"] / "panel.js").is_file() or p["id"] in brought
        if has_code:
            assert p.get("help"), f"panel {p['id']} has no HELP"
    for sec in doc["nav"]:
        for item in sec["items"]:
            if item["href"].startswith("/static/handbook/"):
                continue                                  # the handbook itself
            assert item.get("help"), f"page {item['id']} has no HELP"
    index = (WEB / "index.html").read_text()
    assert 'class="sbtn nav ph-help" href="/static/handbook/dashboard.html"' in index      # the dashboard's own, top right
    targets = [p["help"] for p in doc["panels"] if p.get("help")] + ["/static/handbook/dashboard.html"]
    targets += [i["help"] for s in doc["nav"] for i in s["items"] if i.get("help")]
    listed = {e["url"] for e in every()}
    for url in targets:
        page, _, anchor = url.partition("#")
        assert page in listed, f"HELP {url}: not a handbook page"
        if anchor:
            assert anchor in read(file_of(page)).ids, f"HELP {url}: no such anchor"


def test_links_resolve_and_a_feature_links_only_into_what_it_needs():
    for e in every():
        page = read(file_of(e["url"]))
        for href in page.links:
            if href.startswith(("http:", "https:", "mailto:")):
                continue
            target, _, anchor = href.partition("#")
            if not target:
                assert not anchor or anchor in page.ids, f"{e['url']}: #{anchor}"
                continue
            url = target if target.startswith("/") else e["url"].rsplit("/", 1)[0] + "/" + target
            path = file_of(url)
            assert path and (path.is_file() or (path / "index.html").is_file()), f"{e['url']}: {href}"
            m = re.match(r"/(?:plugins|countries)/([^/]+)/handbook/", url)
            if m and e["owner"] != "core" and m.group(1) != e["owner"]:
                assert m.group(1) in graph.needs(e["owner"]), f"{e['url']} links into {m.group(1)}, which it does not need"
            if anchor and path.suffix == ".html":
                assert anchor in read(path).ids, f"{e['url']}: {href}"


def test_a_screen_word_is_the_screens():
    table = texts.table("en")
    for e in every():
        for key, text in read(file_of(e["url"])).ui:
            assert key in table, f"{e['url']}: {key} is no key"
            said = " ".join(re.sub(r"\{\w+\}", " ", table[key]).split()).casefold()
            assert " ".join(text.split()).casefold() in said, f"{e['url']}: «{text}» is not {key}'s «{table[key]}»"


def test_pictures_have_their_legends_and_stay_small():
    total = 0
    for e in every():
        path = file_of(e["url"])
        page = read(path)
        for fig, numbers in page.markers.items():
            assert numbers == page.legend.get(fig, set()), f"{e['url']}: markers {numbers} legend {page.legend.get(fig)}"
        for img in page.imgs:
            src = path.parent / img["src"]
            assert src.suffix.lower() in IMAGES, f"{e['url']}: {img['src']}"
            assert img.get("data-taken") and img.get("data-screen"), f"{e['url']}: {img['src']} needs data-taken and data-screen"
    for folder in [WEB / "static" / "handbook", *SRC.glob("*/*/web/handbook")]:
        size = sum(p.stat().st_size for p in folder.rglob("*") if p.suffix.lower() in IMAGES)
        if folder != WEB / "static" / "handbook":
            assert size <= FEATURE_IMAGES, f"{folder}: {size} bytes of pictures"
        total += size
    assert total <= ALL_IMAGES


def test_examples_are_generic():
    for e in every():
        words = " ".join(read(file_of(e["url"])).text)
        calls = set(CALL.findall(words)) - GENERIC_CALLS
        grids = set(GRID.findall(words)) - GENERIC_GRIDS
        assert not calls and not grids, f"{e['url']}: {sorted(calls | grids)}"


# -- /api/handbook --------------------------------------------------------------------

@pytest.fixture
def installed(monkeypatch):
    def only(*ids):
        monkeypatch.setattr(features, "installed_now", lambda: set(ids))
    return only


def test_the_contents_list_every_page_and_mark_what_is_not_installed(installed):
    # The whole handbook everywhere (the maintainer, 2026-10-25); a feature not installed is tagged.
    installed("receiver")
    doc = handbook.document("en")
    pages = {p["url"]: p for g in doc["groups"] for p in g["pages"]}
    assert pages["/plugins/receiver/handbook/monitor.html"]["installed"] is True
    assert pages["/plugins/winlink/handbook/winlink.html"]["installed"] is False
    assert all(p["installed"] for u, p in pages.items() if u.startswith("/static/"))
    assert [g["id"] for g in doc["groups"]] == [g for g in handbook.definition()["groups"] if g in {x["id"] for x in doc["groups"]}]
    names = {f["id"] for f in doc["not_installed"]}                 # apart: only those with no page of their own
    assert "winlink" not in names and "receiver" not in names
    assert all(not features.manifests()[f].get("handbook") for f in names)
    assert doc["words"]["tag"] and doc["words"]["page_note"]


def test_portable_lists_what_portable_offers(installed, monkeypatch):
    installed()
    monkeypatch.setenv("OASIS_PORTABLE", "1")
    from oasis.common import portable
    monkeypatch.setattr(portable, "on", lambda: True)
    urls = [p["url"] for g in handbook.document("en")["groups"] for p in g["pages"]]
    assert "/static/handbook/netlog.html" in urls and "/static/handbook/setup.html" not in urls


def test_the_route_serves_it(installed):
    from oasis.server.app import create_app
    installed()
    client = create_app().test_client()
    r = client.get("/api/handbook")
    assert r.status_code == 200 and r.get_json()["groups"][0]["id"] == "start"
    assert '"/plugins/winlink/handbook/winlink.html"' in json.dumps(r.get_json())
    # Nothing installed: a feature's handbook pages are served, nothing else of it.
    assert client.get("/plugins/winlink/handbook/winlink.html").status_code == 200
    assert client.get("/plugins/winlink/handbook/img/winlink-main.jpg").status_code == 200
    assert client.get("/plugins/winlink/panel/panel.js").status_code == 404
    assert client.get("/plugins/winlink/handbook/../panel/panel.js").status_code == 404
    assert client.get("/plugins/winlink/handbook/%2e%2e/panel/panel.js").status_code == 404
