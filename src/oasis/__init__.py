"""OASIS: the information and coordination layer of an off-grid amateur-radio station."""

import json
from pathlib import Path

# version.json is the single source of the version. It lives inside the package
# because it ships; pyproject.toml reads it through this attribute.
__version__ = json.loads((Path(__file__).parent / "version.json").read_text())["version"]
