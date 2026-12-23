"""Listening to a pass (the satellites plugin's listen option): which
downlinks can be heard, the Doppler, the recordings, the listener's rules
(with a stand-in engine: no dongle), satellites-configure and the routes."""
import calendar
import importlib.machinery
import importlib.util
import json
import wave
from pathlib import Path

import pytest

from oasis.common import features
from oasis.plugins.satellites import listen_api, recordings
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

PLUGIN = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "satellites"
WRITE = {OASIS_REQUEST_HEADER: "1"}
ISS = {"norad": 25544, "name": "ISS", "designator": None,
       "l1": "1 25544U 98067A   08264.51782528 -.00002182  00000-0 -11606-4 0  2927",
       "l2": "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.72125391563537",
       "downlinks": [{"mode": "FM", "freq_mhz": 145.8}, {"mode": "BPSK", "freq_mhz": 437.8}]}
EPOCH = calendar.timegm((2008, 9, 20, 12, 25, 40))


def test_which_downlinks_can_be_heard():
    assert [listen_api.mode_for(m) for m in ("FM", "FMN", "AFSK", "GMSK USP", "SSTV", "APT")] == ["NFM"] * 6
    assert [listen_api.mode_for(m) for m in ("USB", "SSB", "LSB", "CW", "DSB")] == ["USB", "USB", "LSB", "CW", "USB"]
    assert [listen_api.mode_for(m) for m in ("BPSK", "LoRa", "", None)] == [None] * 4
    assert listen_api.mode_for("LRPT") == "WFM" and listen_api.decoders("LRPT") == ["lrpt"]     # its 240 kHz IF, recorded
    assert listen_api.is_local("127.0.0.1") and listen_api.is_local("::ffff:127.0.0.1")
    assert not listen_api.is_local("192.0.2.20")


def test_the_doppler_raises_a_coming_satellite_and_lowers_a_going_one():
    pytest.importorskip("sgp4")
    from oasis.plugins.satellites import doppler, predict
    assert doppler.heard_hz(437_800_000, -7.0) == pytest.approx(437_800_000 + 437.8e6 * 7 / doppler.C_KMS)
    sat, home = predict.satrec(ISS), predict.site(41.71, -72.73)
    p = predict.passes(sat, home, EPOCH, 24, 10.0)[0]
    assert doppler.range_rate(sat, home, p["aos"] + 30) < 0 < doppler.range_rate(sat, home, p["los"] - 30)
    # The ISS on 2 m: a few kHz either way, never more than about 3.6.
    assert abs(doppler.heard_hz(145.8e6, doppler.range_rate(sat, home, p["aos"] + 5)) - 145.8e6) < 3700


def test_a_recording_is_a_wav_with_its_sidecar_and_the_oldest_go_first(tmp_path):
    clock = iter(range(1000, 2000)).__next__
    w = recordings.Writer(tmp_path, recordings.file_name("SO-50 (SaudiSat 1C)", EPOCH), 12000, {"norad": 27607}, clock=clock)
    w.write(b"\x01\x00" * 12000)
    w.close()
    assert w.name == "SO-50-SaudiSat-1C_20080920-122540.wav"
    with wave.open(str(tmp_path / w.name)) as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()) == (1, 2, 12000, 12000)
    meta = recordings.listing(tmp_path)[0]
    assert meta["norad"] == 27607 and meta["seconds"] == 1.0 and meta["bytes"] > 24000
    assert recordings.safe(tmp_path, "../state.db") is None and recordings.safe(tmp_path, "x.json") is None
    for i in range(3):                                   # three more, each newer
        (tmp_path / f"A_{i}.wav").write_bytes(b"x" * 1000)
        (tmp_path / f"A_{i}.json").write_text("{}")
        import os
        os.utime(tmp_path / f"A_{i}.wav", (3000 + i, 3000 + i))
    os.utime(tmp_path / w.name, (2000, 2000))
    assert recordings.prune(tmp_path, budget=2500) == [w.name, "A_0.wav"]
    assert [r["file"] for r in recordings.listing(tmp_path)] == ["A_2.wav", "A_1.wav"]
    assert recordings.prune(tmp_path, budget=0) == ["A_1.wav"]               # the newest always stays
    assert recordings.delete(tmp_path, "A_2.wav") and not (tmp_path / "A_2.json").exists()


class Chain:
    audio_rate = 48000


class Quiet:
    """A tap that never has audio: the stand-in engine makes none."""

    def get(self, timeout=1.0):
        import time
        time.sleep(0.02)
        return None


class FakeEngine:
    def __init__(self):
        self.tuned_hz, self.mode, self.running, self.chain, self.subs = 0, None, False, Chain(), []

    def set_mode(self, mode):
        self.mode = mode

    def tune(self, hz):
        self.tuned_hz = hz

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def subscribe(self):
        self.subs.append(Quiet())
        return self.subs[-1]

    def unsubscribe(self, sub):
        self.subs.remove(sub)

    def status(self):
        return {"tuned_hz": self.tuned_hz, "channel_dbfs": -90.0, "source": "rtl", "serial": "42", "audio_rate": 48000,
                "stalled": False, "data_seen": True, "last_error": None, "config_errors": []}


@pytest.fixture
def listener(tmp_path):
    pytest.importorskip("sgp4")
    from oasis.plugins.satellites import predict, roster
    from oasis.plugins.satellites.satellites import Listener
    roster.save({"built_at": "x", "count": 1, "satellites": [ISS]}, tmp_path / "satellites" / "roster.json")
    home = predict.site(41.71, -72.73)
    first = predict.passes(predict.satrec(ISS), home, EPOCH, 24, 10.0)[0]
    now = {"t": first["aos"] + 60}
    li = Listener(FakeEngine(), tmp_path, identity="42", clock=lambda: now["t"], station=home)
    return li, now, first


def test_listening_follows_the_doppler_and_stops_after_los(listener):
    from oasis.plugins.satellites.satellites import Declined
    li, now, p = listener
    with pytest.raises(Declined, match="not_demodulable"):
        li.listen(25544, 1)
    with pytest.raises(Declined, match="unknown_satellite"):
        li.listen(1, 0)
    li.listen(25544, 0)
    eng = li.engine
    assert eng.running and eng.mode == "NFM" and li.stop_at == pytest.approx(p["los"] + 10, abs=2)   # LOS to the second
    assert 145_800_000 < eng.tuned_hz < 145_804_000                      # coming: heard higher
    now["t"] = p["los"] - 30
    li.tick()
    assert 145_796_000 < eng.tuned_hz < 145_800_000                      # going: heard lower
    li.set_trim(-500)
    assert li.status()["trim_hz"] == -500 and eng.tuned_hz == round(145.8e6 + li.doppler_hz - 500)
    now["t"] = p["los"] + 11
    li.tick()
    assert not eng.running and not li.status()["listening"]


def test_a_trim_is_kept_for_its_dongle(listener, tmp_path):
    from oasis.plugins.satellites.satellites import Listener, Declined
    li, _, _ = listener
    li.set_trim(1200)
    with pytest.raises(Declined, match="bad_trim"):
        li.set_trim(50_000)
    assert Listener(FakeEngine(), tmp_path, identity="42").trim_hz == 1200
    assert Listener(FakeEngine(), tmp_path, identity="other").trim_hz == 0


def test_a_recording_only_in_its_pass_and_it_ends_with_it(listener, tmp_path):
    from oasis.plugins.satellites.satellites import Declined
    li, now, p = listener
    with pytest.raises(Declined, match="not_listening"):
        li.record(True)
    li.listen(25544, 0)
    li.record(True)
    rec = li.status()["recording"]
    assert rec["file"].startswith("ISS_") and li.rec_stop_at == pytest.approx(p["los"] + 10, abs=2)
    now["t"] = p["los"] + 12
    li.tick()
    assert li.status()["recording"] is None and not li.status()["listening"]      # both end at LOS + 10 s
    meta = recordings.listing(recordings.folder(tmp_path))[0]
    assert meta["norad"] == 25544 and meta["mode"] == "NFM" and meta["freq_hz"] == 145_800_000
    now["t"] = p["los"] + 600                         # between passes: listening yes, recording no
    li.listen(25544, 0)
    assert li.pass_["aos"] - 300 > now["t"]
    with pytest.raises(Declined, match="no_pass_now"):
        li.record(True)


def _helper():
    path = PLUGIN / "satellites-configure"
    loader = importlib.machinery.SourceFileLoader("satellites_configure", str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("satellites_configure", loader))
    loader.exec_module(mod)
    return mod


def test_configure_writes_the_sdr_and_refuses_the_draws(tmp_path):
    h, env = _helper(), tmp_path / "oasis-satellites"
    assert h.main(["--device", "rtl-sdr-00000042", "--identity", "00000042",
                   "--params", json.dumps({"gain": "30", "ppm": -2})], env=str(env)) == 0
    assert "SOURCE=rtl\nSERIAL=00000042\nGAIN=30\nPPM=-2\n" in env.read_text()
    assert h.main(["--device", "pluto"], env=str(env)) == 0 and "SOURCE=pluto:ip:pluto.local" in env.read_text()
    assert h.main(["--device", "draws-audio", "--port", "right"], env=str(env)) == 2


def test_configure_takes_a_cat_radios_audio_and_refuses_a_digirig_with_no_radio(tmp_path):
    h, env = _helper(), tmp_path / "oasis-satellites"
    assert h.main(["--device", "IC-705 12004094", "--identity", "IC-705 12004094", "--port", "audio",
                   "--params", "{}"], env=str(env)) == 0
    assert 'SOURCE=cat\nSERIAL=\nGAIN=auto\nPPM=0\nRX=1\nDEVICE="IC-705 12004094"\n' in env.read_text()
    assert h.main(["--device", "digirig-AB12", "--identity", "AB12", "--port", "audio",
                   "--params", json.dumps({"rig": 3060})], env=str(env)) == 0
    assert 'DEVICE="digirig-AB12"' in env.read_text()
    assert h.main(["--device", "digirig-AB12", "--identity", "AB12", "--port", "audio",
                   "--params", json.dumps({"rig": 0})], env=str(env)) == 2          # nobody to retune
    assert h.main(["--device", 'bad"id', "--port", "audio"], env=str(env)) == 2


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"satellites"})
    return create_app().test_client()


def test_listening_with_no_daemon_says_so_and_recordings_are_served(client, tmp_path):
    from oasis.plugins.satellites import routes
    routes.LISTENER = "http://127.0.0.1:9"                                    # nobody there
    r = client.post("/api/satellites/listen", json={"norad": 25544, "downlink": 0}, headers=WRITE)
    assert r.status_code == 503 and r.get_json()["code"] == "satellites.listen.down"
    assert client.post("/api/satellites/listen", json={"norad": "x"}, headers=WRITE).status_code == 400
    folder = Path(recordings.folder(tmp_path))
    w = recordings.Writer(folder, "ISS_20081009-000000.wav", 48000, {"norad": 25544})
    w.write(b"\x00\x00" * 480)
    w.close()
    d = client.get("/api/satellites/recordings").get_json()
    assert [x["file"] for x in d["recordings"]] == ["ISS_20081009-000000.wav"] and d["budget"] == recordings.BUDGET_BYTES
    r = client.get("/api/satellites/recordings/ISS_20081009-000000.wav")
    assert r.status_code == 200 and r.mimetype == "audio/wav" and r.data[:4] == b"RIFF"
    assert client.get("/api/satellites/recordings/..%2Fstate.db").status_code == 404
    assert client.delete("/api/satellites/recordings/ISS_20081009-000000.wav", headers=WRITE).get_json()["ok"]
    assert client.get("/api/satellites/recordings").get_json()["recordings"] == []


def test_the_daemon_takes_control_only_from_this_machine_and_never_from_a_browser(listener):
    import threading
    import urllib.error
    import urllib.request
    from oasis.plugins.satellites.satellites import Server
    li, _, _ = listener
    srv = Server(li, ("127.0.0.1", 0))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        def post(path, body, origin=None):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **({"Origin": origin} if origin else {})})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())
        assert post("/listen", {"norad": 25544, "downlink": 0}, origin="http://evil.example")[0] == 403
        code, d = post("/listen", {"norad": 25544, "downlink": 0})
        assert code == 200 and d["listening"] and d["mode"] == "NFM" and d["nominal_hz"] == 145_800_000
        assert post("/listen", {"norad": 25544, "downlink": 1}) == (409, {"ok": False, "code": "not_demodulable"})
        assert post("/listen", {"norad": "x"})[0] == 400
        with urllib.request.urlopen(base + "/status", timeout=5) as r:
            assert json.loads(r.read())["norad"] == 25544
        assert post("/stop", {})[1]["listening"] is False
    finally:
        srv.shutdown()


def test_which_downlinks_are_decoded():
    assert [listen_api.decodes(m) for m in ("AFSK", "AFSK TUBiX10", "APRS", "afsk")] == [True] * 4
    assert [listen_api.decodes(m) for m in ("FM", "FSK", "GMSK", "SSTV", "", None)] == [False] * 6
    assert listen_api.decoders("SSTV") == ["sstv"] and listen_api.decoders("AFSK") == ["packets"]
    assert listen_api.decoders("FM") == []


class FakeDecoder:
    made = []

    def __init__(self, engine, *_, **__):
        self.engine, self.running = engine, False
        FakeDecoder.made.append(self)

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def status(self):
        return {"count": 1, "level": 50, "error": None, "packets": [{"src": "N0CALL"}]}


def iss_listener(tmp_path, **kw):
    pytest.importorskip("sgp4")
    from oasis.plugins.satellites import predict, roster
    from oasis.plugins.satellites.satellites import Listener
    iss = {**ISS, "downlinks": [{"mode": "FM", "freq_mhz": 145.8}, {"mode": "AFSK", "freq_mhz": 145.825},
                                {"mode": "SSTV", "freq_mhz": 145.8}]}
    roster.save({"built_at": "x", "count": 1, "satellites": [iss]}, tmp_path / "satellites" / "roster.json")
    home = predict.site(41.71, -72.73)
    first = predict.passes(predict.satrec(iss), home, EPOCH, 24, 10.0)[0]
    now = {"t": first["aos"] + 60}
    return Listener(FakeEngine(), tmp_path, identity="42", clock=lambda: now["t"], station=home, **kw), now, first


def test_a_downlink_is_decoded_only_while_its_live_is_on(tmp_path):
    from oasis.plugins.satellites.satellites import Declined
    FakeDecoder.made.clear()
    li, _, _ = iss_listener(tmp_path, decoder=FakeDecoder, sstv=FakeDecoder)
    li.listen(25544, 1)
    st = li.status()
    assert st["decoders"] == ["packets"] and st["live"] == [] and st["decode"] is None and not FakeDecoder.made
    li.set_live("packets", True)
    one = FakeDecoder.made[-1]
    assert one.running and li.status()["live"] == ["packets"] and li.status()["decode"]["packets"] == [{"src": "N0CALL"}]
    with pytest.raises(Declined, match="not_this_downlink"):
        li.set_live("sstv", True)
    li.listen(25544, 2)                                                         # another downlink: LIVE is off again
    assert not one.running and li.status()["live"] == [] and li.status()["decoders"] == ["sstv"]
    li.set_live("sstv", True)
    assert li.status()["sstv"] is not None
    li.set_live("sstv", False)
    assert not FakeDecoder.made[-1].running
    li.listen(25544, 0)
    assert li.status()["decoders"] == [] and li.status()["decode"] is None
    li.stop()
    with pytest.raises(Declined, match="not_listening"):
        li.set_live("packets", True)


def test_a_recording_says_its_downlink_and_is_decoded_when_it_ends_if_the_station_says_so(tmp_path):
    from oasis.plugins.satellites import settings
    spawned = []
    li, now, p = iss_listener(tmp_path, spawn=spawned.append)
    li.listen(25544, 1)
    li.record(True)
    name = li.writer.name
    li.stop_recording()
    meta = recordings.sidecar(recordings.folder(tmp_path), name)
    assert meta["downlink_mode"] == "AFSK" and meta["downlink"] == 1 and spawned == []      # by hand: nothing started
    settings.save({"decode_after": "auto"}, tmp_path / "satellites" / settings.FILE)
    now["t"] += 1
    li.record(True)
    li.stop_recording()
    assert len(spawned) == 1 and spawned[0].endswith(".wav")
    li.listen(25544, 0)                                                         # voice: nothing to decode
    now["t"] += 1
    li.record(True)
    li.stop_recording()
    assert len(spawned) == 1


class FakeDirewolf:
    def __init__(self, argv, **_):
        import io
        self.argv, self.ended = argv, False
        self.conf = Path(argv[argv.index("-c") + 1]).read_text()
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO(b"Dire Wolf version 1.7\n"
                                 b"ISS audio level = 48(12/10)   [NONE]   __|||||||\n"
                                 b"[0.4] N0CALL-7>CQ,RS0ISS*,WIDE2-1:=4730.00N/12200.00W-hello\n"
                                 b"[0.3] N0CALL>APRS:>status\n")

    def terminate(self):
        self.ended = True

    def wait(self, timeout=None):
        return 0


def test_the_decoder_runs_direwolf_receive_only_and_keeps_the_latest_first():
    import time
    from oasis.plugins.radio import direwolf
    from oasis.plugins.satellites import decode
    procs = []
    eng = FakeEngine()
    d = decode.Decoder(eng, popen=lambda argv, **kw: procs.append(FakeDirewolf(argv, **kw)) or procs[-1], clock=lambda: 100.0)
    assert d.start()
    p = procs[0]
    assert p.conf == direwolf.CONF and "AGWPORT 0" in p.conf and "KISSPORT 0" in p.conf     # no port: it can only listen
    assert p.argv[-1] == "-" and "48000" in p.argv
    for _ in range(50):
        if d.status()["count"] == 2:
            break
        time.sleep(0.02)
    st = d.status()
    assert st["count"] == 2 and st["level"] == 48
    assert [x["src"] for x in st["packets"]] == ["N0CALL", "N0CALL-7"]                     # newest first
    assert st["packets"][1] == {"at": 100.0, "src": "N0CALL-7", "dest": "CQ", "path": "RS0ISS*,WIDE2-1",
                                "payload": "=4730.00N/12200.00W-hello"}
    conf = Path(p.argv[p.argv.index("-c") + 1])
    d.stop()
    assert p.ended and not eng.subs and not conf.exists()


def test_no_direwolf_says_so():
    from oasis.plugins.satellites import decode

    def missing(*_, **__):
        raise FileNotFoundError("direwolf")
    d = decode.Decoder(FakeEngine(), popen=missing)
    assert not d.start() and d.status()["error"] == "no_direwolf"


def test_decode_live_and_pictures_through_oasis_web(client, tmp_path, monkeypatch):
    from oasis.plugins.satellites import decode_file, routes
    routes.LISTENER = "http://127.0.0.1:9"
    assert client.post("/api/satellites/listen/live", json={"kind": "radar", "on": True}, headers=WRITE).status_code == 400
    assert client.post("/api/satellites/listen/live", json={"kind": "sstv", "on": True}, headers=WRITE).status_code == 503
    folder = Path(recordings.folder(tmp_path))
    for name, meta in (("ISS_1.wav", {"downlink_mode": "SSTV", "mode": "NFM"}), ("SO-50_1.wav", {"downlink_mode": "FM", "mode": "NFM"})):
        w = recordings.Writer(folder, name, 48000, meta)
        w.close()
    started = []
    monkeypatch.setattr(decode_file, "spawn", lambda name, python: started.append((name, python)))
    assert client.post("/api/satellites/recordings/ISS_1.wav/decode", headers=WRITE).get_json()["ok"]
    assert started == [("ISS_1.wav", "/usr/bin/python3")]                    # numpy: the system Python's
    r = client.post("/api/satellites/recordings/SO-50_1.wav/decode", headers=WRITE)
    assert r.status_code == 409 and r.get_json()["code"] == "satellites.recordings.nothing_to_decode"
    open(recordings.marker(str(folder), "ISS_1.wav"), "w").close()
    r = client.post("/api/satellites/recordings/ISS_1.wav/decode", headers=WRITE)
    assert r.status_code == 409 and r.get_json()["code"] == "satellites.recordings.decoding"
    assert client.get("/api/satellites/recordings").get_json()["recordings"][1]["decoding"] is True
    assert client.post("/api/satellites/recordings/none.wav/decode", headers=WRITE).status_code == 404
    pics = Path(recordings.pictures(tmp_path))
    pics.mkdir(parents=True)
    (pics / "ISS_1_1.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    r = client.get("/api/satellites/pictures/ISS_1_1.png")
    assert r.status_code == 200 and r.mimetype == "image/png"
    assert client.get("/api/satellites/pictures/..%2Fstate.db").status_code == 404
