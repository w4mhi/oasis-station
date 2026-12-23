import pytest

from oasis.common import userfiles
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("rel", ["../state.db", "../../etc/passwd", "a/../../x"])
def test_paths_cannot_escape_their_root(data, rel):
    with pytest.raises(userfiles.Refused):
        userfiles.resolve("manuals", rel)


def test_absolute_path_stays_inside_its_root(data):
    assert userfiles.resolve("manuals", "/etc/passwd") == (data / "user" / "manuals" / "etc" / "passwd").resolve()


def test_symlink_out_of_a_root_is_refused(data, tmp_path):
    root = data / "user" / "manuals"
    root.mkdir(parents=True)
    (root / "leak").symlink_to(tmp_path)
    with pytest.raises(userfiles.Refused):
        userfiles.resolve("manuals", "leak/state.db")


def test_unknown_root_and_kind_are_refused(data):
    with pytest.raises(userfiles.Refused):
        userfiles.root_dir("configuration")
    with pytest.raises(userfiles.Refused):
        userfiles.form_dir("../manuals")


@pytest.mark.parametrize("name", ["", "a/b.json", ".hidden.json", "x.exe", "..json"])
def test_bad_form_filenames(data, name):
    with pytest.raises(userfiles.Refused):
        userfiles.save_form("net-log", name, "{}")


def test_form_store_round_trip(data):
    assert userfiles.save_form("net-log", "a.json", "{}") == "forms/net-log/a.json"
    userfiles.save_form("net-log", "b.csv", "x")
    assert [f["name"] for f in userfiles.list_forms("net-log", "csv")] == ["b.csv"]
    assert userfiles.form_path("net-log", "a.json").read_text() == "{}"


def test_files_api(data):
    c = create_app().test_client()
    assert c.get("/api/files/browse?root=manuals").get_json()["entries"] == []
    (data / "user" / "manuals").mkdir(parents=True)
    (data / "user" / "manuals" / "ftm.pdf").write_bytes(b"%PDF")
    entries = c.get("/api/files/browse?root=manuals").get_json()["entries"]
    assert entries[0]["name"] == "ftm.pdf"
    assert c.get("/api/files/get?root=manuals&path=ftm.pdf").data == b"%PDF"
    assert c.get("/api/files/get?root=manuals&path=../state.db").status_code == 400
    assert c.get("/api/files/browse?root=nope").status_code == 400


def test_forms_api(data):
    c = create_app().test_client()
    r = c.post("/api/forms/save", json={"kind": "net-log", "filename": "n.json", "content": "{}"}, headers=H)
    assert r.get_json()["saved"] == "forms/net-log/n.json"
    assert c.get("/api/forms/list?kind=net-log").get_json()["files"][0]["name"] == "n.json"
    assert c.get("/api/forms/file?kind=net-log&name=n.json").data == b"{}"
    assert c.post("/api/forms/save", json={"kind": "net-log", "filename": "n.json"}).status_code == 403


def test_radio_cards_csv_user_copy_wins(data):
    c = create_app().test_client()
    shipped = c.get("/api/radio-cards/csv").data
    assert shipped.startswith(b"Operation,")
    (data / "user" / "radio-cards").mkdir(parents=True)
    (data / "user" / "radio-cards" / "radio-cards.csv").write_text("Operation,MyRadio\n")
    assert c.get("/api/radio-cards/csv").data == b"Operation,MyRadio\n"
