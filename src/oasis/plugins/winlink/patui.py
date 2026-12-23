"""Pat's web UI, served back to Pat through its PAT_WEB_DEV_ADDR hook: Pat
fetches dist/index.html, config.html and template.html from here and
reverse-proxies every /dist/* asset here, so OASIS's overlay runs at Pat's
origin (Pat's WebSocket refuses any other). Pat's own pinned dist, with the
OASIS theme added; its config editor replaced by OASIS's page. Stdlib only."""
import html
import re
from pathlib import Path

DIST = Path("/usr/share/oasis/winlink/pat-web/dist")        # install.py extracts it there
OVERLAY = Path(__file__).resolve().parent / "web" / "patui"
OVERLAY_URL = "oasis/"                                      # /dist/oasis/<file>: ours
TEXTS = "oasis/texts.json"                                  # the overlay's words, rendered by oasis-web
RADIO = "oasis/radio.json"                                  # whether Pat can tune the radio, rendered by oasis-web
# The tag the theme follows, per page (index.html is at /ui, the others below it).
ANCHORS = {"index.html": '<link href="dist/css/style.css" rel="stylesheet" />',
           "template.html": '<link href="../dist/css/style.css" rel="stylesheet">'}
THEME = {"index.html": '<link href="dist/oasis/oasis-theme.css" rel="stylesheet">\n'
                       '<link href="dist/oasis/oasis.css" rel="stylesheet">\n'
                       '<script src="dist/oasis/framed.js"></script>',
         "template.html": '<link href="../dist/oasis/oasis-theme.css" rel="stylesheet">'}
# The overlay's script, after Pat's (index.html only: the framed mailbox).
SCRIPT_ANCHOR = '<script src="dist/js/app.js"></script>'
SCRIPT = '<script src="dist/oasis/oasis.js"></script>'
_TEXT = re.compile(r'(<(\w+)[^>]*\bdata-text="([a-z0-9_.-]+)"[^>]*>)(</\2>)')


def inject(name, page):
    """Pat's page with the theme after its stylesheet, and on the mailbox the
    overlay's script after Pat's; once only. A page whose anchor moved (a Pat
    update) is served as Pat wrote it."""
    anchor, tag = ANCHORS.get(name), THEME.get(name)
    if not anchor or tag in page or anchor not in page:
        return page
    page = page.replace(anchor, f"{anchor}\n{tag}", 1)
    if name == "index.html" and SCRIPT_ANCHOR in page:
        page = page.replace(SCRIPT_ANCHOR, f"{SCRIPT_ANCHOR}\n{SCRIPT}", 1)
    return page


def fill_texts(page, t):
    """Fill each empty data-text element with its words, escaped (Pat's page
    cannot load OASIS's texts.js). Pat's own {{...}} fields are left alone."""
    return _TEXT.sub(lambda m: m.group(1) + html.escape(t(m.group(3))) + m.group(4), page)


def resolve(path, dist=None, overlay=None):
    """(file, kind) for a /dist/ path: kind 'page' (inject), 'ours' (fill
    texts), 'file', or (None, None). Never outside either folder."""
    dist = Path(dist or DIST)
    overlay = Path(overlay or OVERLAY)
    if path == "config.html":
        return overlay / "config.html", "ours"
    if path.startswith(OVERLAY_URL):
        base, rel = overlay, path[len(OVERLAY_URL):]
    else:
        base, rel = dist, path
    target = (base / rel).resolve()
    if base.resolve() not in target.parents or not target.is_file():
        return None, None
    if base == dist and rel in ANCHORS:
        return target, "page"
    return target, "file"
