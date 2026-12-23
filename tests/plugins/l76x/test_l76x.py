"""The L76X GPS HAT (plugins/l76x): its config.txt block, the serial console
taken off its port and put back, its presence as gpsd sees it, and the clock
script that takes it as the time source."""
import json

from oasis.common import features
from oasis.plugins.gps import install as gps
from oasis.plugins.l76x import detect, install, settings


def test_the_block_is_ours_and_carries_pps_only_when_wired():
    text = "[all]\ndtparam=audio=on\n"
    out, changed = install.add_block(text, pps=False)
    assert changed and install.UART in out and install.PPS not in out
    assert install.add_block(out, pps=False) == (out, False)                  # once
    with_pps, changed = install.add_block(out, pps=True)
    assert changed and with_pps.count(install.BEGIN) == 1 and install.PPS in with_pps
    back, changed = install.remove_block(with_pps)
    assert changed and back.strip() == text.strip()


def test_the_console_comes_off_the_port_and_goes_back():
    cmdline = "console=serial0,115200 console=tty1 root=PARTUUID=abc rootwait\n"
    text, taken = install.strip_console(cmdline)
    assert taken == ["console=serial0,115200"] and "serial0" not in text and "console=tty1" in text
    assert install.restore_console(text, taken).split() == cmdline.split()
    assert install.strip_console("console=tty1 root=x\n")[1] == []


def test_udev_hands_the_header_uart_to_gpsd_and_names_its_pps():
    assert 'SYMLINK=="serial0"' in install.UDEV_TEXT and "gpsdctl@%k.service" in install.UDEV_TEXT
    assert f'SYMLINK+="{install.LINK}"' in install.UDEV_TEXT and install.PPS_LINK in install.UDEV_TEXT


def test_present_only_when_gpsd_has_recognised_a_receiver_on_its_uart():
    seen = detect.Seen(node_fn=lambda: "/dev/ttyS0")
    assert seen.answer() is None                                               # gpsd not heard: unknown
    seen.feed({"class": "DEVICES", "devices": [{"path": "/dev/ttyS0"}]})
    assert seen.answer() is False                                              # the port, no NMEA yet
    seen.feed({"class": "DEVICE", "path": "/dev/ttyS0", "activated": "2026-10-09T12:00:00Z", "driver": "NMEA0183"})
    assert seen.answer() is True
    seen.feed({"class": "DEVICE", "path": "/dev/ttyS0", "activated": 0})
    assert seen.answer() is False
    assert detect.Seen(node_fn=lambda: None).answer() is None                  # no UART yet: still unknown until gpsd


def test_the_watcher_reports_a_sighting_and_wakes_the_detector():
    w = detect.Watcher({"gps-l76x": {"detect": {"gpsd": {"link": "/dev/oasis-l76x"}}}})
    w.seen.node_fn = lambda: "/dev/ttyS0"
    assert w.wanted() and w.unknown_kinds() == {"gps-l76x"}
    w.feed_line(json.dumps({"class": "DEVICES", "devices": [{"path": "/dev/ttyS0", "driver": "NMEA0183"}]}))
    assert w.sightings() == [("gps-l76x", None, {"tty": "/dev/ttyS0"})] and w.unknown_kinds() == set()
    w.drain()


def test_the_clock_takes_the_l76x_when_there_is_no_draws():
    script = gps.SCRIPT_TEXT
    assert script.index("/dev/ttySC0 ]") < script.index('"$L76X" = "ttyS0"')     # the DRAWS's first
    assert "chrony.clk.ttyS0.sock refid GPS3" in script and "lock GPS3 refid PPS" in script
    assert f"readlink -f {gps.L76X_LINK}" in script


def test_the_setting_is_a_bool_and_install_reads_it(tmp_path, monkeypatch):
    from oasis.common import db
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.record_installed(conn, "gps", "2.0.0")                                  # what it needs
    conn.close()
    assert settings.load() == {"pps": False}
    assert settings.save(True) == {"pps": True}
    lines = []
    steps = features.install_job({"feature": "l76x", "dry_run": True, "user": "op"}, lines.append)
    assert all(s.get("ok", True) for s in steps), steps
    assert any("PPS on GPIO 4" in s["name"] for s in steps)


def test_it_conflicts_with_the_draws_both_ways():
    from oasis.common import graph
    assert "draws" in graph.conflicts("l76x") and "l76x" in graph.conflicts("draws")


def test_a_refclock_left_in_chrony_conf_on_our_socket_is_named(tmp_path):
    conf = tmp_path / "chrony.conf"
    conf.write_text("confdir /etc/chrony/conf.d\n# OASIS GPS refclock (added by common/gpsd_chrony.py)\n"
                    "refclock SOCK /run/chrony.clk.ttyS0.sock refid GPS precision 1e-1\nrefclock PHC /dev/ptp0\n")
    assert gps.foreign_refclocks(conf) == ["refclock SOCK /run/chrony.clk.ttyS0.sock refid GPS precision 1e-1"]
    assert gps.foreign_refclocks(tmp_path / "none") == []
