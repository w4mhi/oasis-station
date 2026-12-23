"""Winlink's live audio (plugins/winlink/radio_audio.py): Direwolf's level
pushed as it decodes, the meter only while kept alive, and the test frame's
refusals."""
import pytest

from oasis.plugins.winlink import link, radio_audio
from oasis.state.client import Refused

DRAWS = {"device": "draws-audio", "port": "left", "kind": "draws-audio", "channel": 0, "ptt": "gpio12",
         "card": "draws", "pcm": "draws_shared_in", "channels": 2, "control": "ADC Level", "tnc_unit": "oasis-tnc-draws",
         "raw_max": 64, "raw_step": 6, "kiss": 8001}


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def make(target=(DRAWS, "N0CALL"), active=True):
    sent, frames = [], []
    clock = Clock()
    r = radio_audio.RadioAudio(lambda *a: sent.append(a), start=False, clock=clock, target=lambda: target,
                               active=lambda u: active, capture=lambda t: [{"channel": 0, "rms_dbfs": -30.0}],
                               send=lambda ch, call, base: frames.append((ch, call)))
    return r, sent, frames, clock


def test_a_reading_is_pushed_per_channel():
    r, sent, _f, _c = make()
    r.take({"MESSAGE": "N0CALL audio level = 47(12/9)", "__REALTIME_TIMESTAMP": "2000000"})
    r.take({"MESSAGE": "[0.4] N0CALL>APRS:test", "__REALTIME_TIMESTAMP": "2000000"})
    assert sent == [("winlink.rx", {"channels": {"0": {"level": 47, "mark": 12, "space": 9, "at": 2.0, "warning": None}}})]


def test_the_meter_reads_the_winlinks_channel_and_says_when_there_is_no_modem():
    r, *_ = make()
    assert r.meter_once() == {"channels": [{"channel": 0, "rms_dbfs": -30.0}], "channel": 0, "error": None}
    r, *_ = make(target=({"modem": "radio"}, "N0CALL"))
    assert r.meter_once()["error"] == "no_modem"


def test_one_test_frame_and_its_refusals():
    r, sent, frames, clock = make()
    assert r.test_transmit() == {"sent": True, "channel": 0} and frames == [(0, "N0CALL")]
    assert sent[-1][0] == "winlink.test_transmit" and sent[-1][1]["syslog"] == "winlink.syslog.test_transmit"
    with pytest.raises(Refused) as e:
        r.test_transmit()
    assert e.value.code == "winlink.too_soon" and len(frames) == 1
    clock.t += radio_audio.TEST_EVERY_S
    r.test_transmit()
    assert len(frames) == 2
    for target, active, code in (((DRAWS, ""), True, "winlink.bad_callsign"), ((DRAWS, "N0/CALL"), True, "winlink.bad_callsign"),
                                 (({"modem": "radio"}, "N0CALL"), True, "winlink.no_modem"),
                                 ((None, "N0CALL"), True, "winlink.no_modem"), ((DRAWS, "N0CALL"), False, "winlink.tnc_down")):
        r, _s, frames, _c = make(target=target, active=active)
        with pytest.raises(Refused) as e:
            r.test_transmit()
        assert e.value.code == code and frames == []


def test_the_test_frame_names_who_pressed():
    r, sent, _frames, _clock = make()
    r.test_transmit("Dan tablet")
    assert sent[-1][1]["by"] == "Dan tablet" and sent[-1][1]["syslog"] == "winlink.syslog.test_transmit_by"


def test_the_provider_takes_the_two_calls():
    calls = []

    class Radio:
        def keepalive(self):
            calls.append("meter")
            return {"meter": True}

        def test_transmit(self, by=None):
            calls.append(f"test by {by}")
            return {"sent": True}

        def republish(self):
            calls.append("again")

    p = link.Link(None, lambda *a: None, start=False, radio=Radio(), measure=lambda: {"internet": True})
    assert p.handle("winlink.meter", {}, "oasis-web") == {"meter": True}
    assert p.handle("winlink.test_transmit", {"by": "Tablet"}, "oasis-web") == {"sent": True}
    p.republish()
    assert calls == ["meter", "test by Tablet", "again"]
    with pytest.raises(Refused):
        p.handle("winlink.other", {}, "oasis-web")


def test_the_tnc_units_followed_come_from_the_catalogue():
    assert radio_audio.tnc_units() == [*(f"oasis-tnc-cat@{n}" for n in range(8)), "oasis-tnc-drapi", "oasis-tnc-draws"]
