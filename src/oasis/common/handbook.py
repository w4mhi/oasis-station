"""The handbook's contents (specs/2026-10-21-handbook-spec.md): core's pages
(configuration/core/handbook.json, served from web/static/handbook/) and every
feature's (its manifest's "handbook", served from its web/handbook/, installed or
not: the whole handbook is there, the maintainer 2026-10-25), grouped and ordered
for the sidebar, a page of a feature not installed marked so. GET /api/handbook
serves it.
"""
import json

from oasis.common import features, paths, portable, texts

CORE_URL = "/static/handbook/"


def definition():
    with open(paths.config("core", "handbook.json")) as f:
        return json.load(f)


def page_id(page):
    return page.rsplit(".", 1)[0]


def entries(installed=None):
    """Every page: {id, owner, url, group, order, stub, key}. installed: the
    features whose pages count (default: those installed now)."""
    out = [{"id": page_id(p["page"]), "owner": "core", "url": CORE_URL + p["page"], "group": p["group"],
            "order": p["order"], "stub": bool(p.get("stub")), "portable": p.get("portable", True),
            "key": f"handbook.page.{page_id(p['page'])}"} for p in definition()["pages"]]
    mans = features.manifests()
    if installed is None:
        installed = features.installed_now() & set(mans)
    for fid in sorted(installed):
        for p in mans[fid].get("handbook", []):
            out.append({"id": page_id(p["page"]), "owner": fid, "url": f"{features.base_url(fid)}/handbook/{p['page']}",
                        "group": p["group"], "order": p["order"], "stub": bool(p.get("stub")),
                        "portable": p.get("portable", True), "key": f"{fid}.handbook.{page_id(p['page'])}"})
    return out


def document(lang=None):
    """{groups: [{id, title, pages: [{id, title, url, stub, installed}]}],
    not_installed: [{id, title, summary}] (the features not installed with no
    page of their own), words, home}."""
    lang = lang or texts.current()
    on_portable = portable.on()
    mans = features.manifests()
    installed = features.installed_now() & set(mans)          # portable: its country pack, nothing else
    pages = [e for e in entries(set(mans)) if e["portable"] or not on_portable]
    groups = []
    for gid in definition()["groups"]:
        mine = sorted((e for e in pages if e["group"] == gid), key=lambda e: (e["order"], e["id"]))
        if mine:
            groups.append({"id": gid, "title": texts.render(f"handbook.group.{gid}", lang),
                           "pages": [{"id": e["id"], "title": texts.render(e["key"], lang), "url": e["url"],
                                      "stub": e["stub"], "installed": e["owner"] == "core" or e["owner"] in installed}
                                     for e in mine]})
    absent = [{"id": fid, "title": texts.render(f"{fid}.title", lang), "summary": texts.render(f"{fid}.summary", lang)}
              for fid in sorted(set(mans) - installed) if not mans[fid].get("handbook")]
    return {"groups": groups, "not_installed": absent, "home": CORE_URL + "introduction.html",
            "words": {"handbook": texts.render("handbook.word", lang), "close": texts.render("handbook.close", lang),
                      "not_installed": texts.render("handbook.not_installed", lang),
                      "tag": texts.render("handbook.tag.not_installed", lang),
                      "page_note": texts.render("handbook.page_not_installed", lang)}}
