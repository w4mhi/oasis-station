"""The winlink plugin: Pat's config, its UI files with the overlay, the
outbox, the password, the internet link, the installer's pieces and the
manifest's pins. No Pat runs here."""
import io
import json
import re
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from oasis.common import db, features, jsonfile
from oasis.plugins.winlink import config, install, link, patui, routes, settings
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}
PLUGIN = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "winlink"
INDEX = ('<html><head><title>{{.AppName}}</title>\n<link href="dist/css/style.css" rel="stylesheet" />\n'
         '</head><body><span id="mycall">{{.Mycall}}</span><script src="dist/js/app.js"></script></body></html>')


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    return tmp_path


@pytest.fixture
def app(data, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"winlink"})
    return create_app().test_client()


@pytest.fixture
def dist(tmp_path, monkeypatch):
    d = tmp_path / "pat-web" / "dist"
    (d / "css").mkdir(parents=True)
    (d / "index.html").write_text(INDEX)
    (d / "template.html").write_text('<link href="../dist/css/style.css" rel="stylesheet">')
    (d / "css" / "style.css").write_text("body{}")
    monkeypatch.setattr(patui, "DIST", d)
    return d


# ── Pat's config ──────────────────────────────────────────────────────────────

def test_the_config_is_ours_on_top_of_pats_own():
    pats = {"mycall": "OLD", "http_addr": "localhost:8080", "connect_aliases": {"mine": "telnet://x"},
            "secure_login_password": "kept", "auto_download_size_limit": -1}
    out = config.build(pats, "N0CALL", "EM66", "")
    assert out["mycall"] == "N0CALL" and out["locator"] == "EM66" and out["http_addr"] == "127.0.0.1:8102"      # behind its gate
    assert out["secure_login_password"] == "kept"                  # empty never clears a working one
    assert out["auto_download_size_limit"] == -1                   # Pat's other keys stay
    assert out["connect_aliases"] == {"mine": "telnet://x",
                                      "telnet": "telnet://N0CALL:CMSTelnet@cms.winlink.org:8772/wl2k"}
    assert config.build(pats, "N0CALL", "EM66", "new")["secure_login_password"] == "new"


def test_the_config_is_written_0600_from_setup_and_the_station(data, tmp_path):
    conn = db.connect()
    db.set_station_settings(conn, {"callsign": "n0call", "grid": "EM66"})
    settings.save_password("s3cret")
    home = tmp_path / "home"
    config.write(home=home, conn=conn)
    path = config.config_path(home)
    doc = json.loads(path.read_text())
    assert (doc["mycall"], doc["locator"], doc["secure_login_password"]) == ("N0CALL", "EM66", "s3cret")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(settings.path().stat().st_mode) == 0o600


def test_print_says_the_config_it_would_write_and_writes_nothing(data, tmp_path, capsys):
    """DIAG's DIFFERS for Pat's config (the manifest's `print`): the same text
    write() puts down, Pat's own keys kept; nothing written, no forms seeded."""
    conn = db.connect()
    db.set_station_settings(conn, {"callsign": "n0call", "grid": "EM66"})
    home = tmp_path / "home"
    path = config.config_path(home)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"mycall": "OLD", "pats_own": 1}))
    before = path.read_text()
    assert config.main(["--print"], home=home, conn=conn) == 0
    files = json.loads(capsys.readouterr().out)["files"]
    assert path.read_text() == before and not config.forms_dir(home).exists()
    config.write(home=home, conn=conn)
    assert files == {str(path): path.read_text()}
    assert json.loads(files[str(path)])["pats_own"] == 1


def test_a_password_must_be_one_short_line(data):
    for bad in ("a\nb", "x" * 65, 5, None):
        with pytest.raises(ValueError):
            settings.save_password(bad)
    settings.save_password("")
    assert settings.load() == {"password": ""}


def test_the_forms_are_seeded_once_per_version(tmp_path):
    share = tmp_path / "share"
    share.mkdir()
    with zipfile.ZipFile(share / "Standard_Forms_1.1.22.0.zip", "w") as z:
        z.writestr("ICS USA Forms/ICS213.txt", "form")
    home = tmp_path / "home"
    assert config.seed_forms(home=home, share=share) == "Standard_Forms_1.1.22.0.zip"
    forms = config.forms_dir(home)
    assert (forms / "ICS USA Forms" / "ICS213.txt").read_text() == "form"
    (forms / "mine.txt").write_text("x")
    config.seed_forms(home=home, share=share)
    assert (forms / "mine.txt").exists()                           # same version: left as it is
    assert config.seed_forms(home=home, share=tmp_path / "none") is None


# ── Pat's UI with the overlay ─────────────────────────────────────────────────

def test_the_theme_follows_pats_stylesheet_once_and_a_moved_anchor_is_left_alone():
    once = patui.inject("index.html", INDEX)
    assert once.count("dist/oasis/oasis-theme.css") == 1
    assert once.index("dist/css/style.css") < once.index("dist/oasis/oasis-theme.css") < once.index("app.js")
    assert patui.inject("index.html", once) == once
    assert once.index("dist/oasis/framed.js") < once.index("</head>")             # framed before first paint
    assert once.index("dist/js/app.js") < once.index("dist/oasis/oasis.js")      # the overlay after Pat's code
    assert "{{.Mycall}}" in once                                   # Pat's template fields are Pat's
    moved = INDEX.replace("dist/css/style.css", "dist/css/main.css")
    assert patui.inject("index.html", moved) == moved
    assert "../dist/oasis/oasis-theme.css" in patui.inject("template.html",
                                                           '<link href="../dist/css/style.css" rel="stylesheet">')


def test_our_page_gets_its_words_escaped():
    page = '<h1 data-text="a.b"></h1><p class="x" data-text="a.c"></p>{{.Version}}'
    out = patui.fill_texts(page, {"a.b": "Set up <here>", "a.c": "ok"}.get)
    assert out == '<h1 data-text="a.b">Set up &lt;here&gt;</h1><p class="x" data-text="a.c">ok</p>{{.Version}}'


def test_paths_resolve_inside_pats_dist_or_ours_and_nowhere_else(dist):
    assert patui.resolve("index.html") == ((dist / "index.html").resolve(), "page")
    assert patui.resolve("css/style.css")[1] == "file"
    assert patui.resolve("config.html") == (patui.OVERLAY / "config.html", "ours")
    assert patui.resolve("oasis/oasis-theme.css")[0] == (patui.OVERLAY / "oasis-theme.css").resolve()
    for bad in ("../../etc/passwd", "oasis/../../routes.py", "css/missing.css"):
        assert patui.resolve(bad) == (None, None)


def test_pat_fetches_its_page_with_the_theme_and_no_oasis_csp(app, dist):
    r = app.get("/winlink/patui/dist/index.html")
    assert r.status_code == 200 and "dist/oasis/oasis-theme.css" in r.get_data(as_text=True)
    assert "Content-Security-Policy" not in r.headers               # Pat's page, at Pat's origin
    r = app.get("/winlink/patui/dist/config.html")
    assert "OASIS" in r.get_data(as_text=True) and 'data-text="winlink.patui.config.title"></h1>' not in r.get_data(as_text=True)
    assert app.get("/winlink/patui/dist/oasis/oasis-theme.css").status_code == 200
    assert app.get("/winlink/patui/dist/nothing.js").status_code == 404


def test_the_index_frames_pats_port():
    from oasis.server import app as server
    assert "http://*:8082" in server.CONTENT_SECURITY_POLICY.split("frame-src")[1].split(";")[0]


# ── the outbox and the settings ───────────────────────────────────────────────

def test_a_queued_message_is_pats_201_in_prose(app, monkeypatch):
    sent = []

    def pat(path, method="GET", body=None, headers=None):
        sent.append((path, method, headers))
        return 201, "Message posted (1.00 kB)"
    monkeypatch.setattr(routes, "_pat", pat)
    r = app.post("/api/winlink/outbox", data={"to": "N0CALL", "subject": "s", "body": "b", "date": "2026-10-05T00:00:00Z"},
                 content_type="multipart/form-data", headers=H)
    assert r.status_code == 200 and r.get_json() == {"ok": True}
    assert sent[0][:2] == ("/api/mailbox/out", "POST") and sent[0][2]["Content-Type"].startswith("multipart/form-data")


def test_a_queued_message_names_who_queued_it(app, monkeypatch):
    from oasis.plugins.winlink import connects
    published = []
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (201, "Message posted"))
    monkeypatch.setattr(connects.client, "publish_once", lambda src, topic, data: published.append((topic, data)) or True)
    app.post("/api/winlink/outbox", data={"to": "N0CALL", "subject": "Shelter status", "body": "b"},
             content_type="multipart/form-data", headers=H)
    topic, data = published[-1]
    assert topic == "winlink.queued" and (data["to"], data["subject"]) == ("N0CALL", "Shelter status")
    assert data["by"] and data["syslog"] == "winlink.syslog.queued"


def test_the_outbox_says_why_not(app, monkeypatch):
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (None, "refused"))
    form = {"to": "N0CALL"}
    assert app.post("/api/winlink/outbox", data=form, content_type="multipart/form-data",
                    headers=H).get_json()["code"] == "winlink.pat_down"
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (400, "Missing date value"))
    r = app.post("/api/winlink/outbox", data=form, content_type="multipart/form-data", headers=H)
    assert r.status_code == 502 and "Missing date value" in r.get_json()["error"]
    assert app.post("/api/winlink/outbox", json={"to": "x"}, headers=H).get_json()["code"] == "winlink.bad_message"
    assert app.post("/api/winlink/outbox", data=form, content_type="multipart/form-data").status_code == 403


def test_status_reads_pat_or_says_it_is_not_running(app, monkeypatch):
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (200, '{"connected": true, "dialing": false}'))
    assert app.get("/api/winlink/status").get_json() == {"ok": True, "running": True, "connected": True, "dialing": False}
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (None, "down"))
    assert app.get("/api/winlink/status").get_json() == {"ok": True, "running": False}


def test_mailbox_counts_the_inbox_for_the_tag(app, monkeypatch):
    inbox = '[{"MID": "A", "Unread": true}, {"MID": "B", "Unread": false}, {"MID": "C", "Unread": true}]'
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (200, inbox))
    assert app.get("/api/winlink/mailbox").get_json() == {"ok": True, "total": 3, "unread": 2}
    for down in ((None, "refused"), (500, "boom"), (200, "not json"), (200, "{}")):
        monkeypatch.setattr(routes, "_pat", lambda *a, d=down, **k: d)
        assert app.get("/api/winlink/mailbox").get_json() == {"ok": True, "total": None, "unread": None}


def test_messages_are_every_folder_newest_first_read_only(app, monkeypatch):
    boxes = {
        "/api/mailbox/in": [{"MID": "A", "Date": "2026-10-23T17:16:00-07:00", "From": {"Addr": "N0CALL"}, "To": [{"Addr": "N1CALL"}],
                             "Cc": None, "Subject": "Net tonight", "Body": "x" * 70000, "Files": [{"Name": "map.png"}], "Unread": True}],
        "/api/mailbox/out": [],
        "/api/mailbox/sent": [{"MID": "B", "Date": "2026-10-24T09:41:00-07:00", "From": {"Addr": "N1CALL"},
                               "To": [{"Addr": "N0CALL"}], "Cc": [{"Addr": "N2CALL"}], "Subject": "", "Body": "ok", "Files": None}],
        "/api/mailbox/archive": None,
    }
    monkeypatch.setattr(routes, "_pat", lambda path, *a, **k: (200, json.dumps(boxes[path])))
    got = app.get("/api/winlink/messages").get_json()["messages"]
    assert [(m["box"], m["mid"]) for m in got] == [("sent", "B"), ("in", "A")]
    assert got[0]["to"] == ["N0CALL", "N2CALL"] and got[1]["files"] == ["map.png"] and got[1]["unread"]
    assert "body" not in got[0]                                        # Pat's lists carry none
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (None, "refused"))
    assert app.get("/api/winlink/messages").get_json() == {"ok": True, "messages": None}


def test_one_message_is_its_body_and_files_and_only_from_a_folder(app, monkeypatch):
    asked = []
    msg = {"MID": "A", "Body": "x" * 70000, "Files": [{"Name": "map.png"}]}
    monkeypatch.setattr(routes, "_pat", lambda path, *a, **k: asked.append(path) or (200, json.dumps(msg)))
    got = app.get("/api/winlink/messages/in/A").get_json()
    assert asked == ["/api/mailbox/in/A"] and got["files"] == ["map.png"] and len(got["body"]) == routes.MAX_BODY
    assert app.get("/api/winlink/messages/config/A").status_code == 404
    assert app.get("/api/winlink/messages/in/A..").status_code == 404
    assert asked == ["/api/mailbox/in/A"]


def test_read_marks_one_message_in_pat_only_in_a_folder(app, monkeypatch):
    asked = []
    monkeypatch.setattr(routes, "_pat", lambda path, method="GET", body=None, headers=None:
                        asked.append((path, method, json.loads(body))) or (200, ""))
    assert app.post("/api/winlink/messages/in/A1/read", headers=H).get_json() == {"ok": True}
    assert asked == [("/api/mailbox/in/A1/read", "POST", {"read": True})]             # Pat's own body
    assert app.post("/api/winlink/messages/config/A1/read", headers=H).status_code == 404
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (None, "refused"))
    assert app.post("/api/winlink/messages/in/A1/read", headers=H).status_code == 503
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (500, "Unable to open file"))
    assert app.post("/api/winlink/messages/in/A1/read", headers=H).get_json()["code"] == "winlink.read_failed"


def test_setup_saves_the_password_and_never_shows_it(app):
    assert app.get("/api/winlink/settings").get_json()["has_password"] is False
    assert app.put("/api/winlink/settings", json={"password": "s3cret"}, headers=H).get_json()["has_password"]
    got = app.get("/api/winlink/settings").get_json()
    assert got["has_password"] is True and "s3cret" not in json.dumps(got)
    assert app.put("/api/winlink/settings", json={"password": "a\nb"}, headers=H).status_code == 400


# ── the link ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("out,code,want", [("full\n", 0, True), ("limited", 0, False), ("none", 0, False),
                                           ("portal", 0, False), ("unknown", 0, None), ("", 8, None)])
def test_the_internet_is_networkmanagers_word(out, code, want):
    class R:
        stdout, returncode = out, code
    assert link.internet(run=lambda *a, **k: R()) is want


def test_the_link_publishes_on_change_and_on_the_heartbeat():
    sent, reading = [], {"internet": True}
    lk = link.Link({}, lambda topic, data: sent.append((topic, dict(data))), measure=lambda: dict(reading), start=False)
    lk.tick(now=0)
    lk.tick(now=10)
    reading["internet"] = False
    lk.tick(now=20)
    lk.tick(now=20 + link.HEARTBEAT_S)
    assert sent == [("winlink.link", {"internet": True}), ("winlink.link", {"internet": False}),
                    ("winlink.link", {"internet": False})]


def test_a_missing_nmcli_is_unknown():
    def boom(*a, **k):
        raise FileNotFoundError("nmcli")
    assert link.internet(run=boom) is None


# ── install ───────────────────────────────────────────────────────────────────

def test_pats_dist_comes_out_of_its_source_tarball_without_maps(tmp_path):
    tarball = tmp_path / "v1.0.0.tar.gz"
    with tarfile.open(tarball, "w:gz") as tar:
        for name, body in (("pat-1.0.0/web/dist/index.html", INDEX), ("pat-1.0.0/web/dist/js/app.js", "x"),
                           ("pat-1.0.0/web/dist/js/app.js.map", "{}"), ("pat-1.0.0/main.go", "package main")):
            info = tarfile.TarInfo(name)
            info.size = len(body.encode())
            tar.addfile(info, io.BytesIO(body.encode()))
    dest = install.extract_dist(tarball, tmp_path / "share" / "pat-web" / "dist")
    assert sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file()) == ["index.html", "js/app.js"]


def test_the_unit_is_the_reconcilers_and_writes_the_config_first():
    text = install.unit("op", "/home/op", "/home/op/oasis-station")
    assert "User=op" in text and "Environment=HOME=/home/op" in text
    assert "ExecStartPre=/usr/bin/python3 -m oasis.plugins.winlink.config" in text
    assert "PAT_WEB_DEV_ADDR=http://127.0.0.1:8083/winlink/patui" in text and "ExecStart=/usr/bin/python3 -m oasis.plugins.winlink.gate /usr/bin/pat http" in text
    assert "Restart=" not in text and "[Install]" not in text          # decision 15: the reconciler alone


def test_every_download_is_pinned_and_the_ui_matches_pat():
    m = json.loads((PLUGIN / "manifest.json").read_text())
    d = m["downloads"]
    assert d["pat"]["version"] == d["pat-web"]["version"]            # the overlay hooks this Pat's page
    for spec in d.values():
        assert set(spec["files"]) == set(m["arches"]) == {"arm64", "amd64"}
        for f in spec["files"].values():
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and spec["version"] in f["url"]
    assert "winlink_send" in m["capabilities"]                       # the net log and the ICS forms queue into it


def test_a_password_change_restarts_pat(data):
    from oasis.state import reconciler
    rec = reconciler.Reconciler.__new__(reconciler.Reconciler)

    class S:
        conn = db.connect()
    rec.state = S()
    item = {"id": "winlink", "feeder": None}
    before = rec._settings(item)
    assert before is not None
    settings.save_password("new")
    after = rec._settings(item)
    assert after != before
    db.set_station_settings(S.conn, {"grid": "EM66"})
    assert rec._settings(item) != after
    assert rec._settings({"id": "nwr", "feeder": None}) is None      # no settings declared: nothing


def test_the_overlay_gets_its_words_with_their_placeholders(app):
    got = app.get("/winlink/patui/dist/oasis/texts.json").get_json()
    assert got["winlink.patui.search.shown"] == "{shown} of {total} shown"       # filled in Pat's page
    assert all(k.startswith("winlink.patui.") for k in got)


def test_the_overlay_reads_pats_body_field_by_its_name():
    # Pat's message JSON names it Body; old oasis read m.body and searched nothing.
    js = (PLUGIN / "web" / "patui" / "oasis.js").read_text()
    assert "m.Body" in js and "#folder table tbody tr" in js


def test_pat_retunes_a_cat_radio_through_rigctld_and_lets_go_of_it_after():
    out = config.build({}, "N0CALL", "EM66", "", "cat0", "ic-705")
    assert out["hamlib_rigs"] == {"ic-705": {"address": "127.0.0.1:4532", "network": "tcp"}}
    assert out["ax25"] == {"engine": "linux", "rig": "ic-705"} and out["ax25_linux"]["port"] == "cat0"
    back = config.build(out, "N0CALL", "EM66", "", "drw0")         # Winlink moved to the DRAWS
    assert back["ax25"]["rig"] == "" and back["ax25_linux"]["port"] == "drw0"
    own = config.build({"ax25": {"rig": "mine"}, "hamlib_rigs": {"mine": {"address": "10.0.0.5:4532"}}}, "N0CALL", "EM66", "")
    assert own["ax25"]["rig"] == "mine"                              # the operator's own rig is left alone
    two = config.build({}, "N0CALL", "EM66", "", "cat2", "ic-705", 2)            # the radio in slot 2
    assert two["hamlib_rigs"]["ic-705"]["address"] == "127.0.0.1:4534"
    assert config.build(two, "N0CALL", "EM66", "", "drw0")["ax25"]["rig"] == ""  # still ours, let go


def test_pat_lists_only_the_radio_winlink_is_on():
    # .46, 2026-10-19: the IC-705's entry stayed beside the FT-857's, and Pat asked both at its start.
    was = config.build({}, "N0CALL", "EM66", "", "cat0", "ic-705")
    now = config.build(was, "N0CALL", "EM66", "", "cat0", "digirig")
    assert list(now["hamlib_rigs"]) == ["digirig"] and now["ax25"]["rig"] == "digirig"
    mine = dict(now, hamlib_rigs=dict(now["hamlib_rigs"], mine={"address": "10.0.0.5:4532"}))
    gone = config.build(mine, "N0CALL", "EM66", "", "drw0")                    # Winlink left the radio
    assert gone["hamlib_rigs"] == {"mine": {"address": "10.0.0.5:4532"}} and gone["ax25"]["rig"] == ""
    assert "hamlib_rigs" not in config.build(was, "N0CALL", "EM66", "", "drw0")


def test_pats_rigctld_is_the_cat_plugins():
    from oasis.plugins.cat import rig
    assert config.RIGCTLD == f"127.0.0.1:{rig.PORT}" and config.rigctld(5) == f"127.0.0.1:{rig.port(5)}"


def test_a_cat_radios_levels_are_its_menu_through_oasis_cat():
    from oasis.common import hardware
    from oasis.plugins.winlink import audio as wa
    a = hardware.audio("ic-705")
    assert (a["control"], a["tx_control"], a["raw_step"], a["raw_max"], a["kiss"]) == ("cat:0110", "cat:0116", 13, 255, 8021)
    menu, sent = {"0110": 128, "0116": 250}, []

    def post(body):
        sent.append(body)
        if body["op"] == "menu_level":
            menu[body["item"]] = body["value"]
        return {"ok": True, "result": {"item": body["item"], "value": f"{menu[body['item']]:04d}" if body["op"] == "menu_read" else menu[body["item"]]}}
    assert wa.read_control(a, post=post) == {0: {"raw": 128, "db": None, "pct": 50}}
    assert wa.trim(a, 0, 1, post=post) == {"control": {0: {"raw": 141, "db": None, "pct": 55}}, "clamped": None}
    assert wa.trim(a, 0, 1, which="tx_control", post=post)["clamped"] == "max" and menu["0116"] == 255
    menu["0116"] = 255
    assert wa.trim(a, 0, 1, which="tx_control", post=post) == {"control": {0: {"raw": 255, "db": None, "pct": 100}}, "clamped": "max"}
    assert all(b["op"] != "menu_level" or b["item"] in ("0110", "0116") for b in sent)


def test_the_cards_oasis_cat_is_the_cat_plugins():
    from oasis.plugins.cat import daemon
    from oasis.plugins.winlink import audio as wa
    assert wa.cat_url(0) == f"http://127.0.0.1:{daemon.port(0)}/control"
    assert wa.cat_url(3) == f"http://127.0.0.1:{daemon.port(3)}/control"     # one oasis-cat per radio


def test_radio_offers_the_stations_pat_last_called_over_ax25():
    from oasis.plugins.winlink import recent
    log = [
        '{"what":"connect","network":"AX.25","remote_addr":"N0CALL-10","freq":{"hz":145010000},"success":false}',
        '{"what":"exchange","network":"AX.25","remote_addr":"N0CALL-10"}',
        '{"what":"connect","network":"telnet","remote_addr":"CMS","success":true}',
        'not json',
        '{"what":"connect","network":"AX.25","remote_addr":"N0CALL-10","freq":{"hz":144920000},"success":true}',
        '{"what":"connect","network":"AX.25","remote_addr":"N0CALL-10","freq":{"hz":144920000},"success":true}',
        '{"what":"connect","network":"AX.25","remote_addr":"bad call; rm","success":true}',
    ]
    got = recent.parse(log)
    assert [(s["call"], s["hz"], s["ok"]) for s in got] == [("N0CALL-10", 144920000, True), ("N0CALL-10", 145010000, False)]
    assert recent.url(got[0]) == "ax25:///N0CALL-10?freq=144920"
    assert recent.url({"call": "N0CALL-10", "hz": None}) == "ax25:///N0CALL-10"


def test_pat_dials_an_ht_on_a_digirig_with_no_rig(tmp_path):
    # No radio chosen on the DigiRig: Pat gets its AX.25 port and no rig to retune.
    from oasis.common import db, devices
    conn = db.connect(tmp_path / "state.db")
    ht = devices.seen(conn, "digirig", "aaaa")
    devices.assign(conn, ht, "audio", "winlink")
    assert config.radio(conn) == ("cat0", None, 0)
    devices.set_params(conn, ht, {"rig": 3060})
    devices.assign(conn, ht, "audio", "winlink")
    assert config.radio(conn) == ("cat0", "digirig", 0)
    conn.close()


def test_pat_dials_a_digirig_lite_with_no_rig(tmp_path):
    # .46, 2026-10-28: Pat was given rigctld 4532 for the Lite and every connect's QSY failed.
    from oasis.common import db, devices
    conn = db.connect(tmp_path / "state.db")
    lite = devices.seen(conn, "digirig-lite", "3-1")
    devices.assign(conn, lite, "audio", "winlink")
    assert config.radio(conn) == ("cat0", None, 0)
    radio = devices.seen(conn, "ic-705", "12004094")                  # a radio with CAT still gets its rig
    devices.assign(conn, radio, "audio", "winlink")
    assert config.radio(conn)[1] == "ic-705"
    conn.close()


def test_pats_connect_dialog_learns_whether_the_radio_can_be_tuned(app, data):
    # .46, 2026-10-19: an HT on a DigiRig (no CAT) and a remembered 144.920: "Unable to QSY", no connect.
    from oasis.common import devices
    assert app.get("/winlink/patui/dist/oasis/radio.json").get_json() == {"radio": False, "tunes": False}  # telnet only
    conn = db.connect(data / "state.db")
    ht = devices.seen(conn, "digirig", "aaaa")
    devices.assign(conn, ht, "audio", "winlink")
    assert app.get("/winlink/patui/dist/oasis/radio.json").get_json() == {"radio": True, "tunes": False}
    devices.set_params(conn, ht, {"rig": 1022})
    conn.close()
    assert app.get("/winlink/patui/dist/oasis/radio.json").get_json() == {"radio": True, "tunes": True}
