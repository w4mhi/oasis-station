"""Pairing from the page: the terminal reader against bytes captured on .46, and
the pairing conversation against a scripted bluetoothctl."""
import queue
import threading
import time
from pathlib import Path

import pytest

from oasis.common import hardware
from oasis.plugins.bluetooth import pairing
from oasis.state.client import Refused

FIX = Path(__file__).parent / "fixtures"
TH_D75 = "90:CE:B8:D7:A4:EB"


def read_all(data, chunk=97):
    r = pairing.Reader()
    out = []
    for i in range(0, len(data), chunk):
        out += r.feed(data[i:i + chunk])
    return out


def test_the_reader_reads_a_real_terminal_in_any_chunks():
    # bluetoothctl 5.82 on .46: colours, \r redraws, backspaces, the shell prompt.
    data = (FIX / "pty-scan.bin").read_bytes()
    for chunk in (1, 7, 97, 4096):
        events = read_all(data, chunk)
        kinds = [k for k, _ in events]
        assert kinds[0] == "agent"
        assert ("new", ("DF:13:8F:28:79:CE", "SmartBatterySense HQ2527PMT2Q")) in events
        assert ("info", (TH_D75, "public")) in events
        assert ("not_available", ("00:11:22:33:44:55",)) in events


def test_a_question_is_read_before_its_line_ends():
    # The agent's question IS the prompt: no newline comes until it is answered.
    r = pairing.Reader()
    assert r.feed(b"\r\x1b[0;94m[agent]\x1b[0m Confirm passkey 482916 (yes/no): ") == [("confirm", ("482916",))]
    assert r.feed(b"yes\r\n") == []                 # the echo does not ask again
    assert r.feed(b"[agent] Enter PIN code: ") == [("pin", ())]
    assert r.feed(b"Pairing successful\r\n") == [("paired", ())]


def test_each_question_and_answer_line():
    r = pairing.Reader()
    lines = {
        b"[agent] Accept pairing (yes/no): ": ("accept", ()),
        b"[agent] Authorize service 00001101-0000-1000-8000-00805f9b34fb (yes/no): ":
            ("authorize", ("00001101-0000-1000-8000-00805f9b34fb",)),
        b"[agent] Enter passkey (number in 0-999999): ": ("passkey", ()),
        b"[agent] Passkey: 019283\r\n": ("show", ("019283",)),
        b"[agent] PIN code: 0000\r\n": ("show", ("0000",)),
        b"Failed to pair: org.bluez.Error.AuthenticationFailed\r\n":
            ("failed", ("org.bluez.Error.AuthenticationFailed",)),
        b"Changing 90:CE:B8:D7:A4:EB trust succeeded\r\n": ("trusted", ()),
        b"[CHG] Device 90:CE:B8:D7:A4:EB RSSI: 0xffffffb5 (-75)\r\n": ("rssi", (TH_D75, "-75")),
        b"[CHG] Device 90:CE:B8:D7:A4:EB Name: TH-D75\r\n": ("name", (TH_D75, "TH-D75")),
    }
    for raw, want in lines.items():
        assert r.feed(raw) == [want], raw


class FakeShell:
    """bluetoothctl, scripted: each command sent queues what it answers."""

    script = {}

    def __init__(self):
        self.events = queue.Queue()
        self.sent = []
        self.secret = []

    @staticmethod
    def available():
        return True

    def start(self):
        self.events.put(("agent", ()))

    def send(self, line, secret=False):
        self.sent.append(line)
        if secret:
            self.secret.append(line)
        for ev in self.script.get(line, []):
            self.events.put(ev)

    def next(self, timeout):
        try:
            return self.events.get(timeout=min(timeout, 0.05))
        except queue.Empty:
            return None

    def close(self):
        pass


class Rfkill:
    """A Bluetooth soft block: lifted by unblock() unless refused."""
    def __init__(self, soft=False, refuse=False):
        self.soft, self.refuse, self.tries = soft, refuse, 0

    def blocked(self):
        return self.soft

    def unblock(self):
        self.tries += 1
        if self.refuse:
            return False
        self.soft = False
        return True


class Bench:
    def __init__(self, script, answers=None, rfkill=None):
        self.rfkill = rfkill or Rfkill()
        self.published = []
        self.changed = []
        shell = type("Shell", (FakeShell,), {"script": script})
        self.shells = []

        def make():
            sh = shell()
            self.shells.append(sh)
            return sh
        make.available = lambda: True

        self.ran = []

        def run(argv, timeout=None):
            self.ran.append(argv)
            for prefix, out in (answers or {}).items():
                if " ".join(argv).startswith(prefix) or " ".join(argv[2:]).startswith(prefix):
                    return out
            if argv[:3] == ["bluetoothctl", "devices", "Paired"]:
                return f"Device {TH_D75} TH-D75\n"
            if argv[:2] == ["bluetoothctl", "remove"]:
                return "Device has been removed\n"
            return "UUID: Serial Port (00001101-0000-1000-8000-00805f9b34fb)\n"
        self.p = pairing.Pairing(hardware.kinds(), lambda t, d, level=None: self.published.append((t, d, level)),
                                 watcher=type("W", (), {"nudge": staticmethod(self.changed.append)})(),
                                 shell=make, run=run, rfkill=(self.rfkill.blocked, self.rfkill.unblock))

    def topics(self, topic):
        return [(d, level) for t, d, level in self.published if t == topic]

    def stage(self):
        stages = self.topics("bluetooth.pairing")
        return stages[-1][0] if stages else {}

    def wait(self, check, timeout=3):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(0.02)
        return False


KNOWN = {f"info {TH_D75}": [("info", (TH_D75, "public"))]}


def test_a_confirmed_passkey_pairs_and_trusts():
    bench = Bench({**KNOWN, f"pair {TH_D75}": [("confirm", ("482916",))],
                   "yes": [("paired", ())], f"trust {TH_D75}": [("trusted", ())]})
    bench.p.names[TH_D75] = "TH-D75"
    assert bench.p.handle("bluetooth.pair", {"mac": TH_D75.lower()}, "oasis-web") == {"started": "pair"}
    assert bench.wait(lambda: bench.stage().get("stage") == "asking")
    assert bench.stage()["passkey"] == "482916" and bench.stage()["model"] == "th-d75"
    with pytest.raises(Refused):
        bench.p.handle("bluetooth.answer", {"value": "yes"}, "oasis-web")     # a confirm takes true/false
    bench.p.handle("bluetooth.answer", {"value": True}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("stage") == "done")
    bench.p.thread.join(2)
    assert bench.topics("bluetooth.paired") == [({"mac": TH_D75, "name": "TH-D75", "model": "th-d75",
                                                  "trusted": True, "syslog": "bluetooth.syslog.paired"}, "info")]
    assert bench.changed == [TH_D75] and bench.p.busy is None
    assert bench.shells[0].sent == ["default-agent", f"info {TH_D75}", f"pair {TH_D75}", "yes", f"trust {TH_D75}"]


def test_a_pin_is_typed_and_a_wrong_one_fails_with_a_warning():
    bench = Bench({**KNOWN, f"pair {TH_D75}": [("pin", ())],
                   "1234": [("failed", ("org.bluez.Error.AuthenticationFailed",))]})
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("prompt") == "pin")
    for bad in ("", "12 34", "x" * 17):
        with pytest.raises(Refused) as e:
            bench.p.handle("bluetooth.answer", {"value": bad}, "oasis-web")
        assert e.value.code == "bluetooth.bad_pin"
    bench.p.handle("bluetooth.answer", {"value": "1234"}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.stage()["stage"] == "failed" and bench.stage()["reason"] == "auth_failed"
    failed, level = bench.topics("bluetooth.pair_failed")[0]
    assert level == "warning" and failed["reason_text"] == "bluetooth.reason.auth_failed"
    assert failed["syslog"] == "bluetooth.syslog.pair_failed"


def test_a_forgotten_radio_is_looked_for_first():
    bench = Bench({f"info {TH_D75}": [("not_available", (TH_D75,))],
                   "scan on": [("new", (TH_D75, "TH-D75"))],
                   f"pair {TH_D75}": [("paired", ())], f"trust {TH_D75}": [("trusted", ())]})
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    bench.p.thread.join(3)
    assert [d["stage"] for d, _ in bench.topics("bluetooth.pairing")] == \
        ["starting", "searching", "pairing", "trusting", "done"]
    assert bench.shells[0].sent[2:6] == ["scan on", f"info {TH_D75}", "scan off", f"pair {TH_D75}"]


VICTRON = "DF:13:8F:28:79:CE"


def test_a_low_energy_device_is_paired_while_the_scan_hears_it():
    # .46, 2026-10-19: a Victron Smart Battery Sense (random address) failed with
    # ConnectionAttemptFailed before asking its passkey: BlueZ connects to it only on a
    # fresh advertisement, and the scan was off. Paired by hand with the scan on, it worked.
    bench = Bench({f"info {VICTRON}": [("info", (VICTRON, "random"))],
                   "scan on": [("rssi", (VICTRON, "-70"))],
                   f"pair {VICTRON}": [("passkey", ())], "0": [("paired", ())],
                   f"trust {VICTRON}": [("trusted", ())]})
    bench.p.names[VICTRON] = "SmartBatterySense"
    bench.p.handle("bluetooth.pair", {"mac": VICTRON}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("prompt") == "passkey")
    bench.p.handle("bluetooth.answer", {"value": "000000"}, "oasis-web")
    bench.p.thread.join(3)
    assert bench.stage()["stage"] == "done"
    sent = bench.shells[0].sent
    assert sent[1:4] == [f"info {VICTRON}", "scan on", f"pair {VICTRON}"]        # the scan still on
    assert sent.index("scan off") > sent.index(f"pair {VICTRON}")


def test_already_paired_is_trusted_all_the_same():
    bench = Bench({**KNOWN, f"pair {TH_D75}": [("failed", ("org.bluez.Error.AlreadyExists",))],
                   f"trust {TH_D75}": [("trusted", ())]})
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.stage()["stage"] == "done"


def test_the_operator_cancels_while_asked():
    bench = Bench({**KNOWN, f"pair {TH_D75}": [("confirm", ("111111",))]})
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("stage") == "asking")
    bench.p.handle("bluetooth.cancel", {}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.stage()["reason"] == "canceled"
    assert f"cancel-pairing {TH_D75}" in bench.shells[0].sent


def test_cancel_during_the_search_is_a_cancel_not_not_found():
    bench = Bench({f"info {TH_D75}": [("not_available", (TH_D75,))]})
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("stage") == "searching")
    bench.p.handle("bluetooth.cancel", {}, "oasis-web")
    bench.p.thread.join(3)
    assert bench.stage()["reason"] == "canceled"


def test_one_thing_at_a_time_and_bad_input_refused():
    bench = Bench({**KNOWN, f"pair {TH_D75}": [("confirm", ("1",))]})
    with pytest.raises(Refused) as e:
        bench.p.handle("bluetooth.pair", {"mac": "not-a-mac"}, "oasis-web")
    assert e.value.code == "bluetooth.bad_mac"
    with pytest.raises(Refused) as e:
        bench.p.handle("bluetooth.answer", {"value": True}, "oasis-web")
    assert e.value.code == "bluetooth.nothing_to_answer"
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    with pytest.raises(Refused) as e:
        bench.p.handle("bluetooth.scan", {}, "oasis-web")
    assert e.value.code == "bluetooth.busy"
    bench.p.handle("bluetooth.cancel", {}, "oasis-web")
    bench.p.thread.join(2)


def test_a_scan_lists_named_radios_nearby_known_models_first():
    phone = "AA:BB:CC:DD:EE:01"
    bench = Bench({"scan on": [
        ("new", ("11:22:33:44:55:66", "11-22-33-44-55-66")),          # unnamed: nothing to pick
        ("new", (phone, "Pixel 8")), ("rssi", (phone, "-40")),
        ("rssi", (TH_D75, "-70")),                                    # cached, seen now
    ]})
    bench.p.names[TH_D75] = "TH-D75"
    bench.p.handle("bluetooth.scan", {}, "oasis-web")
    bench.p.thread.join(pairing.SCAN_S + 3)
    done = bench.topics("bluetooth.scan")[-1][0]
    assert done["stage"] == "done"
    assert [(d["mac"], d["model"], d["paired"], d["rssi"]) for d in done["devices"]] == [
        (TH_D75, "th-d75", True, -70), (phone, None, False, -40)]
    assert bench.topics("bluetooth.bonds")[-1][0][0]["serial_port"] is True


def test_remove_says_so():
    bench = Bench({})
    bench.p.handle("bluetooth.remove", {"mac": TH_D75}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.topics("bluetooth.unpaired")[0] == (
        {"mac": TH_D75, "name": TH_D75, "model": None, "ok": True, "detail": None,
         "syslog": "bluetooth.syslog.unpaired"}, "info")
    assert bench.changed == [TH_D75]


@pytest.fixture(autouse=True)
def short_scan(monkeypatch):
    monkeypatch.setattr(pairing, "SCAN_S", 0.5)
    yield
    for t in threading.enumerate():
        if t.name.startswith("bluetooth-"):
            t.join(3)


def test_every_reason_and_syslog_text_exists():
    # SYSLOG and the Setup section show what the events name; a missing key
    # would show as a bare key.
    import re
    from oasis.common import texts
    table = texts.table("en")
    for key in pairing.REASON_TEXT.values():
        assert key in table, key
    source = (Path(pairing.__file__)).read_text()
    for key in set(re.findall(r'"(bluetooth\.syslog\.[a-z_]+)"', source)):
        assert key in table, key
    assert set(pairing.REASONS.values()) <= set(pairing.REASON_TEXT)


def test_the_th_d75s_real_pairing_reads_as_one_question():
    # bluetoothctl 5.82 on .46, 2026-10-01 14:14: the TH-D75 asked to confirm
    # a passkey, and the terminal drew the question twice.
    r = pairing.Reader()
    out = []
    for raw in (b"\r\x1b[0;94m[bluetoothctl]\x1b[0m> Attempting to pair with 90:CE:B8:D7:A4:EB\r\n",
                b"Request confirmation\r\n",
                b"\x1b[1;31m[agent]\x1b[0m Confirm passkey 591611 (yes/no): ",
                b"\r\x1b[1;31m[agent]\x1b[0m Confirm passkey 591611 (yes/no): ",
                b"yes\r\nPairing successful\r\n",
                b"Changing 90:CE:B8:D7:A4:EB trust succeeded\r\n"):
        out += r.feed(raw)
    assert out == [("confirm", ("591611",)), ("confirm", ("591611",)), ("paired", ()), ("trusted", ())]
    # The second is the redraw: the session asks the operator once.
    bench = Bench({**KNOWN, f"pair {TH_D75}": [("confirm", ("591611",)), ("confirm", ("591611",))],
                   "yes": [("paired", ())], f"trust {TH_D75}": [("trusted", ())]})
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("stage") == "asking")
    time.sleep(0.2)
    assert [d.get("prompt") for d, _ in bench.topics("bluetooth.pairing")].count("confirm") == 1
    bench.p.handle("bluetooth.answer", {"value": True}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.stage()["stage"] == "done"


HEADSET = "00:1B:66:AA:BB:CC"
HEADSET_INFO = f"""Device {HEADSET} (public)
\tName: WH-1000
\tAlias: WH-1000
\tIcon: audio-headset
\tPaired: yes
\tConnected: no
\tUUID: Audio Sink                (0000110b-0000-1000-8000-00805f9b34fb)
"""


def test_a_device_bluez_already_knew_is_named_from_its_record_and_the_adapter_powered_first():
    # .17, 2026-10-19: a scan by hand first, then ours heard the headset only as signal strength.
    bench = Bench({"scan on": [("rssi", (HEADSET, "-50"))]},
                  answers={f"bluetoothctl info {HEADSET}": HEADSET_INFO})
    bench.p.handle("bluetooth.scan", {}, "oasis-web")
    bench.p.thread.join(pairing.SCAN_S + 3)
    done = bench.topics("bluetooth.scan")[-1][0]
    assert [(d["mac"], d["name"], d["audio"]) for d in done["devices"]] == [(HEADSET, "WH-1000", True)]
    assert bench.shells[0].sent[:2] == ["power on", "scan on"]


def test_a_scan_on_an_adapter_that_stays_off_says_so():
    bench = Bench({"scan on": [("not_ready", ())]})
    bench.p.handle("bluetooth.scan", {}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.topics("bluetooth.scan")[-1][0]["reason"] == "adapter_off"
    r = pairing.Reader()
    assert r.feed(b"Failed to start discovery: org.bluez.Error.NotReady\r\n") == [("not_ready", ())]


WPCTL = """Audio
 ├─ Sinks:
 │  *   56. alsa_output.platform-fef00700.hdmi.hdmi-stereo [vol: 1.00]
 │      91. bluez_output.00_1B_66_AA_BB_CC.1 [vol: 0.50]
"""


def _audio_bench(connect_out, wpctl=WPCTL):
    return Bench({}, answers={"bluetoothctl devices Paired": f"Device {HEADSET} WH-1000\n",
                              f"bluetoothctl info {HEADSET}": HEADSET_INFO,
                              f"bluetoothctl connect {HEADSET}": connect_out,
                              "wpctl status": wpctl, "wpctl set-default": ""})


def test_connect_makes_the_headset_the_sound_output():
    bench = _audio_bench("Attempting to connect\nConnection successful\n")
    bench.p.refresh_bonds()
    assert bench.p.bonds[0]["audio"] is True and bench.p.bonds[0]["serial_port"] is False
    bench.p.handle("bluetooth.connect", {"mac": HEADSET}, "oasis-web")
    bench.p.thread.join(3)
    default = next(a for a in bench.ran if "set-default" in a)
    assert default[-2:] == ["set-default", "91"] and default[1].startswith("XDG_RUNTIME_DIR=")
    assert bench.topics("bluetooth.connected") == [({"mac": HEADSET, "name": "WH-1000", "model": None,
                                                     "syslog": "bluetooth.syslog.connected"}, "info")]


def test_connect_with_no_sound_output_or_no_answer_is_a_warning(monkeypatch):
    monkeypatch.setattr(pairing, "SINK_S", 0.2)
    bench = _audio_bench("Connection successful\n", wpctl="Audio\n")
    bench.p.refresh_bonds()
    bench.p.handle("bluetooth.connect", {"mac": HEADSET}, "oasis-web")
    bench.p.thread.join(3)
    failed, level = bench.topics("bluetooth.connect_failed")[0]
    assert level == "warning" and failed["reason"] == "no_sound"
    bench = _audio_bench("Failed to connect: org.bluez.Error.Failed\n")
    bench.p.refresh_bonds()
    bench.p.handle("bluetooth.connect", {"mac": HEADSET}, "oasis-web")
    bench.p.thread.join(3)
    assert bench.topics("bluetooth.connect_failed")[0][0]["reason"] == "not_reached"


def test_only_a_paired_audio_device_connects():
    bench = Bench({})
    bench.p.refresh_bonds()                         # the TH-D75: a radio, not audio
    with pytest.raises(Refused) as e:
        bench.p.handle("bluetooth.connect", {"mac": TH_D75}, "oasis-web")
    assert e.value.code == "bluetooth.not_audio"


def test_headphones_paired_are_connected_at_once():
    bench = _audio_bench("Connection successful\n")
    bench.p.shell = type("Shell", (FakeShell,), {"script": {
        f"info {HEADSET}": [("info", (HEADSET, "public"))], f"pair {HEADSET}": [("paired", ())],
        f"trust {HEADSET}": [("trusted", ())]}})
    bench.p.shell.available = staticmethod(lambda: True)
    bench.p.handle("bluetooth.pair", {"mac": HEADSET}, "oasis-web")
    bench.p.thread.join(3)
    assert bench.stage()["stage"] == "done" and bench.topics("bluetooth.connected")


def test_a_typed_passkey_never_reaches_the_journal(capsys):
    # .46, 2026-10-19: bluetoothctl echoed the Battery Sense's passkey and the journal kept it.
    import os
    sh = pairing.Shell()
    r, sh.fd = os.pipe()                                       # bluetoothctl's terminal, here a pipe
    sh.send("482916", secret=True)
    assert os.read(r, 64) == b"482916\r"
    sh._log("482916")
    sh._log("[agent] Enter passkey (number in 0-999999): 482916")
    sh._log("Pairing successful")
    err = capsys.readouterr().err
    assert "482916" not in err and err.count("(answer hidden)") == 2 and "Pairing successful" in err
    os.close(r)
    os.close(sh.fd)


def test_the_pairing_sends_a_pin_or_passkey_as_a_secret():
    bench = Bench({f"info {VICTRON}": [("info", (VICTRON, "random"))], "scan on": [("rssi", (VICTRON, "-70"))],
                   f"pair {VICTRON}": [("passkey", ())], "123456": [("paired", ())],
                   f"trust {VICTRON}": [("trusted", ())]})
    bench.p.handle("bluetooth.pair", {"mac": VICTRON}, "oasis-web")
    assert bench.wait(lambda: bench.stage().get("prompt") == "passkey")
    bench.p.handle("bluetooth.answer", {"value": "123456"}, "oasis-web")
    bench.p.thread.join(3)
    assert bench.shells[0].secret == ["123456"]


def test_a_scan_lifts_a_bluetooth_soft_block_first_and_says_so():
    # .28, 2026-10-29: switched off from the desktop, the block survived reboots and power on failed.
    bench = Bench({"scan on": [("rssi", (HEADSET, "-50"))]},
                  answers={f"bluetoothctl info {HEADSET}": HEADSET_INFO}, rfkill=Rfkill(soft=True))
    bench.p.handle("bluetooth.scan", {}, "oasis-web")
    bench.p.thread.join(pairing.SCAN_S + 4)
    assert bench.rfkill.tries == 1 and not bench.rfkill.soft
    assert bench.topics("bluetooth.unblocked") == [({"syslog": "bluetooth.syslog.unblocked"}, "info")]
    assert bench.topics("bluetooth.scan")[-1][0]["stage"] == "done"


def test_a_block_the_station_may_not_lift_is_named_and_nothing_starts():
    bench = Bench({}, rfkill=Rfkill(soft=True, refuse=True))
    bench.p.handle("bluetooth.scan", {}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.topics("bluetooth.scan")[-1][0]["reason"] == "blocked" and bench.shells == []
    bench.p.handle("bluetooth.pair", {"mac": TH_D75}, "oasis-web")
    bench.p.thread.join(2)
    assert bench.stage()["reason"] == "blocked" and bench.shells == []
    assert bench.topics("bluetooth.pair_failed")[-1][0]["reason_text"] == "bluetooth.reason.blocked"


def test_no_block_nothing_touched():
    bench = Bench({"scan on": []})
    bench.p.handle("bluetooth.scan", {}, "oasis-web")
    bench.p.thread.join(pairing.SCAN_S + 3)
    assert bench.rfkill.tries == 0 and bench.topics("bluetooth.unblocked") == []


def test_rfkill_read_from_sysfs_and_the_unblock_is_one_change_all_event(tmp_path):
    import struct
    for name, kind, soft in (("rfkill0", "bluetooth", "1"), ("rfkill1", "wlan", "0")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "type").write_text(kind + "\n")
        (tmp_path / name / "soft").write_text(soft + "\n")
    assert pairing.blocked(tmp_path)
    (tmp_path / "rfkill0" / "soft").write_text("0\n")
    assert not pairing.blocked(tmp_path) and not pairing.blocked(tmp_path / "none")
    dev = tmp_path / "rfkill"
    assert pairing.unblock(dev)
    assert struct.unpack("=IBBBB", dev.read_bytes()) == (0, 2, 3, 0, 0)    # idx, BLUETOOTH, CHANGE_ALL, soft 0
    assert not pairing.unblock(tmp_path / "no" / "rfkill")
