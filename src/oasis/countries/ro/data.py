"""The RO pack's dataset on the DATA card (common/datasets.py): the band
plan, shipped (ANCOM's TNABF)."""
from oasis.common import band_plan


def plan():
    return {"present": True, "as_of": band_plan.as_of("ro-ancom")}
