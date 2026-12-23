"""The station's language: chosen in Station, offered from the language files,
and used by everything the server renders and the browser loads."""
import pytest

from oasis.common import db, station, texts
from oasis.server.app import create_app

HEADERS = {"X-OASIS-Request": "1"}


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect().close()
    return tmp_path


@pytest.fixture
def client():
    return create_app().test_client()


def speak(client, lang):
    r = client.put("/api/station", json={"language": lang}, headers=HEADERS)
    assert r.status_code == 200, r.get_json()


def test_choices_come_from_what_ships():
    fields = station.fields()
    assert fields["language"]["choices"] == texts.codes()
    assert fields["language"]["default"] == "en"
    assert fields["country"]["choices"] == station.countries() == ["RO", "US"]


def test_a_language_without_a_file_is_refused(client, data):
    r = client.put("/api/station", json={"language": "xx"}, headers=HEADERS)
    assert r.status_code == 400
    assert r.get_json()["code"] == "station.not_a_choice"


def test_choices_are_named_for_the_operator(client, data):
    fields = client.get("/api/station").get_json()["fields"]
    # A language by its own name, whatever the station speaks.
    assert fields["language"]["choice_names"] == {"en": "English", "ro": "Română"}
    # A country by its code, the same in every language.
    assert fields["country"]["choice_names"] == {"RO": "RO", "US": "US"}
    assert fields["units"]["choice_names"] == {"imperial": "Imperial", "metric": "Metric"}
    assert fields["callsign"]["label"] == "Callsign"
    speak(client, "ro")
    fields = client.get("/api/station").get_json()["fields"]
    assert fields["language"]["choice_names"]["en"] == "English"
    assert fields["country"]["choice_names"] == {"RO": "RO", "US": "US"}
    assert fields["callsign"]["label"] == "Indicativ"


def test_texts_follow_the_station_language(client, data):
    body = client.get("/api/texts").get_json()
    assert (body["lang"], body["plural"]) == ("en", ["one", "other"])
    assert body["texts"]["layout.network"] == "Network"
    speak(client, "ro")
    body = client.get("/api/texts").get_json()
    assert (body["lang"], body["plural"]) == ("ro", ["one", "few", "other"])
    assert body["texts"]["layout.network"] == "Rețea"
    # A plugin's own words come along with it.
    assert body["texts"]["ap_fallback.rescan"] == "Caută din nou"


def test_without_a_station_the_language_is_english(client, tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "absent"))
    assert client.get("/api/texts").get_json()["lang"] == "en"


def test_the_layout_is_rendered_in_the_station_language(client, data):
    speak(client, "ro")
    doc = client.get("/api/layout").get_json()
    titles = {p["id"]: p["title"] for p in doc["panels"]}
    assert titles["netlog"] == "JURNAL REȚEA"
    assert doc["nav"][0]["label"] == "Proceduri"                    # SYSOP is a group now, not a page section
    sysop = next(g for g in doc["groups"] if g["id"] == "sysop")
    assert sysop["title"] == "Sysop" and titles["setup"] == "CONFIGURARE"         # Setup is a panel (2.206)
    assert {p["id"]: p["label"] for p in doc["panels"]}["netlog"] == "Jurnal de rețea"


def test_errors_carry_a_code_and_speak_the_station_language(client, data):
    r = client.put("/api/station", json={"units": "furlongs"}, headers=HEADERS)
    body = r.get_json()
    assert body["code"] == "station.not_a_choice"
    assert body["error"] == "Units must be one of: imperial, metric."
    speak(client, "ro")
    body = client.put("/api/station", json={"units": "furlongs"}, headers=HEADERS).get_json()
    # The field's name is a key too, so it arrives translated inside the sentence.
    assert body["error"] == "Unități: trebuie să fie una dintre: imperial, metric."


def test_a_missing_translation_falls_back_to_english(monkeypatch):
    real = texts.own

    def partial(lang):
        out = real(lang)
        if lang == "ro":
            out.pop("layout.network")
        return out
    monkeypatch.setattr(texts, "own", partial)
    texts.reload()
    try:
        assert texts.table("ro")["layout.network"] == "Network"
        assert texts.table("ro")["layout.refresh.title"] == "Reîncarcă panoul de control"
    finally:
        texts.reload()


def test_render_fills_text_placeholders_from_keys():
    assert texts.render("error.station.empty", "en", field_text="station.field.grid") == "Grid square cannot be empty."
    assert texts.render("error.station.empty", "ro", field_text="station.field.grid") == "Locator: nu poate fi gol."


def test_every_language_file_is_kept_sorted():
    # tools-dev/langfile.py's order: the meta keys first, then every key sorted. The
    # core files had drifted (21 keys out of place, 2026-10-07).
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "src" / "oasis" / "configuration"
    for path in root.glob("*/languages/*.json"):
        keys = [k for k in json.loads(path.read_text(encoding="utf-8")) if not k.startswith("_")]
        assert keys == sorted(keys), path


def test_texts_can_be_asked_in_another_shipped_language(client, data):
    # The voice reads its own language: Jenny's sentences stay English on a Romanian station.
    speak(client, "ro")
    body = client.get("/api/texts?lang=en").get_json()
    assert body["lang"] == "en" and body["texts"]["layout.network"] == "Network"
    assert client.get("/api/texts?lang=xx").get_json()["lang"] == "ro"     # not shipped: the station's
