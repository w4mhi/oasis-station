"""What 2.x changed in the receiver's sources: a dongle that is not plugged in
is refused (old oasis passed the serial through, and rtl_sdr read it as an
index: somebody else's radio)."""
import pytest

pytest.importorskip("numpy")

from oasis.common import sdr  # noqa: E402
from oasis.plugins.radio import sources  # noqa: E402


@pytest.mark.real_enumeration
def test_a_dongle_that_is_not_plugged_in_is_refused_never_guessed(monkeypatch):
    monkeypatch.setattr(sdr, "enumerate_devices", lambda: [(0, "00000042")])
    monkeypatch.setattr(sdr, "device_args", lambda serial, enumerate=sdr.enumerate_devices:
                        (lambda i: None if i is None else ["-d", str(i)])(sdr.pick_index(serial, enumerate())))
    with pytest.raises(RuntimeError, match="not plugged in"):
        sources.build_argv("00000031", 146_520_000, 1_200_000)
    argv = sources.build_argv("00000042", 146_520_000, 1_200_000)
    assert argv[argv.index("-d") + 1] == "0"              # its index, never the serial
    for missing in (None, ""):
        with pytest.raises(RuntimeError, match="device 0"):
            sources.build_argv(missing, 146_520_000, 1_200_000)   # never index 0 by default


def test_the_pluto_is_addressed_by_the_uri_receiver_configure_writes():
    src = sources.source_for("pluto:ip:pluto.local")
    assert src.name == "pluto" and src.uri == "ip:pluto.local"
    assert src.argv(146_520_000, 2_400_000)[:3] == ["iio_readdev", "-u", "ip:pluto.local"]


def test_each_source_names_its_rail_so_only_clipped_samples_count():
    import numpy as np
    rtl = sources.RtlSource()
    on = np.abs(rtl.to_complex(np.array([0, 255, 1, 254], dtype=np.uint8)).view(np.float32))
    assert list(on >= rtl.clip_level) == [True, True, False, False]
    pluto = sources.PlutoSource()
    on = np.abs(pluto.to_complex(np.array([2047, -2048, 2046, -2046], dtype="<i2")).view(np.float32))
    assert list(on >= pluto.clip_level) == [True, True, False, False]
