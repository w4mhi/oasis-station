"""Read-only FM channels. Each active pair shares one worker and one wideband tap."""
import threading

import numpy as np

from oasis.plugins.radio import chain, dsp, levels
from oasis.plugins.radio.engine import LEVEL_EMA, SPECTRUM_FFT, Subscriber, SQUELCH_OPEN_FLOOR

MAX_CHANNELS = 3
MAX_LISTENERS = 12


def catalogue(state, memories, kept):
    if not state:
        return {}
    center, rate, tuned, mode = state
    rows = {}

    def add(hz, mode, label, source):
        if mode in ("NFM", "WFM") and 2 * abs(hz - center) + levels.BANDWIDTH[mode] <= rate:
            rows.setdefault((hz, mode), dict(hz=hz, mode=mode, label=label, source=source))

    for bank in ("stored", "presets"):
        for item in memories.get(bank, []):
            add(item["f"], item["mode"], item["label"], bank)
    for hz in kept:
        add(hz, "NFM", "", "scan")
    add(tuned, mode, "", "dial")
    return rows


class Channel:
    def __init__(self, tap, state, key):
        self.tap = tap
        self.center, rate = state[:2]
        self.hz, mode = key
        self.chain = chain.Chain(rate, mode, self.hz - self.center)
        self.gate = dsp.Squelch()
        self.window = np.hanning(SPECTRUM_FFT).astype(np.float32)
        self.baseline = None
        self.listeners = set()

    def process(self, iq, engine):
        audio, rf = self.chain.process(iq)
        threshold = SQUELCH_OPEN_FLOOR
        if engine.squelch_db:
            # Calibrate from the same samples as the RF gate, never a previous dial frame.
            spec = dsp.spectrum(iq, self.window)
            span, bw = self.chain.sample_rate, self.chain.bandwidth
            floor = levels.floor_db(spec, levels.bins_for(bw, span, spec.size))
            power = levels.channel_db(spec, self.center, span, self.hz, bw)
            baseline = floor + dsp.channel_power_db(rf) - power
            if self.baseline is None:
                self.baseline = baseline
            else:
                self.baseline += LEVEL_EMA * (baseline - self.baseline)
            threshold = self.baseline + engine.squelch_db
        return self.gate(audio, self.chain.audio_rate, rf, threshold)


class Channels:
    def __init__(self, server):
        self.server = server
        self.engine = server.engine
        self.lock = threading.Lock()
        self.active = {}
        self._catalogue = None
        self._catalogue_lock = threading.Lock()

    def rows(self, state):
        # Memory and scan updates replace their collections as a unit.
        with self._catalogue_lock:
            banks, kept = self.server.banks, self.server.scan["kept"]
            old = self._catalogue
            if old is None or state != old[0] or banks is not old[1] or kept is not old[2]:
                self._catalogue = state, banks, kept, catalogue(state, banks, kept)
            return self._catalogue[3]

    def subscribe(self, key):
        with self.lock:
            state = self.engine.wideband_state()
            if key not in self.rows(state):
                raise ValueError
            if sum(len(ch.listeners) for ch in self.active.values()) >= MAX_LISTENERS:
                raise OverflowError
            channel = self.active.get(key)
            if channel and not self.engine.wideband_active(channel.tap):
                self._close(key, channel)
                channel = None
            if not channel:
                if len(self.active) >= MAX_CHANNELS:
                    raise OverflowError
                tap = self.engine.subscribe_wideband(*state[:2])
                if tap is None:
                    raise ValueError
                channel = self.active[key] = Channel(tap, state, key)
                threading.Thread(target=self._run, args=(key, channel),
                                 name="rx-channel", daemon=True).start()
            listener = Subscriber()
            channel.listeners.add(listener)
            return listener

    def _close(self, key, channel):
        if self.active.get(key) is channel:
            del self.active[key]
            self.engine.unsubscribe_wideband(channel.tap)
            channel.listeners.clear()

    def unsubscribe(self, key, listener):
        with self.lock:
            channel = self.active.get(key)
            if channel:
                channel.listeners.discard(listener)
                if not channel.listeners:
                    self._close(key, channel)

    def valid(self, key, listener):
        with self.lock:
            channel = self.active.get(key)
            return bool(channel and listener in channel.listeners and self.engine.wideband_active(channel.tap))

    def _run(self, key, channel):
        try:
            while not self.server.stopping and self.engine.wideband_active(channel.tap):
                iq = channel.tap.get(timeout=0.25)
                if key not in self.rows(self.engine.wideband_state()):
                    break
                if iq is None:
                    continue
                audio = channel.process(iq, self.engine)
                with self.lock:
                    for listener in channel.listeners:
                        listener.push((channel.chain.audio_rate, audio))
        finally:
            with self.lock:
                self._close(key, channel)
