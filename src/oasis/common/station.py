"""The station template (configuration/core/station.json) and validation against it.

The template says which station settings exist, their types and their
defaults. It is read-only; a station's own values live in state.db.

A choice field lists its choices, or names where they come from with
choices_from: "languages" (the language files that ship) or "countries" (the
country packs that ship, by folder: countries/us is "US"). A number field may
take choices_from "aprs" (configuration/core/channels.json): a frequency, named by its region.
"""
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from oasis.common import channels, paths, texts


class InvalidSetting(texts.CodedError):
    """A value the template does not allow, or a key it does not define."""


@lru_cache(maxsize=1)
def template():
    with open(paths.config("core", "station.json")) as f:
        return json.load(f)


def countries():
    """Country codes with a pack: one folder per country under countries/."""
    base = Path(str(paths.package_files())) / "countries"
    return sorted(d.name.upper() for d in base.iterdir() if d.is_dir() and not d.name.startswith("_"))


def _choices(spec):
    source = spec.get("choices_from")
    if source == "languages":
        return texts.codes()
    if source == "countries":
        return countries()
    if source == "aprs":
        return channels.setup_choices()
    return spec["choices"]


def fields():
    """The template's fields, with every choice list resolved."""
    out = {}
    for key, spec in template()["fields"].items():
        spec = dict(spec)
        if spec["type"] == "choice" or "choices_from" in spec:
            spec["choices"] = _choices(spec)
        out[key] = spec
    return out


def choice_name(key, choice, lang=None):
    """A choice as the operator reads it: a language by its own name, a country
    by its ISO code (US, RO, GB: known in every language), a number by itself
    (map_zoom), anything else by station.<key>.<choice>."""
    source = template()["fields"][key].get("choices_from")
    if source == "languages":
        return next((lang_["name"] for lang_ in texts.languages() if lang_["code"] == choice), choice)
    if source == "countries":
        return choice
    if source == "aprs":
        return channels.name(choice)
    if isinstance(choice, (int, float)):
        return f"{choice:g}"
    return texts.render(f"station.{key}.{choice}", lang)


def described(lang=None):
    """fields() with what the operator reads: label, and choice_names for choices."""
    out = fields()
    for key, spec in out.items():
        spec["label"] = texts.render(f"station.field.{key}", lang)
        if "choices" in spec:
            spec["choice_names"] = {c: choice_name(key, c, lang) for c in spec["choices"]}
    return out


def defaults():
    return {key: spec["default"] for key, spec in fields().items()}


def validate(key, value):
    """Return the value if the template allows it; raise InvalidSetting if not."""
    spec = fields().get(key)
    if spec is None:
        raise InvalidSetting("station.unknown_setting", name=key)
    kind = spec["type"]
    if value is None:
        if spec["default"] is None:
            return None
        raise InvalidSetting("station.empty", field_text=f"station.field.{key}")
    if kind == "string":
        if not isinstance(value, str):
            raise InvalidSetting("station.not_text", field_text=f"station.field.{key}")
        if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
            raise InvalidSetting("station.bad_format", field_text=f"station.field.{key}", value=value)
        return value
    if kind == "number":
        # bool is an int in Python; a checkbox value is never a frequency.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InvalidSetting("station.not_number", field_text=f"station.field.{key}")
        if not math.isfinite(value):
            raise InvalidSetting("station.not_number", field_text=f"station.field.{key}")
        if "min" in spec and value < spec["min"]:
            raise InvalidSetting("station.too_small", field_text=f"station.field.{key}", min=spec["min"])
        if "max" in spec and value > spec["max"]:
            raise InvalidSetting("station.too_large", field_text=f"station.field.{key}", max=spec["max"])
        if "choices" in spec and value not in spec["choices"]:
            raise InvalidSetting("station.not_a_choice", field_text=f"station.field.{key}",
                                 choices=", ".join(choice_name(key, c) for c in spec["choices"]))
        return value
    if kind == "choice":
        if value not in spec["choices"]:
            raise InvalidSetting("station.not_a_choice", field_text=f"station.field.{key}",
                                 choices=", ".join(spec["choices"]))
        return value
    raise InvalidSetting("station.bad_template", name=key, kind=kind)
