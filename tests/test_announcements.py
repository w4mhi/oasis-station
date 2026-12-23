"""configuration/<owner>/announcements.json: when the station speaks and which
message. Each owner's own file; the words are its language file's."""
import json
import re

import pytest

from oasis.common import announcements, features, layout, paths, texts

OWNERS = sorted(p.parent.name for p in paths.configuration_dir().glob(f"*/{announcements.FILE}"))
PLACEHOLDER = re.compile(r"\{(\w+)\}")
VOICE_TAG = re.compile(r"</?([a-z]+)[^>]*>")


def test_the_shipped_files_are_valid_and_their_owners_speak():
    assert {"speech", "satellites", "nwr"} <= set(OWNERS)
    for owner in OWNERS:
        assert announcements.own(owner), owner
        assert features.manifests()[owner].get("speaks"), f"{owner} ships announcements and declares no speaker"


def test_every_message_is_a_key_of_its_owner_using_only_its_fields():
    en = texts.own("en")
    for owner in OWNERS:
        for row in announcements.own(owner):
            assert row["say"] in en, row["say"]
            used = set(PLACEHOLDER.findall(en[row["say"]]))
            assert used <= set(row.get("fields", [])), (owner, row["id"], used)


def test_a_message_carries_only_the_voices_tags():
    for lang in texts.codes():
        for key, value in texts.own(lang).items():
            if ".say." in key:
                assert set(VOICE_TAG.findall(value)) <= {"morse", "chime", "pause"}, (lang, key)


def test_assembled_ids_carry_their_owner():
    rows = announcements.assembled(["satellites", "speech"])
    ids = [r["id"] for r in rows]
    assert "satellites.pass.ten" in ids and "speech.greeting" in ids and len(ids) == len(set(ids))
    ten = next(r for r in rows if r["id"] == "satellites.pass.ten")
    assert ten["owner"] == "satellites" and ten["lead_s"] == 600 and ten["on"] is True
    assert next(r for r in rows if r["id"] == "satellites.pass.aos")["on"] is False
    assert announcements.own("traffic") == [] or announcements.own("traffic")     # none shipped is fine


@pytest.mark.parametrize("doc", [
    {}, {"announcements": [{"id": "a", "on": "yes", "say": "x.say.a"}]},
    {"announcements": [{"id": "a", "on": True, "say": "other.say.a"}]},
    {"announcements": [{"id": "a", "on": True, "say": "x.say.a", "lead_s": -1}]},
    {"announcements": [{"id": "a", "on": True, "say": "x.say.a", "lead": 5}]},
    {"announcements": [{"id": "a", "on": True, "say": "x.say.a"}, {"id": "a", "on": True, "say": "x.say.a"}]},
])
def test_a_file_that_contradicts_itself_is_refused(doc):
    with pytest.raises(announcements.Invalid):
        announcements.validate("x", doc)


def test_the_layout_hands_the_page_the_installed_speakers_announcements(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"speech", "satellites"})
    ids = {a["id"] for a in layout.document()["announcements"]}
    assert "speech.bell.voice" in ids and "satellites.pass.five" in ids
    assert not any(i.startswith("nwr.") for i in ids)


# -- the station's own changes (Setup) ---------------------------------------------------

@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"speech", "satellites"})
    return tmp_path


def test_a_change_is_the_stations_and_only_what_differs_is_kept(station):
    row = announcements.save("satellites", "pass.ten", {"lead_s": 600 + 300, "text": "{name} in {minutes} minutes."})
    assert row["lead_s"] == 900 and row["text"] == "{name} in {minutes} minutes." and row["changed"] == ["lead_s", "text"]
    kept = json.loads((station / "satellites" / "announcements.json").read_text())
    assert kept == {"pass.ten": {"lead_s": 900, "text": "{name} in {minutes} minutes."}}
    assert announcements.own("satellites")[0]["lead_s"] == 600                                # what ships is untouched
    ten = next(r for r in announcements.assembled(["satellites"], shipped=True) if r["id"] == "satellites.pass.ten")
    assert ten["lead_s"] == 900 and ten["shipped"] == {"lead_s": 600, "text": None}
    assert announcements.save("satellites", "pass.ten", None)["changed"] == []                # RESET
    assert json.loads((station / "satellites" / "announcements.json").read_text()) == {}


@pytest.mark.parametrize("change, why", [
    ({"on": False}, "on"), ({"lead_s": -5}, "lead_s"), ({"lead_s": 10 ** 6}, "lead_s"), ({"every_s": 5}, "every_s"),
    ({"say": "x"}, "say"), ({"text": "  "}, "text"), ({"text": "x" * 301}, "text"),
    ({"text": "{callsign} is up."}, "text_fields"), ({"text": "<script>x</script>"}, "text_tags"),
    ({"text": "a < b"}, "text_tags"),
])
def test_a_change_the_station_cannot_keep_is_refused(station, change, why):
    with pytest.raises(announcements.Invalid) as exc:
        announcements.save("satellites", "pass.ten", change)
    assert str(exc.value) == why


def test_a_kept_change_the_code_no_longer_accepts_falls_back_to_what_ships(station):
    (station / "satellites").mkdir()
    (station / "satellites" / "announcements.json").write_text(json.dumps(
        {"pass.ten": {"lead_s": "soon"}, "pass.gone": {"on": False}, "pass.five": {"on": False, "lead_s": 240}}))
    rows = {r["id"]: r for r in announcements.effective("satellites")}
    assert rows["pass.ten"]["lead_s"] == 600 and "pass.gone" not in rows
    # an "on" kept before Setup lost its switch is ignored, the rest of the change kept
    assert rows["pass.five"]["on"] is True and rows["pass.five"]["lead_s"] == 240 and rows["pass.five"]["changed"] == ["lead_s"]


def test_setup_reads_and_writes_them_and_the_page_gets_the_change(station):
    from oasis.server.app import create_app
    c = create_app().test_client()
    write = {"X-OASIS-Request": "1"}
    ids = [r["id"] for r in c.get("/api/announcements").get_json()["rows"]]
    assert "speech.greeting" in ids and "satellites.pass.aos" in ids
    r = c.put("/api/announcements/satellites/pass.ten", json={"lead_s": 900}, headers=write)
    assert r.get_json()["row"]["lead_s"] == 900 and r.get_json()["row"]["changed"] == ["lead_s"]
    ten = next(a for a in layout.document()["announcements"] if a["id"] == "satellites.pass.ten")
    assert ten["lead_s"] == 900
    off = c.put("/api/announcements/satellites/pass.aos", json={"on": True}, headers=write)       # no switch here
    assert off.status_code == 400 and off.get_json()["code"] == "announcement.value"
    bad = c.put("/api/announcements/satellites/pass.ten", json={"text": "{nope}"}, headers=write)
    assert bad.status_code == 400 and bad.get_json()["code"] == "announcement.text_fields"
    assert c.put("/api/announcements/nwr/alert", json={"lead_s": 5}, headers=write).status_code == 404      # not installed
    assert c.put("/api/announcements/satellites/pass.none", json={"lead_s": 5}, headers=write).status_code == 404
    assert c.put("/api/announcements/satellites/pass.ten", json={"lead_s": 5}).status_code != 200           # a write needs the header
    assert c.delete("/api/announcements/satellites/pass.ten", headers=write).get_json()["row"]["lead_s"] == 600


def test_every_sample_gives_each_field_the_message_uses():
    en = texts.own("en")
    for owner in OWNERS:
        for row in announcements.own(owner):
            used = set(PLACEHOLDER.findall(en[row["say"]]))
            assert used <= set(row.get("sample", {})), (owner, row["id"])
