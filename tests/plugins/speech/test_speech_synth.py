"""The speech plugin's synthesis, routes, settings and install, with a fake
Piper (no model in CI)."""
import fcntl
import subprocess
import wave
from types import SimpleNamespace

import pytest

from oasis.common import features
from oasis.plugins.speech import install, settings, synth
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def fake_wav(path, seconds=0.1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\0\0" * int(22050 * seconds))


@pytest.fixture
def voice(tmp_path, monkeypatch):
    home = tmp_path / "speech-home"
    (home / "voices").mkdir(parents=True)
    (home / "lib" / "piper").mkdir(parents=True)
    (home / "voices" / "en_GB-jenny_dioco-medium.onnx").write_bytes(b"model")
    (home / "voices" / "en_GB-jenny_dioco-medium.onnx.json").write_text('{"audio": {"sample_rate": 22050}}')
    monkeypatch.setenv(synth.HOME_ENV, str(home))
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path / "data"))
    calls = []

    def piper(argv, input=None, **kw):
        calls.append({"argv": argv, "input": input, "env": kw.get("env", {})})
        fake_wav(argv[argv.index("-f") + 1])
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(subprocess, "run", piper)
    monkeypatch.setattr(features, "installed_now", lambda: {"speech"})
    return SimpleNamespace(home=home, calls=calls)


def test_the_voice_is_named_from_its_model(voice):
    assert synth.voice_name() == "Jenny"
    assert synth.model().name == "en_GB-jenny_dioco-medium.onnx"


def test_a_model_without_its_json_is_no_voice(voice):
    (voice.home / "voices" / "en_GB-jenny_dioco-medium.onnx.json").unlink()
    assert synth.model() is None
    assert synth.status()["available"] is False
    with pytest.raises(synth.Refused) as e:
        synth.synthesize("hello")
    assert (e.value.code, e.value.status) == ("speech.unavailable", 503)


@pytest.mark.parametrize("text,code", [("", "speech.empty_text"), ("   ", "speech.empty_text"),
                                       ("x" * 301, "speech.text_too_long"), ("a\x07b", "speech.invalid_text")])
def test_text_it_will_not_say(voice, text, code):
    with pytest.raises(synth.Refused) as e:
        synth.synthesize(text)
    assert (e.value.code, e.value.status) == (code, 400)
    assert voice.calls == []


def test_the_text_goes_on_stdin_and_the_wav_is_cached(voice):
    p = synth.synthesize("The time is eighteen hundred Zulu.", kind="time_utc_hh00")
    assert p.name.startswith("TIME_UTC_HH00_") and p.suffix == ".wav"
    (call,) = voice.calls
    assert "The time is" not in " ".join(call["argv"])          # never in argv
    assert call["input"] == "The time is eighteen hundred Zulu."
    assert call["env"]["PYTHONPATH"] == str(voice.home / "lib")
    assert synth.synthesize("The time is eighteen hundred Zulu.", kind="time_utc_hh00") == p
    assert len(voice.calls) == 1                                  # the second from the cache
    assert not list(p.parent.glob("*.part"))


def test_a_kind_that_is_not_one_only_loses_its_label(voice):
    p = synth.synthesize("hello", kind="../../etc")
    assert p.parent == synth.cache_dir() and "_" not in p.stem


def test_another_voice_is_another_cache_entry(voice):
    a = synth.synthesize("hello")
    (voice.home / "voices" / "en_GB-jenny_dioco-medium.onnx").rename(voice.home / "voices" / "en_US-amy-low.onnx")
    (voice.home / "voices" / "en_GB-jenny_dioco-medium.onnx.json").rename(voice.home / "voices" / "en_US-amy-low.onnx.json")
    assert synth.synthesize("hello") != a


def test_piper_failing_is_a_503_and_leaves_nothing(voice, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "boom"))
    with pytest.raises(synth.Refused) as e:
        synth.synthesize("hello")
    assert (e.value.code, e.value.status) == ("speech.failed", 503)
    assert not list(synth.cache_dir().glob("*.wav*"))


def test_the_lock_holds_across_open_files(voice):
    # flock belongs to the open file, so this stands in for another worker process.
    synth.cache_dir().mkdir(parents=True)
    with open(synth.cache_dir() / ".lock", "w") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(synth.Refused) as e:
            synth.synthesize("hello", wait=0.2)
    assert e.value.code == "speech.busy"
    assert synth.synthesize("hello").is_file()                     # released: it speaks


def test_prune_keeps_the_newest_and_drops_the_oldest(voice, monkeypatch):
    import os
    d = synth.cache_dir()
    d.mkdir(parents=True)
    for i, name in enumerate(["old.wav", "mid.wav", "new.wav"]):
        (d / name).write_bytes(b"x" * 100)
        os.utime(d / name, (1000 + i, 1000 + i))
    synth.prune(budget=150)
    assert sorted(p.name for p in d.glob("*.wav")) == ["new.wav"]
    synth.prune(budget=0)
    assert [p.name for p in d.glob("*.wav")] == ["new.wav"]         # never the newest


def test_say_serves_the_wav_with_its_own_etag(voice):
    c = create_app().test_client()
    r = c.get("/api/speech/say?text=hello&kind=intro")
    assert r.status_code == 200 and r.mimetype == "audio/wav"
    etag = r.headers["ETag"]
    assert c.get("/api/speech/say?text=hello&kind=intro", headers={"If-None-Match": etag}).status_code == 304
    assert c.head("/api/speech/say?text=hello&kind=intro").status_code == 200
    assert len(voice.calls) == 1


def test_say_refuses_with_a_code(voice):
    body = create_app().test_client().get("/api/speech/say?text=").get_json()
    assert body["code"] == "speech.empty_text" and body["error"]


def test_status_has_every_key(voice):
    s = create_app().test_client().get("/api/speech/status").get_json()
    assert set(s) == {"ok", "available", "voice", "model", "sample_rate_hz", "voices", "cache_entries",
                      "cache_bytes", "cache_budget_bytes"}
    assert (s["available"], s["voice"], s["sample_rate_hz"]) == (True, "Jenny", 22050)
    assert s["voices"] == [{"id": "en_GB-jenny_dioco-medium", "name": "Jenny", "lang": "en"}]


def mihai(voice):
    (voice.home / "voices" / "ro_RO-mihai-medium.onnx").write_bytes(b"model")
    (voice.home / "voices" / "ro_RO-mihai-medium.onnx.json").write_text('{"audio": {"sample_rate": 22050}}')


def test_the_station_chooses_the_voice_among_the_installed(voice, tmp_path):
    from oasis.common import db
    mihai(voice)
    assert synth.model().stem == "en_GB-jenny_dioco-medium"          # no station yet: the first
    (tmp_path / "data").mkdir()
    conn = db.connect()
    db.seed_station_defaults(conn)
    db.set_station_settings(conn, {"voice": "ro_RO-mihai-medium"})
    assert (synth.model().stem, synth.voice_name(), synth.voice_lang()) == ("ro_RO-mihai-medium", "Mihai", "ro")
    s = create_app().test_client().get("/api/speech/status").get_json()
    assert s["model"] == "ro_RO-mihai-medium" and [v["name"] for v in s["voices"]] == ["Jenny", "Mihai"]
    db.set_station_settings(conn, {"voice": "en_US-nobody-low"})     # chosen, not installed: the first
    conn.close()
    assert synth.model().stem == "en_GB-jenny_dioco-medium"


def test_the_install_proves_every_voice_without_reading_the_station(voice, monkeypatch):
    from oasis.plugins.speech import install
    mihai(voice)
    monkeypatch.setattr(synth, "wanted", lambda: (_ for _ in ()).throw(AssertionError("root must not open state.db")))
    steps = []
    ctx = SimpleNamespace(step=lambda text, ok=True, error=None: steps.append(text))
    install.prove(ctx)
    assert [c["argv"][c["argv"].index("-m", 2) + 1].rsplit("/", 1)[-1] for c in voice.calls] == [
        "en_GB-jenny_dioco-medium.onnx", "ro_RO-mihai-medium.onnx"]
    assert steps == ["Jenny speaks: the greeting was synthesized", "Mihai speaks: the greeting was synthesized"]


def test_quiet_hours_are_kept_and_checked(voice):
    c = create_app().test_client()
    assert c.get("/api/speech/settings").get_json()["quiet_from"] == 22
    r = c.put("/api/speech/settings", json={"quiet_from": 23}, headers=H).get_json()
    assert (r["quiet_from"], r["quiet_to"]) == (23, 7)
    assert c.put("/api/speech/settings", json={"quiet_to": 24}, headers=H).status_code == 400
    assert c.put("/api/speech/settings", json={"quiet_to": True}, headers=H).status_code == 400
    assert settings.load(synth.paths.data_dir() / "speech" / settings.FILE)["quiet_from"] == 23


class Ctx:
    def __init__(self):
        self.steps, self.dry_run = [], False

    def log(self, _):
        pass

    def step(self, name, ok=True, error=None):
        self.steps.append((name, ok, error))
        return ok


def test_the_install_proof_needs_a_sound(voice):
    ctx = Ctx()
    assert install.prove(ctx)
    (argv_call,) = voice.calls
    assert "OASIS" in argv_call["input"] and "Jenny" in argv_call["input"]
    assert not list(synth.cache_dir().glob("*")) if synth.cache_dir().exists() else True   # never the cache
    silent = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", "")             # noqa: E731
    with pytest.raises(RuntimeError):
        install.prove(Ctx(), run=silent)


def test_install_refuses_a_system_with_no_onnxruntime_package(monkeypatch):
    from oasis.common import features
    ctx = Ctx()
    ctx.manifest = {"suites": ["trixie"]}
    ctx.apt_install = lambda *a: pytest.fail("nothing is installed on a system it cannot run on")
    monkeypatch.setattr(features, "_os_release", lambda path: {"id": "ubuntu", "suite": "noble"})
    with pytest.raises(RuntimeError):
        install.install(ctx)
    assert ctx.steps[-1][1] is False and "noble" in ctx.steps[-1][2]


def test_onnxruntime_is_pinned_from_1_22_never_debians():
    # Debian's 1.21.0 (and upstream's) dies on a Pi 4 / CM4 / Pi 400: an ARMv8.2 FP16
    # instruction runs while its library loads (SIGILL; .28, 2026-10-29). 1.22.1 does not.
    m = features.manifests()["speech"]
    assert "python3-onnxruntime" not in m["apt"] and "python3-numpy" in m["apt"]
    ort = m["downloads"]["onnxruntime"]
    assert tuple(int(p) for p in ort["version"].split(".")[:2]) >= (1, 22)
    for arch in ("arm64", "amd64"):
        f = ort["files"][arch]
        assert f["url"].endswith(".whl") and "cp313" in f["url"] and len(f["sha256"]) == 64


def _wheel(path, package):
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{package}/__init__.py", "")
    return str(path)


def test_install_unpacks_onnxruntime_beside_piper(voice, tmp_path, monkeypatch):
    monkeypatch.setattr(features, "_os_release", lambda path: {"id": "debian", "suite": "trixie"})
    ctx = Ctx()
    ctx.manifest = features.manifests()["speech"]
    ctx.apt_install = lambda *a: None
    wheels = {"piper-tts": _wheel(tmp_path / "piper.whl", "piper"), "onnxruntime": _wheel(tmp_path / "ort.whl", "onnxruntime")}
    models = tmp_path / "models"
    models.mkdir()

    def download(name):
        if name in wheels:
            return wheels[name]
        f = models / ("en_GB-jenny_dioco-medium.onnx.json" if name.endswith("config") else "en_GB-jenny_dioco-medium.onnx")
        f.write_text("{}" if name.endswith("config") else "model")
        return str(f)
    ctx.download = download
    install.install(ctx)
    lib = voice.home / "lib"
    assert (lib / "piper" / "__init__.py").is_file() and (lib / "onnxruntime" / "__init__.py").is_file()
    assert any("onnxruntime 1.22" in name for name, ok, _ in ctx.steps)


def test_piper_stopped_by_a_signal_says_which(voice):
    killed = lambda argv, **kw: subprocess.CompletedProcess(argv, -4, "", "")          # noqa: E731
    ctx = Ctx()
    with pytest.raises(RuntimeError):
        install.prove(ctx, run=killed)
    name, ok, error = ctx.steps[-1]
    assert ok is False and "SIGILL" in error and "instruction" in error
