"""Install and remove the speech plugin. Run as root by the worker.

  - python3-numpy and python3-pathvalidate from Debian (apt): what Piper and
    onnxruntime import.
  - Piper and onnxruntime (their wheels, pinned) unpacked into HOME/lib, no pip,
    no venv: the system Python runs them with that on PYTHONPATH. Not Debian's
    onnxruntime: its 1.21 dies on a Pi 4 / CM4 (an ARMv8.2 instruction at load).
  - The voices (manifest "voices", each pinned to a piper-voices commit) into
    HOME/voices, with their attribution. The station chooses one in Setup.
  - The proof: Piper says each voice's greeting into a scratch file; nothing
    written there means the install failed.

Remove deletes HOME and the cache; the settings (quiet hours) are kept.
"""
import shutil
import signal
import subprocess
import tempfile
import zipfile
from pathlib import Path

from oasis.common import features, paths, texts
from oasis.plugins.speech import synth

ATTRIBUTION = """The voice: Jenny (Dioco), en_GB-jenny_dioco-medium, from rhasspy/piper-voices.
Credit it as "Jenny (Dioco)"; its licence is the voice's own (see its MODEL_CARD), not CC-BY.
The voice: Mihai, ro_RO-mihai-medium, from rhasspy/piper-voices; its dataset is CC0.
Piper: piper-tts, GPL-3.0.
"""


def install(ctx):
    suite, suites = features._os_release("/etc/os-release")["suite"], ctx.manifest.get("suites", [])
    if suite not in suites:
        ctx.step("onnxruntime", ok=False, error=f"Piper's onnxruntime is built for Python 3.13, which "
                                               f"{' and '.join(suites)} has; this system is {suite or 'unknown'}")
        raise RuntimeError("no onnxruntime for this system")
    ctx.apt_install()
    ctx.step("python3-numpy, python3-pathvalidate")
    home = synth.home()
    wheels = [ctx.download("piper-tts"), ctx.download("onnxruntime")]
    files = [(ctx.download(v["model"]), ctx.download(v["config"])) for v in ctx.manifest["voices"]]
    if ctx.dry_run:
        return ctx.step(f"Piper and the voices into {home} (dry run)")
    lib = home / "lib"
    shutil.rmtree(lib, ignore_errors=True)
    lib.mkdir(parents=True)
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as z:
            z.extractall(lib)
    pins = ctx.manifest["downloads"]
    ctx.step(f"Piper {pins['piper-tts']['version']} and onnxruntime {pins['onnxruntime']['version']} in {lib}")
    voices = home / "voices"
    shutil.rmtree(voices, ignore_errors=True)
    voices.mkdir(parents=True)
    for model, config in files:
        shutil.copyfile(model, voices / Path(model).name)
        shutil.copyfile(config, voices / Path(config).name)
    (voices / "ATTRIBUTION.txt").write_text(ATTRIBUTION)
    ctx.step(f"the voices: {', '.join(synth.voice_name(m) for m in synth.voices())}")
    return prove(ctx)


def prove(ctx, run=None):
    """Piper says each voice's greeting into a scratch file (never the operator's
    cache, and never through the station's choice: root must not open state.db)."""
    run = run or subprocess.run
    done = None
    for m in synth.voices():
        done = _prove(ctx, run, m)
    return done


def _prove(ctx, run, m):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "greeting.wav"
        r = run([synth.SYSTEM_PYTHON, "-m", "piper", "-m", str(m), "-f", str(out)],
                input=texts.render("speech.say.greeting", synth.voice_lang(m), name=synth.voice_name(m)), text=True, capture_output=True,
                timeout=synth.SYNTH_TIMEOUT_S, env={"PYTHONPATH": str(synth.home() / "lib"), "PATH": "/usr/bin:/bin"})
        if r.returncode != 0 or not out.is_file() or out.stat().st_size == 0:
            ctx.step(f"{synth.voice_name(m)} speaks", ok=False, error=_why(r))
            raise RuntimeError("Piper wrote no sound")
    return ctx.step(f"{synth.voice_name(m)} speaks: the greeting was synthesized")


def _why(r):
    """A signal named: SIGILL said only "no sound written" on .28 (2026-10-29)."""
    if r.returncode < 0:
        sig = signal.Signals(-r.returncode).name
        hint = ": this CPU lacks an instruction it uses" if sig == "SIGILL" else ""
        return f"Piper was stopped by {sig}{hint}"
    return (r.stderr or "no sound written").strip()[-200:]


def remove(ctx):
    for path in (synth.home(), paths.data_dir() / "speech" / "cache"):
        ctx.log(f"remove {path}")
        if not ctx.dry_run:
            shutil.rmtree(path, ignore_errors=True)
    ctx.step("speech removed: Piper, the voice and the cache; the quiet hours are kept")
