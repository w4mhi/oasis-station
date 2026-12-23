from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def repo():
    return REPO


@pytest.fixture(autouse=True)
def root_copy_current(request, monkeypatch):
    """A test machine has no /opt/oasis-station: the root worker's copy reads as this
    version unless a test is about it (marked copy_real)."""
    if request.node.get_closest_marker("copy_real"):
        return
    from oasis.common import codecopy
    monkeypatch.setattr(codecopy, "sync_needed", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def own_data_dir(tmp_path_factory, monkeypatch):
    """No test opens the checkout's own data/ (create_app and the ledger would
    migrate the maintainer's state.db); a test that sets its own directory wins."""
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path_factory.mktemp("data")))


@pytest.fixture
def displacing(monkeypatch):
    """A catalogue where a kind gives way to another, to hold the displacement
    rules: since GPS became automatic (every receiver feeds the clock) no
    shipped kind displaces another. Here a Pluto displaces an RTL-SDR."""
    import copy

    from oasis.common import hardware
    doc = copy.deepcopy(hardware.catalogue())
    doc["kinds"]["rtl-sdr"]["displaced_by"] = ["pluto"]
    monkeypatch.setattr(hardware, "catalogue", lambda: doc)
    return doc


def pytest_configure(config):
    config.addinivalue_line("markers", "real_enumeration: the receiver tests' librtlsdr stand-in is off")
    config.addinivalue_line("markers", "copy_real: codecopy.sync_needed as it is (tests of the root-owned copy)")
