"""RTL-SDR primitives: a serial is not an index, and auto gain is no -g."""
from oasis.common import sdr

DEVICES = [(0, "00000001"), (1, "00001000")]           # .31, 2026-09-23


def test_a_serial_is_resolved_to_its_index_never_read_as_one():
    assert sdr.pick_index("00000001", DEVICES) == 0     # "-d 00000001" opened index 1
    assert sdr.pick_index("00001000", DEVICES) == 1
    assert sdr.pick_index("000000F2", DEVICES) is None
    assert sdr.device_args("00001000", enumerate=lambda: DEVICES) == ["-d", "1"]
    assert sdr.device_args("000000F2", enumerate=lambda: DEVICES) is None


def test_automatic_gain_leaves_g_out():
    assert sdr.gain_args("auto") == [] and sdr.gain_args(None) == [] and sdr.gain_args("") == []
    assert sdr.gain_args("32.8") == ["-g", "32.8"]


def usb_tree(tmp_path, serial, bus=3, dev=74, ids=("0bda", "2838")):
    d = tmp_path / "3-1"
    d.mkdir(parents=True)
    for name, value in (("idVendor", ids[0]), ("idProduct", ids[1]), ("serial", serial),
                        ("busnum", str(bus)), ("devnum", str(dev))):
        (d / name).write_text(value + "\n")
    return str(tmp_path)


def test_a_dongle_is_found_on_the_bus_by_its_serial_without_opening_it(tmp_path):
    root = usb_tree(tmp_path, "V30001")
    assert sdr.on_bus("V30001", root=root) == (3, 74)
    assert sdr.on_bus("V40002", root=root) is None
    assert sdr.on_bus("V30001", root=str(tmp_path / "none")) is None
    assert sdr.on_bus("ABC", root=usb_tree(tmp_path / "x", "ABC", ids=("10c4", "ea60"))) is None   # not an RTL-SDR


def wedged(answers_after_reset=True):
    """.46, 2026-10-21: V30001 on the bus, librtlsdr reading its strings as empty."""
    state = {"reset": [], "clock": 0.0}
    def enumerate():
        ok = answers_after_reset and state["reset"]
        return [(0, "V40002"), (1, "V30001" if ok else ""), (2, "ADSB0002")]
    kw = dict(enumerate=enumerate, bus=lambda s: (3, 74) if s == "V30001" else None,
              reset=lambda b, d: state["reset"].append((b, d)) or True,
              sleep=lambda s: None, clock=lambda: state["clock"])
    return state, kw


def test_a_dongle_that_hung_on_the_bus_is_reset_and_found_again():
    sdr._reset_at.clear()
    state, kw = wedged()
    assert sdr.device_args("V30001", **kw) == ["-d", "1"]
    assert state["reset"] == [(3, 74)]


def test_the_reset_is_tried_at_most_once_a_minute_and_never_for_an_absent_dongle():
    sdr._reset_at.clear()
    state, kw = wedged(answers_after_reset=False)
    assert sdr.device_args("V30001", **kw) is None
    assert sdr.device_args("V30001", **kw) is None                    # a backoff's retry, seconds later
    assert len(state["reset"]) == 1
    state["clock"] = sdr.RESET_GAP_S
    sdr.device_args("V30001", **kw)
    assert len(state["reset"]) == 2
    assert sdr.device_args("000000F2", **kw) is None and len(state["reset"]) == 2
    assert sdr.device_args("V40002", **kw) == ["-d", "0"] and len(state["reset"]) == 2


def test_the_journal_says_plugged_in_but_silent_apart_from_not_plugged_in():
    assert "does not answer" in sdr.missing("V30001", bus=lambda s: (3, 74))
    assert sdr.missing("V30001", bus=lambda s: None) == "rtl-sdr V30001 is not plugged in"


class FakeLib:
    """librtlsdr as ctypes sees it: .46's three dongles (2026-10-26), each as it reported itself."""
    DONGLES = [("Realtek", "RTL2838UHIDIR", "V40002", 5), ("Realtek", "RTL2832U", "ADSB0002", 5),
               ("RTLSDRBlog", "Blog V4", "00000041", 6), ("Noname", "Odd", "X1", 9)]

    def __init__(self, held=()):
        self.held, self.opened, self.closed = set(held), [], []

    def rtlsdr_get_device_count(self):
        return len(self.DONGLES)

    def rtlsdr_get_device_usb_strings(self, i, m, p, s):
        m.value, p.value, s.value = (x.encode() for x in self.DONGLES[i][:3])
        return 0

    def rtlsdr_open(self, ref, i):
        if i in self.held:
            return -6                                   # usb_claim_interface: a service holds it
        self.opened.append(i)
        ref._obj.value = 100 + i
        return 0

    def rtlsdr_get_tuner_type(self, dev):
        return self.DONGLES[dev.value - 100][3] if hasattr(dev, "value") else self.DONGLES[dev - 100][3]

    def rtlsdr_close(self, dev):
        self.closed.append(dev)
        return 0


def test_each_dongles_words_are_read_without_opening_any():
    lib = FakeLib()
    assert sdr.usb_words(lib=lib) == {"V40002": ("Realtek", "RTL2838UHIDIR"), "ADSB0002": ("Realtek", "RTL2832U"),
                                      "00000041": ("RTLSDRBlog", "Blog V4"), "X1": ("Noname", "Odd")}
    assert lib.opened == []


def test_the_tuner_is_named_as_librtlsdr_names_it_and_the_dongle_closed_again():
    lib = FakeLib()
    assert sdr.tuner(0, lib=lib) == "Rafael Micro R820T"
    assert sdr.tuner(2, lib=lib) == "Rafael Micro R828D"
    assert sdr.tuner(3, lib=lib) == "tuner type 9"                 # one this table does not know: as read
    assert len(lib.closed) == 3
    assert sdr.tuner(1, lib=FakeLib(held={1})) is None             # held by a service: not read
