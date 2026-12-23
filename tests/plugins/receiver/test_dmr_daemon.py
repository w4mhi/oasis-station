"""oasis-dmr end to end (plugins/receiver/dmr.py): a fake receiver (its /spectrum's
mode, its /audio) and a fake DSD-FME (call lines on stderr, stereo voice on stdout).
Made-up IDs."""
import http.client
import json
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler

import pytest

from oasis.plugins.receiver import dmr, dmr_ids

FAKE_DSD = """#!{python} -I
import sys, threading, time
threading.Thread(target=lambda: [None for _ in iter(lambda: sys.stdin.buffer.read(4096), b"")], daemon=True).start()
for i in range(4):
    sys.stderr.write("12:00:00 Sync: +DMR MS/DM MODE/MONO | Color Code=01 | VC* \\n")
    sys.stderr.write(" SLOT 1 TGT=91 SRC=3100001 Group Call \\n")
    sys.stderr.flush()
    sys.stdout.buffer.write(b"\\x10\\x00\\x20\\x00" * 800)     # left 16, right 32
    sys.stdout.buffer.flush()
    time.sleep(0.2)
time.sleep(60)
"""


class FakeReceiver(BaseHTTPRequestHandler):
    mode = "DMR"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        try:
            while True:
                if self.path == "/spectrum":
                    self.wfile.write((json.dumps({"mode": FakeReceiver.mode}) + "\n").encode())
                else:
                    self.wfile.write(b"\0" * 9600)
                self.wfile.flush()
                time.sleep(0.1)
        except OSError:
            pass


@pytest.fixture
def station(tmp_path, monkeypatch):
    fake = tmp_path / "dsd-fme"
    fake.write_text(FAKE_DSD.format(python=sys.executable))
    fake.chmod(0o755)
    monkeypatch.setattr(dmr, "DSD", str(fake))
    rx = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeReceiver)
    rx.daemon_threads = True
    rx.handle_error = lambda *a: None                           # a client hanging up is not a failure here
    threading.Thread(target=rx.serve_forever, daemon=True).start()
    (tmp_path / "user" / "dmr").mkdir(parents=True)
    (tmp_path / "user" / "dmr" / "c.csv").write_text('"Radio ID","Callsign","Name","Country"\n3100001,N0CALL,Ann,United States\n')
    names = dmr_ids.Names(where=tmp_path / "user" / "dmr", dest=tmp_path / "ids.db")
    st = dmr.Station(names=names, rx_port=rx.server_address[1])
    srv = dmr.serve(st, port=0, bind="127.0.0.1")
    FakeReceiver.mode = "DMR"
    yield st, srv.server_address[1]
    st.stopping = True
    st.stop()
    srv.shutdown()
    rx.shutdown()


def events(port, want, timeout=8.0):
    """The SSE events until one of kind `want` (or the time is up)."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    c.request("GET", "/events", headers={"Origin": "http://127.0.0.1:8083"})
    r = c.getresponse()
    assert r.getheader("Access-Control-Allow-Origin") == "http://127.0.0.1:8083"
    seen, end = [], time.monotonic() + timeout
    while time.monotonic() < end:
        line = r.readline().decode()
        if line.startswith("data: "):
            seen.append(json.loads(line[6:]))
            if seen[-1]["kind"] == want:
                break
    c.close()
    return seen


def test_a_call_is_decoded_named_and_ends(station):
    st, port = station
    seen = events(port, "call")
    assert seen[0]["kind"] == "hello"
    call = seen[-1]["call"]
    assert (call["tg"], call["src"], call["cc"], call["call"], call["name"]) == (91, 3100001, 1, "N0CALL", "Ann")
    assert any(e["kind"] == "slots" and e["slots"]["1"] for e in seen)


def test_the_voice_is_one_slot_or_both_at_8_khz(station):
    st, port = station
    time.sleep(1.0)
    got = {}
    for ts in ("1", "2", "both"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", f"/audio?ts={ts}")
        r = c.getresponse()
        assert r.getheader("X-Audio-Rate") == "8000"
        got[ts] = r.read(1600)
        c.close()
    assert set(got["1"]) <= {0, 16} and set(got["2"]) <= {0, 32} and set(got["both"]) <= {0, 24}


def test_leaving_dmr_stops_the_decoder(station):
    st, port = station
    end = time.monotonic() + 5
    while st.proc is None and time.monotonic() < end:
        time.sleep(0.1)
    assert st.proc is not None
    FakeReceiver.mode = "NFM"
    end = time.monotonic() + 5
    while st.proc is not None and time.monotonic() < end:
        time.sleep(0.1)
    assert st.proc is None
