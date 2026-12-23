"""A recording decoded after the pass (plugins/satellites/decode_file.py): what
its downlink carries, packets by direwolf (a stand-in here), SSTV pictures
into the operator's files, the result in the recording's sidecar."""
import json
import os
import subprocess
import wave

import pytest

from oasis.plugins.satellites import decode_file, recordings


def a_recording(tmp_path, name, meta, pcm=b"\0\0" * 4800, rate=48000):
    folder = recordings.folder(tmp_path)
    os.makedirs(folder, exist_ok=True)
    with wave.open(os.path.join(folder, name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    recordings.write_sidecar(folder, name, {"file": name, **meta})
    return folder


def test_what_a_recording_carries():
    assert decode_file.kinds_for({"downlink_mode": "AFSK"}) == ["packets"]
    assert decode_file.kinds_for({"downlink_mode": "SSTV"}) == ["sstv"]
    assert decode_file.kinds_for({"downlink_mode": "FM", "mode": "NFM"}) == []
    assert decode_file.kinds_for({"mode": "NFM"}) == ["packets", "sstv"]              # from before it was kept: try both
    assert decode_file.kinds_for({"mode": "USB"}) == []


def test_packets_by_direwolf_receive_only():
    seen = {}

    def run(argv, **kw):
        seen["argv"], seen["input"] = argv, kw["input"]
        seen["conf"] = open(argv[argv.index("-c") + 1]).read()
        out = b"[0.4] N0CALL-7>CQ,RS0ISS*:=4730.00N/12200.00W-hi\n[0.3] N0CALL>APRS:>x\nnoise\n"
        return subprocess.CompletedProcess(argv, 0, stdout=out)
    got = decode_file.packets(b"\1\0" * 10, 48000, run=run)
    assert [p["src"] for p in got] == ["N0CALL-7", "N0CALL"] and got[0]["path"] == "RS0ISS*"
    assert seen["input"] == b"\1\0" * 10 and "48000" in seen["argv"] and "KISSPORT 0" in seen["conf"]


def test_a_decode_keeps_its_result_and_says_while_it_runs(tmp_path):
    folder = a_recording(tmp_path, "ISS_20261014-174200.wav", {"downlink_mode": "AFSK", "mode": "NFM", "name": "ISS"})
    during = {}

    def found(pcm, rate):
        during["listed"] = recordings.listing(folder)[0]["decoding"]
        return [{"src": "N0CALL-7", "dest": "CQ", "path": "", "payload": "a"},
                {"src": "N0CALL-7", "dest": "CQ", "path": "", "payload": "b"},
                {"src": "N0CALL-9", "dest": "CQ", "path": "", "payload": "c"}]
    done = decode_file.run("ISS_20261014-174200.wav", data_dir=tmp_path, clock=lambda: 5.0, decode_packets=found)
    assert during["listed"] is True
    assert done["packets"]["count"] == 3 and done["packets"]["calls"] == ["N0CALL-7", "N0CALL-9"]
    row = recordings.listing(folder)[0]
    assert row["decoding"] is False and row["decoded"]["at"] == 5.0 and row["name"] == "ISS"     # the sidecar kept
    with pytest.raises(ValueError):
        decode_file.run("../state.db", data_dir=tmp_path)


def test_sstv_pictures_go_to_the_operators_files(tmp_path):
    np = pytest.importorskip("numpy")
    from test_sstv import audio, segments, sent
    m, img = sent("Robot36", 30)
    pcm = (np.clip(audio(segments(m, img), 48000), -1, 1) * 32767).astype("<i2").tobytes()
    a_recording(tmp_path, "ISS_20261014-180000.wav", {"downlink_mode": "SSTV", "mode": "NFM"}, pcm=pcm)
    done = decode_file.run("ISS_20261014-180000.wav", data_dir=tmp_path)
    assert [(p["file"], p["mode"]) for p in done["sstv"]] == [("ISS_20261014-180000_1.png", "Robot36")]
    path = recordings.picture(tmp_path, "ISS_20261014-180000_1.png")
    assert path and open(path, "rb").read(8) == b"\x89PNG\r\n\x1a\n"
    assert path.startswith(os.path.join(str(tmp_path), "user", "satellites"))
    assert recordings.picture(tmp_path, "../ISS.png") is None


def test_spawn_runs_on_the_system_python_in_its_own_session(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    seen = {}
    decode_file.spawn("ISS_1.wav", python="/usr/bin/python3", popen=lambda argv, **kw: seen.update(argv=argv, **kw))
    assert seen["argv"] == ["/usr/bin/python3", "-m", "oasis.plugins.satellites.decode_file", "ISS_1.wav"]
    assert seen["start_new_session"] and seen["env"]["OASIS_DATA_DIR"] == str(tmp_path)
    assert os.path.isdir(os.path.join(seen["env"]["PYTHONPATH"], "oasis"))
    assert json.dumps(seen["argv"])
