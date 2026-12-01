"""The confirmed market regime state a strategy document declares (ADR 0033).

Same semantics as the legacy ``RegimeGateEvaluator`` (``sigmarail_lab/runtime/regime_gate.py``),
so ported strategies take the same regime days:

- the score is the weighted mean of the ``mkt`` fields named in ``weights``; a field with
  no value adds 0 but its weight still counts;
- a day is on when the score is at or above ``threshold``; the state switches on after
  ``confirm_on`` consecutive on days and off after ``confirm_off`` consecutive off days;
- with no market row, ``block`` counts the day as off and reads the day as off; ``allow``
  leaves the counts and the state unchanged and reads the day as on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from sigmarail_spec.document import RegimeBlock


@dataclass
class RegimeState:
    block: RegimeBlock
    state: bool = False
    consecutive_on: int = 0
    consecutive_off: int = 0

    def score(self, row: Mapping[str, Any]) -> float:
        total = sum(self.block.weights.values())
        value = sum(float(row[f]) * w for f, w in self.block.weights.items() if row.get(f) is not None)
        return value / total

    def update(self, row: Mapping[str, Any] | None) -> tuple[float | None, bool]:
        """Advance one decision; return the day's ``(score, on)``."""
        if not row:
            if self.block.missing == "allow":
                return None, True
            self._off()
            return None, False
        score = self.score(row)
        if score >= self.block.threshold:
            self.consecutive_on += 1
            self.consecutive_off = 0
            if self.consecutive_on >= self.block.confirm_on:
                self.state = True
        else:
            self._off()
        return score, self.state

    def _off(self) -> None:
        self.consecutive_off += 1
        self.consecutive_on = 0
        if self.consecutive_off >= self.block.confirm_off:
            self.state = False


__all__ = ["RegimeState"]
