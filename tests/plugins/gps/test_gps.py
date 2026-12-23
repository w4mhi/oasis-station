import os
"""The gps plugin: gpsd's reports gated into a reading, chrony's answer read as
a time source, the history held before it is logged, and the files the
installer writes."""
import pytest

from oasis.common import features
from oasis.plugins.gps import install, reader

TPV3 = {"class": "TPV", "device": "/dev/ttyACM0", "mode": 3, "lat": 41.7131, "lon": -72.7234, "altMSL": 61.2}
TPV1 = {"class": "TPV", "device": "/dev/ttyACM0", "mode": 1, "lat": 41.7131, "lon": -72.7234}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_hdop_zero_is_no_value_and_a_dead_fix_has_no_position():
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "SKY", "hdop": 0.0})
    f.feed(TPV1)                                   # gpsd still sends the last lat/lon
    r = f.reading()
    assert r["fix"] == "none" and r["lat"] is None and r["lon"] is None and r["hdop"] is None
    f.feed(TPV3)
    assert f.reading()["hdop"] is None             # 0.0 is gpsd's no-value
    f.feed({"class": "SKY", "hdop": 1.3})
    r = f.reading()
    assert (r["fix"], r["lat"], r["hdop"], r["alt_m"]) == ("3d", 41.7131, 1.3, 61.2)
    f.feed(dict(TPV3, mode=2))
    assert f.reading()["alt_m"] is None            # 2D: no altitude


def test_satellite_counts_carry_their_age_and_expire():
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "SKY", "uSat": 7, "nSat": 12})
    f.feed({"class": "SKY", "hdop": 1.1})          # most SKY reports carry no counts
    c.now += 30
    f.feed(TPV3)
    r = f.reading()
    assert (r["sats_used"], r["sats_seen"], r["sats_age_s"]) == (7, 12, 30)
    c.now += reader.SKY_KEEP_S
    f.feed(TPV3)
    assert f.reading()["sats_used"] is None
    f.feed({"class": "SKY", "satellites": [{"used": True}, {"used": False}, {"used": True}]})
    assert f.reading()["sats_used"] == 2 and f.reading()["sats_seen"] == 3


def test_a_silent_gpsd_is_no_known_mode():
    c = Clock()
    f = reader.Fix(c)
    f.feed(TPV3)
    c.now += reader.TPV_KEEP_S
    assert f.reading()["fix"] is None and f.reading()["lat"] is None


def test_what_keeps_the_clock():
    def run(answers):
        return lambda argv: answers.get(argv[-1])         # "sources" or "tracking"
    gps = "#,*,GPS0,0,4,377,10,-0.012,-0.012,0.250\n^,-,192.0.2.1,2,6,377,40,0.001,0.001,0.010\n"
    ntp = "#,?,GPS0,0,4,0,-,0,0,0\n^,*,192.0.2.1,2,6,377,40,0.001,0.001,0.010\n"
    none = "#,?,GPS0,0,4,0,-,0,0,0\n"
    synced = "47505330,GPS0,1,1759356000.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,Normal\n"
    never = "00000000,,0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,Not synchronised\n"
    assert reader.time_source(run({"sources": gps})) == "gps"
    assert reader.time_source(run({"sources": ntp})) == "ntp"
    assert reader.time_source(run({"sources": none, "tracking": synced})) == "holdover"
    assert reader.time_source(run({"sources": none, "tracking": never})) == "none"
    assert reader.time_source(lambda argv: None) is None        # chrony could not be asked


def test_a_change_is_logged_once_it_has_held():
    c = Clock()
    sent = []
    r = reader.Reader({}, lambda topic, data, level=None: sent.append((topic, data, level)),
                      run=lambda argv: None, clock=c, start=False)
    r.gpsd = True
    r.fix.feed(TPV1)
    r.tick()
    c.now += 1
    r.fix.feed(TPV3)
    r.tick()                                       # 3D seen, not held yet
    c.now += reader.HOLD_S
    r.fix.feed(TPV3)
    r.tick()
    logged = [(d["value"], d["syslog"], level) for t, d, level in sent if t == "gps.fix_changed"]
    assert logged == [("3d", "gps.syslog.fix_3d", "info")]     # the brief NO FIX never held
    c.now += 1
    r.fix.feed(TPV1)
    r.tick()
    c.now += reader.HOLD_S
    r.fix.feed(TPV1)
    r.tick()
    assert [d["value"] for t, d, _ in sent if t == "gps.fix_changed"][-1] == "none"
    assert [lv for t, _, lv in sent if t == "gps.fix_changed"][-1] == "warning"
    assert any(t == "gps.fix" for t, _, _ in sent)


def test_the_chrony_lines():
    text = install.chrony_text()
    assert "refclock SOCK /run/chrony.clk.ttyACM0.sock refid GPS0 precision 1e-1 offset 0.0 delay 0.5" in text
    assert "refclock SOCK /run/chrony.clk.ttyACM1.sock refid GPS1" in text
    assert "maxchange 3600 1 -1" in text and "SHM" not in text
    assert 'USBAUTO="true"' in install.GPSD_TEXT and 'GPSD_OPTIONS="-n"' in install.GPSD_TEXT
    assert "After=chrony.service" in install.DROPIN_TEXT


OLD_OASIS = """# Serve time even if not synchronized to a time source.
#local stratum 10
# OASIS GPS refclock (added by common/gpsd_chrony.py)
refclock SOCK /run/chrony.clk.ttyS0.sock refid GPS precision 1e-1 offset 0.0 delay 0.5
confdir /etc/chrony/conf.d
"""


def test_old_oasis_refclock_is_removed_with_its_marker_and_nothing_else():
    # .31, 2026-10-24: old oasis's line stopped the GPS install; an operator would not know to remove it.
    text, removed = install.without_old_oasis(OLD_OASIS)
    assert removed == ["# OASIS GPS refclock (added by common/gpsd_chrony.py)",
                       "refclock SOCK /run/chrony.clk.ttyS0.sock refid GPS precision 1e-1 offset 0.0 delay 0.5"]
    assert "refclock" not in text and "#local stratum 10" in text and "confdir /etc/chrony/conf.d" in text


def test_an_unmarked_refclock_is_left_for_the_operator():
    mine = "refclock SOCK /run/chrony.clk.ttyS0.sock refid GPS\n"
    assert install.without_old_oasis(mine) == (mine, [])
    other = "# OASIS GPS refclock (added by common/gpsd_chrony.py)\nrefclock PPS /dev/pps0 refid PPS\n"
    assert install.without_old_oasis(other) == (other, [])      # the marker, but not on our socket


def test_install_restarts_chrony_before_gpsd(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.manifest = features.manifest(install.__name__.split(".")[2])
    monkeypatch.setattr(ctx, "apt_install", lambda *p: lines.append("apt " + " ".join(p or ctx.manifest["apt"])))
    install.install(ctx)
    restarts = [ln for ln in lines if ln.startswith("$ systemctl restart")]
    assert restarts == ["$ systemctl restart chrony", "$ systemctl restart gpsd.socket gpsd"]
    assert "apt gpsd chrony" in lines
    # fake-hwclock does nothing on Debian 13 (its package masks its unit): the
    # floor is systemd's own file, refreshed only while chrony is synchronised.
    assert "$ systemctl enable --now oasis-clock-floor.timer" in lines
    assert all(s["ok"] for s in ctx.steps)


def test_the_reader_refuses_calls():
    r = reader.Reader({}, lambda *a, **k: None, run=lambda argv: None, start=False)
    with pytest.raises(Exception):
        r.handle("gps.anything", {}, "web")


def test_the_clock_floor_never_follows_a_wrong_clock():
    assert 'grep -q ",Normal"; then mkdir -p /var/lib/systemd/timesync && touch /var/lib/systemd/timesync/clock;' \
        in install.FLOOR_SERVICE
    assert "; else echo" in install.FLOOR_SERVICE      # not synchronised is a skip, never a failure
    exec_line = next(ln for ln in install.FLOOR_SERVICE.splitlines() if ln.startswith("ExecStart="))
    assert "$" not in exec_line and "%" not in exec_line       # systemd would expand them
    assert "OnUnitActiveSec=1h" in install.FLOOR_TIMER
    assert 'OPTIONS=""' in install.GPSD_TEXT


def test_the_counts_age_alone_does_not_send_a_reading():
    c = Clock()
    sent = []
    r = reader.Reader({}, lambda topic, data, level=None: sent.append(topic),
                      run=lambda argv: None, clock=c, start=False)
    r.gpsd = True
    r.fix.feed({"class": "SKY", "uSat": 0, "nSat": 1})
    r.fix.feed(TPV1)
    r.tick()
    for _ in range(5):
        c.now += 1
        r.fix.feed(TPV1)
        r.tick()                                   # only sats_age_s moves
    assert sent.count("gps.fix") == 1
    c.now += reader.HEARTBEAT_S
    r.tick()
    assert sent.count("gps.fix") == 2              # the heartbeat still goes


def test_two_receivers_are_never_mixed_and_the_better_fix_is_shown():
    # The field swap: the DRAWS GPS searching (its antenna failed), a USB GPS
    # plugged in beside it with a 3D fix. chrony uses the USB one; so does the card.
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "DEVICES", "devices": [{"path": "/dev/ttyACM0"}, {"path": "/dev/ttySC0"}]})
    f.feed({"class": "TPV", "device": "/dev/ttySC0", "mode": 1})   # the DRAWS GPS: searching
    f.feed({"class": "SKY", "device": "/dev/ttySC0", "satellites": []})
    f.feed(TPV3)                                                   # the USB u-blox: 3D
    f.feed({"class": "SKY", "device": "/dev/ttyACM0", "hdop": 0.9, "uSat": 9, "nSat": 14})
    r = f.reading()
    assert r["device"] == "/dev/ttyACM0" and r["fix"] == "3d" and r["receivers"] == 2
    assert (r["sats_used"], r["sats_seen"], r["hears_nothing"]) == (9, 14, False)   # nothing of the DRAWS one's
    f.feed({"class": "TPV", "device": "/dev/ttySC0", "mode": 3, "lat": 1.0, "lon": 2.0})
    r = f.reading()
    assert r["device"] == "/dev/ttySC0" and r["lat"] == 1.0          # a tie: the DRAWS board's
    assert (r["sats_used"], r["hdop"]) == (0, None)                 # its own empty list, not the USB one's 9
    f.feed({"class": "DEVICES", "devices": [{"path": "/dev/ttyACM0"}]})       # DRAWS gone
    assert f.reading()["device"] == "/dev/ttyACM0" and f.reading()["fix"] == "3d"


def test_with_no_fix_anywhere_the_draws_receiver_is_shown():
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "DEVICES", "devices": [{"path": "/dev/ttyACM0"}, {"path": "/dev/ttySC0"}]})
    f.feed({"class": "TPV", "device": "/dev/ttyACM0", "mode": 1})
    f.feed({"class": "TPV", "device": "/dev/ttySC0", "mode": 1})
    assert f.reading()["device"] == "/dev/ttySC0"


def test_on_a_tie_the_order_is_draws_l76x_usb_then_the_radio():
    radio, usb, l76x, draws = "/dev/oasis-cat-gps", "/dev/ttyACM0", "/dev/ttyAMA0", "/dev/ttySC0"
    c = Clock()
    f = reader.Fix(c)
    paths = [radio, usb, l76x, draws]
    f.feed({"class": "DEVICES", "devices": [{"path": p} for p in paths]})
    for p in paths:
        f.feed({"class": "TPV", "device": p, "mode": 3, "lat": 1.0, "lon": 2.0})
    for expected in paths[::-1]:
        assert f.reading()["device"] == expected
        f.feed({"class": "DEVICE", "path": expected, "activated": 0})


def test_the_radio_is_shown_when_it_has_the_only_fix():
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "DEVICES", "devices": [{"path": "/dev/ttySC0"}, {"path": "/dev/oasis-cat-gps"}]})
    f.feed({"class": "TPV", "device": "/dev/ttySC0", "mode": 1})
    f.feed({"class": "TPV", "device": "/dev/oasis-cat-gps", "mode": 2, "lat": 1.0, "lon": 2.0})
    r = f.reading()
    assert r["device"] == "/dev/oasis-cat-gps" and r["fix"] == "2d"
    assert r["each"] == {"/dev/ttySC0": "none", "/dev/oasis-cat-gps": "2d"}


def test_each_receiver_sending_nothing_reads_none():
    # A radio whose GPS is off: gpsd holds the port, no TPV comes.
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "DEVICES", "devices": [{"path": "/dev/oasis-cat-gps"}]})
    assert f.reading()["each"] == {"/dev/oasis-cat-gps": None}
    f.feed({"class": "TPV", "device": "/dev/oasis-cat-gps", "mode": 1})
    assert f.reading()["each"] == {"/dev/oasis-cat-gps": "none"}
    c.now += reader.TPV_KEEP_S
    assert f.reading()["each"] == {"/dev/oasis-cat-gps": None}


def test_a_clock_change_must_hold_longer_than_a_boot_takes_to_sync():
    c = Clock()
    sent = []
    source = {"value": "#,?,GPS0,0,4,0,-,0,0,0\n"}
    never = "00000000,,0,0,0,0,0,0,0,0,0,0,0,0,Not synchronised\n"
    synced_ntp = "^,*,192.0.2.1,2,6,377,40,0.001,0.001,0.010\n"

    def run(argv):
        return source["value"] if argv[-1] == "sources" else never
    r = reader.Reader({}, lambda topic, data, level=None: sent.append((topic, data)), run=run, clock=c, start=False)
    r.gpsd = True
    for _ in range(4):                       # 40 s after boot: still "none"
        c.now += reader.CLOCK_EVERY_S / 3
        r.source_at = None
        r.tick()
    source["value"] = synced_ntp             # chrony synchronised
    for _ in range(12):
        c.now += reader.CLOCK_EVERY_S / 3
        r.source_at = None
        r.tick()
    clock = [d["value"] for t, d in sent if t == "gps.clock_changed"]
    assert clock == ["ntp"]                  # the boot-time "none" never reached SYSLOG


def test_a_receiver_that_goes_is_no_longer_counted():
    c = Clock()
    f = reader.Fix(c)
    f.feed({"class": "DEVICES", "devices": [{"path": "/dev/ttyACM0"}, {"path": "/dev/ttySC0"}]})
    f.feed(TPV3)
    f.feed({"class": "DEVICE", "path": "/dev/ttyACM0", "activated": 0})          # unplugged
    r = f.reading()
    assert r["receivers"] == 1 and r["device"] == "/dev/ttySC0"
    f.feed({"class": "DEVICE", "path": "/dev/ttySC0"})                          # closed, no activated
    assert f.reading()["device"] is None and f.reading()["receivers"] == 0
    f.feed({"class": "DEVICE", "path": "/dev/ttyACM0", "activated": "2026-10-01T22:50:00.000Z"})
    assert f.reading()["device"] == "/dev/ttyACM0"


def test_a_receiver_that_hears_nothing_is_told_from_one_acquiring():
    c = Clock()
    f = reader.Fix(c)
    bare = {"class": "SKY", "device": "/dev/ttySC0", "hdop": 0.0}
    tpv = {"class": "TPV", "device": "/dev/ttySC0", "mode": 1}
    f.feed(bare)
    f.feed(tpv)
    assert f.reading()["hears_nothing"] is False          # a minute first: a GSV may be on its way
    for _ in range(reader.SKY_KEEP_S):
        c.now += 1
        f.feed(bare)
        f.feed(tpv)
    r = f.reading()
    assert r["hears_nothing"] is True and r["sats_seen"] is None    # the DRAWS SkyTraq: no GSV at all
    f.feed({"class": "SKY", "device": "/dev/ttySC0", "satellites": [{"used": False}]})
    assert f.reading()["hears_nothing"] is False          # one satellite heard: acquiring
    f.feed({"class": "SKY", "device": "/dev/ttySC0", "satellites": []})
    assert f.reading()["hears_nothing"] is True           # a receiver that says none in view
    f.feed(dict(tpv, mode=3))
    assert f.reading()["hears_nothing"] is False          # a fix hears, whatever SKY said
    c.now += reader.TPV_KEEP_S
    f.feed(dict(tpv, mode=1))
    assert f.reading()["hears_nothing"] is True
    c.now += reader.SKY_KEEP_S + 1                        # SKY stopped, the empty list aged out:
    f.feed(dict(tpv, mode=1))                             # no evidence either way
    assert f.reading()["hears_nothing"] is False


def _run_script(tmp_path, draws, pps):
    """The pre-start script, run by sh, with its devices and files under tmp_path."""
    import subprocess
    dev, conf = tmp_path / "dev", tmp_path / "conf.d"
    dev.mkdir()
    conf.mkdir()
    for name, there in (("ttySC0", draws), ("oasis-draws-pps", pps)):
        if there:
            (dev / name).touch()
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    text = (install.SCRIPT_TEXT.replace("/dev/", f"{dev}/").replace("/etc/chrony/conf.d/", f"{conf}/")
            .replace(f"{install.GPSD_TMP}/", f"{tmp}/"))
    subprocess.run(["sh", "-c", text], check=True)
    gps = (conf / "oasis-gps.conf").read_text()
    pps_file = conf / "oasis-gps-pps.conf"
    return gps, pps_file.read_text() if pps_file.exists() else None


def test_a_draws_station_gives_chrony_the_board_alone_and_its_pps(tmp_path):
    gps, pps = _run_script(tmp_path, draws=True, pps=True)
    assert "refid GPS2" in gps and "ttyACM" not in gps and "maxchange 3600 1 -1" in gps
    assert "GPSR" not in gps                                      # a radio's GPS never beside the board
    assert [p.name for p in (tmp_path / "tmp").iterdir()] == ["chrony.clk.ttySC0.sock"]
    assert install.PPS_LINE == "refclock PPS /dev/oasis-draws-pps lock GPS2 refid PPS"
    assert pps.endswith("refclock PPS " + str(tmp_path / "dev") + "/oasis-draws-pps lock GPS2 refid PPS\n")


def test_without_draws_the_usb_ports_wait_and_there_is_no_pps(tmp_path):
    gps, pps = _run_script(tmp_path, draws=False, pps=True)       # a PPS without its GPS2: never locked to nothing
    assert "refid GPS0" in gps and "refid GPS1" in gps and "GPS2" not in gps and pps is None
    assert "refclock SOCK /run/chrony.clk.oasis-cat-gps.sock refid GPSR precision 1e-1 offset 0.0 delay 2.0" in gps
    links = {p.name: os.readlink(p) for p in (tmp_path / "tmp").iterdir()}
    # gpsd as its own user sends to /tmp's name (.46, 2026-10-17: no GPS had ever reached chrony).
    assert links == {f"chrony.clk.{n}.sock": f"/run/chrony.clk.{n}.sock" for n in ("ttyACM0", "ttyACM1", "oasis-cat-gps")}
    assert install.TMPFILES_TEXT.endswith("x /tmp/chrony.clk.*.sock\n")


def test_a_radio_gps_never_counts_beside_a_usb_one():
    # chrony combines a source only within combinelimit (3x) of the best's distance
    # (half the delay): the radio's must stay outside it.
    assert install.RADIO_DELAY_S / 2 > 3 * install.NMEA_DELAY_S / 2
    assert install.RADIO_DELAY_S / 2 < 3                          # under chrony's maxdistance: usable alone


def test_the_radio_gps_name_is_the_cat_plugins():
    from oasis.plugins.cat import names
    from oasis.plugins.gps import reader
    assert f"/dev/{install.RADIO_NODE}" == names.GPS_LINK == reader.ORDER[-1][0]


def test_the_script_runs_before_chrony_and_the_old_one_is_removed(monkeypatch):
    # "+": chrony.service is ProtectSystem=strict, /etc is read-only inside it.
    assert "ExecStartPre=-+/usr/local/libexec/oasis/gps-refclocks" in install.DROPIN_TEXT_CHRONY
    # .46, 2026-10-17: gpsd (user gpsd) could not send into root's 0755 socket.
    assert "ExecStartPost=-+/bin/sh -c 'chown gpsd /run/chrony.clk.*.sock'" in install.DROPIN_TEXT_CHRONY
    assert "$" not in install.DROPIN_TEXT_CHRONY and "%" not in install.DROPIN_TEXT_CHRONY
    assert install.PPS_LINE not in install.chrony_text()  # never in the file chrony always reads
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    monkeypatch.setattr(ctx, "apt_install", lambda *p: None)
    install.install(ctx)
    install.remove(ctx)
    for path in (install.SCRIPT, install.DROPIN):
        assert any(path in ln for ln in lines if "write" in ln), path
    for path in (install.SCRIPT, install.DROPIN, install.PPS_FILE, *install.OLD_FILES):
        assert any(path in ln for ln in lines if "remove" in ln or "rm" in ln), path

def test_the_clock_source_tells_pps_from_nmea():
    assert reader.parse_sources("#,*,PPS,0,4,377,10,0,0,0\n#,-,GPS2,0,4,377,10,0.3,0.3,0.35\n") == "pps"
    assert reader.parse_sources("#,*,GPS0,0,4,377,10,0,0,0\n") == "gps"
    assert reader.parse_sources("^,*,192.0.2.1,2,6,377,40,0.001,0.001,0.010\n") == "ntp"
    assert reader.parse_sources("#,?,PPS,0,4,0,-,0,0,0\n") is None
    assert set(reader.CLOCK_SYSLOG) == {"pps", "gps", "ntp", "holdover", "none"}
