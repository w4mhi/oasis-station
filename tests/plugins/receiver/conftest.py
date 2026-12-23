"""The receiver's tests (ported from old oasis's tests/test_receiver_*.py).

A STATION WHERE EVERY DONGLE IS PLUGGED IN. 2.x resolves a serial to its
librtlsdr index and refuses one that is not there (common/sdr.py: a serial is
not an index). These tests are about the command line pinning the dongle, so
the enumeration is stood in for: every serial resolves to itself. That an
absent serial is refused is tested on its own (test_sources_2x.py)."""
import pytest

from oasis.common import sdr


@pytest.fixture(autouse=True)
def every_dongle_present(monkeypatch, request):
    if request.node.get_closest_marker("real_enumeration"):
        return
    monkeypatch.setattr(sdr, "device_args", lambda serial, enumerate=None: ["-d", str(serial)])
