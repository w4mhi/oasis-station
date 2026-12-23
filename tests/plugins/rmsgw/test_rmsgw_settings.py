"""The gateway's settings (plugins/rmsgw/settings.py): what a callsign may be,
the defaults, and that a bad value is refused before anything is written."""
import json
import stat

import pytest

from oasis.common import features
from oasis.plugins.rmsgw import settings


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("call,err", [
    ("N0CALL-10", None), ("n0call-1", None), ("N0CALL-15", None),
    ("N0CALL", "rmsgw.error.callsign_no_ssid"), ("N0CALL-0", "rmsgw.error.callsign_ssid"),
    ("", "rmsgw.error.callsign_empty"), ("N0CALL/P", "rmsgw.error.callsign_slash"),
    ("N0CALLXX", "rmsgw.error.callsign_base"), ("AB", "rmsgw.error.callsign_base"),
    ("N0CALL-16", "rmsgw.error.callsign_ssid"), ("N0CALL-x", "rmsgw.error.callsign_ssid"),
])
def test_a_gateway_callsign_is_one_ax25_can_carry(call, err):
    assert settings.valid_callsign(call) == err


def test_nothing_set_is_the_defaults_and_never_the_stations_callsign(data):
    s = settings.load()
    assert s["callsign"] == "" and s["password"] == "" and s["frequency_mhz"] is None
    assert (s["power"], s["height"], s["gain"], s["direction"], s["hours"], s["service_code"]) == (50, 10, 0, 0, "24/7", "PUBLIC")


def test_saved_upper_cased_private_and_a_bad_value_writes_nothing(data):
    settings.save({"callsign": "n0call-10", "password": "pw", "frequency_mhz": 145.03})
    doc = json.loads(settings.path().read_text())
    assert doc["callsign"] == "N0CALL-10" and doc["frequency_mhz"] == 145.03
    assert stat.S_IMODE(settings.path().stat().st_mode) == 0o600
    with pytest.raises(settings.Invalid) as e:
        settings.save({"frequency_mhz": 9999})
    assert e.value.field == "frequency_mhz"
    with pytest.raises(settings.Invalid) as e:
        settings.save({"callsign": "N0CALL/M"})
    assert e.value.key == "rmsgw.error.callsign_slash"
    with pytest.raises(settings.Invalid):
        settings.save({"power": True})
    assert json.loads(settings.path().read_text())["callsign"] == "N0CALL-10"


def test_unknown_fields_and_lines_are_refused(data):
    with pytest.raises(settings.Invalid):
        settings.save({"shell": "x"})
    with pytest.raises(settings.Invalid):
        settings.save({"city": "a\nb"})


def test_the_manifest_declares_the_service_its_callsign_and_needs_ax25():
    m = features.manifests()["rmsgw"]
    assert m["needs"] == ["ax25"]
    svc = m["services"]["winlink-gw"]
    assert svc["chain"] is True and svc["units"] == ["oasis-rmsgw", "oasis-rmsgw-aci.timer"]
    assert svc["ax25_callsign"] == {"file": "rmsgw/settings.json", "key": "callsign"}
    assert features.service_providers()["winlink-gw"]["ax25_callsign"] == svc["ax25_callsign"]
    for arch in ("arm64", "amd64"):
        f = m["downloads"]["rmsgw-src"]["files"][arch]
        assert f["sha256"] == "eba985c25dfd3c9533f7015e97aa98a75db21ae71a5f612ba0fb80e23b04ba69"
        assert "3147f017545f43c4b83ef6a037b8b0e38d0719af" in f["url"]
