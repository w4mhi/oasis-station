"""Winlink's audio (plugins/winlink/audio.py): Direwolf's level from its
journal (lines captured on .46, 2026-10-08), the dBFS meter, the trim, the
test frame and where it applies."""
import array
import math
import subprocess

import pytest

from oasis.common import db, devices, hardware
from oasis.plugins.winlink import audio

T = 1791478020780670


def rec(msg, us=T):
    return {"MESSAGE": msg, "__REALTIME_TIMESTAMP": str(us)}


def feed(lines):
    p = audio.Pairing()
    return [r for r in (p.feed(rec(m)) for m in lines) if r]


def test_a_level_counts_with_the_frame_received_after_it():
    out = feed(["N0CALL audio level = 41(11/6)    __|||||__", "[1.4] N0CALL>N0CALM-10:(SABM cmd, p=1)"])
    assert out == [{"level": 41, "mark": 11, "space": 6, "at": T / 1e6, "channel": 1, "warning": None}]


def test_the_warning_between_belongs_to_that_channel():
    out = feed(["N0CALL audio level = 3(0/0)    ___|_____",
                "Audio input level is too low.  Increase so most stations are around 50.",
                "[0.3] N0CALL>N0CALM-10:(RR res, n(r)=3, f=1)",
                "N0CALL audio level = 41(11/6)    __||||___", "[1.3] N0CALL>N0CALM-10:(RR res, n(r)=3, f=1)"])
    assert [(r["channel"], r["level"], r["warning"]) for r in out] == [(0, 3, "low"), (1, 41, None)]


def test_our_own_transmit_and_other_lines_drop_a_level():
    assert feed(["N0CALL audio level = 41(11/6)", "[1L] N0CALM-10>N0CALL:(UA res, f=1)"]) == []
    assert feed(["N0CALL audio level = 41(11/6)", "Digipeater WIDE2 ...", "[1.4] N0CALL>N0CALM-10:(DM res, f=1)"]) == []
    assert feed(["[1.4] N0CALL>N0CALM-10:(DM res, f=1)"]) == []


def pcm(left, right, n=4800):
    a = array.array("h")
    for i in range(n):
        a.extend([int(left * math.sin(i / 7)), int(right * math.sin(i / 5))])
    return a.tobytes()


def test_each_channel_measured_apart():
    out = audio.levels(pcm(3276, 0), 2)
    assert out[0]["channel"] == 0 and -24 < out[0]["rms_dbfs"] < -22 and not out[0]["silent"]
    assert out[1] == {"channel": 1, "rms_dbfs": -120.0, "peak": 0, "clipping": False, "silent": True}
    assert audio.levels(pcm(32767, 100), 2)[0]["clipping"] is True


AMIXER = """Simple mixer control 'ADC Level',0
  Capabilities: volume
  Playback channels: Front Left - Front Right
  Capture channels: Front Left - Front Right
  Limits: 0 - 64
  Front Left: 6 [9%] [-9.00dB]
  Front Right: 60 [94%] [18.00dB]
"""
DRAWS = {"card": "draws", "pcm": "draws_shared_in", "channels": 2, "control": "ADC Level", "tnc_unit": "oasis-tnc-draws",
         "raw_max": 64, "raw_step": 6, "kiss": 8001}


class Amixer:
    def __init__(self, text=AMIXER):
        self.text, self.calls = text, []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        if argv[0] == "sudo":
            return subprocess.CompletedProcess(argv, 0, "", "")
        if argv[3] == "sset":
            left, right = argv[-1].split(",")
            self.text = AMIXER.replace("Left: 6 [9%] [-9.00dB]", f"Left: {left} [0%] [{int(left) / 2 - 12:.2f}dB]") \
                              .replace("Right: 60 [94%] [18.00dB]", f"Right: {right} [0%] [{int(right) / 2 - 12:.2f}dB]")
        return subprocess.CompletedProcess(argv, 0, self.text, "")


def test_the_control_read_per_channel():
    assert audio.read_control(DRAWS, Amixer()) == {0: {"raw": 6, "db": -9.0}, 1: {"raw": 60, "db": 18.0}}


def test_a_press_is_3_db_on_one_channel_from_the_value_read():
    run = Amixer()
    out = audio.trim(DRAWS, 0, 1, run)
    assert run.calls[1] == ["amixer", "-c", "draws", "sset", "ADC Level", "--", "12,60"]   # the other channel kept
    assert out["control"][0] == {"raw": 12, "db": -6.0} and out["clamped"] is None


def test_a_limit_says_so_and_writes_nothing_past_it():
    assert audio.trimmed(2, -1) == (0, "min") and audio.trimmed(62, 1) == (64, "max")
    run = Amixer(AMIXER.replace("Left: 6 [9%] [-9.00dB]", "Left: 0 [0%] [-12.00dB]"))
    out = audio.trim(DRAWS, 0, -1, run)
    assert out["clamped"] == "min" and len(run.calls) == 1


def test_the_test_frame():
    frame = audio.ui_frame("N0CALL-10")
    assert frame[:7] == bytes(c << 1 for c in b"APDW17") + b"\xe0"
    assert frame[7:14] == bytes(c << 1 for c in b"N0CALL") + bytes([0x60 | (10 << 1) | 1])
    assert frame[14:16] == b"\x03\xf0" and frame.endswith(b"OASIS TEST")
    assert audio.kiss(b"a\xc0b\xdb") == b"\xc0\x00a\xdb\xdcb\xdb\xdd\xc0"


def test_the_test_is_about_3_seconds_in_one_write():
    frames = audio.test_frames("N0CALL")
    assert len(frames) == 2 and all(len(f) == 16 + 200 for f in frames)
    assert frames[0][16:].startswith(b"OASIS TEST 1/2 N0CALL ")
    bits = sum((len(f) + 2 + 2) * 8 for f in frames)            # + FCS and a flag each
    assert 2.6 < bits / 1200 < 3.4

    class Sock:
        def __init__(self):
            self.writes = []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def sendall(self, b):
            self.writes.append(b)
    sock = Sock()
    audio.send_test(1, "N0CALL", connect=lambda addr, timeout: sock if addr == ("127.0.0.1", 8002) else None)
    assert len(sock.writes) == 1 and sock.writes[0].count(b"\xc0\x00") == 2


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    yield c
    c.close()


def test_where_it_applies(conn):
    assert audio.target(conn) is None
    devices.seen(conn, "draws")
    devices.assign(conn, "draws-audio", "right", ["winlink"])
    t = audio.target(conn)
    assert (t["channel"], t["ptt"], t["pcm"], t["tnc_unit"]) == (1, "gpio23", "draws_shared_in", "oasis-tnc-draws")
    bt = devices.seen(conn, "bt-kiss", "AA:BB:CC:DD:EE:FF", model="th-d75")
    devices.assign(conn, bt, "kiss", ["winlink"])
    assert audio.target(conn) == {"modem": "radio"}


# ── the routes ────────────────────────────────────────────────────────────────

from oasis.common import features  # noqa: E402
from oasis.plugins.winlink import routes  # noqa: E402
from oasis.server.app import create_app  # noqa: E402

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    c = db.connect(tmp_path / "state.db")
    devices.seen(c, "draws")
    devices.assign(c, "draws-audio", "left", ["winlink"])
    c.close()
    monkeypatch.setattr(features, "installed_now", lambda: {"winlink", "ax25"})
    run = Amixer()
    monkeypatch.setattr(audio.subprocess, "run", run)
    routes._trims.clear()
    return create_app().test_client(), run


def test_the_card_learns_where_and_the_levels_now(app):
    client, _run = app
    d = client.get("/api/winlink/audio").get_json()
    assert d["target"]["channel"] == 0 and d["control"] == {"0": {"raw": 6, "db": -9.0}, "1": {"raw": 60, "db": 18.0}}


def test_trim_steps_the_winlink_channel_and_remembers_when(app):
    client, run = app
    d = client.post("/api/winlink/audio/trim", json={"step": 1}, headers=H).get_json()
    assert d["control"]["0"]["raw"] == 12 and d["control"]["1"]["raw"] == 60 and "0" in d["trimmed_at"]
    assert run.calls[-1][:2] == ["sudo", "-n"] and run.calls[-1][2].endswith("winlink-audio-store")
    assert d["stored"] is True                                       # kept across a power cut
    assert client.post("/api/winlink/audio/trim", json={"step": 2}, headers=H).status_code == 400
    assert client.post("/api/winlink/audio/trim", json={"step": True}, headers=H).status_code == 400
    assert client.post("/api/winlink/audio/trim", json={"step": 1}).status_code != 200      # the header


def test_the_live_calls_are_forwarded(app, monkeypatch):
    client, _run = app
    seen = []
    monkeypatch.setattr(routes.client, "call", lambda name, args: seen.append(name) or {"sent": True})
    assert client.post("/api/winlink/audio/test-transmit", headers=H).get_json() == {"ok": True, "sent": True}
    client.post("/api/winlink/audio/keepalive", headers=H)
    assert seen == ["winlink.test_transmit", "winlink.meter"]

    def refuse(name, args):
        raise routes.client.StateRefused("winlink.too_soon", s=4)
    monkeypatch.setattr(routes.client, "call", refuse)
    r = client.post("/api/winlink/audio/test-transmit", headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "winlink.too_soon"


DRAPI_AMIXER = """Simple mixer control 'Capture',0
  Capabilities: cvolume
  Capture channels: Front Left - Front Right
  Limits: Capture 0 - 31
  Front Left: Capture 31 [100%] [12.00dB]
  Front Right: Capture 31 [100%] [12.00dB]
"""


def test_the_dra_pi_is_one_channel_on_a_stereo_control_in_1_5_db_steps():
    drapi = hardware.audio("dra-pi")
    assert (drapi["card"], drapi["control"], drapi["channels"], drapi["kiss"]) == ("audioinjectorpi", "Capture", 1, 8011)
    calls = []

    def run(argv, **kw):                                        # a mono value sets both sides alike
        calls.append(argv)
        text = DRAPI_AMIXER if not any(c[3] == "sset" for c in calls) else DRAPI_AMIXER.replace(" 31 [100%] [12.00dB]", " 29 [93%] [9.00dB]")
        return subprocess.CompletedProcess(argv, 0, text, "")
    assert audio.read_control(drapi, run) == {0: {"raw": 31, "db": 12.0}}
    out = audio.trim(drapi, 0, -1, run)                         # a press down: 3 dB, 2 raw steps
    assert calls[2][3:] == ["sset", "Capture", "--", "29"] and out["clamped"] is None
    assert out["control"] == {0: {"raw": 29, "db": 9.0}}
    assert audio.trimmed(30, 1, 2, 31) == (31, "max")


def test_the_dra_pi_test_frame_goes_to_its_own_kiss_port():
    seen = []

    class Sock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def sendall(self, b):
            pass
    audio.send_test(0, "N0CALL", 8011, connect=lambda addr, timeout: (seen.append(addr), Sock())[1])
    assert seen == [("127.0.0.1", 8011)]


def test_a_digirigs_card_is_found_by_its_place_and_trims_its_rx_gain():
    # WINLINK's TEST and meter for the IC-7000 on a DigiRig (.46, 2026-10-18).
    from oasis.common import hardware
    from oasis.plugins.winlink import audio as wa
    spec = hardware.audio("digirig", 1)
    asked = []
    out = wa.placed(spec, {"identity": "3e54"}, find=lambda tty: asked.append(tty) or 3)
    assert asked == ["/dev/oasis-3e54-cat"]
    assert out["card"] == "3" and out["pcm"] == "oasis_cat_shared:3" and out["control"] == "param:rx_gain"
    assert out["tnc_unit"] == "oasis-tnc-cat@1" and out["kiss"] == 8022            # its slot's chain
    gone = wa.placed(spec, {"identity": "3e54"}, find=lambda tty: None)
    assert gone["pcm"] is None
    with pytest.raises(OSError):
        wa.capture(gone)
    assert wa.placed(hardware.audio("ic-705"), {"identity": "x"})["card"] == "IC705"   # by name: untouched


def test_the_ptt_named_is_the_lines_or_cats():
    from oasis.plugins.winlink import audio as wa
    assert wa._ptt("draws-audio", {"id": "left", "ptt": "gpio12"}, {}) == "gpio12"
    audio_port = {"id": "audio", "with": "cat"}
    assert wa._ptt("digirig", audio_port, {"rig": 0, "ptt": "rts"}) == "rts"      # an HT: the DigiRig keys
    assert wa._ptt("digirig", audio_port, {"rig": 3060, "ptt": "rts"}) == "cat"



def test_winlinks_rx_level_on_a_digirig_is_its_rx_gain_one_value_everywhere():
    # Old oasis trimmed a DigiRig's RX level in WINLINK; 2.x hid it (no ALSA control named).
    from oasis.common import hardware
    from oasis.plugins.winlink import audio as wa
    t = {**wa.placed(hardware.audio("digirig", 0), {"identity": "3e54"}, find=lambda tty: 3),
         "kind": "digirig", "device": "digirig-3e54", "channel": 0, "slot": 0, "params": {"rx_gain": 27}}
    assert wa.read_control(t) == {0: {"raw": 27, "db": 15}}                            # +15 dB
    kept, ran, told = [], [], []
    out = wa.trim(t, 0, 1, run=lambda argv, **kw: ran.append(argv[-2:]), keep=lambda d, p: kept.append((d, p)),
                  post=lambda body: told.append(body) or {"ok": True, "result": {"rx_gain": body["value"]}})
    assert out == {"control": {0: {"raw": 30, "db": 18}}, "clamped": None}             # a press is 3 dB
    assert kept == [("digirig-3e54", {"rx_gain": 30})]                                  # STATION and RADIO see it
    assert ran == [["name=Auto Gain Control", "off"], ["name=Mic Capture Volume", "30"]]    # the card at once
    assert told[0]["op"] == "card_gain" and told[0]["value"] == 30                     # oasis-cat's next capture keeps it
    # A DigiRig with no CAT (an HT): no oasis-cat to tell, the trim still holds.
    def refused(body):
        raise OSError("oasis-cat: connection refused")
    out = wa.trim(dict(t, params={"rx_gain": 34}), 0, 1, run=lambda argv, **kw: None, keep=lambda d, p: None, post=refused)
    assert out["control"][0]["raw"] == 35 and out["clamped"] == "max"                  # up to the top, said so
    out = wa.trim(dict(t, params={"rx_gain": 35}), 0, 1, run=lambda argv, **kw: pytest.fail("set"), keep=lambda d, p: pytest.fail("kept"))
    assert out["clamped"] == "max"
