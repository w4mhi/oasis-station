"""tools-dev/check-pins reads every manifest's pins and knows each URL's shape."""
import importlib.util
import json
from importlib.machinery import SourceFileLoader


def _tool(repo):
    loader = SourceFileLoader("check_pins", str(repo / "tools-dev" / "check-pins"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("check_pins", loader))
    loader.exec_module(module)
    return module


def test_each_shape_gives_what_to_ask_and_what_is_pinned(repo):
    tool = _tool(repo)
    assert tool.shape("https://github.com/la5nta/pat/releases/download/v1.0.0/pat_1.0.0_linux_arm64.deb") == ("release", "la5nta/pat", "1.0.0")
    assert tool.shape("https://github.com/la5nta/pat/archive/refs/tags/v1.0.0.tar.gz") == ("release", "la5nta/pat", "1.0.0")
    sha = "3147f017545f43c4b83ef6a037b8b0e38d0719af"
    assert tool.shape(f"https://github.com/nwdigitalradio/rmsgw/archive/{sha}.tar.gz") == ("commit", "nwdigitalradio/rmsgw", sha)
    assert tool.shape("https://files.pythonhosted.org/packages/87/c7/08/piper_tts-1.6.0-cp39-abi3-manylinux_2_17_aarch64.whl") == ("pypi", "piper-tts", "1.6.0")
    rev = "c10ece1aade47bb51c153c893d14e5bf8e5b7117"
    assert tool.shape(f"https://huggingface.co/rhasspy/piper-voices/resolve/{rev}/en/x.onnx") == ("hf", "rhasspy/piper-voices", rev)
    assert tool.shape("https://api.getpat.io/v1/forms/standard-templates/Standard_Forms_1.1.22.0.zip") == ("forms", "", "1.1.22.0")
    assert tool.shape("https://example.org/file.deb") == (None, "", "")


def test_every_shipped_pin_is_listed_with_its_owner(repo):
    tool = _tool(repo)
    winlink = json.loads((repo / "src/oasis/plugins/winlink/manifest.json").read_text())
    assert {(owner, name) for owner, name, _, _ in tool.downloads(winlink)} == {
        ("winlink", "pat"), ("winlink", "pat-web"), ("winlink", "pat-forms")}
    receiver = json.loads((repo / "src/oasis/plugins/receiver/manifest.json").read_text())
    assert ("receiver.dmr", "dsd-fme-src") in {(owner, name) for owner, name, _, _ in tool.downloads(receiver)}
