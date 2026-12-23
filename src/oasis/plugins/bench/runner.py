"""BENCH's one run: SWEEP (rtl_power, or the Pluto's own sweeper), TUNE (rtl_fm, or
the Pluto's IQ demodulated here, piped through Python into a decoder) or CALIBRATE.

Bench owns the processes and the view published as bench.run. Tests drive
tick() and replace clock; nothing here sleeps except the autostep thread.
"""
import collections
import copy
import logging
import os
import shutil
import subprocess
import threading
import time

from oasis.common import sdr
from oasis.plugins.bench import attempts, calibrate, plutosweep, store, sweep, tune, tuners
from oasis.plugins.bench import audio as audio_mod
from oasis.plugins.radio import direwolf
from oasis.state import client

LIVE = ("sweeping", "listening", "tuning", "calibrating")
TUNING = ("listening", "tuning")
HEARD = 20
LOG_LINES = 120       # direwolf's own lines kept for the panel
BLOCKS_KEPT = 1200    # 2 min of the pump's 0.1 s blocks (level, SNR), for the attempts' why
GROUP_MAX = 60        # lines held while DCD is on; a DCD stuck on lets them through
PEAK_BLOCKS = 10      # the SNR's peak over the last second
TICK_S = 0.25
GRACE_S = 3
SETTLE_S = 1.5        # gain/ppm/fir restart rtl_fm once, this long after the last change
TAKEN_CHECK_S = 30    # a TUNE sweep holds the dongle for up to ~2 h: STATION may assign it meanwhile
PIPE = subprocess.PIPE

CRASHED = {"key": "bench.run_crashed", "vars": {}}
_ASK = object()       # _restart's "ask the bus yourself"
log = logging.getLogger(__name__)

# Names reach the operator as keys (*_text), never as identifiers. Spelled out for test_texts.
_TOOL = {"sweep": "bench.tool.sweep", "tune": "bench.tool.tune", "cal": "bench.tool.cal"}
_PARAM = {"tool": "bench.param.tool", "mode": "bench.param.mode", "preset": "bench.param.preset",
          "freq_hz": "bench.param.freq_hz", "gain": "bench.param.gain", "ppm": "bench.param.ppm",
          "vol": "bench.param.vol", "fir": "bench.param.fir", "gains": "bench.param.gains",
          "ppms": "bench.param.ppms", "firs": "bench.param.firs", "step_s": "bench.param.step_s",
          "plan": "bench.param.plan", "seconds": "bench.param.seconds", "bw_hz": "bench.param.bw_hz",
          "ab": "bench.param.ab", "band": "bench.param.band", "deemph": "bench.param.deemph"}


def _bad_param(name):
    return client.Refused("bench.bad_param", param_text=_PARAM.get(name, name))


def _busy(tool):
    return client.Refused("bench.busy", tool_text=_TOOL.get(tool, tool))


def _bad(err):
    """A sweep/tune ValueError as the Refused the operator reads; codes spelled out for test_texts."""
    code = str(err)
    if code == "bench.no_serial":
        return client.Refused("bench.no_serial")
    if code == "bench.not_plugged":
        return client.Refused("bench.not_plugged")
    if code == "bench.not_answering":
        return client.Refused("bench.not_answering")
    return _bad_param(code)


def _bad_request(reason):
    """clamp_request's {"key", "vars"} as a Refused. *_text is one pass, so a
    reason with placeholders of its own gets its own code."""
    if reason["key"] == "bench.sweep.too_many_bins":
        return client.Refused("bench.too_many_bins", **reason["vars"])
    if reason["key"] == "bench.sweep.bad_dwell":
        return client.Refused("bench.bad_dwell", **reason["vars"])
    return client.Refused("bench.bad_request", reason_text=reason["key"])


def _end(proc):
    """terminate, GRACE_S, then kill. Never raises; True when the child is gone (reaped)."""
    if proc is None:
        return True
    try:
        proc.terminate()
        try:
            proc.wait(timeout=GRACE_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=GRACE_S)
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        return proc.poll() is not None
    except OSError:
        return False


def _close(f):
    try:
        if f is not None:
            f.close()
    except (OSError, ValueError):
        pass


class Pipeline:
    """rtl_fm -> pump (volume, our level, the SNR) -> decoder -> reader (parsed events, every line).
    Each block also goes to the audio taps, so a listener hears what the decoder hears."""

    def __init__(self, radio_argv, decoder_argv, decoder, vol, popen=subprocess.Popen, wrap=None, taps=None,
                 snr=None):
        self.radio_argv, self.decoder_argv, self.decoder = radio_argv, decoder_argv, decoder
        self._wrap = wrap               # the Pluto: its IQ demodulated here (radio.fm), read as rtl_fm's audio
        self._taps, self._snr = taps, snr
        self.vol = vol
        self.level = self.snr = None
        self._popen = popen
        self._block = tune.rate_for(decoder) // 10 * 2      # 0.1 s of int16, an even size
        self._events = collections.deque(maxlen=1000)
        self._log = collections.deque(maxlen=1000)            # (time read, line): every line direwolf printed
        self._blocks = collections.deque(maxlen=BLOCKS_KEPT)  # (time written, our level, SNR), each block
        self._lock = threading.Lock()
        self._radio = self._dec = self._pump = self._reader = None
        self._stopped = False
        self._stop_lock = threading.Lock()

    def start(self):
        self._radio = self._popen(self.radio_argv, stdout=PIPE, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
        try:
            self._dec = self._popen(self.decoder_argv, stdin=PIPE, stdout=PIPE,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        except Exception:
            _end(self._radio)
            raise
        self._pump = threading.Thread(target=self._pump_loop, name="bench-pump", daemon=True)
        self._reader = threading.Thread(target=self._read_loop, name="bench-reader", daemon=True)
        self._pump.start()
        self._reader.start()

    def _pump_loop(self):
        src, dst = self._radio.stdout, self._dec.stdin
        if self._wrap is not None:
            src = self._wrap(src)
        carry = b""
        try:
            while not self._stopped:
                chunk = src.read(self._block)
                if not chunk:
                    break
                # scale() drops an odd byte; carry it so samples stay aligned.
                data = carry + chunk
                cut = len(data) - len(data) % 2
                carry = data[cut:]
                if not cut:
                    continue
                out, self.level = tune.scale(data[:cut], self.vol)
                self.snr = self._snr(out) if self._snr is not None else None
                with self._lock:
                    self._blocks.append((time.time(), self.level, self.snr))
                dst.write(out)
                dst.flush()
                if self._taps is not None:
                    self._taps.put(out)
        except (OSError, ValueError):
            pass
        finally:
            _close(dst)       # EOF tells the decoder rtl_fm is gone

    def _read_loop(self):
        out = self._dec.stdout
        try:
            while True:
                line = out.readline()
                if not line:
                    break
                if isinstance(line, bytes):
                    line = line.decode("utf-8", "replace")
                ev = tune.parse(self.decoder, line)
                with self._lock:
                    if line.strip():
                        self._log.append((time.time(), line.rstrip()))
                    if ev is not None:
                        self._events.append(ev)
        except (OSError, ValueError):
            pass

    def lines(self):
        with self._lock:
            out = list(self._events)
            self._events.clear()
        return out

    def take_log(self):
        """[(t, line)]: what the decoder printed since the last ask."""
        with self._lock:
            out = list(self._log)
            self._log.clear()
        return out

    def blocks(self, t0, t1):
        """(our level, SNR) of each block written to the decoder between t0 and t1."""
        with self._lock:
            return [(lv, s) for t, lv, s in self._blocks if t0 <= t <= t1]

    def snr_peak(self):
        with self._lock:
            recent = [s for _, _, s in list(self._blocks)[-PEAK_BLOCKS:] if s is not None]
        return max(recent) if recent else None

    def set_vol(self, vol):
        self.vol = vol

    def alive(self):
        return all(p is not None and p.poll() is None for p in (self._radio, self._dec))

    def returncode(self):
        for p in (self._radio, self._dec):
            rc = p.poll() if p is not None else None
            if rc is not None:
                return rc
        return None

    def stop(self):
        """Both children ended and reaped; False when one is still alive after kill."""
        with self._stop_lock:
            if self._stopped:
                return self.gone()
            self._stopped = True
        _end(self._radio)
        _end(self._dec)
        for t in (self._pump, self._reader):
            if t is not None:
                t.join(1)
        # Close only what no thread still reads: a close under a blocked read can hang.
        if self._pump is None or not self._pump.is_alive():
            _close(self._radio and self._radio.stdout)
        if self._reader is None or not self._reader.is_alive():
            _close(self._dec and self._dec.stdout)
        return self.gone()

    def gone(self):
        return self.radio_gone() and self._gone(self._dec)

    def radio_gone(self):
        """rtl_fm, the dongle's holder, has exited."""
        return self._gone(self._radio)

    @staticmethod
    def _gone(p):
        try:
            return p is None or p.poll() is not None
        except OSError:
            return False


def _idle():
    return {"tool": None, "state": "idle", "serial": None, "started_at": None, "elapsed_s": None,
            "error": None, "sweep": None, "tune": None, "cal": None}


def _source(dongle, gain="auto", ppm=0):
    """The radio library's source for a bench SDR (numpy: imported only when one is opened)."""
    from oasis.plugins.radio import sources
    if dongle.get("kind") == "pluto":
        return sources.PlutoSource(gain=gain, ppm=ppm, rx=(dongle.get("params") or {}).get("rx") or 1)
    return sources.RtlSource(serial=dongle["serial"], gain=gain, ppm=ppm)


def _snr():
    """The SNR reader (numpy), or None without numpy: TUNE still runs, the why can't read it."""
    try:
        from oasis.plugins.bench import snr
    except ImportError:
        return None
    return snr.Snr()


class Bench:
    """One run at a time. _ctl serializes start/stop/set/tick; _lock guards the view;
    _pub sends snapshots in order. publish is never called under _lock."""

    def __init__(self, publish, devices, plugged, popen=subprocess.Popen, clock=time.monotonic,
                 which=shutil.which, run_dir="/run/oasis-bench", autostep=True, taps=None, audio=False,
                 snr=_snr, read_tuner=sdr.tuner, record=lambda device, tuner: None):
        self.publish, self.devices, self.plugged = publish, devices, plugged
        self.read_tuner, self.record = read_tuner, record      # identify: librtlsdr's read, kept on the device
        self._popen = popen
        self.clock, self.which, self.run_dir, self.autostep = clock, which, run_dir, autostep
        self._lock = threading.Lock()
        self._ctl = threading.Lock()
        self._pub = threading.Lock()
        self._view = _idle()
        self._run = 0
        self._t0 = self._t1 = None
        self._proc = self._pipe = self._thread = None
        self._wake = threading.Event()
        self._serial = self._kind = self._conf = None
        self._radio_kind = "rtl-sdr"     # the SDR's kind; _kind is the decoder's
        self._dongle = {}                # the SDR a TUNE runs on (the Pluto's port is in its params)
        self._packets = collections.deque()
        self._last_keepalive = self._last_pub = self._checked_at = None
        self._plan, self._index, self._base, self._step_s = [], 0, {}, tune.STEP_S
        self._step_t0, self._step_pkts, self._step_levels, self._step_dw = None, 0, [], []
        self._settle_at = self._ran = None
        self._stuck = {}      # serial -> a pipeline whose rtl_fm outlived kill
        self.taps = taps if taps is not None else audio_mod.Taps()
        self._audio = bool(audio)
        self._make_snr = snr             # () -> the SNR reader or None
        self._dwlog = collections.deque(maxlen=LOG_LINES)
        self._tries = attempts.Attempts(lambda t0, t1: self._pipe.blocks(t0, t1) if self._pipe is not None else [])
        self._group = []                 # the lines of the DCD still open
        self._since = None

    # ── the view ─────────────────────────────────────────────────────────────

    def view(self):
        with self._lock:
            v = copy.deepcopy(self._view)
            if self._t0 is not None:
                end = self._t1 if self._t1 is not None else self.clock()
                v["elapsed_s"] = int(end - self._t0)
        return v

    def _publish(self):
        with self._pub:
            v = self.view()
            try:
                self.publish(v)
            except Exception:       # a dropped bus must not kill a run; the daemon resends on reconnect
                pass

    def keepalive(self):
        with self._lock:
            self._last_keepalive = self.clock()
        return self.view()

    # ── start / stop / set ───────────────────────────────────────────────────

    def start(self, args):
        args = args or {}
        with self._ctl:
            with self._lock:
                if self._view["state"] in LIVE:
                    raise _busy(self._view["tool"])
            tool = args.get("tool")
            if tool not in ("sweep", "tune", "cal"):
                raise _bad_param("tool")
            serial = args.get("serial")
            if not serial:
                raise client.Refused("bench.no_serial")
            # An rtl_fm that outlived kill may still hold its dongle: that dongle waits until it is gone.
            stuck = self._stuck.get(serial)
            if stuck is not None:
                if not stuck.radio_gone():
                    raise client.Refused("bench.tune_stuck")
                del self._stuck[serial]
            dongle = tuners.pick(tuners.split(self.devices(), self.plugged()), serial)
            if tool == "sweep":
                self._start_sweep(args, dongle)
            elif tool == "cal":
                self._start_cal(args, dongle)
            else:
                self._start_tune(args, dongle)
        return self.view()

    def identify(self, args):
        """A free RTL-SDR's tuner chip as librtlsdr names it, kept on its device row (DIAG shows
        it later). It opens the dongle for a moment: never a held one, never during a run."""
        serial = str((args or {}).get("serial") or "")
        with self._ctl:
            with self._lock:
                if self._view["state"] in LIVE:
                    raise _busy(self._view["tool"])
            if serial in self._stuck:
                raise client.Refused("bench.tune_stuck")
            dongle = tuners.pick(tuners.split(self.devices(), self.plugged()), serial)
            index = sdr.pick_index(serial, self.plugged()) if dongle["kind"] == "rtl-sdr" else None
            name = self.read_tuner(index) if index is not None else None
            if name:
                self.record(dongle["device"], name)
        return {"serial": serial, "tuner": name}

    def stop(self):
        with self._ctl:
            with self._lock:
                live = self._view["state"] in LIVE
            if live:
                self._end_run("stopped", None)
        return self.view()

    def set(self, args):
        """Records a live change; never takes _ctl, so a web request never waits on a restart."""
        args = args or {}
        with self._lock:
            run, state = self._run, self._view["state"]
            live = self._view["tool"] == "tune" and state in TUNING
        if not live:
            return self.view()
        changes = {}
        for name in ("vol", "gain", "ppm", "fir"):
            if name in args:
                try:
                    changes[name] = tune.clamp(name, args[name], self._radio_kind)
                except ValueError as e:
                    raise _bad(e) from None
        reset = args.get("reset") is True
        # A TUNE sweep owns gain and ppm; the volume is the operator's, but in a VOL step.
        if state == "tuning" and (set(changes) - {"vol"} or ("vol" in changes and self._step_stage() == "vol")):
            raise _busy("tune")
        # The view shows the new values now; tick() restarts once they settle.
        with self._lock:
            same = self._run == run and self._view["state"] == state
            if same:
                self._view["tune"].update(changes)
                if set(changes) & {"gain", "ppm", "fir"}:
                    self._settle_at = self.clock() + SETTLE_S
                if reset:
                    self._dw_reset()
                    self._view["tune"]["dw"] = self._dw_view(self._pipe)
                pipe = self._pipe
        if not same:                # the run ended meanwhile
            return self.view()
        if "vol" in changes and pipe is not None:
            pipe.set_vol(changes["vol"])
        self._publish()
        return self.view()

    def _dw_reset(self):
        self._dwlog.clear()
        self._tries.reset()
        self._group = []
        self._since = int(time.time())

    def _dw_view(self, pipe):
        """The tries newest first, direwolf's lines, the count of each why, the SNR now."""
        summary = self._tries.summary()
        ok = summary.get("bench.why.decoded", 0) + summary.get("bench.why.marginal", 0)
        tries = self._tries.list()
        last = next((e for e in tries if e["result"] == "decoded"), None)
        return {"attempts": tries, "log": list(self._dwlog), "summary": summary,
                "dw_level": last["dw"] if last else None, "dw_tones": last["tones"] if last else None,
                "decoded": ok, "failed": sum(summary.values()) - ok, "since": self._since,
                "snr": pipe.snr if pipe is not None else None,
                "snr_peak": pipe.snr_peak() if pipe is not None else None}

    def _begin(self, view):
        """Install a new run's view (under _ctl)."""
        with self._lock:
            self._run += 1
            self._view = view
            self._t0, self._t1 = self.clock(), None
            self._wake = threading.Event()
            return self._run

    def _guarded(self, run, fn, *args):
        """A run thread's body: an unexpected exception ends the run, never leaves it live."""
        try:
            fn(*args)
        except Exception:
            log.exception("bench run crashed")
            with self._ctl:
                with self._lock:
                    mine = self._run == run and self._view["state"] in LIVE
                if mine:
                    self._end_run("failed", dict(CRASHED))

    def _end_run(self, state, error):
        """Finish the live run (under _ctl): children stopped first, then published."""
        with self._lock:
            self._view["state"], self._view["error"] = state, error
            self._t1 = self.clock()
            # A LISTEN's view says what rtl_fm last ran with, not a change still settling.
            t = self._view["tune"]
            if self._view["tool"] == "tune" and t["mode"] == "listen" and self._ran:
                t.update(self._ran)
            self._settle_at = None
            pipe, proc = self._pipe, self._proc
            self._proc = None
            self._wake.set()
        if pipe is not None:
            pipe.stop()
        _end(proc)
        self._publish()
        self.taps.close()

    # ── SWEEP ────────────────────────────────────────────────────────────────

    def _start_sweep(self, args, dongle):
        pid = args.get("preset") or None
        if pid is not None:
            p = sweep.preset(pid)
            if p is None:
                raise _bad_param("preset")
            lo, hi = p["lo_hz"], p["hi_hz"]
            step = args["step_hz"] if "step_hz" in args else p["step_hz"]     # any bin on any band
        else:
            lo, hi, step = args.get("lo_hz"), args.get("hi_hz"), args.get("step_hz")
        pluto = dongle.get("kind") == "pluto"
        bounds = (plutosweep.MIN_HZ, plutosweep.MAX_HZ) if pluto else (sweep.MIN_HZ, sweep.MAX_HZ)
        ok, req = sweep.clamp_request(lo, hi, step, args.get("dwell_s", sweep.DEFAULT_DWELL_S), bounds)
        if not ok:
            raise _bad_request(req)
        label = str(args.get("label") or "")[:60]
        serial = dongle["serial"]
        if pluto:
            gain, argv = plutosweep.clamp_gain(args.get("gain", plutosweep.DEFAULT_GAIN)), None
        else:
            gain = sweep.clamp_gain(args.get("gain", sweep.DEFAULT_GAIN_DB))
            try:
                argv = sweep.command(req["lo_hz"], req["hi_hz"], req["step_hz"], req["dwell_s"], serial, gain,
                                     device_args=sdr.device_args)
            except ValueError as e:
                raise _bad(e) from None
        record = {"serial": serial, "model": dongle.get("model"), "preset": pid, "label": label,
                  "lo_hz": req["lo_hz"], "hi_hz": req["hi_hz"], "step_hz": req["step_hz"], "req_step_hz": req["step_hz"],
                  "dwell_s": req["dwell_s"], "gain": gain}
        run = self._begin({**_idle(), "tool": "sweep", "state": "sweeping", "serial": serial,
                           "started_at": int(time.time()), "elapsed_s": 0,
                           "sweep": {k: record[k] for k in ("lo_hz", "hi_hz", "step_hz", "dwell_s", "gain", "label")}})
        self._publish()
        body = self._run_pluto_sweep if pluto else self._run_sweep
        self._thread = threading.Thread(target=self._guarded, args=(run, body, run, argv, record, dongle),
                                        name="bench-sweep", daemon=True)
        self._thread.start()

    def _run_sweep(self, run, argv, record, _dongle=None):
        out = None
        try:
            proc = self._popen(argv, stdout=PIPE, stderr=PIPE, text=True, start_new_session=True)
        except OSError:
            proc = None
        if proc is not None:
            with self._lock:
                mine = self._run == run and self._view["state"] == "sweeping"
                if mine:
                    self._proc = proc
            if not mine:            # stopped while rtl_power was starting
                _end(proc)
                return
            try:
                out, _err = proc.communicate(timeout=record["dwell_s"] + 30)
            except subprocess.TimeoutExpired:
                _end(proc)
            except (OSError, ValueError):
                pass
        self._finish_sweep(run, record, sweep.parse_csv(out) if out else None)

    def _run_pluto_sweep(self, run, _argv, record, dongle):
        """The Pluto's sweeper (plutosweep): one reader for every hop."""
        try:
            parsed = plutosweep.measure(_source(dongle, gain=record["gain"], ppm=(dongle.get("params") or {}).get("ppm") or 0),
                                        self._popen, record["lo_hz"], record["hi_hz"], record["step_hz"],
                                        record["dwell_s"], lambda: self._live(run, "sweeping"),
                                        lambda proc: self._hold(run, "sweeping", proc))
        except (OSError, ValueError, RuntimeError, ImportError):
            parsed = None
        self._finish_sweep(run, record, parsed)

    def _live(self, run, state):
        with self._lock:
            return self._run == run and self._view["state"] == state

    def _hold(self, run, state, proc):
        """A run thread's radio process, for STOP to end; ended now when the run already stopped."""
        with self._lock:
            mine = self._run == run and self._view["state"] == state
            if mine:
                self._proc = proc
        if not mine:
            _end(proc)

    def _finish_sweep(self, run, record, parsed):
        sid, error = None, None
        with self._lock:
            if self._run != run or self._view["state"] != "sweeping":
                return              # stopped meanwhile: save nothing
        if parsed is None:
            error = {"key": "bench.sweep.no_data", "vars": {}}
        else:
            try:
                sid = store.save_sweep(dict(record, at=int(time.time()), lo_hz=parsed["lo_hz"],
                                            step_hz=parsed["step_hz"], bins=parsed["bins"]))
            except (OSError, ValueError):
                error = {"key": "bench.sweep.not_saved", "vars": {}}
        with self._lock:
            if self._run != run or self._view["state"] != "sweeping":
                return              # stop() already said so
            self._proc = None
            self._t1 = self.clock()
            if sid is not None:
                self._view["state"] = "done"
                self._view["sweep"]["id"] = sid
            else:
                self._view["state"], self._view["error"] = "failed", error
        self._publish()

    # ── CALIBRATE ────────────────────────────────────────────────────────────

    def _start_cal(self, args, dongle):
        """How far the SDR hears a known signal off, measured with no correction (calibrate)."""
        radio = dongle.get("kind") or "rtl-sdr"
        try:
            freq = tune.clamp("freq_hz", args.get("freq_hz"), radio)
        except ValueError as e:
            raise _bad(e) from None
        seconds = args.get("seconds", calibrate.SECONDS[0])
        if seconds not in calibrate.SECONDS:
            raise _bad_param("seconds")
        try:
            bw = int(args.get("bw_hz"))
        except (TypeError, ValueError, OverflowError):
            raise _bad_param("bw_hz") from None
        if not calibrate.BW_RANGE[0] <= bw <= calibrate.BW_RANGE[1]:
            raise _bad_param("bw_hz")
        gain = args.get("gain", "auto")
        if gain != "auto":
            try:
                gain = tune.clamp("gain", gain, radio)
            except ValueError as e:
                raise _bad(e) from None
        if radio != "pluto":
            try:
                sweep.device_for(dongle["serial"], sdr.device_args)
            except ValueError as e:
                raise _bad(e) from None
        stored = (dongle.get("params") or {}).get("ppm")
        c = {"freq_hz": freq, "bw_hz": bw, "seconds": seconds, "gain": gain, "name": str(args.get("name") or "")[:40],
             "current_ppm": stored if isinstance(stored, int) else 0, "offset_hz": None, "error_ppm": None,
             "suggested_ppm": None, "snr_db": None, "spectrum": None}
        run = self._begin({**_idle(), "tool": "cal", "state": "calibrating", "serial": dongle["serial"],
                           "started_at": int(time.time()), "elapsed_s": 0, "cal": c})
        self._publish()
        self._thread = threading.Thread(target=self._guarded, args=(run, self._run_cal, run, dongle, c),
                                        name="bench-cal", daemon=True)
        self._thread.start()

    def _run_cal(self, run, dongle, c):
        try:
            got = calibrate.capture(_source(dongle, gain=c["gain"], ppm=0), self._popen, c["freq_hz"], c["seconds"],
                                    lambda: self._live(run, "calibrating"),
                                    lambda proc: self._hold(run, "calibrating", proc))
            found = calibrate.analyse(got[0], got[1], c["freq_hz"], c["bw_hz"]) if got else None
        except (OSError, ValueError, RuntimeError, ImportError):
            found = None
        with self._lock:
            if self._run != run or self._view["state"] != "calibrating":
                return              # stopped meanwhile
            self._proc = None
            self._t1 = self.clock()
            if found and "offset_hz" in found:
                self._view["cal"].update(found)
                self._view["state"] = "done"
            elif found:
                self._view["cal"]["snr_db"] = found["snr_db"]
                self._view["state"], self._view["error"] = "failed", {"key": "bench.cal.weak",
                                                                      "vars": {"snr": found["snr_db"], "min": calibrate.MIN_SNR_DB}}
            else:
                self._view["state"], self._view["error"] = "failed", {"key": "bench.cal.no_data", "vars": {}}
        self._publish()

    # ── TUNE ─────────────────────────────────────────────────────────────────

    def _start_tune(self, args, dongle):
        mode = args.get("mode", "listen")
        if mode not in ("listen", "sweep"):
            raise _bad_param("mode")
        radio = dongle.get("kind") or "rtl-sdr"
        if "fir" not in args and radio != "pluto":       # absent is not off: off is an explicit null
            raise _bad_param("fir")
        try:
            nums = {n: tune.clamp(n, args.get(n), radio) for n in ("freq_hz", "gain", "ppm", "vol", "fir")}
        except ValueError as e:
            raise _bad(e) from None
        if mode == "sweep":
            try:
                pick = tune.selection(args, radio)
            except ValueError as e:
                raise _bad(e) from None
        kind = tune.decoder(self.which)
        if kind is None:
            raise client.Refused("bench.no_decoder")
        if radio == "pluto" and kind != "direwolf":         # the Pluto's audio is 48 kHz: direwolf's
            raise client.Refused("bench.no_direwolf")
        serial = dongle["serial"]
        if radio != "pluto":
            try:
                sweep.device_for(serial, sdr.device_args)       # refuse now; each pipeline asks again
            except ValueError as e:
                raise _bad(e) from None
        self._serial, self._kind, self._radio_kind, self._dongle = serial, kind, radio, dongle
        self._conf = os.path.join(self.run_dir, "oasis-tune.conf")
        if kind == "direwolf":
            try:
                os.makedirs(self.run_dir, exist_ok=True)
                with open(self._conf, "w") as f:
                    f.write(tune.CONF)
            except OSError:
                raise client.Refused("bench.no_run_dir", path=self.run_dir) from None
        t = {"mode": mode, **nums, "decoder": kind, "level": None, "band": None, "demod": None,
             "rate_k": None, "errors": None, "decodes_30s": 0, "per_min": 0, "heard": [],
             "step": None, "of": None, "seconds_left": None, "results": [], "best": None,
             "plan": None, "step_s": None, "audio": self._audio}
        self._dw_reset()
        t["dw"] = self._dw_view(None)
        self.taps.open()
        self._packets.clear()
        self._last_pub = self._settle_at = self._ran = None
        if mode == "sweep":
            self._plan, self._index = tune.plan(pick["gains"], pick["ppms"], pick["firs"], pick["vols"]), 0
            self._step_s = pick["step_s"]
            self._base = {"gain": nums["gain"], "ppm": nums["ppm"], "fir": nums["fir"], "vol": nums["vol"]}
            # The run's own plan and step: a reloaded page draws this grid, not today's picker.
            t["plan"], t["step_s"] = [list(p) for p in self._plan], self._step_s
            self._apply_step(t)
            t["seconds_left"] = tune.seconds_left(len(self._plan), 0, 0, self._step_s)
        run = self._begin({**_idle(), "tool": "tune", "state": "listening" if mode == "listen" else "tuning",
                           "serial": serial, "started_at": int(time.time()), "elapsed_s": 0, "tune": t})
        self._step_pkts, self._step_levels, self._step_dw = 0, [], []
        self._pipe = None
        if not self._restart():
            return
        # After the restart: a slow stop of the old children must not eat the window.
        self._last_keepalive = self._step_t0 = self._checked_at = self.clock()
        self._publish()
        if self.autostep:
            self._thread = threading.Thread(target=self._guarded, args=(run, self._loop, run),
                                            name="bench-tune", daemon=True)
            self._thread.start()

    def _step_stage(self):
        return self._plan[self._index][0] if self._index < len(self._plan) else None

    def _apply_step(self, t):
        stage, value = self._plan[self._index]
        t["gain"] = value if stage == "gain" else self._base["gain"]
        t["ppm"] = value if stage == "ppm" else self._base["ppm"]
        t["fir"] = value if stage == "fir" else self._base["fir"]
        t["vol"] = value if stage == "vol" else self._base["vol"]
        t["step"], t["of"] = self._index + 1, len(self._plan)

    def _restart(self, holder=_ASK):
        """A new pipeline at the view's settings (under _ctl). False: the run failed.
        holder: tick's answer from _holder(), asked before _ctl so no bus call runs under it."""
        if self._pipe is not None:
            if holder is _ASK:
                holder = self._holder()
            if self._taken(holder):
                return False
        with self._lock:
            old, self._pipe = self._pipe, None
        # Never two rtl_fm on one dongle: the old pair is reaped before the new one spawns.
        if old is not None and not old.stop():
            if not old.radio_gone():
                self._stuck[self._serial] = old
            self._end_run("failed", {"key": "bench.tune.stuck", "vars": {}})
            return False
        with self._lock:
            t = dict(self._view["tune"])
        try:
            wrap = None
            if self._radio_kind == "pluto":
                from oasis.plugins.radio import fm
                src = _source(self._dongle, gain=t["gain"], ppm=t["ppm"])
                lo, rate = fm.tuning(t["freq_hz"])
                src.prepare(lo, rate)
                radio = src.argv(lo, rate)
                wrap = lambda out: fm.Demodulated(out, src)        # noqa: E731
            else:
                radio = tune.radio_argv(self._serial, t["freq_hz"], tune.rate_for(self._kind), t["gain"],
                                        t["ppm"], t["fir"], device_args=sdr.device_args)
            pipe = Pipeline(radio, tune.decoder_argv(self._kind, self._conf), self._kind, t["vol"], self._popen, wrap,
                            taps=self.taps, snr=self._make_snr())
            pipe.start()
        except (OSError, ValueError, RuntimeError, ImportError):
            self._end_run("failed", {"key": "bench.tune.exited", "vars": {"rc": -1}})
            return False
        with self._lock:
            self._pipe = pipe
            self._ran = {k: t[k] for k in ("gain", "ppm", "fir")}
            v = self._view["tune"]
            pipe.set_vol(v["vol"])              # a volume set during the restart
            if all(v[k] == t[k] for k in ("gain", "ppm", "fir")):
                self._settle_at = None          # a change already started: no second restart
        return True

    def _holder(self, serial=None):
        """The services now holding the run's dongle, or None. A bus call: no lock needed."""
        self._checked_at = self.clock()
        try:
            split = tuners.split(self.devices(), self.plugged())
        except Exception:           # a lost bus is no evidence: the next check asks again
            return None
        for t in split["held"]:
            if t["serial"] == (serial or self._serial):
                return ", ".join(t["services"])
        return None

    def _taken(self, holder):
        """True when holder names a service, and the run is ended (under _ctl)."""
        if holder is None:
            return False
        self._end_run("failed", {"key": "bench.taken", "vars": {"serial": self._serial, "services": holder}})
        return True

    def _loop(self, run):
        while True:
            with self._lock:
                if self._run != run or self._view["state"] not in TUNING:
                    return
                wake = self._wake
            self.tick()
            wake.wait(TICK_S)

    def tick(self):
        """One step of a TUNE run: drain events, update the view, check idle, death and step end."""
        now = self.clock()
        with self._lock:
            run, serial, state = self._run, self._serial, self._view["state"]
            check = self._checked_at is not None and now - self._checked_at >= TAKEN_CHECK_S
            due = ((self._settle_at is not None and now >= self._settle_at) or check
                   or (state == "tuning" and self._step_t0 is not None and now - self._step_t0 >= self._step_s))
            due = due and self._view["tool"] == "tune" and state in TUNING
        holder = self._holder(serial) if due else _ASK        # the bus call, before _ctl
        with self._ctl:
            with self._lock:
                state = self._view["state"]
                if self._view["tool"] != "tune" or state not in TUNING or self._pipe is None:
                    return
                pipe = self._pipe
                if self._run != run:
                    holder = _ASK               # asked for another run: no answer this tick
                settle = self._settle_at is not None and now >= self._settle_at
                if settle:
                    self._settle_at = None
            events, logs = pipe.lines(), pipe.take_log()
            with self._lock:
                t = self._view["tune"]
                before = copy.deepcopy(t)
                self._absorb(t, events, pipe.level, now, state)
                self._absorb_log(t, logs, pipe)
                changed = t != before
            if not pipe.alive():
                self._end_run("failed", {"key": "bench.tune.exited", "vars": {"rc": pipe.returncode()}})
            elif settle:
                self._packets.clear()
                if self._restart(holder):
                    self._publish()
            elif check and holder is not _ASK and self._taken(holder):
                pass                # _taken ended the run
            elif state == "tuning" and now - self._step_t0 >= self._step_s:
                self._next_step(holder)
            elif changed and (self._last_pub is None or now - self._last_pub >= 1):
                self._last_pub = now
                self._publish()

    def _absorb(self, t, events, level, now, state):
        """Fold one tick's events into the tune view (under _lock)."""
        if level is not None:
            t["level"], t["band"] = level, tune.level_band(level)
            if state == "tuning":
                self._step_levels.append(level)
        for ev in events:
            if isinstance(ev, tune.Level):
                t["demod"] = [ev.lo, ev.hi]
                if state == "tuning":
                    self._step_dw.append(ev.level)
            elif isinstance(ev, tune.Stat):
                t["rate_k"], t["errors"] = ev.rate_k, ev.errors
            elif isinstance(ev, tune.Packet):
                self._packets.append(now)
                self._step_pkts += 1
                t["heard"] = [{"at": int(time.time()), "src": ev.src, "dest": ev.dest, "path": ev.path,
                               "level": level, "step": t["step"]}] + t["heard"][:HEARD - 1]
        while self._packets and self._packets[0] < now - tune.WINDOW_S:
            self._packets.popleft()
        t["decodes_30s"] = len(self._packets)
        t["per_min"] = len(self._packets) * 60 // tune.WINDOW_S
        if state == "tuning":
            t["seconds_left"] = tune.seconds_left(len(self._plan), self._index, now - self._step_t0, self._step_s)

    def _absorb_log(self, t, logs, pipe):
        """direwolf's lines into the log and the tries (under _lock). A DCD's lines wait for
        its close: one that held no frame becomes one line. The 2 s stats are the bar's."""
        for at, line in logs:
            ev = direwolf.parse(line)
            if isinstance(ev, tune.Stat):
                continue
            opening = isinstance(ev, direwolf.Dcd) and ev.on and self._tries.open_id is None
            closed = self._tries.feed(at, ev) if ev is not None else None
            if self._tries.open_id is None and closed is None and not opening:
                self._dwlog.append({"t": at, "text": line, "id": None, "kind": ""})
                continue
            kind = "pk" if isinstance(ev, tune.Packet) else "dcd" if isinstance(ev, direwolf.Dcd) else ""
            self._group.append({"t": at, "text": line, "id": self._tries.open_id or (closed or {}).get("id"),
                                "kind": kind})
            if closed is not None:
                self._flush(closed)
            elif len(self._group) > GROUP_MAX:
                self._dwlog.extend(self._group)
                self._group = []
        t["dw"] = self._dw_view(pipe)

    def _flush(self, closed):
        """A closed DCD's lines into the log; one that held nothing is one line, its length."""
        group, self._group = self._group, []
        if closed["result"] == "failed" and not any(g["kind"] == "pk" for g in group):
            self._dwlog.append({"t": closed["at"], "text": None, "id": closed["id"], "kind": "fail", "ms": closed["ms"]})
        else:
            self._dwlog.extend(group)

    def _next_step(self, holder=_ASK):
        """Close the step, rank a stage after its last step (the next stage runs at its best), then next or done."""
        stage, value = self._plan[self._index]
        levels, dws = self._step_levels, self._step_dw
        with self._lock:
            t = self._view["tune"]
            # direwolf's own level ranks VOL: ours moves with VOL and says nothing on FM.
            t["results"].append([stage, value, self._step_pkts,
                                 round(sum(levels) / len(levels)) if levels else 0,
                                 round(sum(dws) / len(dws)) if dws else None])
            self._index += 1
            finished = self._index >= len(self._plan)
            if not finished and self._plan[self._index][0] != stage:
                r = tune.rank(t["results"])
                if tune.ranked(r, stage):
                    self._base[stage] = r[stage]
            if finished:
                t["best"] = self._best(t["results"])
                if t["best"]:
                    t["gain"], t["ppm"], t["fir"], t["vol"] = (t["best"]["gain"], t["best"]["ppm"],
                                                               t["best"]["fir"], t["best"]["vol"])
                t["seconds_left"] = 0
            else:
                self._apply_step(t)
                t["seconds_left"] = tune.seconds_left(len(self._plan), self._index, 0, self._step_s)
                # decodes_30s and per_min describe this step, not the last one.
                self._packets.clear()
                t["decodes_30s"] = t["per_min"] = 0
                self._step_pkts, self._step_levels, self._step_dw = 0, [], []
        if finished:
            self._end_run("done", None)
            return
        if self._restart(holder):
            self._step_t0 = self.clock()
            self._publish()

    def _best(self, results):
        r = tune.rank(results)
        if r is None:
            return None
        gain = r["gain"] if r["gain"] is not None else self._base["gain"]
        ppm = r["ppm"] if r["ppm"] is not None else self._base["ppm"]
        fir = r["fir"] if tune.ranked(r, "fir") else self._base["fir"]
        vol = r["vol"] if tune.ranked(r, "vol") else self._base["vol"]
        # per_min and level are the last scored stage's winner: it ran at every earlier best.
        if tune.ranked(r, "vol"):
            stage = "vol"
        elif tune.ranked(r, "fir"):
            stage = "fir"
        elif tune.ranked(r, "ppm"):
            stage = "ppm"
        else:
            stage = "gain"
        value = r[stage]
        row = next(x for x in results if x[0] == stage and x[1] == value)
        return {"gain": gain, "ppm": ppm, "fir": fir, "vol": vol, "per_min": round(row[2] * 60 / self._step_s),
                "level": row[3]}
