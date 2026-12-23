import pytest

from oasis.plugins.bench import tuners
from oasis.state import client


def row(serial, services=(), kind="rtl-sdr", present=True):
    return {"id": f"{kind}-{serial}", "kind": kind, "identity": serial, "model": "RTL-SDR Blog V4",
            "label": None, "present": present, "assignments": {"rx": list(services)} if services else {}}


ROWS = [row("00000001"), row("00000031", ["nwr"]), row("00000041", ["feed"]), row("00000099"),
        {"id": "pluto", "kind": "pluto", "identity": None, "model": None, "label": None, "present": True, "assignments": {}}]
PLUGGED = [(0, "00000041"), (1, "00000001"), (2, "00000031")]


def test_free_and_held():
    s = tuners.split(ROWS, PLUGGED)
    assert [t["serial"] for t in s["free"]] == ["00000001", "pluto"]        # 99 is not plugged; the Pluto last
    assert [(t["serial"], t["services"]) for t in s["held"]] == [("00000031", ["nwr"]), ("00000041", ["feed"])]


def test_a_held_or_unknown_dongle_is_refused_never_replaced():
    s = tuners.split(ROWS, PLUGGED)
    assert tuners.pick(s, "00000001")["serial"] == "00000001"
    with pytest.raises(client.Refused) as e:
        tuners.pick(s, "00000041")
    assert e.value.code == "bench.held"
    with pytest.raises(client.Refused) as e:
        tuners.pick(s, "00000077")
    assert e.value.code == "bench.unknown_dongle"


def test_nothing_free_is_its_own_refusal():
    s = tuners.split([row("00000031", ["nwr"])], [(0, "00000031")])
    with pytest.raises(client.Refused) as e:
        tuners.pick(s, None)
    assert e.value.code == "bench.no_free"


def test_a_dongle_carries_its_stored_gain_and_ppm():
    rows = [dict(row("00000001"), params={"gain": "37.2", "ppm": 3, "fir": "3", "vol": 0.5, "bias_t": True}),
            row("00000031", ["nwr"])]
    s = tuners.split(rows, [(0, "00000001"), (1, "00000031")])
    assert s["free"][0]["params"] == {"gain": "37.2", "ppm": 3, "fir": "3", "vol": 0.5}
    assert s["held"][0]["params"] == {"gain": None, "ppm": None, "fir": None, "vol": None}       # nothing stored


def test_fir_and_volume_count_only_once_the_sdr_has_them():
    # devices fills every setting with its default; "params_set" says which were stored. An SDR whose
    # FIR and volume were never set gives None, so TUNE starts from the operator's last instead.
    never = dict(row("00000042"), params={"gain": "32.8", "ppm": 0, "fir": "off", "vol": 1.0},
                 params_set=["gain", "ppm"])
    s = tuners.split([never], [(0, "00000042")])
    assert s["free"][0]["params"] == {"gain": "32.8", "ppm": 0, "fir": None, "vol": None}
    applied = dict(never, params={"gain": "32.8", "ppm": 0, "fir": "3", "vol": 0.5}, params_set=["fir", "gain", "ppm", "vol"])
    assert tuners.split([applied], [(0, "00000042")])["free"][0]["params"]["vol"] == 0.5


def test_each_rtl_sdr_carries_its_tuner_and_words_as_read():
    rows = [dict(row("V40002"), tuner="Rafael Micro R820T"), row("00000041", ["feed"])]
    s = tuners.split(rows, [(0, "V40002"), (1, "00000041")], {"V40002": ("Realtek", "RTL2838UHIDIR")})
    assert (s["free"][0]["tuner"], s["free"][0]["words"]) == ("Rafael Micro R820T", ["Realtek", "RTL2838UHIDIR"])
    assert (s["held"][0]["tuner"], s["held"][0]["words"]) == (None, None)        # never read; words not given
