import http.client
import threading
import time

import pytest

from oasis.plugins.bench import audio


@pytest.fixture
def served():
    taps = audio.Taps()
    srv = audio.serve(taps, ("127.0.0.1", 0))
    yield taps, srv.server_address[1]
    srv.stopping = True
    srv.shutdown()
    srv.server_close()


def get(port, path, method="GET"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    c.request(method, path)
    return c, c.getresponse()


def test_no_run_is_404(served):
    taps, port = served
    _, r = get(port, "/audio")
    assert r.status == 404


def test_only_get(served):
    taps, port = served
    taps.open()
    for m in ("POST", "PUT", "DELETE"):
        _, r = get(port, "/audio", m)
        assert r.status == 405


def test_the_audio_streams_with_its_rate(served):
    taps, port = served
    taps.open()
    _, r = get(port, "/audio")
    assert r.status == 200 and r.getheader("X-Audio-Rate") == "48000"
    assert "X-Audio-Rate" in r.getheader("Access-Control-Expose-Headers")
    for _ in range(50):                 # the listener subscribes as the response starts
        taps.put(b"\x02\x00" * 10)
        time.sleep(0.01)
    assert r.read(20) == b"\x02\x00" * 10


def test_the_end_of_the_run_ends_the_stream(served):
    taps, port = served
    taps.open()
    _, r = get(port, "/audio")
    assert r.status == 200
    threading.Timer(0.3, taps.close).start()
    t0 = time.monotonic()
    r.read()                            # returns when the zero-length chunk arrives
    assert time.monotonic() - t0 < 3 and not taps.is_open()


def test_at_most_four_listeners():
    taps = audio.Taps()
    taps.open()
    subs = [taps.subscribe() for _ in range(4)]
    assert all(subs) and taps.subscribe() is None
    taps.unsubscribe(subs[0])
    assert taps.subscribe() is not None


def test_a_slow_listener_never_blocks_put():
    taps = audio.Taps()
    taps.open()
    taps.subscribe()                    # never read
    t0 = time.monotonic()
    for _ in range(1000):
        taps.put(b"\x00\x00" * 4800)
    assert time.monotonic() - t0 < 1.0


def test_a_port_in_use_is_none_not_a_crash():
    taps = audio.Taps()
    first = audio.serve(taps, ("127.0.0.1", 0))
    try:
        assert audio.serve(taps, ("127.0.0.1", first.server_address[1])) is None
    finally:
        first.shutdown()
        first.server_close()
