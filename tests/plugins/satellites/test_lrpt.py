"""Meteor LRPT (the satellites.lrpt option, specs/2026-10-21-meteor-lrpt-spec.md):
the IQ recorded by itself in the pass, SatDump after it, a few pictures kept
and the IQ dropped, or kept when none came. No SDR, no SatDump."""
import calendar
import os
from pathlib import Path

import pytest

from oasis.common import features
from oasis.plugins.satellites import decode_file, install, listen_api, recordings
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

WRITE = {OASIS_REQUEST_HEADER: "1"}
# The ISS's elements, with a made-up LRPT downlink: an orbit to predict a pass from.
SAT = {"norad": 25544, "name": "METEOR-TEST", "designator": None,
       "l1": "1 25544U 98067A   08264.51782528 -.00002182  00000-0 -11606-4 0  2927",
       "l2": "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.72125391563537",
       "downlinks": [{"mode": "LRPT", "freq_mhz": 137.9}, {"mode": "FM", "freq_mhz": 145.8}]}
EPOCH = calendar.timegm((2008, 9, 20, 12, 25, 40))


class Chain:
    audio_rate, channel_rate = 48000, 240000


class Quiet:
    def get(self, timeout=1.0):
        import time
        time.sleep(0.02)
        return None


class CatLike:
    """A radio that demodulates: no IQ."""

    def __init__(self):
        self.tuned_hz, self.mode, self.running, self.chain = 0, None, False, Chain()

    def set_mode(self, mode):
        self.mode = mode

    def tune(self, hz):
        self.tuned_hz = hz

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def subscribe(self):
        return Quiet()

    def unsubscribe(self, sub):
        pass

    def status(self):
        return {"tuned_hz": self.tuned_hz, "channel_dbfs": None, "source": "cat", "serial": "x", "audio_rate": 48000,
                "stalled": False, "data_seen": True, "last_error": None, "config_errors": []}


class Sdr(CatLike):
    def __init__(self):
        super().__init__()
        self.iq_subs = []

    def subscribe_iq(self):
        self.iq_subs.append(Quiet())
        return self.iq_subs[-1]

    def unsubscribe_iq(self, sub):
        self.iq_subs.remove(sub)


def listener(tmp_path, engine, before_aos_s=-60):
    pytest.importorskip("sgp4")
    from oasis.plugins.satellites import predict, roster
    from oasis.plugins.satellites.satellites import Listener
    roster.save({"built_at": "x", "count": 1, "satellites": [SAT]}, tmp_path / "satellites" / "roster.json")
    home = predict.site(41.71, -72.73)
    first = predict.passes(predict.satrec(SAT), home, EPOCH, 24, 10.0)[0]
    now = {"t": first["aos"] - before_aos_s}
    return Listener(engine, tmp_path, identity="42", clock=lambda: now["t"], station=home), now, first


def test_an_lrpt_downlink_records_its_iq_by_itself_once_the_pass_window_opens(tmp_path):
    li, now, p = listener(tmp_path, Sdr(), before_aos_s=600)               # ten minutes before AOS
    li.listen(25544, 0)
    assert li.engine.mode == "WFM" and li.status()["decoders"] == ["lrpt"]
    li.tick()
    assert li.status()["recording"] is None                               # not yet: 5 minutes before AOS
    now["t"] = p["aos"] - 200
    li.tick()
    rec = li.status()["recording"]
    assert rec["iq"] and rec["file"].endswith(".cs8") and li.engine.iq_subs
    meta = recordings.sidecar(recordings.folder(tmp_path), rec["file"])
    assert meta["format"] == "cs8" and meta["rate"] == 240000 and meta["downlink_mode"] == "LRPT"
    li.record(False)                                                      # REC off: this pass is skipped
    li.tick()
    assert li.status()["recording"] is None and not li.engine.iq_subs
    li.listen(25544, 0)                                                   # a new START records again
    li.tick()
    assert li.status()["recording"]["iq"]
    now["t"] = p["los"] + 11
    li.tick()
    assert li.status()["recording"] is None


def test_lrpt_needs_an_sdr_a_cat_radio_has_no_iq(tmp_path):
    from oasis.plugins.satellites.satellites import Declined
    li, _, _ = listener(tmp_path, CatLike())
    with pytest.raises(Declined, match="needs_sdr"):
        li.listen(25544, 0)
    li.listen(25544, 1)                                                   # its FM downlink is heard as ever


def test_the_iq_is_interleaved_int8_and_a_decoded_row_outlives_it(tmp_path):
    np = pytest.importorskip("numpy")
    w = recordings.IqWriter(tmp_path, "M_20261021-120000.cs8", 240000, {"norad": 1})
    w.write(np.array([0.5 - 0.25j, -1.5 + 0j], np.complex64))
    w.close()
    raw = (tmp_path / "M_20261021-120000.cs8").read_bytes()
    assert list(np.frombuffer(raw, np.int8)) == [64, -32, -127, 0] and w.seconds == pytest.approx(2 / 240000)
    recordings.write_sidecar(str(tmp_path), w.name, {**recordings.sidecar(str(tmp_path), w.name),
                                                      "decoded": {"lrpt": [{"file": "M_lrpt_colour.png"}]}})
    recordings.drop_data(str(tmp_path), w.name)
    rows = recordings.listing(str(tmp_path))
    assert [(r["file"], r["data"], r["iq"], r["bytes"]) for r in rows] == [(w.name, False, True, 0)]
    assert rows[0]["decoded"]["lrpt"][0]["file"] == "M_lrpt_colour.png"
    assert decode_file.kinds_for(rows[0]) == []                          # nothing left to decode
    assert recordings.delete(str(tmp_path), w.name) and recordings.listing(str(tmp_path)) == []


def test_satdump_runs_its_meteor_pipeline_on_the_cs8_at_the_lowest_priority():
    argv = decode_file.lrpt_argv("/r/M.cs8", "/r/.out", 240000)
    assert argv[:4] == ["nice", "-n", "19", "satdump"]
    assert argv[4:8] == ["meteor_m2-x_lrpt", "baseband", "/r/M.cs8", "/r/.out"]
    assert argv[8:] == ["--samplerate", "240000", "--baseband_format", "cs8"]
    assert decode_file.kinds_for({"file": "M.cs8"}) == ["lrpt"] and decode_file.kinds_for({"format": "cs8"}) == ["lrpt"]


def test_the_pictures_kept_are_the_corrected_colour_with_and_without_a_map_and_the_thermal():
    out = "/w/MSU-MR"
    files = [f"{out}/MSU-MR-1.png", f"{out}/msu_mr_rgb_AVHRR_221_False_Color.png",
             f"{out}/msu_mr_rgb_AVHRR_221_False_Color_corrected.png",
             f"{out}/msu_mr_rgb_AVHRR_221_False_Color_corrected_map.png",
             f"{out}/msu_mr_rgb_AVHRR_3a21_False_Color_projected.png",
             f"{out}/msu_mr_rgb_10.8um_Thermal_IR_(Uncalibrated)_corrected.png", f"{out}/product.cbor"]
    assert decode_file.lrpt_choose(files) == {
        "colour": f"{out}/msu_mr_rgb_AVHRR_221_False_Color_corrected.png",
        "colour_map": f"{out}/msu_mr_rgb_AVHRR_221_False_Color_corrected_map.png",
        "thermal": f"{out}/msu_mr_rgb_10.8um_Thermal_IR_(Uncalibrated)_corrected.png"}
    assert decode_file.lrpt_choose([f"{out}/MSU-MR-1.png"]) == {}         # raw channels only: no picture


def test_satdumps_pictures_are_copied_and_its_folder_removed(tmp_path):
    iq = tmp_path / "rec" / "M_1.cs8"
    iq.parent.mkdir()
    iq.write_bytes(b"\0" * 8)

    def run(argv, **kw):
        out = Path(argv[7]) / "MSU-MR"
        out.mkdir(parents=True)
        (out / "rgb_AVHRR_221_False_Color_corrected.png").write_bytes(b"png")
        (out / "MSU-MR-2.png").write_bytes(b"raw")
    kept = decode_file.lrpt(str(iq), 240000, str(tmp_path / "pics"), "M_1", run=run)
    assert kept == [{"file": "M_1_lrpt_colour.png", "kind": "colour"}]
    assert (tmp_path / "pics" / "M_1_lrpt_colour.png").read_bytes() == b"png"
    assert sorted(os.listdir(iq.parent)) == ["M_1.cs8"]                   # SatDump's output gone


@pytest.mark.parametrize("pictures,iq_left", [([{"file": "M_1_lrpt_colour.png", "kind": "colour"}], False), ([], True)])
def test_the_iq_goes_once_a_picture_came_and_stays_when_none_did(tmp_path, pictures, iq_left):
    folder = Path(recordings.folder(tmp_path))
    folder.mkdir(parents=True)
    (folder / "M_1.cs8").write_bytes(b"\0" * 8)
    recordings.write_sidecar(str(folder), "M_1.cs8", {"file": "M_1.cs8", "format": "cs8", "rate": 240000})
    done = decode_file.run("M_1.cs8", data_dir=tmp_path, decode_lrpt=lambda *a: pictures)
    assert done["lrpt"] == pictures and (folder / "M_1.cs8").exists() == iq_left
    row = recordings.listing(str(folder))[0]
    assert row["decoded"]["lrpt"] == pictures and row["data"] == iq_left


@pytest.fixture
def client(tmp_path, monkeypatch):
    pytest.importorskip("sgp4")
    from oasis.plugins.satellites import roster, routes
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    roster.save({"built_at": "x", "count": 1, "satellites": [SAT]}, tmp_path / "satellites" / "roster.json")
    routes.LISTENER = "http://127.0.0.1:9"                               # nobody there
    installed = {"satellites", "satellites.listen"}
    monkeypatch.setattr(features, "installed_now", lambda: installed)
    return create_app().test_client(), installed


def test_lrpt_is_started_and_decoded_only_with_its_option(client, tmp_path):
    c, installed = client
    r = c.post("/api/satellites/listen", json={"norad": 25544, "downlink": 0}, headers=WRITE)
    assert r.status_code == 409 and r.get_json()["code"] == "satellites.listen.no_lrpt"
    assert c.post("/api/satellites/listen", json={"norad": 25544, "downlink": 1}, headers=WRITE).status_code == 503
    folder = Path(recordings.folder(tmp_path))
    folder.mkdir(parents=True)
    (folder / "M_1.cs8").write_bytes(b"\0" * 8)
    recordings.write_sidecar(str(folder), "M_1.cs8", {"file": "M_1.cs8", "format": "cs8"})
    assert c.post("/api/satellites/recordings/M_1.cs8/decode", headers=WRITE).get_json()["code"] == "satellites.listen.no_lrpt"
    r = c.get("/api/satellites/recordings/M_1.cs8")
    assert r.mimetype == "application/octet-stream" and "attachment" in r.headers["Content-Disposition"]
    installed.add(listen_api.LRPT_OPTION)
    assert c.post("/api/satellites/listen", json={"norad": 25544, "downlink": 0}, headers=WRITE).status_code == 503
    from oasis.common import layout
    assert "lrpt" in layout.capabilities()                                # an option's capability counts


def test_the_option_needs_listening_and_installs_on_trixie_only(monkeypatch):
    opt = features.nodes()[listen_api.LRPT_OPTION]
    assert opt["needs"] == ["satellites", "satellites.listen"] and opt["apt"] == ["satdump"] and opt["suites"] == ["trixie"]

    class Ctx:
        manifest = opt
        steps, apt = [], 0

        def apt_install(self):
            Ctx.apt += 1

        def step(self, text, ok=True, error=None):
            Ctx.steps.append((text, ok))
    monkeypatch.setattr(features, "_os_release", lambda path: {"suite": "noble"})
    with pytest.raises(RuntimeError):
        install.install_lrpt(Ctx())
    assert Ctx.apt == 0 and Ctx.steps[-1][1] is False
    monkeypatch.setattr(features, "_os_release", lambda path: {"suite": "trixie"})
    install.install_lrpt(Ctx())
    assert Ctx.apt == 1
