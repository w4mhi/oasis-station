"""The version of the code on disk. A deploy changes it under the running
processes, whose own (oasis.__version__) is what they started with."""
import json

from oasis import __version__
from oasis.common import paths


def on_disk():
    try:
        return json.loads((paths.package_files() / "version.json").read_text())["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return __version__
