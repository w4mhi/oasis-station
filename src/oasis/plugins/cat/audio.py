"""The CAT radio's audio for the console: its USB sound card, captured while
someone listens, as RADIO's :8090 serves an SDR's (raw s16le mono, its rate in
X-Audio-Rate).

The card is found by its USB position: a sibling of the radio's CAT port on
the radio's own hub (the IC-705: hub 3-1, CAT 3-1.2, sound 3-1.4 on .46), never
by its name: a PCM2901 is in many radios and the SignaLink.

The IC-705 sends its USB audio unsquelched (its USB AF SQL menu is off by
default: -22 dBFS of hiss with the squelch closed, .46 2026-10-16), so the
audio is gated by the squelch's state oasis-cat already reads."""
import queue
import subprocess
import threading
import time
from pathlib import Path

from oasis.common import hardware, usbaudio
from oasis.plugins.cat import names

RATE = 24000                    # mono: voice and data to 12 kHz
CHUNK = RATE * 2 // 10          # 100 ms of s16le
IDLE_S = 5                      # the capture stops this long after the last listener goes
QUEUE = 20                      # 2 s: a listener further behind is dropped and redials


def pcm(card, sys_root="/sys"):
    """What arecord opens: the card's shared capture when the plugin named the
    card (Direwolf may hold it too), else the card itself."""
    try:
        name = (Path(sys_root) / "class" / "sound" / f"card{card}" / "id").read_text().strip()
    except OSError:
        name = ""
    kind = next((k for k, spec in hardware.kinds().items() if spec.get("plugin") == "cat" and names.card_id(k) == name), None)
    if kind:
        return names.shared_pcm(kind)
    return f"{names.SHARED_BY_INDEX}:{card}" if name else f"plughw:{card},0"   # a DigiRig's: shared by its number


def find_card(tty, sys_root="/sys"):
    """The ALSA card index of the sound card on the same USB hub as the CAT tty, or None."""
    return usbaudio.card_beside(tty, sys_root)


class Capture:
    """One arecord for every listener, started by the first and stopped after the last.

    card: the card's index, or a function finding it, asked at each start: the
    sound card enumerates after the CAT port, so oasis-cat may start before it
    is there. is_open() says whether the squelch is open; closed, listeners get
    silence."""

    def __init__(self, card, is_open=lambda: True, run=subprocess.Popen, clock=time.monotonic, pcm=lambda n: f"plughw:{n},0",
                 prepare=lambda n: None):
        self.find, self.pcm, self.prepare = (card if callable(card) else (lambda: card)), pcm, prepare
        self.card, self.is_open, self.run, self.clock = None, is_open, run, clock
        self.listeners, self.lock = set(), threading.Lock()
        self.proc, self.last_left = None, None

    def listen(self):
        """A listener's queue, or None when there is no sound card beside the radio."""
        q = queue.Queue(QUEUE)
        with self.lock:
            if self.proc is None:
                self.card = self.find()
                if self.card is None:
                    return None
                self._start()
            self.listeners.add(q)
        return q

    def leave(self, q):
        with self.lock:
            self.listeners.discard(q)
            if not self.listeners:
                self.last_left = self.clock()

    def _start(self):
        self.prepare(self.card)
        self.proc = self.run(["arecord", "-q", "-D", self.pcm(self.card), "-f", "S16_LE", "-r", str(RATE),
                              "-c", "1", "-t", "raw", "--buffer-time=200000"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True, name="cat-audio").start()

    def _pump(self, proc):
        silence = bytes(CHUNK)
        while True:
            chunk = proc.stdout.read(CHUNK)
            if not chunk:
                break
            out = chunk if self.is_open() else silence[:len(chunk)]
            with self.lock:
                for q in list(self.listeners):
                    try:
                        q.put_nowait(out)
                    except queue.Full:
                        self.listeners.discard(q)         # too slow: it redials
                idle = not self.listeners and self.last_left is not None and self.clock() - self.last_left > IDLE_S
                if idle:
                    self.proc = None
            if idle:
                proc.terminate()
                break
        with self.lock:
            if self.proc is proc:
                self.proc = None
            for q in list(self.listeners):               # the stream ends; the player redials
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass


def set_gain(gain, run=subprocess.run):
    """A DigiRig's CM108 capture (its `rx_gain`), set before each capture: it comes back
    at gain 16 with AGC on after a replug, which clipped the IC-7000's ACC audio (.46,
    2026-10-18: gain 0 -19.5 dBFS RMS, unclipped). None leaves the card alone."""
    def apply(card):
        if gain is None or card is None:
            return
        for name, value in (("Auto Gain Control", "off"), ("Mic Capture Volume", str(gain))):
            run(["amixer", "-q", "-c", str(card), "cset", f"name={name}", value], check=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return apply
