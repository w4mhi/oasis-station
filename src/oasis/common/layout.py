"""What the index layout shows: panels, navigation, masthead items.

configuration/core/layout.json is the single source for panel order and the
navigation taxonomy. An entry is shown only when what it points at is present,
so the layout never offers a panel or a page that is not there. Names are
rendered here, in the station's language, from the keys layout.json implies.
"""
import json
from functools import lru_cache
from urllib.parse import urlsplit

from oasis.common import announcements, features, paths, portable, texts


@lru_cache(maxsize=1)
def definition():
    with open(paths.config("core", "layout.json")) as f:
        return json.load(f)


def _page_exists(href):
    """True when href names a file (or a folder with index.html) in web/, or
    in an installed plugin's or country pack's web/ (served at /plugins/<id>/
    and /countries/<cc>/, app.py)."""
    path = urlsplit(href).path.lstrip("/")
    target = paths.web_root() / path
    for kind in ("plugins/", "countries/"):
        if path.startswith(kind):
            plugin, _, rest = path[len(kind):].partition("/")
            if plugin not in features.manifests() or plugin not in features.installed_now():
                return False
            if features.base_url(plugin) != "/" + kind + plugin:
                return False
            target = features.folder(plugin) / "web" / rest
            if rest == "" or rest.endswith("/"):
                target = target / "index.html"
            return target.is_file()
    if path == "" or path.endswith("/"):
        target = target / "index.html"
    return target.is_file()


def _helped(entry):
    """The entry with its "help" only while that handbook page is there (a
    feature's page goes with the feature)."""
    if entry.get("help") and not _page_exists(entry["help"].split("#")[0]):
        entry = {k: v for k, v in entry.items() if k != "help"}
    return entry


def plugin_panels():
    """{panel id: base URL} of the panels installed plugins bring (manifest
    "panels"): the plugin's web/panel/ folder, served at <base_url>/panel/."""
    out = {}
    for m in _installed_manifests():
        for pid in m.get("panels", []):
            out[pid] = f"{features.base_url(m['id'])}/panel/"
    return out


def panels(lang=None):
    """The panels whose code is present, in the order layout.json gives: a
    core panel (web/panels/<id>/), one an installed plugin brings (with its
    base URL), or a whole page shown in the centre (its page present). Each
    with its title (its bar's word), and its name and line in the rail's drawer."""
    web = paths.web_root()
    brought = plugin_panels()
    provided = set(capabilities())
    out = []

    def words(p):
        base = f"layout.panel.{p['id']}"
        return {"title": texts.render(base, lang), "label": texts.render(f"{base}.label", lang),
                "meta": texts.render(f"{base}.meta", lang)}

    for p in definition()["panels"]:
        if p.get("when") and p["when"] not in provided:
            continue                    # TRAFFIC with nothing to list (NWR alone)
        p = _helped(p)
        if p.get("page"):
            if _page_exists(p["page"]):
                out.append({**p, **words(p)})
        elif (web / "panels" / p["id"] / "panel.js").is_file():
            out.append({**p, **words(p)})
        elif p["id"] in brought:
            out.append({**p, **words(p), "base": brought[p["id"]]})
    return out


def groups(shown, lang=None):
    """[{"id", "title", "panels": [id], "links": [{id, href, label, meta}]}]: the
    groups of panels the rail offers, each with the panels of its own that are
    shown and its page links (SYSOP's Setup: a new tab); a group with no panel
    shown is left out, links and all (run-portable has no SYSOP)."""
    present = {p["id"] for p in shown}
    out = []
    for g in definition().get("groups", []):
        mine = [pid for pid in g["panels"] if pid in present]
        if mine:
            base = f"layout.group.{g['id']}"
            links = [{**k, "label": texts.render(f"{base}.{k['id']}", lang), "meta": texts.render(f"{base}.{k['id']}.meta", lang)}
                     for k in g.get("links", []) if _page_exists(k["href"])]
            out.append({"id": g["id"], "title": texts.render(base, lang), "panels": mine, "links": links})
    return out


def nav(lang=None):
    sections = []
    for sec in definition()["nav"]:
        base = f"layout.nav.{sec['key']}"
        items = [{**_helped(item), "label": texts.render(f"{base}.{item['id']}", lang),
                  "meta": texts.render(f"{base}.{item['id']}.meta", lang)}
                 for item in sec["items"] if _page_exists(item["href"])]
        if items:
            sections.append({**sec, "label": texts.render(base, lang), "items": items})
    return sections


def service_cards(lang=None):
    return [{**c, "title": texts.render(f"layout.service.{c['id']}", lang)}
            for c in definition().get("service_cards", [])]


def _installed_manifests():
    """Installed plugins and packs, and their installed options (an option may provide a capability)."""
    installed = features.installed_now()
    return [m for pid, m in features.nodes().items() if pid in installed]


def capabilities():
    """What installed plugins and packs provide, e.g. "wifi_picker",
    "callsign_lookup" (US pack), "winlink_send" (Winlink plugin)."""
    return sorted({c for m in _installed_manifests() for c in m.get("capabilities", [])})


def masthead_items():
    """Masthead items contributed by installed plugins, in plugin order."""
    return [item for m in _installed_manifests() for item in m.get("masthead", [])]


def speakers():
    """What installed plugins can say aloud (manifest "speaks"), for the speech
    plugin's player: [{"plugin", "kind", "module"}], in plugin order."""
    return [{"plugin": m["id"], **s} for m in _installed_manifests() for s in m.get("speaks", [])]


def map_layers():
    """What installed plugins draw on the traffic map (manifest "map_layers"):
    [{"plugin", "id", "module"}], in plugin order."""
    return [{"plugin": m["id"], **x} for m in _installed_manifests() for x in m.get("map_layers", [])]


def document():
    lang = texts.current()
    shown = panels(lang)
    if portable.on():
        return _portable_document(lang, [p for p in shown if p.get("portable")])
    # A station with no feature yet (after install --clean) opens on SETUP.
    first_run = not (features.installed_now() & set(features.manifests()))
    d = definition()
    default = d.get("first_run_panel", d["default_panel"]) if first_run else d["default_panel"]
    chosen = [p["id"] for p in shown]
    return {
        "panels": shown,
        "groups": groups(shown, lang),
        "default_panel": default if default in chosen else (chosen[0] if chosen else None),
        "first_run": first_run,
        "nav": nav(lang),
        "masthead": masthead_items(),
        "speakers": speakers(),
        "announcements": announcements.assembled(dict.fromkeys(s["plugin"] for s in speakers())),
        "capabilities": capabilities(),
        "service_cards": service_cards(lang),
    }


def _portable_document(lang, shown):
    """run-portable's board: the panels marked "portable" (NET LOGGER), the page
    rail without the sections marked not (SYSOP), no masthead item, no service."""
    return {
        "portable": True,
        "panels": shown,
        "groups": groups(shown, lang),
        "default_panel": shown[0]["id"] if shown else None,
        "nav": [s for s, d in zip(nav(lang), _nav_definitions()) if d.get("portable", True)],
        "masthead": [],
        "speakers": [],
        "capabilities": capabilities(),
        "service_cards": [],
    }


def _nav_definitions():
    """layout.json's nav sections that nav() shows, in its order (it drops empty ones)."""
    out = []
    for sec in definition()["nav"]:
        if any(_page_exists(i["href"]) for i in sec["items"]):
            out.append(sec)
    return out
