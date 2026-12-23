"""Listening to an NWR channel: oasis-nwr's audio on :8089 (plugins/nwr/listen.py)."""
import http.client
import queue
import threading

import pytest

from oasis.plugins.nwr import listen


def test_the_channel_list_is_captures():
    np = pytest.importorskip("numpy")  # noqa: F841
    from oasis.plugins.nwr import capture
    assert listen.CHANNELS_HZ == tuple(hz for _, hz in capture.CHANNELS)
    assert listen.AUDIO_HZ == capture.AUDIO_HZ


def test_the_followed_channel_is_heard_from_the_decoders_audio():
    ls = listen.Listeners()
    q = ls.add(162_550_000)
    ls.feed(iq=None, followed_hz=162_550_000, followed_pcm=b"\x01\x00", rate=0, lo=0)
    assert q.get_nowait() == b"\x01\x00"
    assert ls.chains == {}                          # no second demodulator for it


def test_another_channel_gets_its_own_chain_only_while_listened(monkeypatch):
    made = []

    class FakeChain:
        def __init__(self, hz, rate, lo):
            made.append(hz)

        def __call__(self, iq):
            return b"\x02\x00"
    import sys
    import types

    import oasis.plugins.nwr as nwr
    fake = types.SimpleNamespace(Chain=FakeChain)
    # Both doors of the import: with numpy the real module is already loaded and
    # attached to its package, which `from oasis.plugins.nwr import capture` reads first.
    monkeypatch.setitem(sys.modules, "oasis.plugins.nwr.capture", fake)
    monkeypatch.setattr(nwr, "capture", fake, raising=False)
    ls = listen.Listeners()
    q = ls.add(162_400_000)
    ls.feed(iq="iq", followed_hz=162_550_000, followed_pcm=b"x", rate=1, lo=0)
    ls.feed(iq="iq", followed_hz=162_550_000, followed_pcm=b"x", rate=1, lo=0)
    assert made == [162_400_000] and q.qsize() == 2
    ls.remove(162_400_000, q)
    assert ls.wanted() == [] and ls.chains == {}


def test_a_slow_listener_loses_the_oldest_never_stalls():
    ls = listen.Listeners()
    q = ls.add(162_550_000)
    for i in range(listen.QUEUE_BLOCKS + 5):
        ls.feed(None, 162_550_000, bytes([i]), 0, 0)
    assert q.qsize() == listen.QUEUE_BLOCKS
    assert q.get_nowait() == bytes([5])


@pytest.fixture
def server():
    ls = listen.Listeners()
    srv = listen.serve(ls, port=0)
    yield ls, srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def test_the_stream_answers_this_hosts_pages_and_a_known_channel_only(server):
    ls, port = server
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", "/audio?hz=123", headers={"Origin": "http://127.0.0.1:8083"})
    assert c.getresponse().status == 404
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", "/audio?hz=162550000", headers={"Origin": "http://127.0.0.1:8083"})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("X-Audio-Rate") == "22050"
    assert r.getheader("Access-Control-Allow-Origin") == "http://127.0.0.1:8083"
    for _ in range(50):
        if ls.wanted():
            break
        threading.Event().wait(0.02)
    ls.feed(None, 162_550_000, b"\x05\x00", 0, 0)
    assert r.read(2) == b"\x05\x00"                      # http.client undoes the chunking
    c.close()


def test_another_sites_page_is_not_granted(server):
    _, port = server
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", "/audio?hz=162550000", headers={"Origin": "http://evil.example"})
    r = c.getresponse()
    assert r.getheader("Access-Control-Allow-Origin") is None
    c.close()


def test_the_squelch_opens_above_the_band_and_shuts_with_hysteresis():
    ls = listen.Listeners()
    hz = 162_550_000
    q = ls.add(hz)
    band = {h: -60.0 for h in listen.CHANNELS_HZ}

    def heard(db):
        ls.feed(None, hz, b"\x07\x07", 0, 0, {**band, hz: -60.0 + db})
        return q.get_nowait()
    assert heard(0.5) == b"\x00\x00"                # an empty channel: silence, same length
    assert heard(3.0) == b"\x07\x07"                # opens at 3 dB
    assert heard(2.2) == b"\x07\x07"                # held above 2 dB
    assert heard(1.5) == b"\x00\x00"                # shut below
    ls.feed(None, hz, b"\x07\x07", 0, 0, {})        # not measured yet: shut
    assert q.get_nowait() == b"\x00\x00"


def test_the_decoders_own_audio_is_never_squelched_by_this():
    ls = listen.Listeners()
    pcm = b"\x09\x00"
    ls.feed(None, 162_550_000, pcm, 0, 0, {})       # no listener: nothing to do, nothing changed
    assert pcm == b"\x09\x00"
