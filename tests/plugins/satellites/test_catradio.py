"""oasis-satellites through a CAT radio (specs/2026-10-21-satellites-cat-spec.md):
the hold on oasis-cat, the Doppler sent within a tolerance and a rate, the
audio from the card's shared capture. No radio, no oasis-cat, no arecord."""
import io
import struct

import pytest

from oasis.plugins.satellites import catradio


class FakeCat:
    def __init__(self, refuse=None):
        self.sent, self.refuse = [], refuse or set()
        self.status = {"freq_hz": 145_800_000, "strength_db": -54}

    def post(self, body):
        self.sent.append(body)
        if body["op"] in self.refuse:
            return {"ok": False, "error": "Winlink holds this radio"}
        if body["op"] == "satellites" and body.get("on"):
            return {"ok": True, "result": {"held": True, "sql": body.get("sql", 0.302)}}
        return {"ok": True}

    def get(self):
        return self.status


class FakeArecord:
    def __init__(self, samples):
        self.stdout = io.BytesIO(struct.pack(f"<{len(samples)}h", *samples))
        self.killed = False

    def poll(self):
        return None

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


def radio(cat, clock, spawned=None, samples=()):
    def spawn(argv, **kw):
        p = FakeArecord(list(samples))
        (spawned if spawned is not None else []).append((argv, p))
        return p
    return catradio.CatRadio(post=cat.post, get=cat.get, pcm="ic705_shared_in", identity="IC-705 1",
                             spawn=spawn, clock=lambda: clock["t"])


def test_start_holds_sets_the_mode_and_tunes_then_stop_lets_go():
    cat, clock, spawned = FakeCat(), {"t": 0.0}, []
    r = radio(cat, clock, spawned)
    r.set_mode("NFM")
    r.tune(145_803_000)                                  # before START: kept, sent once held
    assert cat.sent == []
    r.start()
    assert [b["op"] for b in cat.sent] == ["satellites", "sat_mode", "sat_tune"]
    assert cat.sent[1]["mode"] == "FM" and cat.sent[2]["hz"] == 145_803_000
    assert spawned[0][0][:3] == ["arecord", "-q", "-D"] and "ic705_shared_in" in spawned[0][0]
    r.stop()
    assert cat.sent[-1] == {"op": "satellites", "on": False} and spawned[0][1].killed


def test_the_doppler_is_sent_past_its_tolerance_and_never_faster_than_its_rate():
    cat, clock = FakeCat(), {"t": 0.0}
    r = radio(cat, clock)
    r.set_mode("NFM")
    r.tune(145_800_000)
    r.start()
    n = len(cat.sent)
    clock["t"] = 1.0
    r.tune(145_800_400)                                  # FM: 400 Hz is inside 500
    assert len(cat.sent) == n and r.tuned_hz == 145_800_400
    r.tune(145_800_600)
    assert cat.sent[-1] == {"op": "sat_tune", "hz": 145_800_600}
    clock["t"] = 1.1
    r.tune(145_801_200)                                  # past the tolerance, but 0.1 s after the last
    assert cat.sent[-1]["hz"] == 145_800_600
    clock["t"] = 1.0 + catradio.MIN_GAP_S
    r.tune(145_801_200)
    assert cat.sent[-1]["hz"] == 145_801_200
    r.stop()
    r.set_mode("USB")
    r.start()
    clock["t"] = 10.0
    r.tune(145_801_230)                                  # SSB: 30 Hz is past 20
    assert cat.sent[-1] == {"op": "sat_tune", "hz": 145_801_230}


def test_a_refused_hold_is_said_and_nothing_listens():
    cat, clock, spawned = FakeCat(refuse={"satellites"}), {"t": 0.0}, []
    r = radio(cat, clock, spawned)
    r.set_mode("NFM")
    r.start()
    assert "Winlink" in r.status()["last_error"] and spawned == [] and not r.status()["running"]


def test_the_hold_is_renewed_while_it_listens_with_no_page_open():
    cat, clock = FakeCat(), {"t": 0.0}
    r = radio(cat, clock)
    r.set_mode("NFM")
    r.start()
    holds = sum(1 for b in cat.sent if b.get("op") == "satellites" and b.get("on"))
    clock["t"] = catradio.RENEW_S + 1
    r.renew()                                            # its own thread's, page open or not
    assert sum(1 for b in cat.sent if b.get("op") == "satellites" and b.get("on")) == holds + 1
    assert cat.sent[-1] == {"op": "satellites", "on": True, "sql": 0.302}     # the squelch oasis-cat kept, sent back
    r.stop()


def test_audio_reaches_every_subscriber_as_the_engine_gives_it():
    np = pytest.importorskip("numpy")                    # the daemon's (the system Python's)
    cat, clock = FakeCat(), {"t": 0.0}
    r = radio(cat, clock, samples=[16384] * catradio.CHUNK * 2)
    sub = r.subscribe()
    r.set_mode("NFM")
    r.start()
    item = sub.get(timeout=2)
    assert item is not None
    rate, audio = item
    assert rate == catradio.RATE and audio.dtype == np.float32 and abs(float(audio[0]) - 0.5) < 1e-6
    assert r.chain.audio_rate == catradio.RATE
    r.stop()


def test_the_signal_is_the_radios_s_meter():
    cat, clock = FakeCat(), {"t": 0.0}
    r = radio(cat, clock)
    assert r.status()["signal"] == 0.0                   # S0 (-54 dB from S9)
    cat.status["strength_db"] = 60
    clock["t"] = 5.0
    assert r.status()["signal"] == 1.0
    assert r.status()["source"] == "cat" and r.status()["channel_dbfs"] is None
