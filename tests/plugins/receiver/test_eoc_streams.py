"""Drive the HTTP audio paths with one synthetic RTL sample stream."""
import time
from contextlib import ExitStack
from urllib.request import urlopen

import pytest

np = pytest.importorskip("numpy")

from oasis.plugins.radio.engine import BLOCK_SAMPLES, Engine
from oasis.plugins.receiver.daemon import serve


def test_two_eoc_channels_and_primary_dial_are_independent():
    engine = Engine(serial="fake", center_hz=145_500_000, mode="NFM")
    initial = engine.center_hz, engine.tuned_hz, engine.chain.mode
    tones = [(-360_000, "NFM", 750, 3_000), (250_000, "WFM", 1500, 50_000),
             (engine.tuned_hz - engine.center_hz, "NFM", 2250, 3_000)]
    server = serve(engine, port=0, bind="127.0.0.1", publish=False)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    server.banks = {"stored": [dict(f=engine.center_hz + shift, mode=mode, label=mode)
                               for shift, mode, _, _ in tones[:2]]}
    engine.set_squelch_db(4)
    samples = 0

    def feed():
        nonlocal samples
        t = (np.arange(BLOCK_SAMPLES) + samples) / engine.sample_rate
        samples += BLOCK_SAMPLES
        iq = sum(0.23 * np.exp(1j * (2 * np.pi * shift * t + dev / hz * np.sin(2 * np.pi * hz * t)))
                 for shift, _, hz, dev in tones).astype(np.complex64)
        raw = (127.5 + iq.view(np.float32) * 127).astype(np.uint8).tobytes()
        engine._process(raw, time.monotonic())

    try:
        feed()
        with ExitStack() as stack:
            paths = [f"/channel-audio?hz={engine.center_hz + shift}&mode={mode}"
                     for shift, mode, _, _ in tones[:2]] + ["/audio"]
            streams = [stack.enter_context(urlopen(base + path, timeout=4)) for path in paths]
            for _ in range(10):
                feed()
                time.sleep(0.03)
            for stream, (_, _, hz, _) in zip(streams, tones):
                rate = int(stream.headers["X-Audio-Rate"])
                audio = np.frombuffer(stream.read(30_000), dtype="<i2")[1500:]
                power = abs(np.fft.rfft(audio * np.hanning(len(audio))))
                peak = np.fft.rfftfreq(len(audio), 1 / rate)[np.argmax(power)]
                assert abs(peak - hz) < 10
            assert (engine.center_hz, engine.tuned_hz, engine.chain.mode) == initial
        deadline = time.monotonic() + 3
        while (engine._wide or engine._subs) and time.monotonic() < deadline:
            feed()
            time.sleep(0.03)
        assert not engine._wide and not engine._subs
    finally:
        server.stopping = True
        server.shutdown()
        server.server_close()
