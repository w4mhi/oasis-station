"""Hardware detection: what is plugged in, matched against configuration/core/hardware.json.

The detector observes and reports; it never writes state.db. Whoever owns the
state turns its events into device rows (common/devices.py seen()).
"""
