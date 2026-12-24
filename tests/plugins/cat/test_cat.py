"""CAT support (plugins/cat): the udev names of a CAT radio's ports (never a
clock source), rigctld's replies as .46's IC-705 gave them, the daemon's
answering / silent, the flow, cat-configure and the units."""
import importlib.machinery
import os
import importlib.util
import io
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from oasis.common import hardware
from oasis.plugins.cat import caps, daemon, flow, install, models, names, rig, tnc
from oasis.plugins.gps import install as gps

PLUGIN = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "cat"


def test_udev_names_each_port_by_the_radio_chip_and_its_interface():
    text = install.udev_text(hardware.kinds())
    lines = [line for line in text.splitlines() if not line.startswith("#")]
    match = 'SUBSYSTEM=="tty", ATTRS{idVendor}=="0c26", ATTRS{idProduct}=="0036", '
    keep = ', ENV{SYSTEMD_WANTS}=""'                # gpsd's hotplug never probes a CAT port
    plain = [line for line in lines if "oasis-usb-" in line]
    assert [line for line in lines if line not in plain] == [
        # A DigiRig's serial chip, for the radio chosen on it; its sound card is left alone.
        'SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", ATTRS{idProduct}=="ea60", ENV{ID_USB_INTERFACE_NUM}=="00", '
        'SYMLINK+="oasis-$env{ID_SERIAL_SHORT}-cat"' + keep,
        'SUBSYSTEM=="sound", KERNEL=="card*", ATTRS{idVendor}=="08bb", ATTRS{idProduct}=="2901", ATTR{id}="IC705", ENV{ACP_IGNORE}="1"',
        match + 'ENV{ID_USB_INTERFACE_NUM}=="00", SYMLINK+="oasis-$env{ID_SERIAL_SHORT}-cat"' + keep,
        match + 'ENV{ID_USB_INTERFACE_NUM}=="02", SYMLINK+="oasis-$env{ID_SERIAL_SHORT}-gps", '
                'SYMLINK+="oasis-cat-gps", TAG+="systemd", ENV{SYSTEMD_WANTS}+="gpsdctl@oasis\\x2dcat\\x2dgps.service"',
    ]
    # A plain USB serial cable: one line per chip, named by its USB socket (%b).
    chips = hardware.kinds()["usb-serial"]["detect"]["usb"]
    assert plain == [f'SUBSYSTEM=="tty", ATTRS{{idVendor}}=="{v}", ATTRS{{idProduct}}=="{p}", '
                     f'SYMLINK+="oasis-usb-%b-cat"' + keep for v, p in chips]
    assert "# ic-705" in text.splitlines() and "# usb-serial" in text.splitlines()
    # udev reads a "#" after a rule as an invalid key and drops the rule (.46, 2.212.0).
    assert all("#" not in line for line in lines)


def test_the_name_is_udevs_serial():
    # udevadm on .46: ID_SERIAL_SHORT=IC-705_12004094.
    assert names.udev_serial("IC-705 12004094") == "IC-705_12004094"
    assert names.udev_serial("  a  b/c ") == "a_b_c"
    assert names.tty("IC-705 12004094", "cat") == "/dev/oasis-IC-705_12004094-cat"


def test_no_cat_name_is_a_clock_source():
    # gpsd feeds /run/chrony.clk.<basename>.sock; the gps plugin declares refclocks by kernel name only.
    gps_name = names.tty("IC-705 12004094", "gps").rsplit("/", 1)[1]
    assert gps_name not in gps.NODES
    assert f"chrony.clk.{gps_name}.sock" not in gps.chrony_text()


# -- rigctld ------------------------------------------------------------------

# rigctld 4.6.2 and the IC-705 on .46, 2026-10-16 (the extended replies, "+<cmd>").
REPLIES = {
    "l RF": ["get_level: RF", "1", "RPRT 0"],
    "u TONE": ["get_func: TONE", "1", "RPRT 0"],
    "u TSQL": ["get_func: TSQL", "0", "RPRT 0"],
    "f": ["get_freq:", "Frequency: 444525000", "RPRT 0"],
    "m": ["get_mode:", "Mode: FM", "Passband: 12000", "RPRT 0"],
    "l STRENGTH": ["get_level: STRENGTH", "-54", "RPRT 0"],
    "t": ["get_ptt:", "PTT: 0", "RPRT 0"],
    "v": ["get_vfo:", "RPRT -11"],
    "l RFPOWER": ["get_level: RFPOWER", "1", "RPRT 0"],
    "l VD_METER": ["get_level: VD_METER", "14.6316", "RPRT 0"],
    "l SQL": ["get_level: SQL", "0.301961", "RPRT 0"],
    "l AF": ["get_level: AF", "0", "RPRT 0"],
    "r": ["get_rptr_shift:", "Rptr Shift: +", "RPRT 0"],
    "o": ["get_rptr_offs:", "Rptr Offset: 5000000", "RPRT 0"],
    "c": ["get_ctcss_tone:", "CTCSS Tone: 1035", "RPRT 0"],
}


class FakeRigctld:
    """A socket-like file: answers each "+cmd" line from REPLIES."""

    def __init__(self, replies=REPLIES):
        self.replies, self.out, self.asked = replies, io.BytesIO(), []

    def makefile(self, mode):
        return self

    def write(self, data):
        cmd = data.decode().strip()[1:]
        self.asked.append(cmd)
        known = [cmd, "RPRT 0"] if cmd[:1].isupper() else [cmd, "RPRT -1"]     # a set is taken, an unknown get refused
        self.out = io.BytesIO(("\n".join(self.replies.get(cmd, known)) + "\n").encode())

    def flush(self):
        pass

    def readline(self):
        return self.out.readline()

    def close(self):
        pass


def fake_rig(replies=REPLIES):
    server = FakeRigctld(replies)
    return rig.Rig(connect=lambda addr, timeout: server), server


def test_a_reply_is_its_fields_and_a_refusal_raises():
    assert rig.parse(REPLIES["m"]) == {"Mode": "FM", "Passband": "12000"}
    assert rig.parse(REPLIES["l STRENGTH"]) == {"value": "-54"}
    with pytest.raises(rig.RigError) as refused:
        rig.parse(REPLIES["v"])
    assert refused.value.code == -11
    with pytest.raises(rig.RigError):
        rig.parse(["get_freq:", "Frequency: 1"])                  # cut short


def test_a_fast_look_reads_the_dial_and_a_slow_one_the_settings():
    r, server = fake_rig()
    assert rig.read(r, look=1) == {"freq_hz": 444525000, "strength_db": -54, "ptt": False}
    assert server.asked == ["f", "l STRENGTH", "t"]               # the mode is CI-V's: Hamlib's passband lies
    slow = rig.read(r, look=0)
    assert "vd_v" not in slow and slow["offset_hz"] == 5000000      # the supply is CI-V's (civ.vd_volts)
    assert slow["tone_dhz"] == 1035 and slow["squelch"] == 0.301961 and slow["rf_power"] == 1


def test_the_shift_is_read_in_the_consoles_words():
    for said, shift in (("+", "+"), ("-", "-"), ("None", "S"), ("odd", None)):
        for name in ("Rptr Shift", "Repeater Shift"):
            r, _ = fake_rig(dict(REPLIES, r=["get_rptr_shift:", f"{name}: {said}", "RPRT 0"]))
            assert rig.read(r, look=0).get("shift") == shift


def test_a_refused_setting_is_left_out_but_no_frequency_is_no_answer():
    r, _ = fake_rig(dict(REPLIES, **{"l AF": ["get_level: AF", "RPRT -11"]}))
    assert "af" not in rig.read(r, look=0)
    r, _ = fake_rig(dict(REPLIES, f=["get_freq:", "RPRT -5"]))   # the radio off: rigctld times out
    with pytest.raises(rig.RigError):
        rig.read(r, look=1)


def test_rigctld_unreachable_is_no_answer():
    def refuse(addr, timeout):
        raise ConnectionRefusedError("refused")
    with pytest.raises(rig.RigError):
        rig.read(rig.Rig(connect=refuse), look=1)


# -- the daemon ---------------------------------------------------------------

def test_answering_then_silent_after_three_misses():
    state = daemon.State(device="IC-705-12004094", clock=lambda: 100.0)
    q = state.subscribe()
    assert q.get_nowait()["answering"] is None                    # the whole picture first
    state.heard({"freq_hz": 444525000, "mode": "FM"})
    assert q.get_nowait() == {"radio": {"freq_hz": 444525000, "mode": "FM"}, "answering": True}
    state.heard({"freq_hz": 444525000, "mode": "FM"})
    assert q.empty()                                              # nothing changed, nothing sent
    for _ in range(daemon.MISSES - 1):
        state.missed("RPRT -5")
    assert state.snapshot()["answering"] is True and q.empty()
    state.missed("RPRT -5")
    assert q.get_nowait() == {"answering": False, "error": "RPRT -5"}
    assert state.snapshot()["radio"]["freq_hz"] == 444525000      # the last word kept, read with answering False


def test_a_slow_subscriber_is_dropped():
    state = daemon.State()
    q = state.subscribe()
    for hz in range(daemon.QUEUE + 1):
        state.heard({"freq_hz": hz})
    assert q not in state.subscribers


def test_status_is_served_and_shared_only_with_this_host():
    state = daemon.State(device="IC-705-12004094")
    state.heard({"freq_hz": 144390000, "mode": "FM"})
    server = daemon.Server(state, ("127.0.0.1", 0))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/status", headers={"Origin": "http://127.0.0.1:8083"})
        with urllib.request.urlopen(req, timeout=3) as r:
            assert r.headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:8083"
            body = json.loads(r.read())
        assert body["answering"] is True and body["radio"] == {"freq_hz": 144390000, "mode": "FM"}
        req = urllib.request.Request(f"http://127.0.0.1:{port}/status", headers={"Origin": "http://evil.example"})
        with urllib.request.urlopen(req, timeout=3) as r:
            assert r.headers["Access-Control-Allow-Origin"] is None
    finally:
        server.shutdown()
        server.server_close()


# -- the flow -----------------------------------------------------------------

def test_the_flow_is_the_radio_answering():
    up = flow.from_status({"answering": True, "radio": {"freq_hz": 444525000, "mode": "FM", "strength_db": -54}})
    assert up["flowing"] is True and up["level"] == 0.0
    assert up["reading"] == {"key": "cat.reading", "vars": {"mhz": "444.525", "mode": "FM"}}
    assert flow.from_status({"answering": True, "radio": {"freq_hz": 7074000, "strength_db": 6}})["level"] == 0.53
    assert flow.from_status({"answering": False, "radio": {}})["flowing"] is False
    assert flow.from_status(None)["flowing"] is None              # oasis-cat not running: nobody can tell
    assert flow.from_status({"answering": None, "radio": {}})["flowing"] is None


def test_the_provider_publishes_each_radio_on_change():
    sent, up = [], {flow.status_url(0): {"device": "A", "answering": True, "radio": {}},
                    flow.status_url(2): {"device": "B", "answering": False, "radio": {}}}
    f = flow.Flow({}, lambda topic, data: sent.append((topic, data)), ask=lambda url: up.get(url), start=False)
    f.tick(now=0)
    f.tick(now=1)
    assert [(t, d["service"], d["flowing"]) for t, d in sent] == [("cat.flow", "cat@A", True), ("cat.flow", "cat@B", False)]
    del up[flow.status_url(2)]                      # B's oasis-cat stopped: unknown, never silent
    f.tick(now=2)
    assert sent[-1][1]["service"] == "cat@B" and sent[-1][1]["flowing"] is None and len(sent) == 3
    f.tick(now=2 + flow.HEARTBEAT_S)
    assert len(sent) == 5
    assert flow.Flow({}, sent.append, ask=lambda url: None, start=False).tick(now=0) is None   # nothing ever ran: silent bus


# -- cat-configure and the units ------------------------------------------------

def helper():
    loader = importlib.machinery.SourceFileLoader("cat_configure", str(PLUGIN / "cat-configure"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("cat_configure", loader))
    loader.exec_module(mod)
    return mod


IC705 = {"rig": 3085, "baud": 115200, "serial": "8N1", "handshake": "none", "civ": "", "ptt": "cat",
         "line_by": "", "by": "serial"}


def test_the_helper_names_the_port_as_udev_does():
    mod = helper()
    for serial in ("IC-705 12004094", "  a  b/c ", "x\ty"):
        assert mod.udev_serial(serial) == names.udev_serial(serial)
    s = mod.settings("IC-705-12004094", "IC-705 12004094", "cat", IC705)
    assert s["tty"] == names.tty("IC-705 12004094", "cat") and s["rig"] == 3085 and s["baud"] == 115200
    # A plain cable is named by its USB socket, as the udev rule names it.
    s = mod.settings("usb-serial-1-1.3", "1-1.3", "cat", dict(IC705, by="socket"))
    assert s["tty"] == names.socket_tty("1-1.3") == "/dev/oasis-usb-1-1.3-cat"


def test_the_helper_writes_rigctlds_ptt_and_civ_only_when_asked():
    mod = helper()
    plain = mod.text("d", mod.settings("d", "1-1.3", "cat", dict(IC705, by="socket")))
    assert "RIG_ARGS=\n" in plain and "RIG_SERIAL=8N1\n" in plain and "RIG_PTT=cat\n" in plain
    keyed = mod.text("d", mod.settings("d", "1-1.3", "cat", dict(IC705, rig=1022, baud=38400, serial="8N2",
                                                                  ptt="rts", line_by="rigctld", by="socket")))
    assert "RIG_ARGS=--ptt-type=RTS --ptt-file=/dev/oasis-usb-1-1.3-cat\n" in keyed and "RIG_SERIAL=8N2" in keyed
    civ = mod.text("d", mod.settings("d", "x", "cat", dict(IC705, civ="0x94")))
    assert "RIG_ARGS=--set-conf=civaddr=148\n" in civ


@pytest.mark.parametrize("args", [
    ("IC-705-12004094", "IC-705 12004094", "gps", IC705),                                # not the CAT port
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, rig="3085")),
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, baud=300)),
    ("IC-705-12004094", "IC-705; rm -rf /", "cat", IC705),
    ("../etc", "IC-705 12004094", "cat", IC705),
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, rig=0)),                    # no radio
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, serial="9N1")),
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, civ="A4")),
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, ptt="key")),
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, line_by="rigctld")),        # CAT PTT is no line
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, ptt="rts", handshake="hardware")),
    ("IC-705-12004094", "IC-705 12004094", "cat", dict(IC705, by="path")),
])
def test_the_helper_refuses_what_it_should_not_write(args):
    with pytest.raises(ValueError):
        helper().settings(*args)


def test_oasis_cat_owns_the_port_and_rigctld_listens_on_loopback_only():
    text = install.rigctld_unit("op")
    assert "-T 127.0.0.1" in text and "-t ${RIGCTLD_PORT}" in text and "-r /run/oasis-cat/%i/civ" in text   # its oasis-cat's pty
    assert "BindsTo=oasis-cat@%i.service" in text and "After=oasis-cat@%i.service" in text
    assert "EnvironmentFile=/etc/default/oasis-cat-%i" in text
    cat = install.cat_unit("op", "/home/op/oasis-station", "/home/op/oasis-station/data")
    assert "RuntimeDirectory=oasis-cat/%i" in cat and "-m oasis.plugins.cat" in cat and "CAT_PTY=/run/oasis-cat/%i/civ" in cat
    assert "Restart=" not in text and "Restart=" not in cat       # the reconciler restarts (decision 15)


# -- CI-V, the sharer and the controls (2.214) -----------------------------------------

from oasis.plugins.cat import civ, radio as radiomod, sharer as sharermod  # noqa: E402


def test_frames_are_split_whole_and_routed_by_address():
    data = bytes.fromhex("fe fe e0 a4 04 05 03 fd fe fe e1 a4 15 01 01 fd fe fe e0 a4 27 00 00 01 11 fd fe fe e0")
    frames, rest = civ.split(data)
    assert [f.hex(" ") for f in frames] == ["e0 a4 04 05 03", "e1 a4 15 01 01", "e0 a4 27 00 00 01 11"]
    assert rest == bytes.fromhex("fe fe e0")                      # a frame cut short waits for the next read
    assert [civ.to(f) for f in frames] == [civ.RIGCTLD, civ.OASIS, civ.RIGCTLD]
    assert [civ.is_scope(f) for f in frames] == [False, False, True]


def test_what_the_radio_said_on_46_reads_back():
    # The IC-705's answers to E1, 2026-10-16: FM FIL3, squelch open, TSQL 88.5, TONE 103.5, DUP-.
    assert civ.parse_mode(bytes.fromhex("e1 a4 04 05 03")) == ("FM", 3)
    assert civ.parse_squelch(bytes.fromhex("e1 a4 15 01 01")) is True
    assert civ.parse_tsql(bytes.fromhex("e1 a4 1b 01 00 08 85")) == 885
    assert civ.parse_duplex(bytes.fromhex("e1 a4 0f 11")) == "-"
    assert civ.parse_data(bytes.fromhex("e1 a4 1a 06 01 01")) is True
    assert civ.set_tsql(0xA4, 1035) == bytes.fromhex("fe fe a4 e1 1b 01 00 10 35 fd")
    assert civ.set_filter(0xA4, "FM", 3) == bytes.fromhex("fe fe a4 e1 06 05 03 fd")
    assert civ.width_hz("USB", 19) == 1500 and civ.width_hz("CW", 9) == 500 and civ.width_hz("AM", 29) == 6000


def test_the_sharer_gives_rigctld_its_answers_and_keeps_its_own(tmp_path):
    import os
    import pty
    radio_end, port_end = pty.openpty()                          # a fake radio on a pty
    s = sharermod.Sharer(os.ttyname(port_end), str(tmp_path / "civ"), baud=None)
    scope = []
    s.on_scope = scope.append
    s.start()
    rig_fd = os.open(os.readlink(tmp_path / "civ"), os.O_RDWR | os.O_NOCTTY)   # rigctld's side
    sharermod.raw(rig_fd)
    # rigctld asks; the radio sees exactly its frame.
    os.write(rig_fd, bytes.fromhex("fe fe a4 e0 04 fd"))
    assert os.read(radio_end, 64) == bytes.fromhex("fe fe a4 e0 04 fd")
    # oasis-cat asks as E1 while the radio answers both and sends a scope frame.
    import threading
    got = {}
    t = threading.Thread(target=lambda: got.setdefault("e1", s.ask(bytes.fromhex("fe fe a4 e1 15 01 fd"), 2)))
    t.start()
    assert os.read(radio_end, 64) == bytes.fromhex("fe fe a4 e1 15 01 fd")
    os.write(radio_end, bytes.fromhex("fe fe e0 a4 04 05 03 fd fe fe e0 a4 27 00 00 01 11 fd fe fe e1 a4 15 01 01 fd"))
    t.join(3)
    assert got["e1"] == bytes.fromhex("e1 a4 15 01 01")             # its own answer, by address
    assert scope == [bytes.fromhex("e0 a4 27 00 00 01 11")]          # the scope's, not rigctld's
    assert os.read(rig_fd, 64) == bytes.fromhex("fe fe e0 a4 04 05 03 fd")   # rigctld's, and only that


class FakeSharer:
    def __init__(self, answers):
        self.answers, self.sent = answers, []

    def ask(self, frame, timeout=0.5):
        self.sent.append(frame.hex(" "))
        return self.answers.get(frame[4:-1].hex(" "))


def test_a_mode_is_sent_with_the_filter_last_seen_in_it():
    sharer = FakeSharer({"04": bytes.fromhex("e1 a4 04 01 02"), "15 01": bytes.fromhex("e1 a4 15 01 00"),
                         "06 05 01": bytes.fromhex("e1 a4 fb"), "06 01 02": bytes.fromhex("e1 a4 fb")})
    r, _ = fake_rig()
    radio = radiomod.Radio(r, sharer)
    radio.look(1)                                                  # the radio is on USB FIL2
    radio.control("mode", {"mode": "FM"})
    radio.control("mode", {"mode": "USB"})
    assert sharer.sent[-2:] == ["fe fe a4 e1 06 05 01 fd", "fe fe a4 e1 06 01 02 fd"]


@pytest.mark.parametrize("op, args", [
    ("tune", {"hz": 2_000_000_000}), ("mode", {"mode": "SSTV"}), ("level", {"name": "PTT", "value": 1}),
    ("level", {"name": "AF", "value": 2}), ("shift", {"shift": "x"}), ("tone", {"dhz": 1234}), ("ptt", {"on": True}),
])
def test_a_control_the_radio_must_not_take_is_refused(op, args):
    r, _ = fake_rig()
    with pytest.raises(radiomod.Refused):
        radiomod.Radio(r, FakeSharer({})).control(op, args)


def test_control_is_taken_only_from_this_machine_without_an_origin():
    state = daemon.State()
    r, server_ = fake_rig()
    srv = daemon.Server(state, ("127.0.0.1", 0), radiomod.Radio(r, FakeSharer({})))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/control", data=b'{"op": "level", "name": "AF", "value": 0.1}',
                                     headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:8083"})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(req, timeout=3)
        assert refused.value.code == 403
        req = urllib.request.Request(f"http://127.0.0.1:{port}/control", data=b'{"op": "level", "name": "AF", "value": 0.1}',
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            assert json.loads(resp.read())["ok"] is True
        assert server_.asked[-1] == "L AF 0.100"
    finally:
        srv.shutdown()
        srv.server_close()


# -- the radio's audio (2.215) ------------------------------------------------------------

from oasis.plugins.cat import audio  # noqa: E402


def test_the_sound_card_is_the_one_beside_the_radio_on_its_hub(tmp_path):
    # .46's tree: hub 3-1, the radio's CAT 3-1.2:1.0, its PCM2901 3-1.4:1.0; a SignaLink elsewhere.
    devs = tmp_path / "devices"
    for p in ("3-1/3-1.2/3-1.2:1.0", "3-1/3-1.4/3-1.4:1.0", "1-1/1-1.3/1-1.3:1.0", "hdmi0"):
        (devs / p).mkdir(parents=True)
    (tmp_path / "class" / "tty" / "ttyACM0").mkdir(parents=True)
    os.symlink(devs / "3-1/3-1.2/3-1.2:1.0", tmp_path / "class" / "tty" / "ttyACM0" / "device")
    for n, p in ((0, "hdmi0"), (2, "1-1/1-1.3/1-1.3:1.0"), (3, "3-1/3-1.4/3-1.4:1.0")):
        (tmp_path / "class" / "sound" / f"card{n}").mkdir(parents=True)
        os.symlink(devs / p, tmp_path / "class" / "sound" / f"card{n}" / "device")
    (tmp_path / "dev").mkdir()
    os.symlink("/dev/ttyACM0", tmp_path / "dev" / "cat")
    assert audio.find_card("/dev/ttyACM0", str(tmp_path)) == 3
    assert audio.find_card("/dev/ttyACM9", str(tmp_path)) is None


def test_a_digirigs_sound_card_is_found_beside_its_serial_chip(tmp_path):
    # .46, 2026-10-18: hub 3-1, the CP2102N 3-1.2 with its tty under the interface, the CM108 3-1.1.
    devs = tmp_path / "devices"
    for p in ("3-1/3-1.2/3-1.2:1.0/ttyUSB0", "3-1/3-1.1/3-1.1:1.0"):
        (devs / p).mkdir(parents=True)
    (tmp_path / "class" / "tty" / "ttyUSB0").mkdir(parents=True)
    os.symlink(devs / "3-1/3-1.2/3-1.2:1.0/ttyUSB0", tmp_path / "class" / "tty" / "ttyUSB0" / "device")
    (tmp_path / "class" / "sound" / "card3").mkdir(parents=True)
    os.symlink(devs / "3-1/3-1.1/3-1.1:1.0", tmp_path / "class" / "sound" / "card3" / "device")
    assert audio.find_card("/dev/ttyUSB0", str(tmp_path)) == 3


def test_hamlib_472s_offset_and_the_ic7000s_short_data_answer_are_read():
    r, _ = fake_rig(dict(REPLIES, o=["get_rptr_offs:", "Repeater Offset: 600000", "RPRT 0"]))
    assert rig.read(r, look=0)["offset_hz"] == 600000             # Hamlib 4.7.2 renamed "Rptr Offset"
    assert civ.parse_data(bytes.fromhex("e1 70 1a 06 00")) is False   # the IC-7000: no filter byte
    assert civ.parse_data(bytes.fromhex("e1 a4 1a 06 01 01")) is True


class FakeArecord:
    """arecord's stdout as a pipe the test writes into and closes."""

    def __init__(self):
        r, self.w = os.pipe()
        self.stdout = os.fdopen(r, "rb")
        self.terminated = False

    def terminate(self):
        self.terminated = True


def test_one_capture_for_every_listener_and_silence_while_the_squelch_is_closed():
    started, procs = [], []
    opened = iter([True, False])
    chunks = [b"\x01\x02" * (audio.CHUNK // 2), b"\x03\x04" * (audio.CHUNK // 2)]

    def run(argv, **kw):
        started.append(argv)
        procs.append(FakeArecord())
        return procs[-1]

    cap = audio.Capture(3, is_open=lambda: next(opened), run=run)
    a, b = cap.listen(), cap.listen()
    assert len(started) == 1 and started[0][:4] == ["arecord", "-q", "-D", "plughw:3,0"]      # one arecord for both
    for c in chunks:
        os.write(procs[0].w, c)
    os.close(procs[0].w)
    got = [a.get(timeout=2) for _ in range(3)]
    assert got[0] == chunks[0]                       # squelch open: the radio's sound
    assert got[1] == bytes(audio.CHUNK)              # closed: silence, never the IC-705's unsquelched hiss
    assert got[2] is None                            # the stream ended: the player redials
    assert b.get(timeout=2) == chunks[0]


def test_the_sound_card_is_looked_for_at_each_start():
    # .46, 2026-10-17: oasis-cat started with the CAT port, before the radio's
    # sound card enumerated, and LISTEN stayed silent until a restart.
    cards = iter([None, 4])
    procs = []

    def run(argv, **kw):
        procs.append((argv, FakeArecord()))
        return procs[-1][1]

    cap = audio.Capture(lambda: next(cards), run=run)
    assert cap.listen() is None and not procs and not cap.listeners      # not there yet: no listener kept
    q = cap.listen()
    assert q is not None and procs[0][0][3] == "plughw:4,0"
    os.close(procs[0][1].w)


# -- the radio's scope (2.216) -------------------------------------------------------------

from oasis.plugins.cat import scope as scopemod  # noqa: E402


def scope_frames(center=444525000, half=50000):
    head = bytes.fromhex("e0 a4 27 00 00 01 11 00") + civ.to_bcd(center, 5) + civ.to_bcd(half, 5) + b"\x00"
    mids = [bytes.fromhex(f"e0 a4 27 00 00 {d:02d} 11") + bytes([30] * 50) for d in range(2, 11)]
    return [head, *mids, bytes.fromhex("e0 a4 27 00 00 11 11") + bytes([90] * 25)]


def test_a_scope_line_is_475_points_and_its_window():
    line = None
    L = civ.Line()
    for f in scope_frames():
        line = L.feed(f) or line
    assert line["center_hz"] == 444525000 and line["span_hz"] == 100000 and line["mode"] == "center"
    assert len(line["bins"]) == 475 and line["bins"][-1] == 90
    L = civ.Line()                                           # a frame lost: no line, the next one is whole
    frames = scope_frames()
    for f in frames[:4] + frames[5:]:
        assert L.feed(f) is None


def test_the_radio_sends_its_scope_only_while_someone_watches():
    sharer, timers, clock = FakeSharer({}), [], [100.0]

    class Timer:
        def __init__(self, s, fn):
            timers.append(fn)

        def start(self):
            pass

    sc = scopemod.Scope(sharer, clock=lambda: clock[0], later=Timer)
    a = sc.watch()
    b = sc.watch()
    assert sharer.sent == ["fe fe a4 e1 27 11 01 fd"]                # on once, with the first watcher
    for f in scope_frames():
        sc.feed(f)
    assert json.loads(a.get_nowait())["span_hz"] == 100000 and b.qsize() == 1
    sc.leave(a)
    assert timers == []                                              # b still watches
    sc.leave(b)
    clock[0] += scopemod.IDLE_S
    timers[0]()
    assert sharer.sent[-1] == "fe fe a4 e1 27 11 00 fd"               # off once the last has been gone IDLE_S


def test_the_console_knows_the_radio_gps_by_the_udev_name():
    model = (PLUGIN / "web" / "panel" / "model.js").read_text()          # RADIO's, since 2.232
    assert f"export const RADIO_GPS = '{names.GPS_LINK}';" in model


def test_a_menu_item_is_read_by_its_manual_number():
    assert civ.read_menu(0xA4, "0119") == bytes.fromhex("fefe a4 e1 1a 05 01 19 fd")
    assert civ.parse_menu(bytes.fromhex("e1 a4 1a 05 01 19 01"), "0119") == b"\x01"
    assert civ.parse_menu(bytes.fromhex("e1 a4 1a 05 01 18 01"), "0119") is None          # another item's answer
    for bad in ("119", "01a9", 119, None):
        with pytest.raises(ValueError):
            civ.menu_address(bad)


def test_the_radio_sound_card_is_named_and_shared(tmp_path):
    assert names.card_id("ic-705") == "IC705" and names.shared_pcm("ic-705") == "ic705_shared_in"
    text = install.alsa_text(hardware.kinds())
    assert 'pcm.ic705_shared_in {\n    type plug\n    slave.pcm "dsnoop:CARD=IC705,DEV=0"\n}' in text
    # oasis-cat records from the shared capture once udev named the card, else from the card itself.
    for n, name in ((3, "IC705"), (4, "CODEC")):
        (tmp_path / "class" / "sound" / f"card{n}").mkdir(parents=True)
        (tmp_path / "class" / "sound" / f"card{n}" / "id").write_text(name + "\n")
    assert audio.pcm(3, sys_root=tmp_path) == "ic705_shared_in"
    assert audio.pcm(4, sys_root=tmp_path) == "oasis_cat_shared:4"          # a DigiRig's: shared by its number
    assert "pcm.oasis_cat_shared {\n    @args [ CARD ]" in text
    assert audio.pcm(9, sys_root=tmp_path) == "plughw:9,0"


def _held_radio(mod="00"):
    ok = bytes.fromhex("e1 a4 fb")
    answers = {"04": bytes.fromhex("e1 a4 04 01 02"), "1a 06": bytes.fromhex("e1 a4 1a 06 00 00"),
               "1a 05 01 19": bytes.fromhex(f"e1 a4 1a 05 01 19 {mod}")}
    for sent in ("06 05 01", "1a 06 01 01", "1a 05 01 19 01", "1a 05 01 19 00", "06 01 02"):
        answers[sent] = ok
    sharer = FakeSharer(answers)
    r, _ = fake_rig()
    return radiomod.Radio(r, sharer), sharer, answers


def test_winlink_holds_the_radio_in_fm_d_and_puts_back_what_it_found():
    radio, sharer, answers = _held_radio(mod="00")              # USB FIL2, no data, DATA MOD = MIC
    assert radio.control("winlink", {"on": True}) == {"held": True}
    assert sharer.sent[-3:] == ["fe fe a4 e1 06 05 01 fd", "fe fe a4 e1 1a 06 01 01 fd", "fe fe a4 e1 1a 05 01 19 01 fd"]
    answers["15 01"] = bytes.fromhex("e1 a4 15 01 00")
    assert radio.look(1)["held"] is True                         # the console reads it every look
    with pytest.raises(radiomod.Refused):
        radio.control("mode", {"mode": "USB"})                   # the console cannot take it out of FM-D
    answers["04"], answers["1a 06"] = bytes.fromhex("e1 a4 04 05 01"), bytes.fromhex("e1 a4 1a 06 01 01")
    assert radio.control("winlink", {"on": False}) == {"held": False, "restored": True}
    assert sharer.sent[-2:] == ["fe fe a4 e1 06 01 02 fd", "fe fe a4 e1 1a 05 01 19 00 fd"]


def test_winlink_never_puts_back_over_the_operators_own_change():
    radio, sharer, answers = _held_radio(mod="01")
    radio.control("winlink", {"on": True})
    assert "fe fe a4 e1 1a 05 01 19 01 fd" not in sharer.sent      # DATA MOD already USB: not written
    answers["04"] = bytes.fromhex("e1 a4 04 03 01")               # the operator went to CW meanwhile
    before = len(sharer.sent)
    radio.control("winlink", {"on": False})
    assert all(not f.startswith("fe fe a4 e1 06") for f in sharer.sent[before:])


def test_only_data_mod_with_its_own_values_can_be_written():
    assert civ.set_menu(0xA4, "0119", b"\x01") == bytes.fromhex("fefe a4 e1 1a 05 01 19 01 fd")
    assert civ.set_menu(0xA4, "0116", civ.level_bytes(128)) == bytes.fromhex("fefe a4 e1 1a 05 01 16 01 28 fd")
    assert civ.level_bytes(0) == b"\x00\x00" and civ.level_bytes(255) == b"\x02\x55" and civ.parse_level(b"\x01\x28") == 128
    for bad in (256, -1, 1.5, True):
        with pytest.raises(ValueError):
            civ.level_bytes(bad)
    for addr, value in (("0117", b"\x01\x28"), ("0119", b"\x05"), ("0113", b"\x01\x28"), ("0110", b"\x02\x56")):
        with pytest.raises(ValueError):
            civ.set_menu(0xA4, addr, value)


def test_the_cat_tnc_keys_through_rigctld_on_the_radios_shared_card():
    from oasis.plugins.cat import tnc
    text = tnc.build("n0call", "ic-705")
    assert "ADEVICE ic705_shared_in plughw:IC705,0\nARATE 48000\nACHANNELS 1\n" in text
    assert "MYCALL N0CALL\nMODEM 1200\nPTT RIG 2 127.0.0.1:4532\n" in text
    assert "KISSPORT 0\nKISSPORT 8021 0\nAGWPORT 0\nMAXV22 0\n" in text       # never the DRAWS's 8001
    two = tnc.build("n0call", "ic-705", 2)                                     # the radio in slot 2: its own rigctld and KISS
    assert "PTT RIG 2 127.0.0.1:4534\n" in two and "KISSPORT 8023 0\n" in two
    assert hardware.chain("ic-705", "audio", 2)["units"] == [u.replace("@.service", "@2") for u in install.CHAIN]
    assert hardware.chain("ic-705", "audio", 2)["ax25_port"] == "cat2"
    assert hardware.audio("ic-705", 2)["tnc_unit"] == "oasis-tnc-cat@2" and hardware.audio("ic-705", 2)["kiss"] == 8023


def test_the_chain_needs_cat_running_and_never_starts_it():
    unit = install.tnc_unit("op", "/home/op", "/home/op/oasis-station")
    # No Requisite: a DigiRig with no radio has no CAT; with one, the hold refuses
    # a start while oasis-cat is down, and PartOf stops it with CAT.
    assert "PartOf=oasis-rigctld@%i.service" in unit and "Requisite=" not in unit
    requires = [l for l in unit.splitlines() if l.startswith("Requires=")]
    assert requires == ["Requires=oasis-kiss-guard.service"]          # the KISS guard only, never CAT
    assert "BindsTo=" not in unit and "Wants=" not in unit
    # FM-D before Direwolf, put back after; a failed hold stops the start ("-" only on the way out).
    assert unit.index("cat.tnc") < unit.index("cat.hold on") < unit.index("ExecStart=/usr/bin/direwolf")
    assert "ExecStopPost=-/usr/bin/python3 -m oasis.plugins.cat.hold off %i" in unit
    assert "Restart=" not in unit + install.kiss_unit() + install.attach_unit()
    assert "SupplementaryGroups=audio plugdev" in unit             # a DigiRig Lite's PTT: its /dev/hidraw
    assert "kissattach /run/oasis-ax25/kiss-cat%i cat%i" in install.attach_unit()
    assert "TCP:127.0.0.1:$((8021 + %i))" in install.kiss_unit()
    assert set(features_manifest("cat")["chain_units"]) == {u.replace("@.service", "@{slot}") for u in install.CHAIN}


def features_manifest(fid):
    return json.loads((PLUGIN.parent / fid / "manifest.json").read_text())


def test_the_hold_on_must_succeed_and_off_never_fails_the_stop(monkeypatch):
    from oasis.plugins.cat import hold
    asked = []
    monkeypatch.setattr(hold, "ask", lambda on, port: asked.append(port) or {"ok": False, "error": "the radio did not answer"})
    assert hold.main(["on", "0"]) == 1 and hold.main(["off", "3"]) == 0 and asked == [8094, 8097]   # its radio's oasis-cat
    monkeypatch.setattr(hold, "ask", lambda on, port: {"ok": True})
    assert hold.main(["on", "0"]) == 0


def test_the_supply_is_read_on_the_ic705s_own_scale():
    assert civ.read_vd(0xA4) == bytes.fromhex("fefe a4 e1 15 15 fd")
    assert civ.parse_vd(bytes.fromhex("e1 a4 15 15 01 91")) == 191
    assert civ.parse_vd(bytes.fromhex("e1 a4 15 02 01 91")) is None
    assert civ.vd_volts(191) == 12.69                 # Hamlib's IC-7300 scale said 14.68 (.46)
    assert civ.vd_volts(0) == 0.0 and civ.vd_volts(75) == 5.0 and civ.vd_volts(241) == 16.0
    assert civ.vd_volts(120) == 7.98                  # the BP-272 near 8.0 V
    assert civ.vd_volts(255) == 16.93 and civ.vd_volts(None) is None
    assert all(f != "vd_v" for f, *_ in rig.READS)    # never Hamlib's VD_METER


def test_rigctld_stops_at_once():
    # .46, 2026-10-17: with Pat connected, every stop waited systemd's 90 s.
    unit = install.rigctld_unit("op")
    assert "KillSignal=SIGKILL\nSuccessExitStatus=SIGKILL" in unit and "Restart=" not in unit


# -- the RMS gateway beside Pat (gateway.py) -----------------------------------------
from oasis.plugins.cat import gateway as gatewaymod  # noqa: E402

GW = "N0CALL-10"
LISTEN = f"ffff0001 ax0 {GW} * 0 0 0 0 0 3 0 1 0 300 0 0 0 10 10 2 0 7 256 0 0 1001\n"
PAT = "ffff0002 ax0 N0CALL N0CALL-11 3 0 0 0 0 3 0 1 0 300 0 0 0 10 10 2 0 7 256 0 0 1002\n"
VISITOR = f"ffff0003 ax0 {GW} N0CALL-7 3 0 0 0 0 3 0 1 0 300 0 0 0 10 10 2 0 7 256 0 0 1003\n"
REST = (144_940_000, GW)


def test_the_kernels_sessions_are_read_by_their_local_callsign():
    assert gatewaymod.sessions(LISTEN + PAT) == [(GW, "*", 0), ("N0CALL", "N0CALL-11", 3)]
    assert gatewaymod.sessions("") == [] and gatewaymod.sessions("garbage\n") == []


def test_the_radio_rests_on_the_gateway_and_returns_after_a_session():
    g = gatewaymod.Gateway()
    assert g.step(0, LISTEN, REST, 144_920_000) == 144_940_000           # the gateway came up: there
    assert g.step(1, LISTEN, REST, 144_940_000) is None
    assert g.step(2, LISTEN + PAT, REST, 144_920_000) is None            # Pat retuned for its session
    assert not g.busy                                                    # Pat's session is no guard
    assert g.step(3, LISTEN, REST, 144_920_000) is None                  # ended: wait IDLE_S
    assert g.step(3 + gatewaymod.IDLE_S - 1, LISTEN, REST, 144_920_000) is None
    assert g.step(3 + gatewaymod.IDLE_S, LISTEN, REST, 144_920_000) == 144_940_000
    assert g.step(30, LISTEN, REST, 145_500_000) is None                 # the operator's own dial is left alone
    assert g.step(31, "", REST, 144_920_000) is None                     # no gateway listening: nothing to rest on
    assert g.step(32, LISTEN, None, 144_920_000) is None and not g.listening


def test_a_gateway_session_is_guarded():
    g = gatewaymod.Gateway()
    g.step(0, LISTEN + VISITOR, REST, 144_940_000)
    assert g.busy
    g.step(1, LISTEN, REST, 144_940_000)
    assert not g.busy


def test_the_sharer_refuses_rigctlds_retune_while_guarded(tmp_path):
    import os
    import pty
    radio_end, port_end = pty.openpty()
    s = sharermod.Sharer(os.ttyname(port_end), str(tmp_path / "civ"), baud=None)
    s.start()
    rig_fd = os.open(os.readlink(tmp_path / "civ"), os.O_RDWR | os.O_NOCTTY)
    sharermod.raw(rig_fd)
    s.guard = True
    os.write(rig_fd, bytes.fromhex("fe fe a4 e0 05 00 00 92 44 01 fd"))     # set 144.920
    assert os.read(rig_fd, 64) == bytes.fromhex("fe fe e0 a4 fa fd")        # NG, and the radio never saw it
    os.write(rig_fd, bytes.fromhex("fe fe a4 e0 03 fd"))                    # a read still goes through
    assert os.read(radio_end, 64) == bytes.fromhex("fe fe a4 e0 03 fd")
    assert civ.is_freq_set(bytes.fromhex("a4 e0 25 00 00 00 92 44 01"))
    assert not civ.is_freq_set(bytes.fromhex("a4 e0 25 00")) and not civ.is_freq_set(bytes.fromhex("a4 e0 05"))


def test_held_the_radio_watches_the_gateway_and_tunes_through_rigctld():
    radio, sharer, answers = _held_radio()
    sharer.guard = False
    procs = [LISTEN]
    radio.rest_of, radio.proc = (lambda: REST), (lambda: procs[0])
    r, server = fake_rig()
    radio.rig = r
    radio.control("winlink", {"on": True})
    answers["15 01"] = bytes.fromhex("e1 a4 15 01 00")
    out = radio.look(0)
    assert "F 144940000" in server.asked                                     # from 444.525 to the gateway's
    assert out["gateway"] == {"listening": True, "busy": False, "rest_hz": 144_940_000}
    procs[0] = LISTEN + VISITOR
    radio.look(5)
    assert sharer.guard is True
    with pytest.raises(radiomod.Refused):
        radio.control("tune", {"hz": 145_500_000})                           # RADIO's dial waits too
    radio.control("winlink", {"on": False})
    assert sharer.guard is False and radio.look(1)["gateway"] is None


def test_the_gateway_declares_where_the_radio_rests(tmp_path, monkeypatch):
    from oasis.common import db, devices, features, paths
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(paths.state_db_path())
    radio = devices.seen(conn, "ic-705", "12345678")
    devices.assign(conn, radio, "audio", "winlink-gw")
    conn.close()
    assert features.service_providers()["winlink-gw"]["ax25_frequency"] == {"file": "rmsgw/settings.json",
                                                                            "key": "frequency_mhz"}
    (tmp_path / "rmsgw").mkdir()
    (tmp_path / "rmsgw" / "settings.json").write_text(json.dumps({"callsign": "n0call-10", "frequency_mhz": 144.94}))
    assert gatewaymod.resting(radio) == (144_940_000, "N0CALL-10")
    assert gatewaymod.resting("another-radio") is None


# -- cat.json: the radios the plugin knows ------------------------------------------

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture_caps(rig):
    """Hamlib 4.7.2's word on a model, as captured (rigctl -m N -u / -L), or None."""
    dump = FIXTURES / f"caps-{rig}.txt"
    if not dump.exists():
        return None
    return caps.parse_caps(dump.read_text(), (FIXTURES / f"conf-{rig}.txt").read_text())


@pytest.fixture(autouse=True)
def hamlib(monkeypatch):
    """Every test asks the captured Hamlib, never the machine's rigctl."""
    monkeypatch.setattr(caps, "caps", fixture_caps)
    monkeypatch.setattr(caps, "rig_list", lambda: caps.parse_list((FIXTURES / "rigctl-l.txt").read_text()))


def test_hamlibs_list_is_read_whole():
    rigs = caps.parse_list((FIXTURES / "rigctl-l.txt").read_text())
    assert len(rigs) == 312
    assert {"rig": 3073, "mfg": "Icom", "model": "IC-7300", "status": "Stable"} in rigs
    # A model name that touches its version column, a version with no date in it.
    assert {"rig": 25003, "mfg": "Coding Technologies", "model": "Digital World Traveller", "status": "Beta"} in rigs
    assert {"rig": 42001, "mfg": "Harris", "model": "PRC-138", "status": "Alpha"} in rigs


@pytest.mark.parametrize("rig, name, baud, serial, civ, reads, sets, modes", [
    (3073, "Icom IC-7300", 115200, "8N1", "0x94",
     {"freq", "mode", "s", "po", "swr", "alc", "af", "rf", "sql", "rfpower", "ptt", "tone", "tsql"},
     {"freq", "mode", "af", "rf", "sql", "rfpower", "tone", "tsql"}, ["FM", "AM", "USB", "LSB", "CW", "RTTY"]),
    # A Yaesu sets its duplex and offset and never reads them back; 8N2 on the wire.
    (1022, "Yaesu FT-857", 38400, "8N2", "", {"freq", "mode", "s", "po", "rfpower", "ptt"},
     {"freq", "mode", "duplex", "offset", "tone", "tsql"}, ["FM", "AM", "USB", "LSB", "CW", "RTTY", "WFM"]),
    (2035, "Kenwood TM-V71(A)", 57600, "8N1", "",
     {"freq", "mode", "sql", "rfpower", "duplex", "offset", "tone", "tsql"},
     {"freq", "mode", "sql", "rfpower", "duplex", "offset", "tone", "tsql"}, ["FM", "AM"]),
])
def test_hamlibs_caps_are_read_in_the_consoles_words(rig, name, baud, serial, civ, reads, sets, modes):
    c = fixture_caps(rig)
    assert (c["name"], c["baud"], c["serial"], c["civ"]) == (name, baud, serial, civ)
    assert set(c["reads"]) == reads and set(c["sets"]) == sets and c["modes"] == modes
    assert "ptt" not in c["sets"]                       # the console never keys a radio
    assert caps.parse_caps("not a dump") is None


def test_the_shipped_add_ons_are_sound_and_every_cat_kind_has_the_settings():
    assert models.check(models.catalogue()) == []
    assert models.rig_of({"kind": "ic-705"}) == 3085          # plugged in, it needs no setup


def test_an_add_on_that_contradicts_itself_is_refused():
    def doc(**x):
        return {"extras": {"9999": dict({"civ": "0x94", "civ_reads": ["mode"]}, **x), **models.catalogue()["extras"]}}
    assert models.check(doc()) == []
    for bad in ({"civ_reads": ["volume"]}, {"civ_sets": ["ptt"]}, {"scope": "yes"}, {"colour": "red"},
                {"civ_reads": [], "civ": "", "scope": True}, {"civ": "A4"}, {"civ": ""}, {"watts": [[144, 148]]}, {"watts": [[148, 144, 50]]},
                {"watts": [[144, 148, -1]]}, {"watts": "50"}):
        assert models.check(doc(**bad)), bad
    assert models.check({"extras": {"ic-705": {}}})


def test_any_hamlib_radio_runs_with_hamlibs_capabilities():
    # An IC-7300 on a plain USB cable: unknown to OASIS's add-ons, run on Hamlib's word alone.
    dev = {"kind": "usb-serial", "identity": "1-1.3", "params": {"rig": 3073, "baud": 115200}}
    p = models.profile(dev)
    assert p["name"] == "Icom IC-7300" and p["known"] and p["extras"] == [] and p["watts"] == []
    assert {"freq", "s", "rfpower"} <= set(p["reads"]) and "filter" not in p["reads"]
    # A model this Hamlib does not describe still runs: rigctld is the judge.
    assert models.profile(dict(dev, params={"rig": 99998}))["name"] == "Hamlib 99998"
    assert models.profile(dict(dev, params={})) is None          # rig 0: no CAT


def test_oasis_civ_code_counts_only_for_the_radios_it_was_written_for():
    p = models.profile({"kind": "ic-705"})
    assert p["civ"] == "0xA4" and p["extras"] == ["civ", "winlink_hold", "scope"]
    assert {"filter", "width", "data", "squelch_open", "gps"} <= set(p["reads"]) and "WFM" in p["modes"]
    p = models.profile({"kind": "digirig", "params": {"rig": 3060, "baud": 19200}})
    assert p["civ"] == "0x70" and p["extras"] == ["civ"] and p["watts"]
    # Its proven address holds with no word from Hamlib; the operator's own wins.
    assert models.describe(3060, {}, caps=lambda rig: None)["extras"] == ["civ"]
    assert models.describe(3060, {"civ": "0x6E"})["civ"] == "0x6E"


def test_the_reconciler_gets_the_devices_cat_settings():
    assert json.loads(models.args({"kind": "ic-705"})[1]) == \
        {"rig": 3085, "baud": 115200, "serial": "8N1", "handshake": "none", "civ": "", "ptt": "cat",
         "line_by": "", "by": "serial"}
    assert models.args({"kind": "rtl-sdr"}) == []
    helper().settings("IC-705-1", "1", "cat", json.loads(models.args({"kind": "ic-705"})[1]))


def test_a_digirig_runs_the_radio_set_up_on_it():
    assert models.args({"kind": "digirig", "params": {}}) == []
    # A setting from before RADIO SETUP is no longer the schema's: the DigiRig has no radio until set up.
    assert models.args({"kind": "digirig", "params": {"radio": "icom-ic7000"}}) == []
    # .46, 2026-10-18: the IC-7000 on a DigiRig, CI-V at 19200: OASIS's sharer keys its RTS.
    got = json.loads(models.args({"kind": "digirig", "params": {"rig": 3060, "baud": 19200}})[1])
    assert (got["rig"], got["ptt"], got["line_by"]) == (3060, "rts", "")
    # A Yaesu keyed on RTS: rigctld keys the line itself.
    got = json.loads(models.args({"kind": "digirig", "params": {"rig": 1022, "baud": 38400, "serial": "8N2"}})[1])
    assert (got["ptt"], got["line_by"], got["serial"]) == ("rts", "rigctld", "8N2")
    helper().settings("digirig-1", "3e54", "cat", got)
    # A plain cable is found by its socket.
    got = json.loads(models.args({"kind": "usb-serial", "params": {"rig": 3073, "baud": 115200}})[1])
    assert got["by"] == "socket" and got["ptt"] == "cat"


# -- RADIO's memories (memories.py) --------------------------------------------------

def test_a_memory_keeps_its_repeater_and_refuses_what_is_not_one(tmp_path):
    from oasis.plugins.cat import memories
    good = {"f": 444525000, "mode": "FM", "name": "Club\x07 repeater", "shift": "+", "offset": 5000000, "tone_mode": "TONE", "tone": 1035}
    kept, dropped = memories.save(str(tmp_path), [good, {"f": "x"}, {"f": 146520000, "tone": 999}, {"f": 146520000}])
    assert dropped == 2 and kept[0]["name"] == "Club repeater" and kept[0]["offset"] == 5000000
    assert kept[1] == {"f": 146520000, "mode": "FM", "name": "", "shift": "S", "offset": 0, "tone_mode": "OFF", "tone": 1000}
    assert memories.load(str(tmp_path)) == kept
    with pytest.raises(ValueError):
        memories.save(str(tmp_path), "not a list")


def test_the_radios_route_lists_each_radio_with_its_slot_and_its_models_capabilities(tmp_path, monkeypatch):
    from oasis.common import db, devices
    from oasis.plugins.cat import routes
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    a = devices.seen(conn, "ic-705", "11111111")
    b = devices.seen(conn, "ic-705", "22222222")
    devices.assign(conn, a, "cat", "cat")
    devices.assign(conn, b, "cat", "cat")
    conn.close()
    found = routes.radios()
    assert [(r["device"], r["slot"], r["port"]) for r in found] == [(a, 0, 8094), (b, 1, 8095)]
    assert found[0]["rig"] == found[0]["hamlib"] == 3085 and found[0]["name"] == "Icom IC-705"
    assert {"freq", "duplex"} <= set(found[0]["sets"]) and "civ" in found[0]["extras"] and "WFM" in found[0]["modes"]


def test_hamlib_comes_from_backports_on_trixie_only():
    # Trixie's 4.6.2 cannot talk to a TM-V71 (Hamlib 4.6.4 fixed it); the pin
    # takes only Hamlib from backports, never anything else.
    from oasis.common import features
    from oasis.plugins.cat import install
    manifest = features.manifest("cat")
    sources, pin = install.backports(manifest, "trixie")
    assert "Suites: trixie-backports" in sources and f"Signed-By: {install.KEYRING}" in sources
    assert "Package: libhamlib4t64 libhamlib-utils\n" in pin and "Pin: release n=trixie-backports" in pin
    assert set(manifest["apt_sources"][0]["packages"]) == {"libhamlib4t64", "libhamlib-utils"}
    assert install.backports(manifest, "noble") is None


def test_cat_declares_the_direwolf_its_chain_runs_and_takes_it_from_trixie_never_backports():
    # oasis-tnc-cat@ runs /usr/bin/direwolf; backports' 1.8.1 sits at priority 100, below trixie's 1.7.
    from oasis.common import features
    from oasis.plugins.cat import install
    manifest = features.manifest("cat")
    assert "direwolf" in manifest["apt"]
    assert all("direwolf" not in s["packages"] for s in manifest["apt_sources"])
    _, pin = install.backports(manifest, "trixie")
    assert "direwolf" not in pin


IC7000 = {"kind": "digirig", "params": {"rig": 3060, "baud": 19200}}


def test_the_ic7000_is_asked_only_what_it_answered_on_46():
    # 2026-10-18 through a DigiRig set for CI-V: duplex (0F), width (1A 03) and the supply (15 15) are refused.
    sharer = FakeSharer({"04": bytes.fromhex("e1 70 04 05 01"), "15 01": bytes.fromhex("e1 70 15 01 00"),
                         "1a 06": bytes.fromhex("e1 70 1a 06 00"), "1b 01": bytes.fromhex("e1 70 1b 01 00 08 85")})
    r, server = fake_rig(dict(REPLIES, **{"l RF": ["get_level: RF", "RPRT -11"]}))
    radio = radiomod.Radio(r, sharer, address=0x70, model=models.profile(IC7000))
    out = radio.look(0)
    assert out["mode"] == "FM" and out["filter"] == 1 and out["open"] is False and out["tsql_dhz"] == 885
    assert not any(f.startswith(("fe fe 70 e1 0f", "fe fe 70 e1 1a 03", "fe fe 70 e1 15 15")) for f in sharer.sent)
    with pytest.raises(radiomod.Refused):
        radio.control("span", {"hz": 50_000})                       # the IC-705's scope


def test_a_read_the_radio_keeps_refusing_is_dropped_whatever_hamlib_claimed():
    # Hamlib's caps say the IC-7000 reads RF gain; it never answered it on .46.
    r, server = fake_rig(dict(REPLIES, **{"l RF": ["get_level: RF", "RPRT -11"]}))
    radio = radiomod.Radio(r, None, address=0, model=models.profile(IC7000))
    for look in range(0, 10 * (rig.DROP_AFTER + 2), 10):           # the slow looks ask the levels
        radio.look(look)
    assert server.asked.count("l RF") == rig.DROP_AFTER and server.asked.count("l AF") == rig.DROP_AFTER + 2
    # A timeout is no refusal: the radio may be busy, it is asked again.
    r, server = fake_rig(dict(REPLIES, **{"l AF": ["get_level: AF", "RPRT -5"]}))
    radio = radiomod.Radio(r, None, address=0, model=models.profile(IC7000))
    for look in range(0, 10 * (rig.DROP_AFTER + 2), 10):
        radio.look(look)
    assert server.asked.count("l AF") == rig.DROP_AFTER + 2


def test_a_radio_that_is_no_icom_has_its_mode_from_hamlib():
    r, server = fake_rig()
    radio = radiomod.Radio(r, None, address=0, model=models.profile({"kind": "digirig", "params": {"rig": 1022}}))
    assert radio.look(1)["mode"] == "FM" and "m" in server.asked


def test_rigctld_gone_lowers_the_lines_it_may_have_keyed():
    # A killed rigctld (SIGKILL: its unit's KillSignal) never leaves the radio keyed on RTS/DTR.
    lowered = []

    class Owner:
        def rigctld_gone(self):
            lowered.append(True)
    r = rig.Rig(connect=lambda addr, timeout: (_ for _ in ()).throw(ConnectionRefusedError()))
    radio = radiomod.Radio(r, None, address=0, model=models.profile(IC7000), port_owner=Owner())
    stop = threading.Event()
    daemon.poll(daemon.State(), radio, stop, sleep=lambda s: stop.set())
    assert lowered == [True]
    # rigctld only slow (a timeout) is not gone: a keyed Winlink frame is not cut.
    r = rig.Rig(connect=lambda addr, timeout: (_ for _ in ()).throw(TimeoutError()))
    radio = radiomod.Radio(r, None, address=0, model=models.profile(IC7000), port_owner=Owner())
    stop.clear()
    daemon.poll(daemon.State(), radio, stop, sleep=lambda s: stop.set())
    assert lowered == [True]


def test_the_port_is_opened_with_rts_and_dtr_down():
    # A DigiRig keys PTT on RTS, and Linux raises both on open (.46: the TM-V71 keyed).
    import struct
    import termios
    calls = []
    sharermod.lines_down(7, ioctl=lambda fd, req, arg: calls.append((fd, req, struct.unpack("I", arg)[0])))
    assert calls == [(7, termios.TIOCMBIC, termios.TIOCM_RTS | termios.TIOCM_DTR)]


def test_a_passthrough_copies_bytes_both_ways(tmp_path):
    import os
    import pty
    radio_end, port_end = pty.openpty()
    s = sharermod.Passthrough(os.ttyname(port_end), str(tmp_path / "cat"), baud=None)
    s.start()
    rig_fd = os.open(os.readlink(tmp_path / "cat"), os.O_RDWR | os.O_NOCTTY)
    sharermod.raw(rig_fd)
    os.write(rig_fd, b"\x00\x00\x00\x00\x03")                         # an FT-857's frequency read
    assert os.read(radio_end, 64) == b"\x00\x00\x00\x00\x03"
    os.write(radio_end, b"\x14\x65\x20\x00\x08")
    assert os.read(rig_fd, 64) == b"\x14\x65\x20\x00\x08"
    assert s.ask(b"x") is None


def test_on_one_wire_our_echo_is_dropped_and_a_lost_question_asked_again(tmp_path):
    # The IC-7000 on a DigiRig (.46, 2026-10-18): one tune-then-mode in four lost its CI-V frame.
    import os
    import pty
    import threading
    radio_end, port_end = pty.openpty()
    s = sharermod.Sharer(os.ttyname(port_end), str(tmp_path / "civ"), baud=None, radio=0x70)
    s.start()
    rig_fd = os.open(os.readlink(tmp_path / "civ"), os.O_RDWR | os.O_NOCTTY)
    sharermod.raw(rig_fd)
    got = {}
    t = threading.Thread(target=lambda: got.setdefault("e1", s.ask(bytes.fromhex("fe fe 70 e1 04 fd"), 0.3)))
    t.start()
    first = os.read(radio_end, 64)                           # lost: no answer
    second = os.read(radio_end, 64)                          # asked again
    os.write(radio_end, bytes.fromhex("fe fe 70 e1 04 fd fe fe e1 70 04 05 01 fd"))   # its echo, then the answer
    t.join(3)
    assert first == second == bytes.fromhex("fe fe 70 e1 04 fd")
    assert got["e1"] == bytes.fromhex("e1 70 04 05 01")
    os.write(radio_end, bytes.fromhex("fe fe e0 70 03 00 00 15 40 04 fd"))
    assert os.read(rig_fd, 64) == bytes.fromhex("fe fe e0 70 03 00 00 15 40 04 fd")    # no echo of ours before it


def test_a_digirigs_capture_is_set_before_each_capture():
    # Its CM108 comes back at gain 16, AGC on, after a replug: the IC-7000's ACC audio clipped.
    ran = []
    audio.set_gain(0, run=lambda argv, **kw: ran.append(argv))(3)
    assert ran == [["amixer", "-q", "-c", "3", "cset", "name=Auto Gain Control", "off"],
                   ["amixer", "-q", "-c", "3", "cset", "name=Mic Capture Volume", "0"]]
    ran.clear()
    audio.set_gain(None, run=lambda argv, **kw: ran.append(argv))(3)                # the IC-705: left alone
    assert ran == []
    mod = helper()
    assert mod.card_gain({"rx_gain": 4}) == "4" and mod.card_gain({}) == "" and mod.card_gain({"rx_gain": 99}) == ""


def test_one_exchange_is_on_the_wire_at_a_time(tmp_path):
    # Quick clicks on RADIO's dial lost tunes on the IC-7000's one wire (.46, 2026-10-18).
    import os
    import pty
    import select
    import threading
    radio_end, port_end = pty.openpty()
    s = sharermod.Sharer(os.ttyname(port_end), str(tmp_path / "civ"), baud=None, radio=0x70)
    s.start()
    rig_fd = os.open(os.readlink(tmp_path / "civ"), os.O_RDWR | os.O_NOCTTY)
    sharermod.raw(rig_fd)
    os.write(rig_fd, bytes.fromhex("fe fe 70 e0 05 00 00 15 40 04 fd"))     # rigctld tunes
    assert os.read(radio_end, 64) == bytes.fromhex("fe fe 70 e0 05 00 00 15 40 04 fd")
    got = {}
    t = threading.Thread(target=lambda: got.setdefault("e1", s.ask(bytes.fromhex("fe fe 70 e1 04 fd"), 1)))
    t.start()
    assert select.select([radio_end], [], [], 0.15)[0] == []                  # held until the radio answers rigctld
    os.write(radio_end, bytes.fromhex("fe fe e0 70 fb fd"))
    assert os.read(radio_end, 64) == bytes.fromhex("fe fe 70 e1 04 fd")
    os.write(radio_end, bytes.fromhex("fe fe e1 70 04 05 01 fd"))
    t.join(3)
    assert got["e1"] == bytes.fromhex("e1 70 04 05 01")


def test_a_set_the_radio_answers_ng_is_refused():
    # A CI-V set counted as done on any answer, NG included.
    r, _ = fake_rig()
    radio = radiomod.Radio(r, FakeSharer({"0f 12": bytes.fromhex("e1 70 fa")}), address=0x70)
    with pytest.raises(radiomod.Refused, match="refused"):
        radio.control("shift", {"shift": "+"})


def test_rigctlds_ptt_is_rts_on_a_digirig(tmp_path):
    # The IC-7000 on a DigiRig: Direwolf keys through rigctld, the DigiRig's PTT is RTS.
    import os
    import pty
    import select
    import struct
    import termios
    radio_end, port_end = pty.openpty()
    lines = []
    s = sharermod.Sharer(os.ttyname(port_end), str(tmp_path / "civ"), baud=None, radio=0x70, ptt_line="rts",
                         ioctl=lambda fd, req, arg: lines.append((req, struct.unpack("I", arg)[0])))
    s.start()
    assert lines == [(termios.TIOCMBIC, termios.TIOCM_RTS | termios.TIOCM_DTR)]          # down at open
    rig_fd = os.open(os.readlink(tmp_path / "civ"), os.O_RDWR | os.O_NOCTTY)
    sharermod.raw(rig_fd)
    os.write(rig_fd, bytes.fromhex("fe fe 70 e0 1c 00 01 fd"))                           # key
    assert os.read(rig_fd, 64) == bytes.fromhex("fe fe e0 70 fb fd")
    assert lines[-1] == (termios.TIOCMBIS, termios.TIOCM_RTS) and s.keyed
    os.write(rig_fd, bytes.fromhex("fe fe 70 e0 1c 00 fd"))                              # read
    assert os.read(rig_fd, 64) == bytes.fromhex("fe fe e0 70 1c 00 01 fd")
    assert select.select([radio_end], [], [], 0.1)[0] == []                               # the radio heard none of it
    radio = radiomod.Radio(None, s, address=0x70, model=models.profile(IC7000))
    assert radio.control("winlink", {"on": True}) == {"held": True}                        # no FM-D, held all the same
    with pytest.raises(radiomod.Refused):
        radio.control("mode", {"mode": "AM"})                                              # Winlink needs FM
    with pytest.raises(radiomod.Refused, match="mode"):
        radio.control("data", {"on": True})                                                # said without FM-D
    radio.control("winlink", {"on": False})                                                # Direwolf gone: unkeyed
    assert lines[-1] == (termios.TIOCMBIC, termios.TIOCM_RTS) and not s.keyed


def test_direwolf_on_a_digirig_takes_its_card_by_number_and_its_levels():
    text = tnc.build("n0call", "digirig", 1, card=3)
    assert "ADEVICE oasis_cat_shared:3 plughw:3,0" in text and "PTT RIG 2 127.0.0.1:4533" in text
    assert "KISSPORT 8022 0" in text and "MYCALL N0CALL" in text
    ran = []
    tnc.levels(3, {"rx_gain": 2, "tx_level": 60}, run=lambda argv, **kw: ran.append(argv[-2:]))
    assert ran == [["name=Auto Gain Control", "off"], ["name=Mic Capture Volume", "2"], ["name=Speaker Playback Volume", "60"]]
    assert hardware.chain("digirig", "audio", 1)["ax25_port"] == "cat1"


def test_direwolf_keys_a_digirig_with_no_radio_itself():
    # An HT on audio cables: no CAT, no rigctld; Direwolf raises the DigiRig's RTS (or DTR).
    text = tnc.build("n0call", "digirig", 1, card=3, ptt=("/dev/oasis-abc-cat", "RTS"))
    assert "PTT /dev/oasis-abc-cat RTS" in text and "PTT RIG" not in text and "KISSPORT 8022 0" in text
    assert tnc.cat_less({"kind": "digirig", "params": {"rig": 0}})
    assert not tnc.cat_less({"kind": "digirig", "params": {"rig": 3060}})
    # VOX: no PTT line at all, the radio keys on the audio.
    vox = tnc.build("n0call", "digirig", 1, card=3, ptt="vox")
    assert "PTT" not in vox and "KISSPORT 8022 0" in vox
    assert not tnc.cat_less({"kind": "ic-705", "params": {}})


def test_a_digirig_lites_card_and_ptt_are_found_on_its_own_socket(tmp_path):
    # .46, 2026-10-28: the Lite on 3-1 (audio 3-1:1.0, HID 3-1:1.3); a DigiRig behind a hub on 1-1 must not match "1-1".
    from oasis.common import usbaudio
    devs = tmp_path / "devices"
    for p in ("usb3/3-1/3-1:1.0", "usb3/3-1/3-1:1.3/0003:0D8C:0012.0003", "usb1/1-1/1-1.1/1-1.1:1.0"):
        (devs / p).mkdir(parents=True)
    for cls, name, target in (("sound", "card3", "usb3/3-1/3-1:1.0"), ("sound", "card4", "usb1/1-1/1-1.1/1-1.1:1.0"),
                              ("hidraw", "hidraw1", "usb3/3-1/3-1:1.3/0003:0D8C:0012.0003")):
        (tmp_path / "class" / cls / name).mkdir(parents=True)
        os.symlink(devs / target, tmp_path / "class" / cls / name / "device")
    assert usbaudio.card_at("3-1", str(tmp_path)) == 3 and usbaudio.hidraw_at("3-1", str(tmp_path)) == "/dev/hidraw1"
    assert usbaudio.card_at("1-1", str(tmp_path)) is None                # the hub's child is not the hub
    assert usbaudio.card_at("", str(tmp_path)) is None and usbaudio.hidraw_at("1-1.1", str(tmp_path)) is None


def test_direwolf_keys_a_digirig_lite_on_its_cm108_gpio():
    text = tnc.build("n0call", "digirig-lite", 0, card=3, ptt=("CM108", 3, "/dev/hidraw1"))
    assert "start of oasis-tnc-cat@0;" in text.splitlines()[0]                     # the slot, never "{slot}"
    assert "ADEVICE oasis_cat_shared:3 plughw:3,0" in text and "PTT CM108 3 /dev/hidraw1" in text
    assert "PTT RIG" not in text and "KISSPORT 8021 0" in text
    lite = {"kind": "digirig-lite", "params": {"ptt_gpio": 3}}
    assert tnc.own_card(lite) and tnc.cat_less(lite) and not tnc.own_card({"kind": "digirig", "params": {}})
    assert hardware.chain("digirig-lite", "audio", 0)["ax25_port"] == "cat0"


def test_the_lites_config_is_written_from_its_socket(tmp_path, monkeypatch):
    from oasis.common import usbaudio
    dev = {"id": "digirig-lite-3-1", "kind": "digirig-lite", "identity": "3-1", "params": {"ptt_gpio": 4, "tx_level": 50}}
    monkeypatch.setattr(tnc, "radio_device", lambda conn, slot: dev)
    monkeypatch.setattr(tnc.db, "connect_readonly", lambda: object())
    monkeypatch.setattr(tnc.db, "station_settings", lambda conn: {"callsign": "n0call"})
    monkeypatch.setattr(tnc.paths, "state_db_path", lambda: tmp_path)              # exists
    monkeypatch.setattr(tnc, "levels", lambda card, params: None)
    monkeypatch.setattr(usbaudio, "card_at", lambda port: 3 if port == "3-1" else None)
    monkeypatch.setattr(usbaudio, "hidraw_at", lambda port: "/dev/hidraw1" if port == "3-1" else None)
    assert tnc.main(["0"], home=tmp_path) == 0
    assert "PTT CM108 4 /dev/hidraw1" in tnc.conf_path(tmp_path, 0).read_text()
    monkeypatch.setattr(usbaudio, "hidraw_at", lambda port: None)                   # no HID: refused, never guessed
    assert tnc.main(["0"], home=tmp_path) == 1


def test_winlink_finds_the_lites_card_on_its_socket():
    from oasis.plugins.winlink import audio as wl
    out = wl.placed(hardware.audio("digirig-lite", 0), {"identity": "3-1"}, at=lambda port: 3 if port == "3-1" else None)
    assert out["card"] == "3" and out["pcm"] == "oasis_cat_shared:3" and out["control"] == "param:rx_gain"


def test_there_is_no_hold_on_a_radio_with_no_cat(monkeypatch):
    from oasis.plugins.cat import hold
    monkeypatch.setattr(hold, "no_cat", lambda slot: True)
    monkeypatch.setattr(hold, "ask", lambda *a, **k: pytest.fail("oasis-cat asked"))
    assert hold.main(["on", "1"]) == 0 and hold.main(["off", "1"]) == 0


# -- satellites' hold (specs/2026-10-21-satellites-cat-spec.md) ---------------------

def _sat_radio(clock=None):
    r, server = fake_rig()
    radio = radiomod.Radio(r, None, clock=clock or (lambda: 0.0))
    return radio, server


def test_satellites_hold_the_radio_open_its_squelch_and_put_only_that_back():
    radio, server = _sat_radio()
    assert radio.control("satellites", {"on": True}) == {"held": True, "sql": 0.301961}
    assert server.asked[-2:] == ["l SQL", "L SQL 0.000"]                # remembered, then opened
    assert radio.look(1)["held_by"] == "satellites"
    for op, args in (("tune", {"hz": 145_800_000}), ("mode", {"mode": "USB"}), ("filter", {"n": 2})):
        with pytest.raises(radiomod.Refused):
            radio.control(op, args)                                      # the console waits for the pass
    radio.control("sat_tune", {"hz": 145_803_500})
    assert server.asked[-1] == "F 145803500"
    radio.control("sat_mode", {"mode": "FM"})
    assert server.asked[-1] == "M FM 0"
    assert radio.control("satellites", {"on": False}) == {"held": False}
    assert server.asked[-1] == "L SQL 0.302"                             # the squelch back; the dial stays
    assert radio.look(1)["held_by"] is None
    with pytest.raises(radiomod.Refused):
        radio.control("sat_tune", {"hz": 145_800_000})                   # only while held


def test_satellites_and_winlink_never_hold_one_radio_together():
    radio, _ = _sat_radio()
    radio.control("satellites", {"on": True})
    with pytest.raises(radiomod.Refused):
        radio.control("winlink", {"on": True})
    radio.control("satellites", {"on": False})
    radio.winlink = True
    with pytest.raises(radiomod.Refused):
        radio.control("satellites", {"on": True})


def test_a_satellites_hold_nobody_renews_lets_go_by_itself():
    """oasis-satellites gone without a word (killed, crashed): the radio is not held for ever."""
    now = {"t": 0.0}
    radio, server = _sat_radio(clock=lambda: now["t"])
    radio.control("satellites", {"on": True})
    now["t"] = radiomod.SAT_LEASE_S - 1
    radio.control("satellites", {"on": True})                            # renewed: no second squelch saved
    assert server.asked.count("l SQL") == 1
    now["t"] = 2 * radiomod.SAT_LEASE_S
    assert radio.look(1)["held_by"] is None
    assert server.asked[-1] != "L SQL 0.000" and "L SQL 0.302" in server.asked


def test_an_oasis_cat_restarted_mid_pass_puts_back_the_squelch_the_renewal_carries():
    """The new oasis-cat finds the squelch already open: the renewal's value is the one put back."""
    radio, server = _sat_radio()                                         # a fresh oasis-cat, nothing held
    radio.control("satellites", {"on": True, "sql": 0.301961})
    assert "l SQL" not in server.asked and server.asked[-1] == "L SQL 0.000"
    radio.control("satellites", {"on": False})
    assert server.asked[-1] == "L SQL 0.302"
    radio, server = _sat_radio()
    radio.control("satellites", {"on": True, "sql": 7})                  # not a level: the radio is asked
    assert "l SQL" in server.asked


def test_the_relay_never_passes_a_hold_from_a_browser(monkeypatch):
    from oasis.plugins.cat import routes
    assert {"winlink", "satellites", "sat_tune", "sat_mode"} <= routes.OWN_OPS


# -- RADIO SETUP: TEST and the serial framing ----------------------------------------------

def test_test_holds_rts_and_dtr_low_and_never_keys():
    from oasis.plugins.cat import probe
    argv = probe.base(1022, "/dev/oasis-usb-1-1.3-cat", {"baud": 38400, "serial": "8N2", "handshake": "none", "civ": ""})
    conf = argv[-1]
    assert argv[:7] == ["rigctl", "-m", "1022", "-r", "/dev/oasis-usb-1-1.3-cat", "-s", "38400"]
    assert "stop_bits=2" in conf and "dtr_state=OFF" in conf and "rts_state=OFF" in conf    # a DigiRig keys on RTS
    # A hardware handshake owns RTS: it is left to the handshake.
    hw = probe.base(1, "/dev/x", {"baud": 9600, "serial": "8N1", "handshake": "hardware", "civ": "0x94"})[-1]
    assert "rts_state" not in hw and "serial_handshake=Hardware" in hw and "civaddr=148" in hw
    ran = []

    def run(argv, **kw):
        ran.append(argv[8:])
        out = "14074000\nUSB\n2400\n" if argv[8] == "f" else "14074000\n"
        return type("R", (), {"returncode": 0, "stdout": out, "stderr": ""})()
    assert probe.on_port(1022, "/dev/x", {"baud": 38400, "serial": "8N2", "handshake": "none"}, run=run) == \
        {"ok": True, "freq_hz": 14074000, "mode": "USB", "set_ok": True}
    assert ran == [["f", "m"], ["F", "14074000", "f"]]                      # the same frequency back: nothing moves
    assert not any("T" in a or "set_ptt" in a for a in sum(ran, []))


def test_test_says_why_a_radio_did_not_answer():
    from oasis.plugins.cat import probe

    def run(argv, **kw):
        return type("R", (), {"returncode": 1, "stdout": "", "stderr": "rig_open: error = IO error\n"})()
    assert probe.on_port(3073, "/dev/x", {"baud": 115200}, run=run) == {"ok": False, "error": "rig_open: error = IO error"}
    r, _ = fake_rig()
    got = probe.through_rigctld(r)
    assert got["ok"] and got["freq_hz"] == 444525000 and got["mode"] == "FM"


def test_the_port_takes_the_radios_framing(tmp_path):
    import pty
    import termios
    _, port_end = pty.openpty()
    sharermod.raw(port_end, 38400, "8N2", "none")
    flags = termios.tcgetattr(port_end)[2]
    assert flags & termios.CSTOPB and flags & termios.CSIZE == termios.CS8 and not flags & termios.PARENB
    sharermod.raw(port_end, 4800, "7E1", "hardware")
    flags = termios.tcgetattr(port_end)[2]
    assert flags & termios.CSIZE == termios.CS7 and flags & termios.PARENB and not flags & termios.CSTOPB
    assert flags & termios.CRTSCTS


def test_setup_routes_list_hamlibs_radios_and_check_settings_before_a_test(tmp_path, monkeypatch):
    from oasis.plugins.cat import routes
    good = {"rig": 3073, "baud": 115200, "serial": "8N1", "handshake": "none", "civ": "", "ptt": "cat"}
    assert routes._proposed({"settings": good}) == good
    for bad in ({"rig": 0}, {"baud": 300}, {"serial": "9N1"}, {"ptt": "key"}, {"civ": "94"},
                {"ptt": "rts", "handshake": "hardware"}):
        assert routes._proposed({"settings": dict(good, **bad)}) is None, bad
    assert routes._proposed({}) is None


def test_my_radios_keep_one_entry_per_model_the_last_saved(tmp_path):
    from oasis.plugins.cat import myradios
    d = str(tmp_path)
    ft857 = {"rig": 1022, "name": "Yaesu FT-857", "baud": 38400, "serial": "8N2", "handshake": "none", "civ": "",
             "ptt": "rts"}
    myradios.remember(d, ft857, now=lambda: 100)
    myradios.remember(d, dict(ft857, rig=3073, name="Icom IC-7300", baud=115200, serial="8N1", ptt="cat"), now=lambda: 200)
    myradios.remember(d, dict(ft857, baud=9600), now=lambda: 300)                    # saved again: overwritten
    got = myradios.load(d)
    assert [(r["rig"], r["baud"], r["saved_at"]) for r in got] == [(1022, 9600, 300), (3073, 115200, 200)]
    assert [r["rig"] for r in myradios.forget(d, 1022)] == [3073] and len(myradios.load(d)) == 1
    for bad in ({"rig": 0}, {"baud": 300}, {"serial": "9N1"}, {"ptt": "key"}, {"civ": "94"}, {"handshake": "x"}):
        with pytest.raises(ValueError):
            myradios.remember(d, dict(ft857, **bad))
    assert myradios.clean(dict(ft857, name="a\x07b" * 40))["name"].startswith("ab")


def test_a_test_right_after_connect_waits_for_cat_and_never_takes_the_port():
    from oasis.plugins.cat import probe
    calls = {"n": 0}

    def connect(addr, timeout):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionRefusedError()                 # rigctld not up yet
        return FakeRigctld(REPLIES)
    clock = iter(range(100))
    got = probe.through_cat(rig.Rig(connect=connect), sleep=lambda s: None, clock=lambda: next(clock))
    assert got["ok"] and got["freq_hz"] == 444525000
    # CAT never comes up: it says so in the end, still never rigctl on the port.
    clock = iter(range(100))
    got = probe.through_cat(rig.Rig(connect=lambda a, timeout: (_ for _ in ()).throw(ConnectionRefusedError())),
                            wait_s=3, sleep=lambda s: None, clock=lambda: next(clock))
    assert not got["ok"] and got["gone"]


def test_rx_gain_is_set_at_once_and_only_where_the_card_is_oasiss():
    # .46, 2026-10-31: the FT-857 on a DigiRig at gain 0 (-12 dB): speech -38 dBFS RMS, the lamps dark.
    set_to = []
    radio = radiomod.Radio(None, None, address=0, model=models.profile(IC7000), card_gain=set_to.append)
    assert radio.control("card_gain", {"value": 18}) == {"rx_gain": 18} and set_to == [18]
    for bad in (-1, 36, "18", True, None):
        with pytest.raises(radiomod.Refused):
            radio.control("card_gain", {"value": bad})
    with pytest.raises(radiomod.Refused):                        # an IC-705: its codec is not a DigiRig's CM108
        radiomod.Radio(None, None, address=0, model=models.profile({"kind": "ic-705"})).control("card_gain", {"value": 5})
    mod = helper()
    assert mod.card_gain({"rx_gain": 35}) == "35" and mod.card_gain({"rx_gain": 36}) == "" and mod.card_gain({}) == ""


def test_a_browser_cannot_set_rx_gain_through_the_open_relay():
    from oasis.plugins.cat import routes
    assert "card_gain" in routes.OWN_OPS                         # only /api/cat/gain, master, sets and keeps it


def test_a_kiss_radios_cable_is_never_tested_for_cat(monkeypatch):
    # TEST would write CAT commands to a radio that takes packets on this cable.
    import flask
    from oasis.plugins.cat import probe, routes
    monkeypatch.setattr(routes.client, "call", lambda name, args: [
        {"id": "usb-serial-3-2", "kind": "usb-serial", "identity": "3-2", "params": {"tnc": "ferrite", "rig": 3073}, "assignments": {}}])
    monkeypatch.setattr(probe, "on_port", lambda *a: pytest.fail("the port was opened"))
    app = flask.Flask(__name__)
    body = {"device": "usb-serial-3-2", "settings": {"rig": 3073, "baud": 115200, "serial": "8N1", "handshake": "none", "civ": "", "ptt": "cat"}}
    with app.test_request_context("/api/cat/test", method="POST", json=body):
        reply = app.make_response(routes.test())
        assert reply.status_code == 409 and reply.get_json()["code"] == "cat.port_kiss"
