"""Trading costs for a run spec (ADR 0007: every run states fees and slippage).

A run states its costs explicitly; there is no default. Zero is a valid,
stated value. The same object is validated at submit time, carried to the
runtime as JSON, applied to the LEAN fee and slippage models, and echoed in
the run report as the effective cost model.

Commission per order = max(commission_minimum, commission_per_share * |shares|).
Slippage moves every fill price against the order by slippage_bps / 10,000.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from typing import Any

RUN_COSTS_SCHEMA_VERSION = 1

#: Field name -> (description, upper bound). Bounds reject typos such as
#: entering dollars where basis points are meant, not legitimate costs.
RUN_COSTS_FIELDS: dict[str, tuple[str, float]] = {
    "commission_per_share": ("Commission in account currency per share traded.", 1.0),
    "commission_minimum": ("Minimum commission in account currency per order.", 1000.0),
    "slippage_bps": ("Adverse fill-price slippage in basis points of price.", 1000.0),
}

RUN_COSTS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Trading costs applied to the run. All fields are required; there are no defaults.",
    "additionalProperties": False,
    "required": sorted(RUN_COSTS_FIELDS),
    "properties": {
        name: {"type": "number", "minimum": 0, "maximum": bound, "description": text}
        for name, (text, bound) in RUN_COSTS_FIELDS.items()
    },
}


class RunCostsError(ValueError):
    """A run's stated costs are missing or invalid."""


@dataclass(frozen=True)
class RunCosts:
    commission_per_share: float
    commission_minimum: float
    slippage_bps: float

    def commission(self, quantity: float) -> float:
        return max(self.commission_minimum, self.commission_per_share * abs(float(quantity)))

    @property
    def slippage_fraction(self) -> float:
        return self.slippage_bps / 10_000.0

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def describe(self) -> dict[str, Any]:
        """Effective cost model as reported with a run."""
        return {
            "schema_version": RUN_COSTS_SCHEMA_VERSION,
            "stated": True,
            **self.to_dict(),
            "fee_model": "max(commission_minimum, commission_per_share * shares) per order",
            "slippage_model": "constant fraction of price against the order",
        }


def parse_run_costs(value: Any) -> RunCosts:
    """Validate a stated cost object; raise RunCostsError with every problem found."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise RunCostsError(f"costs must be a JSON object: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise RunCostsError("costs must be an object with " + ", ".join(sorted(RUN_COSTS_FIELDS)) + ".")
    problems: list[str] = []
    unknown = sorted(set(value) - set(RUN_COSTS_FIELDS))
    if unknown:
        problems.append("unknown cost fields: " + ", ".join(unknown))
    parsed: dict[str, float] = {}
    for name, (_text, bound) in RUN_COSTS_FIELDS.items():
        if name not in value:
            problems.append(f"{name} is required")
            continue
        raw = value[name]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            problems.append(f"{name} must be a number")
            continue
        number = float(raw)
        if not math.isfinite(number) or number < 0 or number > bound:
            problems.append(f"{name} must be between 0 and {bound:g}")
            continue
        parsed[name] = number
    if problems:
        raise RunCostsError("Invalid costs: " + "; ".join(problems) + ".")
    return RunCosts(**parsed)
