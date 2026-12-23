"""DIAG's HOST: the machine read from a fake /proc, /sys and /dev, as the operator."""
import json

from oasis.common import host

KINDS = {"rtl-sdr": {"identity": "usb.serial", "detect": {"usb": [["0bda", "2838"]]}},
         "gps-usb": {"identity": "usb.port", "detect": {"usb": [["1546", "01a7"]]}},
         "digirig": {"identity": "usb.serial", "detect": {"usb_tree": {"hub": ["0424", "2412"], "children": {}}}},
         "draws": {"identity": "fixed", "detect": {"alsa": {"ids": ["draws", "udrc"]}}},
         "dra-pi": {"identity": "fixed", "detect": {"alsa": {"contains": "audioinjector"}}}}


def _put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _usb(root, name, vid, pid, *, product="", serial=None, speed="480", ma="500mA", cls="00", attrs="80"):
    d = root / "bus/usb/devices" / name
    for k, v in {"idVendor": vid, "idProduct": pid, "product": product, "speed": speed, "bMaxPower": ma,
                 "bDeviceClass": cls, "bmAttributes": attrs}.items():
        _put(d / k, v + "\n")
    if serial is not None:
        _put(d / "serial", serial + "\n")


def test_a_pi_5_board_and_its_processor(tmp_path):
    _put(tmp_path / "dt/model", "Raspberry Pi 5 Model B Rev 1.1\0")
    _put(tmp_path / "proc/cpuinfo", "processor\t: 0\nCPU part\t: 0xd0b\n\nRevision\t: d04171\nSerial\t\t: 71ff4c7cf1f976b9\n")
    for n in range(4):
        f = tmp_path / f"sys/devices/system/cpu/cpu{n}/cpufreq"
        _put(f / "scaling_cur_freq", "1500000")
        _put(f / "cpuinfo_min_freq", "1500000")
        _put(f / "cpuinfo_max_freq", "2400000")
        _put(f / "scaling_governor", "ondemand")
    b = host.board(tmp_path / "proc", tmp_path / "dt", tmp_path / "sys")
    assert b == {"model": "Raspberry Pi 5 Model B Rev 1.1", "pi": True, "revision": "d04171", "serial": "71ff4c7cf1f976b9"}
    c = host.cpu(tmp_path / "proc", tmp_path / "sys")
    assert c["model"] == "Cortex-A76" and len(c["cores"]) == 4 and c["cores"][0]["mhz"] == 1500
    assert (c["min"], c["max"], c["governor"]) == (1500, 2400, "ondemand")


def test_a_pc_is_named_by_its_dmi_and_its_model_name(tmp_path):
    _put(tmp_path / "proc/cpuinfo", "model name\t: Intel(R) Core(TM) i5\n")
    _put(tmp_path / "sys/class/dmi/id/sys_vendor", "Intel Corporation\n")
    _put(tmp_path / "sys/class/dmi/id/product_name", "NUC8i5BEH\n")
    _put(tmp_path / "sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", "3800000")
    b = host.board(tmp_path / "proc", tmp_path / "dt", tmp_path / "sys")
    assert b["model"] == "Intel Corporation NUC8i5BEH" and b["pi"] is False
    assert host.cpu(tmp_path / "proc", tmp_path / "sys")["model"] == "Intel(R) Core(TM) i5"


def test_memory_and_its_swap_on_zram(tmp_path):
    _put(tmp_path / "meminfo", "MemTotal: 8000 kB\nMemAvailable: 6000 kB\nSwapTotal: 2000 kB\nSwapFree: 2000 kB\n")
    _put(tmp_path / "swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 2000 0 100\n")
    m = host.memory(tmp_path)
    assert m == {"ram": 8192000, "available": 6144000, "swap": 2048000, "swap_free": 2048000, "swap_kind": "zram"}


def test_the_usb_tree_names_oasis_s_devices_and_counts_what_the_pi_feeds(tmp_path):
    _usb(tmp_path, "1-1", "0484", "5750", product="MPI7003", serial="MPIഅЉ", speed="12", ma="64mA")
    _usb(tmp_path, "1-2", "0bda", "2838", product="RTL2838UHIDIR", serial="00000042")
    _usb(tmp_path, "3-1", "2109", "3431", product="USB2.0 Hub", ma="100mA", cls="09", attrs="e0")   # its own supply
    _usb(tmp_path, "3-1.2", "1546", "01a7", product="u-blox 7", ma="100mA")
    _usb(tmp_path, "4-1", "0424", "2412", ma="2mA", cls="09")                                        # a Digirig's hub
    _usb(tmp_path, "4-1.1", "0d8c", "013c", ma="100mA")
    for bus, ver, speed in (("usb1", "2.00", "480"), ("usb2", "3.00", "5000"), ("usb3", "2.00", "480"), ("usb4", "2.00", "480")):
        _put(tmp_path / "bus/usb/devices" / bus / "version", f" {ver}\n")
        _put(tmp_path / "bus/usb/devices" / bus / "speed", speed)
    _put(tmp_path / "bus/usb/devices/1-1:1.0/x", "an interface, never a device")
    u = host.usb(tmp_path, KINDS)
    assert [(b["bus"], b["usb"], len(b["devices"])) for b in u["buses"]] == [(1, "2", 2), (2, "3", 0), (3, "2", 2), (4, "2", 2)]
    dev = {d["port"]: d for b in u["buses"] for d in b["devices"]}
    assert dev["1-1"]["serial"] is None                                       # noise is no serial
    assert (dev["1-2"]["kind"], dev["1-2"]["identity"]) == ("rtl-sdr", "00000042")
    assert (dev["3-1.2"]["kind"], dev["3-1.2"]["identity"], dev["3-1.2"]["from_pi"]) == ("gps-usb", "3-1.2", False)
    assert dev["4-1"]["kind"] == "digirig" and dev["4-1.1"]["part_of"] == "digirig" and dev["4-1.1"]["from_pi"]
    assert u["declared_ma"] == 64 + 500 + 100 + 2 + 100                      # the hub with a supply counts, not what it feeds


def test_the_pi_s_usb_budget():
    assert host.usb_budget("Raspberry Pi 5 Model B Rev 1.1", "1") == 1600
    assert host.usb_budget("Raspberry Pi 5 Model B Rev 1.1", "0") == 600
    assert host.usb_budget("Raspberry Pi 4 Model B Rev 1.4") == 1200
    assert host.usb_budget("Intel Corporation NUC8i5BEH") is None


def test_sound_cards_and_the_boot_config(tmp_path):
    _put(tmp_path / "asound/cards", " 0 [vc4hdmi0       ]: vc4-hdmi - vc4-hdmi-0\n                      vc4-hdmi-0\n"
         " 1 [audioinjectorpi]: audioinjector-p - audioinjector-pi-soundcard\n                      audioinjector-pi-soundcard\n")
    cards = host.sound(tmp_path, KINDS)
    assert [(c["index"], c["id"], c["kind"]) for c in cards] == [(0, "vc4hdmi0", None), (1, "audioinjectorpi", "dra-pi")]
    _put(tmp_path / "config.txt", "dtparam=audio=on\n[all]\ndtoverlay=\ndtoverlay=draws\ndtparam=fan_temp0=35000\n# dtoverlay=x\n")
    assert host.boot_config([tmp_path / "missing.txt", tmp_path / "config.txt"]) == {
        "path": tmp_path / "config.txt", "overlays": ["draws"], "params": ["audio=on", "fan_temp0=35000"]}
    assert host.boot_config([tmp_path / "missing.txt"]) is None


def test_the_header_buses(tmp_path):
    for n in ("i2c-1", "spidev0.0", "ttyAMA10", "ttySC0", "ttyUSB0", "null"):
        _put(tmp_path / "dev" / n, "")
    (tmp_path / "sys/class/bluetooth/hci0").mkdir(parents=True)
    assert host.header(tmp_path / "dev", tmp_path / "sys") == {"i2c": ["i2c-1"], "spi": ["spidev0.0"],
                                                               "uart": ["ttyAMA10", "ttySC0"], "bluetooth": ["hci0"]}


def test_lsblk_s_disks_without_ram_or_loops(tmp_path):
    _put(tmp_path / "block/mmcblk0/device/type", "SD\n")
    doc = {"blockdevices": [
        {"name": "loop0", "size": 1, "type": "loop"},
        {"name": "zram0", "size": 2, "type": "disk"},
        {"name": "mmcblk0", "size": 31267487744, "type": "disk", "tran": None, "model": None, "rm": False, "children": [
            {"name": "mmcblk0p1", "size": 536870912, "type": "part", "fstype": "vfat", "mountpoint": "/boot/firmware"},
            {"name": "mmcblk0p2", "size": 30722228224, "type": "part", "fstype": "ext4", "mountpoint": "/"}]},
        {"name": "sda", "size": 64000000000, "type": "disk", "tran": "usb", "model": "Flash  ", "rm": True}]}
    disks = host.parse_lsblk(json.dumps(doc), tmp_path)
    assert [(d["name"], d["kind"], d["removable"], len(d["parts"])) for d in disks] == [("mmcblk0", "sd", False, 2), ("sda", "usb", True, 0)]
    assert disks[1]["model"] == "Flash" and host.parse_lsblk("not json") is None


def test_the_network_s_hardware_only(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "_run", lambda args, timeout=3: json.dumps(
        [{"ifname": "wlan0", "addr_info": [{"family": "inet", "local": "192.0.2.46"}, {"family": "inet6", "local": "fe80::1"}]}]))
    for name, state, speed in (("eth0", "down", "-1"), ("wlan0", "up", "")):
        n = tmp_path / "class/net" / name
        _put(n / "address", "88:a2:9e:28:86:9b")
        _put(n / "operstate", state)
        _put(n / "speed", speed)
        (n / "device").mkdir()
    (tmp_path / "class/net/wlan0/wireless").mkdir()
    _put(tmp_path / "class/net/lo/operstate", "unknown")                     # no device: not hardware
    nets = host.network(tmp_path)
    assert [(n["name"], n["up"], n["wireless"], n["mbps"], n["ipv4"]) for n in nets] == [
        ("eth0", False, False, None, []), ("wlan0", True, True, None, ["192.0.2.46"])]


def test_what_vcgencmd_says():
    assert host.parse_firmware("2026/05/26 16:01:25 \nCopyright") == "2026-05-26"
    assert host.parse_firmware("Sep  7 2026 10:23:43 \n") == "2026-09-07"
    assert host.parse_firmware("") is None
    assert host.parse_volts("volt=0.8566V") == 0.8566
    assert host.parse_volts("     EXT5V_V volt(24)=4.99016000V") == 4.99016
    assert host.parse_volts('error=1 error_msg="Command not registered"') is None


def test_a_part_that_fails_is_none_and_the_rest_is_read(monkeypatch):
    def boom(*a):
        raise RuntimeError("unreadable")
    monkeypatch.setattr(host, "disks", boom)
    d = host.read()
    assert d["disks"] is None and d["board"] is not None and "at" in d
