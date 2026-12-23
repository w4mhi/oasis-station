"""The victron plugin: its settings (the key a secret, never sent back), the
Instant Readout decoder, and Setup's routes."""
import os
import struct

import pytest

from oasis import __version__
from oasis.common import features
from oasis.plugins.victron import decode, reader, settings

KEY = "0f" + "11" * 15                               # a made-up key: its first byte is the check byte


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    return tmp_path


def record(volts, temp_c):
    """A battery-monitor record, packed as the sensor packs it (bits from the LSB)."""
    value = 0xFFFF                                   # remaining minutes: none
    value |= (int(round(volts * 100)) & 0xFFFF) << 16
    value |= 0 << 32                                 # alarm
    value |= int(round((temp_c + 273.15) * 100)) << 48
    value |= 2 << 64                                 # aux mode: temperature
    return value.to_bytes(16, "little")


def advert(plain, key=KEY, model=0xA3A5, kind=0x02, iv=0x87D2):
    return struct.pack("<HHBH", 0x1080, model, kind, iv) + bytes([bytes.fromhex(key)[0]]) + plain


def no_aes(key, iv, body):                           # the record unencrypted: the bits are what is tested here
    return body


def test_a_battery_monitor_record_is_volts_and_temperature():
    r = decode.reading(advert(record(13.31, 21.25)), KEY, aes=no_aes)
    assert r == {"volts": 13.31, "temp_c": 21.25, "model": "Smart Battery Sense (Rev2)"}
    assert decode.reading(advert(record(11.62, -5.0)), KEY, aes=no_aes)["volts"] == 11.62


def test_a_wrong_key_or_another_record_is_said_so():
    with pytest.raises(decode.WrongKey):
        decode.reading(advert(record(13.31, 21.25)), "aa" * 16, aes=no_aes)
    with pytest.raises(decode.NotBattery):
        decode.reading(advert(record(13.31, 21.25), kind=0x01), KEY, aes=no_aes)
    with pytest.raises(ValueError):
        decode.reading(b"\x10\x00", KEY)


def test_the_real_cipher_round_trip():
    # Only where Debian's python3-pycryptodome is (the station): AES-128-CTR, little-endian counter from the IV.
    aes = pytest.importorskip("Cryptodome.Cipher.AES")
    counter = pytest.importorskip("Cryptodome.Util.Counter")
    plain = record(13.31, 21.25)
    enc = aes.new(bytes.fromhex(KEY), aes.MODE_CTR, counter=counter.new(128, initial_value=0x87D2, little_endian=True))
    assert decode.reading(advert(enc.encrypt(plain)), KEY)["volts"] == 13.31


def test_the_settings_keep_the_key_and_never_show_it(data):
    assert settings.missing() == ["victron.ready.sensor", "victron.ready.key"]
    view = settings.save({"sensor": "df:13:8f:28:79:ce", "secret_key": KEY.upper(), "chemistry": "agm"})
    assert view["sensor"] == "DF:13:8F:28:79:CE" and view["key_set"] is True and "secret_key" not in view
    assert KEY not in str(view) and settings.missing() == []
    assert oct(os.stat(settings.path()).st_mode & 0o777) == "0o600"
    settings.save({"secret_key": ""})                 # an empty key keeps the stored one
    assert settings.stored()["secret_key"] == KEY
    assert view["effective"]["critical"] == 11.9 and view["effective"]["floor"] == 11.5     # AGM's defaults


def test_bad_settings_are_refused_naming_the_field(data):
    for bad, field in (({"sensor": "nope"}, "sensor"), ({"secret_key": "123"}, "key"),
                       ({"chemistry": "lead"}, "chemistry"), ({"low": 30}, "volts"),
                       ({"low": 12.0, "critical": 12.4}, "order")):
        with pytest.raises(ValueError) as e:
            settings.save(bad)
        assert str(e.value) == field


def test_setup_routes_never_send_the_key_back(data, monkeypatch):
    from oasis.server.app import create_app
    monkeypatch.setattr(features, "installed_now", lambda: {"victron"})
    app = create_app().test_client()
    h = {"X-OASIS-Request": "1"}
    r = app.put("/api/victron/settings", json={"sensor": "DF:13:8F:28:79:CE", "secret_key": KEY}, headers=h)
    assert r.status_code == 200 and KEY not in r.get_data(as_text=True)
    got = app.get("/api/victron/settings").get_json()
    assert got["key_set"] is True and KEY not in str(got)
    assert app.put("/api/victron/settings", json={"secret_key": "zz"}, headers=h).get_json()["code"] == "victron.bad_setting"
    monkeypatch.setattr(reader, "run_once", lambda *a, **k: {"result": "ok", "volts": 13.31, "rssi": -63})
    assert app.post("/api/victron/test", headers=h).get_json()["volts"] == 13.31
    monkeypatch.setattr(reader, "run_once", lambda *a, **k: {"error": "bluetooth", "detail": "no adapter"})
    assert app.post("/api/victron/discover", headers=h).get_json()["code"] == "victron.no_bluetooth"


def test_the_reader_runs_on_the_system_python_with_the_key_never_on_its_command_line(data):
    seen = {}

    def fake(argv, **kw):
        seen.update(argv=argv, env=kw["env"])
        return type("R", (), {"stdout": '{"devices": []}\n', "stderr": ""})()

    assert reader.run_once("--discover", "8", run=fake) == {"devices": []}
    assert seen["argv"][:3] == ["/usr/bin/python3", "-m", "oasis.plugins.victron.reader"]
    assert seen["env"]["OASIS_DATA_DIR"] == str(data) and KEY not in " ".join(seen["argv"])


def test_the_manifest_brings_the_reader_and_its_packages():
    m = features.manifests()["victron"]
    assert m["safety"] == {"battery": "oasis.plugins.victron.reader"}
    assert set(m["system_python"].values()) <= set(m["apt"])
    assert __version__
