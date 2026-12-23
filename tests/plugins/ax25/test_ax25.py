"""The AX.25 radio chain (plugins/ax25): the DRAWS TNC's config, axports, the
chain the reconciler runs with Winlink on a radio port, and Pat on that port."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

from oasis.common import db, devices, hardware, services
from oasis.common import rfcomm
from oasis.plugins.ax25 import btkiss, install, tnc
from oasis.plugins.winlink import config

HELPER = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "ax25" / "ax25-configure"


def helper():
    loader = importlib.machinery.SourceFileLoader("ax25_configure", str(HELPER))
    spec = importlib.util.spec_from_loader("ax25_configure", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def fake_gpio(root, chips):
    for name, (label, base, n) in chips.items():
        d = root / name
        d.mkdir(parents=True)
        (d / "label").write_text(label + "\n")
        (d / "base").write_text(f"{base}\n")
        (d / "ngpio").write_text(f"{n}\n")
    return str(root)


def test_the_header_bank_is_the_pis_pin_controller_never_an_expander(tmp_path):
    # .46 (Pi 5, 2026-10-07): pinctrl-rp1 at 569 among the brcmstb banks and an 8-line expander.
    g = fake_gpio(tmp_path, {"gpiochip512": ("gpio-brcmstb@107d517c00", 512, 15), "gpiochip569": ("pinctrl-rp1", 569, 54),
                             "gpiochip623": ("1-0050", 623, 8)})
    assert tnc.header_base(g) == 569
    assert tnc.header_base(fake_gpio(tmp_path / "x", {"gpiochip0": ("raspberrypi-exp-gpio", 0, 8)})) is None


def test_the_tnc_drives_both_draws_ports_each_on_its_line_and_kiss_port():
    conf = tnc.build("n0call", 569)
    assert "ADEVICE draws_shared_in plughw:draws,0" in conf and "ACHANNELS 2" in conf
    assert "CHANNEL 0\nMYCALL N0CALL\nMODEM 1200\nPTT GPIO 581" in conf          # left: BCM 12
    assert "CHANNEL 1\nMYCALL N0CALL\nMODEM 1200\nPTT GPIO 592" in conf          # right: BCM 23
    assert "KISSPORT 8001 0\nKISSPORT 8002 1" in conf and "MAXV22 0" in conf and "AGWPORT 0" in conf
    with pytest.raises(ValueError):
        tnc.build("N0CALL", None)                       # no bank found: nothing keyed, never a guess


def test_axports_keeps_every_other_line_and_refuses_no_callsign(tmp_path):
    h = helper()
    path = tmp_path / "axports"
    path.write_text("# mine\nwl2k\tN0CALL-1\t1200\t255\t7\tmy own port\n")
    chain = json.dumps({"ax25_port": "drw0"})
    assert h.main(["--chain", chain, "--station", json.dumps({"callsign": "n0call"})], path=str(path), run_dir=str(tmp_path / "run")) == 0
    text = path.read_text()
    assert "wl2k\tN0CALL-1" in text and "drw0\tN0CALL\t1200\t255\t2" in text
    h.main(["--chain", json.dumps({"ax25_port": "drw1"}), "--station", json.dumps({"callsign": "N0CALL"})], path=str(path), run_dir=str(tmp_path / "run"))
    text = path.read_text()
    assert "drw1\tN0CALL" in text and "drw0\tN0CALL" in text and text.count(h.BEGIN) == 1    # a line per port
    h.main(["--chain", chain, "--station", json.dumps({"callsign": "N0CALL-5"})], path=str(path), run_dir=str(tmp_path / "run"))
    text = path.read_text()
    assert text.count("drw0\t") == 1 and "drw0\tN0CALL-5" in text and "drw1\tN0CALL\t" in text
    assert h.main(["--chain", chain, "--station", "{}"], path=str(path), run_dir=str(tmp_path / "run")) == 2
    assert h.main(["--device", "x", "--brand-new", "1"], path=str(path), run_dir=str(tmp_path / "run")) == 0      # no chain: nothing to write


def test_the_chain_of_a_draws_port():
    assert hardware.chain("draws-audio", "right") == {
        "plugin": "ax25", "units": ["oasis-tnc-draws", "oasis-kissbridge@1", "oasis-kissattach@1"], "ax25_port": "drw1",
        # What the chain reads on the host, each with the unit that reads it (DIAG shows them).
        "files": {"~/.config/direwolf/oasis-draws.conf": "oasis-tnc-draws", "/etc/ax25/axports": "oasis-kissattach@1",
                  "/run/oasis-ax25/drw1.device": "oasis-kissattach@1"}}
    assert hardware.chain("rtl-sdr", "rx") is None


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    yield c
    c.close()


def test_winlink_on_a_draws_port_runs_the_chain_while_ax25_is_installed(conn):
    devices.seen(conn, "draws")                         # a board brings its parts
    did = "draws-audio"
    devices.assign(conn, did, "left", "winlink")
    rows = {r["id"]: r for r in services.picture(conn, {did: True}, {"winlink", "ax25"}, {})}
    assert rows["winlink"]["units"] == ["pat", "oasis-tnc-draws", "oasis-kissbridge@0", "oasis-kissattach@0"]
    assert rows["winlink"]["chain"]["ax25_port"] == "drw0"
    rows = {r["id"]: r for r in services.picture(conn, {did: True}, {"winlink"}, {})}
    assert rows["winlink"]["units"] == ["pat"] and rows["winlink"]["chain"] is None
    assert config.radio_port(conn) == "drw0"


def test_pat_dials_the_kernel_port_only_on_a_radio():
    cfg = config.build({"ax25": {"beacon": {"every": 0}}}, "N0CALL", "AA00aa", "", "drw1")
    assert cfg["ax25"] == {"beacon": {"every": 0}, "engine": "linux"} and cfg["ax25_linux"] == {"port": "drw1"}
    assert "ax25_linux" not in config.build({}, "N0CALL", "AA00aa", "")


def test_the_units_never_restart_by_themselves():
    for text in (install.tnc_unit("op", "/home/op", "/r"), install.bridge_unit(), install.attach_unit()):
        assert "Restart=" not in text and "[Install]" not in text
    assert "kissparms -c 1" in install.attach_unit() and "crc_force=1" in install.MODPROBE_TEXT


def test_the_bridge_never_leaves_a_link_to_a_dead_pty():
    # .46, 2026-10-07: restarted, kissattach found the old link and failed "tcgetattr".
    text = install.bridge_unit()
    assert text.count("rm -f /run/oasis-ax25/kiss-ch%i") == 2
    assert text.index("ExecStartPre=/bin/rm") < text.index("ExecStartPre=/bin/bash")
    assert "SuccessExitStatus=143" in text           # socat's SIGTERM: a stop never reads failed


def test_the_helper_records_which_radio_feeds_the_port(tmp_path):
    h = helper()
    run = tmp_path / "run"
    assert h.main(["--device", "btkiss-AA-BB", "--identity", "AA:BB:CC:DD:EE:FF", "--chain", json.dumps({"ax25_port": "btk"}),
                   "--station", json.dumps({"callsign": "N0CALL"})], path=str(tmp_path / "axports"), run_dir=str(run)) == 0
    assert btkiss.radio(str(run / "btk.device")) == "AA:BB:CC:DD:EE:FF"
    assert "btk\tN0CALL" in (tmp_path / "axports").read_text()


def test_winlink_on_a_bluetooth_tnc_runs_its_link_and_dials_btk(conn):
    did = devices.seen(conn, "bt-kiss", "AA:BB:CC:DD:EE:FF", "th-d75")
    devices.assign(conn, did, "kiss", "winlink")
    rows = {r["id"]: r for r in services.picture(conn, {did: True}, {"winlink", "ax25", "bluetooth"}, {})}
    assert rows["winlink"]["units"] == ["pat", "oasis-btkiss", "oasis-btkiss-attach"]
    assert config.radio_port(conn) == "btk"


SDP = """Service Name: Headset
Service Class ID List:
  "Headset" (0x1108)
Protocol Descriptor List:
  "RFCOMM" (0x0003)
    Channel: 1

Service Name: Serial Port
Service Class ID List:
  "Serial Port" (0x1101)
Protocol Descriptor List:
  "RFCOMM" (0x0003)
    Channel: 2
"""


def test_the_link_dials_the_serial_port_record_never_the_headset():
    assert rfcomm.serial_channel(SDP) == 2
    assert rfcomm.serial_channel(SDP.split("\n\n")[0]) is None and rfcomm.serial_channel("") is None


def test_the_link_carries_bytes_both_ways_and_ends_when_the_radio_closes(tmp_path):
    import os, socket, threading, tty
    radio, ours = socket.socketpair()
    master, slave = os.openpty()
    tty.setraw(slave)
    btkiss.publish(os.ttyname(slave), str(tmp_path / "kiss"))
    assert os.readlink(tmp_path / "kiss") == os.ttyname(slave)
    t = threading.Thread(target=btkiss.pump, args=(ours, master), daemon=True)
    t.start()
    radio.sendall(b"\xc0\x00hello\xc0")
    assert os.read(slave, 64) == b"\xc0\x00hello\xc0"
    os.write(slave, b"\xc0\x00back\xc0")
    assert radio.recv(64) == b"\xc0\x00back\xc0"
    radio.close()
    t.join(2)
    assert not t.is_alive()
    ours.close()
    os.close(master)
    os.close(slave)


def test_the_bluetooth_units_never_restart_and_attach_follows_the_link():
    link, attach = install.btkiss_unit("op", "/home/op", "/r"), install.btattach_unit()
    assert "User=op" in link and "oasis.plugins.ax25.btkiss" in link and "RuntimeDirectory=oasis-btkiss" in link
    assert "BindsTo=oasis-btkiss.service" in attach and "kissattach /run/oasis-btkiss/kiss btk" in attach
    assert "kissparms -c 1 -p btk" in attach
    for text in (link, attach):
        assert "Restart=" not in text and "[Install]" not in text


def test_a_port_carries_the_callsign_it_is_given_over_the_stations(tmp_path):
    h = helper()
    axports = tmp_path / "axports"
    args = ["--port", "drw0", "--chain", json.dumps({"ax25_port": "drw0"}),
            "--station", json.dumps({"callsign": "N0CALL"})]
    assert h.main(args + ["--callsign", "N0CALL-10"], path=str(axports), run_dir=str(tmp_path / "run")) == 0
    assert "drw0\tN0CALL-10\t" in axports.read_text()
    assert h.main(args + ["--callsign", "N0/CALL"], path=str(axports), run_dir=str(tmp_path / "run")) == 2
    assert h.main(args, path=str(axports), run_dir=str(tmp_path / "run")) == 0
    assert "drw0\tN0CALL\t" in axports.read_text()                   # no override: the station's again


def test_axports_keeps_only_the_ports_in_use(tmp_path):
    # .46, 2026-10-08: btk and drw1 both carried the station's callsign; libax25 skipped
    # one ("axconfig: duplicate callsign N0CALL in line 14 of axports file").
    h = helper()
    axports = tmp_path / "axports"
    st = json.dumps({"callsign": "N0CALL"})
    for port in ("btk", "drw1"):
        h.main(["--port", port, "--chain", json.dumps({"ax25_port": port}), "--station", st],
               path=str(axports), run_dir=str(tmp_path / "run"))
    assert "btk\t" in axports.read_text() and "drw1\t" in axports.read_text()     # no --ports: every line kept
    assert h.main(["--port", "drw0", "--chain", json.dumps({"ax25_port": "drw0"}), "--station", st,
                   "--callsign", "N0CALL-10", "--ports", "drw0,drw1"], path=str(axports), run_dir=str(tmp_path / "run")) == 0
    block = axports.read_text().split("# BEGIN OASIS ax25")[1]
    assert "drw0\tN0CALL-10" in block and "drw1\tN0CALL\t" in block and "btk\t" not in block


def test_every_kiss_port_the_catalogue_can_give_is_closed_to_the_lan_and_open_on_lo():
    from oasis.plugins.ax25 import guard
    ports = guard.kiss_ports()
    assert ports == [8001, 8002, 8011, *range(8021, 8029)]     # DRAWS both channels, DRA-Pi, a CAT radio per slot
    rules = guard.ruleset(ports)
    assert rules.index('iifname "lo" accept') < rules.index("reject")
    assert "tcp dport { 8001, 8002, 8011, 8021, " in rules and "policy accept" in rules
    assert rules.count(f"table inet {guard.TABLE}") == 3              # declared, deleted, built: applies twice cleanly
    unit = guard.unit_text()
    assert "Restart=" not in unit and f"nft -f {guard.NFT}" in unit and "RemainAfterExit=yes" in unit


def test_every_direwolf_starts_only_behind_the_guard():
    from oasis.plugins.ax25 import guard, install
    from oasis.plugins.cat import install as cat_install
    for text in (install.tnc_unit("oasis", "/home/oasis", "/r"), install.tnc_unit("oasis", "/home/oasis", "/r", "dra-pi"),
                 cat_install.tnc_unit("oasis", "/home/oasis", "/r")):
        assert f"Requires={guard.UNIT}" in text and guard.UNIT in text.split("After=")[1].split("\n")[0]
