"""services/receiver/common/daemon.py -- the receiver's HTTP contract.

Runs a REAL server against a REAL engine whose subprocess is a fake, so the
contract is tested end to end with no dongle and no systemd.
"""
import pytest  # noqa: E402

# The DSP runs on the system Python with Debian's python3-numpy; the project
# venv has none, so these run where numpy is (the Pi, a numpy venv) and skip here.
pytest.importorskip("numpy")

import json
import unittest
import urllib.error
import urllib.request

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:                                   # pragma: no cover
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from oasis.plugins.receiver import daemon as D
    from oasis.plugins.radio import engine as E


class _Stream:
    def __init__(self, data=b""):
        self._data, self._pos, self.closed = data, 0, False

    def read(self, n):
        if self.closed:
            return b""
        take = min(n, 4096, len(self._data) - self._pos)
        if take <= 0:
            return b""
        out = self._data[self._pos:self._pos + take]
        self._pos += take
        return out

    def readline(self):
        return b""

    def close(self):
        self.closed = True


class _Proc:
    def __init__(self):
        self.stdout, self.stderr = _Stream(), _Stream()

    def terminate(self):
        self.stdout.close()

    kill = terminate

    def wait(self, timeout=None):
        return 0


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ReduceTests(unittest.TestCase):
    def test_it_keeps_peaks_rather_than_averaging_them_away(self):
        # A narrow carrier occupies ONE bin of 4096. Averaging it with seven
        # neighbours of noise floor buries the thing the operator is hunting.
        bins = np.full(4096, -100.0, dtype=np.float32)
        bins[1234] = -20.0
        out = D._reduce(bins, 512)
        self.assertEqual(out.size, 512)
        self.assertAlmostEqual(float(out.max()), -20.0, places=3)
        self.assertAlmostEqual(float(out[1234 // 8]), -20.0, places=3)

    def test_a_narrower_fft_is_passed_through(self):
        bins = np.arange(64, dtype=np.float32)
        self.assertIs(D._reduce(bins, 512), bins)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ApiTests(unittest.TestCase):
    def setUp(self):
        self.eng = E.Engine(serial="0001", center_hz=145_500_000,
                            spawn=lambda argv: _Proc())
        self.srv = D.serve(self.eng, port=0)
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.stopping = True
        self.srv.shutdown()
        self.srv.server_close()
        self.eng.stop()

    def _get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}",
                                    timeout=5) as r:
            return json.loads(r.read())

    def _post(self, path, obj):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(obj).encode(), method="POST",
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_status_describes_the_receiver(self):
        st = self._get("/status")
        for key in ("running", "center_hz", "tuned_hz", "mode", "audio_rate",
                    "window_hz", "channel_dbfs", "squelch_dbfs", "stalled"):
            self.assertIn(key, st)
        self.assertEqual(st["mode"], "NFM")

    def test_activity_lists_the_window(self):
        body = self._get("/activity")
        self.assertEqual(body["signals"], [])
        self.assertEqual(body["span_hz"], self.eng.sample_rate)

    def test_tune_reports_which_kind_of_tuning_it_was(self):
        # The distinction the whole card is built to make visible.
        code, body = self._post("/tune", {"hz": 145_800_000})
        self.assertEqual(code, 200)
        self.assertFalse(body["retuned"], "inside the window must not move the dongle")
        code, body = self._post("/tune", {"hz": 147_000_000})
        self.assertTrue(body["retuned"], "outside the window must move it")
        self.assertEqual(body["center_hz"], 147_000_000)

    def test_the_window_takes_its_lower_edge(self):
        lo = self.eng.window[0] - 300_000
        code, body = self._post("/window", {"lo_hz": lo})
        self.assertEqual(code, 200)
        self.assertTrue(body["changed"])
        self.assertEqual(body["window_hz"], [lo, lo + self.eng.sample_rate])
        code, body = self._post("/window", {"lo_hz": 5_000_000})
        self.assertEqual(code, 400)
        self.assertIn("outside", body["error"])
        self.assertEqual(self._post("/window", {})[0], 400)

    def test_mode_and_squelch_and_gain(self):
        _, body = self._post("/mode", {"mode": "USB"})
        self.assertEqual(body["mode"], "USB")
        self.assertEqual(body["audio_rate"], 12_000)
        _, body = self._post("/squelch", {"db": 10})
        self.assertEqual(body["squelch_db"], 10)
        code, body = self._post("/squelch", {"db": 11})
        self.assertEqual(code, 400)
        _, body = self._post("/gain", {"gain": "30"})
        self.assertEqual(body["gain"], "30")

    def test_a_bad_body_is_the_clients_fault_and_says_so(self):
        # `ok` means the REQUEST succeeded, never that the news is good.
        code, body = self._post("/tune", {})
        self.assertEqual(code, 400)
        self.assertFalse(body["ok"])
        self.assertIn("tune", body["error"])

    def test_an_impossible_frequency_is_refused_with_a_reason(self):
        code, body = self._post("/tune", {"hz": 5_000_000})
        self.assertEqual(code, 400)
        self.assertFalse(body["ok"])
        self.assertIn("outside", body["error"])

    def test_unknown_paths_404(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._get("/waterfall")
        self.assertEqual(cm.exception.code, 404)

    def test_spectrum_streams_ndjson_frames(self):
        self.eng.spectrum = np.linspace(-110, -20, E.SPECTRUM_FFT).astype(np.float32)
        self.eng.spectrum_seq = 7
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}/spectrum", timeout=5) as r:
            self.assertEqual(r.headers["Content-Type"], "application/x-ndjson")
            frame = json.loads(r.readline())
        self.assertEqual(frame["seq"], 7)
        self.assertEqual(len(frame["bins"]), D.SPECTRUM_BINS)
        self.assertEqual(frame["span_hz"], self.eng.sample_rate)
        self.assertTrue(all(isinstance(b, int) for b in frame["bins"]))

    def test_audio_declares_its_rate_in_a_header(self):
        # The rate cannot change mid-stream, so it is stated once and the client
        # redials after a mode change -- which it knows about, having caused it.
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}/audio", timeout=5) as r:
            self.assertEqual(r.headers["X-Audio-Rate"], "48000")
            self.assertEqual(r.headers["Content-Type"], "audio/L16")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class CrossOriginTests(unittest.TestCase):
    """The daemon is on the LAN now, so what it grants a browser matters.

    It moved off loopback because proxying its two streams through Flask held
    one of gunicorn's four worker threads each -- two listening RADIO tabs
    wedged the whole dashboard. Being reachable is the price, so the grant has
    to be exactly right.
    """

    def setUp(self):
        self.eng = E.Engine(serial="0001", spawn=lambda argv: _Proc())
        self.srv = D.serve(self.eng, port=0)
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.stopping = True
        self.srv.shutdown()
        self.srv.server_close()
        self.eng.stop()

    def _req(self, path, origin=None, method="GET", body=None):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers)

    def test_the_dashboard_on_another_port_may_read(self):
        _, h = self._req("/status", origin="http://127.0.0.1:8083")
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "http://127.0.0.1:8083")

    def test_another_site_may_not(self):
        # No grant means the browser refuses to hand the body to the script.
        _, h = self._req("/status", origin="http://evil.example")
        self.assertIsNone(h.get("Access-Control-Allow-Origin"))
        self.assertEqual(h.get("Vary"), "Origin")

    def test_it_is_never_a_wildcard(self):
        for origin in ("http://127.0.0.1:8083", "http://evil.example", None):
            with self.subTest(origin=origin):
                _, h = self._req("/status", origin=origin)
                self.assertNotEqual(h.get("Access-Control-Allow-Origin"), "*")

    def test_a_browser_may_not_post_here_even_from_the_dashboard(self):
        """The hole a wildcard would have opened.

        A POST with a simple content type needs no preflight, so it EXECUTES
        even when the reply is unreadable -- any page on any site retuning the
        operator's receiver. Control goes through Flask, whose proxied calls are
        server-to-server and carry no Origin.
        """
        for origin in ("http://127.0.0.1:8083", "http://evil.example"):
            with self.subTest(origin=origin):
                code, _ = self._req("/tune", origin=origin, method="POST",
                                    body={"hz": 145500000})
                self.assertEqual(code, 403)

    def test_flask_itself_still_controls_the_radio(self):
        # From loopback with no Origin: that is the proxy, and it must keep working.
        code, _ = self._req("/tune", method="POST", body={"hz": 145500000})
        self.assertEqual(code, 200)

    def test_another_machine_may_not_control_it(self):
        # The audit, 2026-10-08: with no Origin, any LAN client could retune it.
        # Control is oasis-web's, from this machine; the LAN reads the streams.
        real = D.is_local
        D.is_local = lambda host: False                 # as if from another machine
        try:
            code, _ = self._req("/tune", method="POST", body={"hz": 145500000})
            self.assertEqual(code, 403)
            code, _ = self._req("/status")
            self.assertEqual(code, 200)                 # reading stays open
        finally:
            D.is_local = real


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class RememberedAndMonitorTests(unittest.TestCase):
    """The squelch and MONITOR's marks survive a restart; /monitor opens with the history."""

    def _serve(self):
        eng = E.Engine(serial="0001", center_hz=462_637_500, spawn=lambda argv: _Proc())
        srv = D.serve(eng, port=0, repo_root=self.root)
        return eng, srv

    def _stop(self, eng, srv):
        srv.stopping = True
        srv.shutdown()
        srv.server_close()
        eng.stop()

    def _post(self, srv, path, obj):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=json.dumps(obj).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_clear_empties_the_activity_list(self):
        eng, srv = self._serve()
        try:
            srv.activity._signals[145_500_000] = {"hz": 145_500_000}
            self.assertEqual(self._post(srv, "/activity/clear", {}), {"ok": True})
            self.assertEqual(srv.activity.list(), [])
        finally:
            self._stop(eng, srv)

    def test_scan_choices_survive_a_restart_reach_the_stream_and_are_measured(self):
        eng, srv = self._serve()
        got = self._post(srv, "/scan/choices", {"kept": [462_700_000], "ignored": [{"hz": 467_215_000, "ringed": True}]})
        self.assertEqual(got["scan"], {"kept": [462_700_000], "ignored": [{"hz": 467_215_000, "ringed": True}]})
        self._stop(eng, srv)
        eng, srv = self._serve()
        try:
            self.assertIn((462_700_000, 12_500), srv.monitor._channels)           # MONITOR's SCAN view has its levels
            rows = {r["hz"]: r for r in srv.activity.list()}
            self.assertTrue(rows[462_700_000]["kept"] and rows[467_215_000]["ignored"])
            self.assertIsNone(rows[462_700_000]["ago_s"])                          # not heard since the start
            with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/monitor", timeout=5) as r:
                first = json.loads(r.readline())
            self.assertEqual(first["scan"]["kept"], [462_700_000])
            with self.assertRaises(urllib.error.HTTPError):
                self._post(srv, "/scan/choices", {"kept": [1], "ignored": [{"hz": 1}]})
        finally:
            self._stop(eng, srv)

    def test_the_squelch_and_the_marks_survive_a_restart(self):
        eng, srv = self._serve()
        self.assertEqual(self._post(srv, "/squelch", {"db": 12})["squelch_db"], 12)
        self.assertEqual(self._post(srv, "/marks", {"marks": [462_562_500, 462_562_500, 462_612_500]})["marks"],
                         [462_562_500, 462_612_500])
        self._stop(eng, srv)
        eng, srv = self._serve()
        try:
            self.assertEqual(eng.squelch_db, 12)
            self.assertEqual(srv.marks, [462_562_500, 462_612_500])
            with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/monitor", timeout=5) as r:
                first = json.loads(r.readline())
                frame = json.loads(r.readline())
            self.assertEqual((first["history"], first["marks"], first["sql_db"]), ([], [462_562_500, 462_612_500], 12))
            self.assertIn("levels", frame)
            self.assertEqual(first["heard"], [])                       # HEARD opens with the list, then once a second
        finally:
            self._stop(eng, srv)
