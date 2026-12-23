"""OASIS's AUTO gain: down fast while samples clip, up slowly while the input is quiet.

The AD9361's own AGC holds the window's average at its target and lets the peaks
clip (FM broadcast on .46: 61 dB, ~1 % on the rail). This one judges by what GAIN
shows: the clipped share and the highest sample. Pure: no radio, no clock.
"""

START_DB = 40                 # clean on FM broadcast at .46, and sensitive enough to climb from
DOWN_DB, DOWN_EVERY_S = 3, 0.5
UP_DB, UP_AFTER_S = 1, 20.0
QUIET_DBFS = -12.0            # the highest sample under this, nothing clipped: room to climb
CLIP_PCT = 0.1                # GAIN's OVERLOAD (model.js OVERLOAD_PCT)


class AutoGain:
    def __init__(self, lo, hi, start=START_DB):
        self.lo, self.hi = int(lo), int(hi)
        self.gain = max(self.lo, min(self.hi, int(start)))
        self._changed_at = None
        self._quiet_since = None

    def step(self, clip_pct, peak_dbfs, now):
        """The new gain when one is due, else None."""
        if clip_pct is None or peak_dbfs is None:
            return None
        if clip_pct >= CLIP_PCT:
            self._quiet_since = None
            if self.gain > self.lo and (self._changed_at is None or now - self._changed_at >= DOWN_EVERY_S):
                return self._set(max(self.lo, self.gain - DOWN_DB), now)
            return None
        if clip_pct > 0 or peak_dbfs >= QUIET_DBFS:
            self._quiet_since = None
            return None
        if self._quiet_since is None:
            self._quiet_since = now
            return None
        if self.gain < self.hi and now - self._quiet_since >= UP_AFTER_S:
            self._quiet_since = now                 # another full quiet spell before the next dB
            return self._set(min(self.hi, self.gain + UP_DB), now)
        return None

    def _set(self, gain, now):
        self.gain, self._changed_at = gain, now
        return gain
