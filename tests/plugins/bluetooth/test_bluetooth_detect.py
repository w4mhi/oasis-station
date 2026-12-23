"""Bluetooth KISS TNCs, against tool output captured on .46 (the TH-D75 and the
TNC3 Mobilinkd, paired 2026-10-01)."""
from pathlib import Path

from oasis.common import hardware
from oasis.hardware import match, watch
from oasis.plugins.bluetooth import detect as bluetooth

FIX = Path(__file__).parent / "fixtures"
TH_D75, MOBILINKD = "90:CE:B8:D7:A4:EB", "34:81:F4:33:AC:D5"


def fixture(name):
    return (FIX / name).read_text()


def test_the_serial_port_channel_is_the_serial_port_records():
    # The TH-D75's first record is its Headset service, on channel 1.
    assert bluetooth.parse_sdp(fixture("sdp-th-d75.txt")) == (True, 2)


def test_a_refusal_inside_a_good_browse_does_not_decide():
    # On .46 the Mobilinkd's browse printed "Connection refused" between two records.
    assert bluetooth.parse_sdp(fixture("sdp-mobilinkd.txt")) == (True, 6)


def test_refused_and_silent_are_told_apart():
    assert bluetooth.parse_sdp("Failed to connect to SDP server on X: Host is down\n") == (False, None)
    assert bluetooth.parse_sdp("Failed to connect to SDP server on X: Connection refused\n") == (False, None)
    assert bluetooth.parse_sdp(None) == (None, None)
    assert bluetooth.parse_sdp("Browsing X ...\n") == (None, None)


def test_paired_devices_and_their_models():
    paired = bluetooth.parse_paired(fixture("bluetoothctl.txt").split("===")[0])
    assert paired == [(TH_D75, "TH-D75"), (MOBILINKD, "TNC3 Mobilinkd")]
    models = hardware.kinds()["bt-kiss"]["models"]
    assert bluetooth.model_of("TH-D75", models) == "th-d75"
    assert bluetooth.model_of("TNC3 Mobilinkd", models) == "mobilinkd"
    assert bluetooth.model_of("Some Speaker", models) is None
    assert bluetooth.offers_serial_port(fixture("bluetoothctl.txt").split("===")[1])


class Bench:
    """bluetoothctl and sdptool as .46 answered, with radios switched on or off."""

    def __init__(self):
        self.on = {TH_D75, MOBILINKD}
        self.paired = fixture("bluetoothctl.txt").split("===")[0]
        self.info = "UUID: Serial Port (00001101-0000-1000-8000-00805f9b34fb)\n"

    def __call__(self, argv, timeout=None):
        if argv[:3] == ["bluetoothctl", "devices", "Paired"]:
            return self.paired
        if argv[:2] == ["bluetoothctl", "info"]:
            return self.info
        mac = argv[2]
        if mac not in self.on:
            return "Failed to connect to SDP server on %s: Host is down\n" % mac
        return fixture("sdp-th-d75.txt" if mac == TH_D75 else "sdp-mobilinkd.txt")


def test_the_watcher_sees_radios_come_and_go():
    bench = Bench()
    clock = [0.0]
    w = bluetooth.Watcher(hardware.kinds(), run=bench, clock=lambda: clock[0])
    assert w.probe_all() is True
    assert sorted(w.sightings()) == [
        ("bt-kiss", MOBILINKD, {"name": "TNC3 Mobilinkd", "channel": 6, "model": "mobilinkd"}),
        ("bt-kiss", TH_D75, {"name": "TH-D75", "channel": 2, "model": "th-d75"}),
    ]
    clock[0] += bluetooth.PRESENT_S
    assert w.probe_all() is False                  # nothing changed, nothing said
    bench.on.discard(TH_D75)                        # switched off
    clock[0] += bluetooth.PRESENT_S
    assert w.probe_all() is True
    assert [s[1] for s in w.sightings()] == [MOBILINKD]


def test_bluetoothctl_that_cannot_answer_changes_nothing():
    bench = Bench()
    w = bluetooth.Watcher(hardware.kinds(), run=bench)
    w.probe_all()
    w.run = lambda argv, timeout=None: None
    assert w.probe_all() is False and len(w.sightings()) == 2


def test_an_unpaired_radio_goes():
    # Removed through OASIS: the pairing code nudges the watcher, at once.
    bench = Bench()
    w = bluetooth.Watcher(hardware.kinds(), run=bench)
    w.probe_all()
    bench.paired = "Device %s TNC3 Mobilinkd\n" % MOBILINKD
    w.nudge(TH_D75)
    assert w.probe_all() is True and [s[1] for s in w.sightings()] == [MOBILINKD]


def test_a_pairing_done_by_hand_is_seen_within_the_paired_interval():
    bench = Bench()
    bench.paired = "Device %s TH-D75\n" % TH_D75
    clock = [0.0]
    w = bluetooth.Watcher(hardware.kinds(), run=bench, clock=lambda: clock[0])
    w.probe_all()
    bench.paired = fixture("bluetoothctl.txt").split("===")[0]      # the Mobilinkd paired by hand
    clock[0] += bluetooth.PAIRED_S - 1
    w.probe_all()
    assert [s[1] for s in w.sightings()] == [TH_D75]
    clock[0] += 1
    assert w.probe_all() is True and len(w.sightings()) == 2


def test_bluetoothctl_is_asked_only_when_the_list_can_have_changed():
    bench = Bench()
    asked = []

    def counting(argv, timeout=None):
        if argv[0] == "bluetoothctl":
            asked.append(argv[1])
        return bench(argv, timeout)
    clock = [0.0]
    w = bluetooth.Watcher(hardware.kinds(), run=counting, clock=lambda: clock[0])
    w.probe_all()
    assert asked.count("devices") == 1 and asked.count("info") == 2     # each radio's services once
    for _ in range(10):                                                 # 10 x 20 s
        clock[0] += bluetooth.ABSENT_S
        w.probe_all()
    assert asked.count("devices") == 1 and asked.count("info") == 2


def test_a_tnc_becomes_a_device_with_its_model():
    bench = Bench()
    w = bluetooth.Watcher(hardware.kinds(), run=bench)
    w.probe_all()
    sightings, dups = match.match([], [], extra=watch._extra([w]))
    assert dups == []
    events = watch.Tracker().update(sightings, dups)
    by_id = {p["identity"]: p for p in events[0]["present"]}
    assert by_id[TH_D75]["model"] == "th-d75" and by_id[TH_D75]["info"]["channel"] == 2


def test_each_radio_on_its_own_schedule():
    # Absent: every 20 s (an off radio pays nothing). Present: every 120 s (each
    # query wakes a battery TNC). One off radio must not make the other pay.
    bench = Bench()
    bench.on = {MOBILINKD}                          # the TH-D75 is off
    clock = [0.0]
    probed = []
    real = bench.__call__

    def counting(argv, timeout=None):
        if argv[0] == "sdptool":
            probed.append(argv[2])
        return real(argv, timeout)
    w = bluetooth.Watcher(hardware.kinds(), run=counting, clock=lambda: clock[0])
    w.probe_all()
    assert w.due == {TH_D75: 20.0, MOBILINKD: 120.0}
    probed.clear()
    clock[0] = 20.0
    w.probe_all()
    assert set(probed) == {TH_D75}                  # the Mobilinkd is not woken
    bench.on.add(TH_D75)                            # switched on
    clock[0] = 40.0
    assert w.probe_all() is True                    # found within 20 s
    assert w.due[TH_D75] == 40.0 + bluetooth.PRESENT_S


def test_info_says_what_plays_sound():
    from oasis.plugins.bluetooth import detect
    radio = (FIX / "bluetoothctl.txt").read_text().split("===")[1]
    assert detect.parse_info(radio) == {"name": "TH-D75", "audio": False, "connected": True}   # Headset AG is the radio's side
    assert detect.parse_info("Device X\n\tAlias: 00-11\n\tIcon: audio-headphones\n")["audio"] is True
    assert detect.parse_info(None) == {"name": "", "audio": False, "connected": False}
