"""The adsb plugin: pinning dump1090-fa to the connected dongle, measuring its
stream (SILENT), the installer, the grants and the aircraft API."""
import importlib.machinery
import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

from oasis.common import features, privileges, reconcile, services
from oasis.plugins.adsb import flow, install

HELPER_PATH = Path(features.folder("adsb")) / "adsb-configure"


def helper():
    loader = importlib.machinery.SourceFileLoader("adsb_configure", str(HELPER_PATH))
    spec = importlib.util.spec_from_loader("adsb_configure", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


PACKAGE_ENV = """# dump1090-fa configuration
ENABLED=true
RECEIVER=rtlsdr
RECEIVER_SERIAL=
RECEIVER_GAIN=60
"""


# -- the configure helper -------------------------------------------------------------

def test_the_pin_is_receiver_serial_and_nothing_else_changes():
    h = helper()
    out = h.pinned(PACKAGE_ENV, "00001090")
    assert "RECEIVER_SERIAL=00001090" in out and "RECEIVER_GAIN=60" in out
    assert out.count("RECEIVER_SERIAL") == 1


def test_a_stale_device_token_in_receiver_options_is_removed():
    # Left there, the start script infers style 5 and drops gain, ports and JSON.
    h = helper()
    out = h.pinned('RECEIVER_OPTIONS="--device 000000F2 --ppm 3"\n', "00001090")
    assert 'RECEIVER_OPTIONS="--ppm 3"' in out and "RECEIVER_SERIAL=00001090" in out


def test_the_helper_writes_refuses_and_says_why(tmp_path, capsys):
    h = helper()
    env = tmp_path / "dump1090-fa"
    assert h.main(["--device", "rtl-sdr-1090", "--identity", "00001090"], env=str(env)) == 2   # never a stand-in
    assert not env.exists()
    env.write_text(PACKAGE_ENV)
    assert h.main(["--device", "x", "--identity", "00001090"], env=str(env)) == 0
    assert "RECEIVER_SERIAL=00001090" in env.read_text() and oct(env.stat().st_mode)[-3:] == "644"
    assert h.main(["--device", "x", "--identity", "0000;rm -rf"], env=str(env)) == 2
    env.write_text(PACKAGE_ENV + 'OVERRIDE_OPTIONS="--net"\n')
    assert h.main(["--device", "x", "--identity", "00001090"], env=str(env)) == 3            # the pin would be ignored
    assert "OVERRIDE_OPTIONS" in capsys.readouterr().err


def test_the_dongles_gain_reaches_dump1090(tmp_path):
    h = helper()
    env = tmp_path / "dump1090-fa"
    env.write_text(PACKAGE_ENV + "ADAPTIVE_DYNAMIC_RANGE=yes\n# RECEIVER_GAIN=10 in a comment stays\n")
    assert h.main(["--device", "x", "--identity", "00001090", "--params", '{"gain": "38.6"}'], env=str(env)) == 0
    text = env.read_text()
    assert "RECEIVER_GAIN=38.6" in text and "ADAPTIVE_DYNAMIC_RANGE=no" in text
    assert text.count("RECEIVER_GAIN=") == 2 and "# RECEIVER_GAIN=10 in a comment stays" in text
    assert h.main(["--device", "x", "--identity", "00001090", "--params", '{"gain": "auto"}'], env=str(env)) == 0
    text = env.read_text()
    assert "\nRECEIVER_GAIN=60\n" in text and "ADAPTIVE_DYNAMIC_RANGE=yes" in text      # the package's own
    assert h.main(["--device", "x", "--identity", "00001090", "--params", '{"gain": "-g 0"}'], env=str(env)) == 2



def test_the_inputs_are_closed_with_zero_never_left_empty(tmp_path):
    # Empty passes no flag and dump1090 opens 30004/30104 on the LAN (.46, 2026-10-22).
    h = helper()
    env = tmp_path / "dump1090-fa"
    env.write_text(PACKAGE_ENV + "NET_RAW_INPUT_PORTS=\nNET_BEAST_INPUT_PORTS=30004,30104\nNET_BEAST_OUTPUT_PORTS=30005\n")
    assert h.main(["--device", "x", "--identity", "00001090"], env=str(env)) == 0
    text = env.read_text()
    assert "\nNET_RAW_INPUT_PORTS=0\n" in text and "\nNET_BEAST_INPUT_PORTS=0\n" in text
    assert "NET_BEAST_OUTPUT_PORTS=30005" in text                      # the outputs stay (Read)

# -- the flow (SILENT) ------------------------------------------------------------------

STATS = {"last1min": {"start": 1000.0, "end": 1060.0, "messages": 30,
                      "local": {"samples_processed": 144000000, "signal": -12.5, "noise": -33.1}}}


def test_stats_read_the_last_full_minute_and_messages_beside_local():
    got = flow.parse_stats(STATS)
    assert got == {"samples_per_s": 2400000, "messages_per_min": 30.0, "signal_dbfs": -12.5, "noise_dbfs": -33.1}
    assert flow.parse_stats({"last1min": {"start": 5, "end": 5}}) is None


def write_run(tmp_path, stats, aircraft=None, age=0):
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    (run / "stats.json").write_text(json.dumps(stats))
    old = time.time() - age
    os.utime(run / "stats.json", (old, old))
    (run / "aircraft.json").write_text(json.dumps(aircraft or {"aircraft": [{"hex": "a1", "lat": 1, "lon": 2}, {"hex": "b2"}]}))
    return run


def test_flowing_is_samples_a_hung_decoder_is_not_flowing_and_nothing_is_unknown(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    run = write_run(tmp_path, STATS)
    got = flow.measure(run, proc)
    assert (got["flowing"], got["aircraft"], got["positioned"]) == (True, 2, 1)
    quiet = dict(STATS, last1min=dict(STATS["last1min"], messages=0))
    assert flow.measure(write_run(tmp_path, quiet), proc)["flowing"] is True       # a quiet sky is not silence
    dead = {"last1min": dict(STATS["last1min"], local={"samples_processed": 0})}
    assert flow.measure(write_run(tmp_path, dead), proc)["flowing"] is False
    assert flow.measure(write_run(tmp_path, STATS, age=flow.STALE_S + 5), proc)["flowing"] is False   # hung
    assert flow.measure(tmp_path / "nothing", proc)["flowing"] is None


def test_the_dongle_opened_is_read_from_the_running_process(tmp_path):
    proc = tmp_path / "proc"
    (proc / "812").mkdir(parents=True)
    (proc / "812" / "comm").write_text("dump1090-fa\n")
    (proc / "812" / "cmdline").write_bytes(b"/usr/bin/dump1090-fa\0--device-index\x0000001090\0--gain\x0060\0")
    (proc / "self").mkdir()
    assert flow.opened_serial(proc) == "00001090"


def test_the_flow_is_published_on_change_and_on_a_heartbeat():
    sent, reading = [], {"flowing": True, "aircraft": 2}
    f = flow.Flow({}, lambda topic, data, *a: sent.append((topic, dict(data))), measure=lambda: dict(reading), start=False)
    f.tick(0)
    f.tick(5)                                         # nothing new
    reading["aircraft"] = 3
    f.tick(10)
    f.tick(10 + flow.HEARTBEAT_S)
    assert [d["aircraft"] for _, d in sent] == [2, 3, 3] and sent[0][0] == "adsb.flow"


# -- SILENT in the picture and the ladder ---------------------------------------------

def test_running_but_not_flowing_is_silent_and_a_wrong_dongle_is_said(tmp_path):
    from oasis.common import db, devices
    conn = db.connect(tmp_path / "state.db")
    sdr = devices.seen(conn, "rtl-sdr", "00001090")
    devices.assign(conn, sdr, "rx", "adsb")
    rows = {r["id"]: r for r in services.picture(conn, {sdr: True}, {"adsb"}, {"dump1090-fa": "ACTIVE"},
                                                 flows={"adsb": {"flowing": False, "device": "00001090"}})}
    assert rows["adsb"]["state"] == "silent" and rows["adsb"]["mismatch"] is False
    rows = {r["id"]: r for r in services.picture(conn, {sdr: True}, {"adsb"}, {"dump1090-fa": "ACTIVE"},
                                                 flows={"adsb": {"flowing": True, "device": "0"}})}
    assert rows["adsb"]["state"] == "active" and rows["adsb"]["mismatch"] is True    # index 0 opened
    conn.close()


def test_silence_is_confirmed_then_restarted_on_the_ladder_and_unknown_freezes():
    w = reconcile.Want(True, "running", ["dump1090-fa.service"])
    lad = reconcile.Ladder(was_up=True, up_since=0)
    for n in range(reconcile.CONFIRM_TICKS - 1):
        action, why, lad = reconcile.step(100 + n, w, "active", lad, data=False)
        assert (action, why) == (None, "confirming_silent")
    action, why, lad = reconcile.step(110, w, "active", lad, data=False)
    assert (action, why, lad.attempts) == ("restart", "silent", 1)
    action, why, lad = reconcile.step(115, w, "active", lad, data=False)
    assert (action, why) == (None, "waiting")                         # 2 minutes before the next
    frozen = reconcile.Ladder(attempts=2, next_at=500)
    assert reconcile.step(9999, w, "active", frozen, data=None)[:2] == (None, "unknown")
    assert frozen.attempts == 2


# -- install, grants, the page's API ----------------------------------------------------

def test_x86_is_refused_with_the_reason(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.manifest = features.manifest("adsb")
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "amd64")
    with pytest.raises(RuntimeError):
        install.install(ctx)
    assert "arm64 and armhf only" in ctx.steps[-1]["error"]


def test_install_leaves_dump1090_to_the_reconciler(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.manifest = features.manifest("adsb")
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
    monkeypatch.setattr(ctx, "bundled_repo", lambda: None)              # online: FlightAware's repository first
    install.install(ctx)
    assert "$ systemctl disable --now dump1090-fa.service" in lines
    assert any("dump1090-fa.service.d/oasis.conf" in ln for ln in lines) and "Restart=no" in install.DROPIN_TEXT
    assert any("flightaware-apt-repository_1.3_all.deb" in ln for ln in lines) and all(s["ok"] for s in ctx.steps)


def test_offline_dump1090_comes_from_the_bundle_alone(monkeypatch):
    lines = []
    ctx = features.Context(lines.append, {}, dry_run=True)
    ctx.manifest = features.manifest("adsb")
    monkeypatch.setattr(ctx, "_dpkg_arch", lambda: "arm64")
    monkeypatch.setattr(ctx, "bundled_repo", lambda: "bundle/apt/debian-trixie-arm64")
    install.install(ctx)
    assert not any("flightaware-apt-repository" in ln for ln in lines)


def test_sudoers_grants_dump1090_and_the_helper():
    text = privileges.sudoers_text("op")
    assert "/usr/bin/systemctl restart dump1090-fa.service" in text
    assert "/usr/local/libexec/oasis/adsb-configure *" in text
    assert "gpsd.service" not in text                                   # automatic: never the reconciler's


def test_the_meter_says_alive_how_much_and_how_clean(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    got = flow.measure(write_run(tmp_path, STATS), proc)
    # 2.4 Msps is a full bar; a noise floor of -33.1 dBFS is clean.
    assert (got["level"], got["quality"]) == (1.0, "ok")
    assert got["reading"] == {"key": "adsb.reading", "vars": {"msgs": 30}}
    assert got["lead"]["key"] == "adsb.lead" and got["lead"]["vars"]["seen"] == 2


def test_quality_follows_the_noise_floor():
    # .46 on 2026-10-02: noise -5.7 dBFS, every sample counted, no aircraft.
    assert flow.quality(-33.1) == "ok"
    assert flow.quality(-15.0) == "warn"
    assert flow.quality(-5.7) == "hot"
    assert flow.quality(None) is None
    m = flow.meter({"samples_per_s": 1_200_000, "messages_per_min": 6.0, "aircraft": 13, "positioned": 9, "noise_dbfs": -5.7})
    assert m == {"level": 0.5, "lead": {"key": "adsb.lead", "vars": {"placed": 9, "seen": 13}},
                 "reading": {"key": "adsb.reading.hot", "vars": {"msgs": 6}}, "quality": "hot"}


def test_no_reading_is_not_zero_and_a_hung_decoder_is(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    assert flow.measure(tmp_path / "nothing", proc)["level"] is None               # nobody can tell: hatched
    hung = flow.measure(write_run(tmp_path, STATS, age=flow.STALE_S + 5), proc)
    assert (hung["level"], hung["reading"]) == (0.0, None)                          # known to carry nothing


def test_each_service_row_names_its_meter_topic(tmp_path):
    from oasis.common import db
    conn = db.connect(tmp_path / "state.db")
    rows = {r["id"]: r for r in services.picture(conn, {}, {"adsb"}, {})}
    assert rows["adsb"]["flow_topic"] == "adsb.flow" and rows["satellites"]["flow_topic"] == "satellites.flow"
    conn.close()
