"""Portfolio allocation step for the v3 runtime (ADR 0013).

Portfolio rules return desired targets per symbol. This fixed framework step turns them
into final target weights under the document's limits:

1. holdings come first and keep their weight unless a rule set a new target or exited them;
   an increase to a holding (an add, ADR 0044) comes with them, after the other holdings,
   ordered like candidates, and is capped by ``max_weight`` and the room left under
   ``max_exposure`` and ``cash_buffer``;
2. new candidates are ordered by the ``order_by`` expressions, then ``ticker`` ascending;
3. they are added while ``max_positions``, ``max_weight`` and ``max_exposure`` allow,
   leaving ``cash_buffer``;
4. when the next candidate does not fit the remaining exposure, ``overflow`` decides:
   ``skip`` skips it and every later candidate; ``scale`` scales the new weights down
   proportionally so they fit.

Every limit is an expression (so parameters can optimize it) and every field is required.
The step reports why each candidate was added, capped, scaled or skipped.

Interpretation recorded for review: a candidate whose desired weight exceeds
``max_weight`` is capped to ``max_weight`` (reason ``capped_max_weight``) rather than
skipped; ADR 0013 does not say which.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

from sigmarail_spec.lang import Node, evaluate, is_unknown, parse_expr

EPS = 1e-12


class AllocationError(ValueError):
    """The allocation block is invalid or a limit cannot be evaluated."""


@dataclass(frozen=True)
class OrderKey:
    expr: Node
    direction: Literal["asc", "desc"]


@dataclass(frozen=True)
class AllocationConfig:
    order_by: tuple[OrderKey, ...]
    max_positions: Node
    max_weight: Node
    max_exposure: Node
    cash_buffer: Node
    overflow: Literal["skip", "scale"]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AllocationConfig:
        required = {"order_by", "max_positions", "max_weight", "max_exposure", "cash_buffer", "overflow"}
        missing = sorted(required - set(data))
        unknown = sorted(set(data) - required)
        if missing or unknown:
            raise AllocationError(
                "allocation: " + "; ".join(
                    ([f"missing {', '.join(missing)}"] if missing else [])
                    + ([f"unknown {', '.join(unknown)}"] if unknown else [])
                )
            )
        if data["overflow"] not in ("skip", "scale"):
            raise AllocationError("allocation.overflow must be 'skip' or 'scale'")
        keys = []
        for i, item in enumerate(data["order_by"]):
            if not isinstance(item, dict) or set(item) != {"expr", "direction"} or item["direction"] not in ("asc", "desc"):
                raise AllocationError(f"allocation.order_by[{i}] needs expr and direction asc|desc")
            keys.append(OrderKey(parse_expr(item["expr"]), item["direction"]))
        return cls(
            order_by=tuple(keys),
            max_positions=parse_expr(data["max_positions"]),
            max_weight=parse_expr(data["max_weight"]),
            max_exposure=parse_expr(data["max_exposure"]),
            cash_buffer=parse_expr(data["cash_buffer"]),
            overflow=data["overflow"],
        )


@dataclass(frozen=True)
class Desired:
    """A Portfolio rule's desired outcome for one symbol."""

    weight: float | None = None  # None with exit=True
    exit: bool = False
    #: A share target with no price to weigh it (ADR 0042): it takes a slot and adds no weight.
    unweighed: bool = False


@dataclass(frozen=True)
class Decision:
    symbol: str
    status: Literal["kept", "retargeted", "increased", "capped_room", "exited", "added", "capped_max_weight",
                    "scaled", "skipped"]
    weight: float
    reason: str
    #: ADR 0044, for an increase to a holding: its weight before and the target the rule asked for.
    held: float | None = None
    requested: float | None = None


@dataclass
class AllocationResult:
    targets: dict[str, float]
    decisions: list[Decision] = field(default_factory=list)
    limits: dict[str, float] = field(default_factory=dict)


def _number(node: Node, values: dict[tuple[str, str], Any], name: str) -> float:
    value = evaluate(node, values)
    if is_unknown(value) or value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AllocationError(f"allocation.{name} did not evaluate to a number (got {value!r})")
    if not math.isfinite(value) or value < 0:
        raise AllocationError(f"allocation.{name} must be a finite number >= 0, got {value}")
    return float(value)


def _sort_key(config: AllocationConfig, symbol: str, row: dict[tuple[str, str], Any]):
    parts: list[Any] = []
    for key in config.order_by:
        value = evaluate(key.expr, row)
        unknown = is_unknown(value) or value is None
        # Unknown sorts last in either direction.
        if unknown:
            parts.append((1, 0))
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            parts.append((0, -value if key.direction == "desc" else value))
        else:
            text = str(value)
            parts.append((0, _Desc(text) if key.direction == "desc" else text))
    parts.append((0, symbol))
    return tuple(parts)


class _Desc:
    __slots__ = ("v",)

    def __init__(self, v: str) -> None:
        self.v = v

    def __lt__(self, other: _Desc) -> bool:
        return self.v > other.v

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Desc) and self.v == other.v


def allocate(
    config: AllocationConfig,
    *,
    desired: dict[str, Desired],
    holdings: dict[str, float],
    rows: dict[str, dict[tuple[str, str], Any]],
    params: dict[tuple[str, str], Any],
) -> AllocationResult:
    """Return final target weights.

    ``holdings`` maps held symbols to their current weight. ``rows`` supplies each
    candidate's ``row`` values for ``order_by``. ``params`` supplies ``param``/``def``
    values for the limits. Symbols absent from the result are not targeted (no change).
    """
    max_positions_f = _number(config.max_positions, params, "max_positions")
    if max_positions_f != int(max_positions_f):
        raise AllocationError(f"allocation.max_positions must be a whole number, got {max_positions_f}")
    max_positions = int(max_positions_f)
    max_weight = _number(config.max_weight, params, "max_weight")
    max_exposure = _number(config.max_exposure, params, "max_exposure")
    cash_buffer = _number(config.cash_buffer, params, "cash_buffer")
    room_total = min(max_exposure, 1.0 - cash_buffer)
    result = AllocationResult(targets={}, limits={
        "max_positions": max_positions, "max_weight": max_weight,
        "max_exposure": max_exposure, "cash_buffer": cash_buffer, "room": room_total,
    })

    # 1. Holdings first. Each keeps at least its current weight until its increase is sized.
    used = 0.0
    positions = 0
    increases: list[str] = []
    for symbol in sorted(holdings):
        want = desired.get(symbol)
        if want is not None and want.exit:
            result.targets[symbol] = 0.0
            result.decisions.append(Decision(symbol, "exited", 0.0, "a Portfolio rule exited the holding"))
            continue
        positions += 1
        if want is not None and want.weight is not None and min(want.weight, max_weight) > holdings[symbol] + EPS:
            increases.append(symbol)
            weight = holdings[symbol]
        elif want is not None and want.weight is not None:
            weight = min(want.weight, max_weight)
            result.targets[symbol] = weight
            result.decisions.append(Decision(symbol, "retargeted", weight, "a Portfolio rule set a new target"))
        else:
            weight = holdings[symbol]
            result.decisions.append(Decision(symbol, "kept", weight, "held; no rule changed it"))
        used += weight

    # ADR 0044: increases to holdings, before new candidates, in candidate order. Each is
    # capped by max_weight and by the room left; an increase doesn't count against max_positions.
    increases.sort(key=lambda s: _sort_key(config, s, rows.get(s, {})))
    for symbol in increases:
        current, wanted = holdings[symbol], desired[symbol].weight
        weight = min(wanted, max_weight)
        room = room_total - used
        if weight - current > room + EPS:
            weight = current + max(room, 0.0)
            result.decisions.append(Decision(
                symbol, "capped_room", weight,
                f"increase from {current:.6g} to {min(wanted, max_weight):.6g} reduced to the room left "
                f"{max(room, 0.0):.6g} under max_exposure and cash_buffer", held=current, requested=wanted))
        else:
            reason = "a Portfolio rule raised the target; fits all limits"
            if wanted > max_weight + EPS:
                reason = f"a Portfolio rule raised the target; capped to max_weight {max_weight:.6g}"
            result.decisions.append(Decision(symbol, "increased", weight, reason, held=current, requested=wanted))
        result.targets[symbol] = weight
        used += weight - current

    # 2. New candidates in order.
    candidates = [
        s for s, want in desired.items()
        if s not in holdings and not want.exit
        and (want.unweighed or (want.weight is not None and want.weight > EPS))
    ]
    candidates.sort(key=lambda s: _sort_key(config, s, rows.get(s, {})))

    added: list[tuple[str, float]] = []
    blocked = False
    for symbol in candidates:
        weight = desired[symbol].weight
        capped = weight > max_weight + EPS
        weight = min(weight, max_weight)
        if blocked:
            result.decisions.append(Decision(symbol, "skipped", 0.0, "an earlier candidate overflowed (overflow=skip)"))
            continue
        if positions + len(added) >= max_positions:
            result.decisions.append(Decision(symbol, "skipped", 0.0, f"max_positions {max_positions} reached"))
            continue
        room = room_total - used - sum(w for _, w in added)
        if weight > room + EPS and config.overflow == "skip":
            blocked = True
            result.decisions.append(Decision(symbol, "skipped", 0.0, f"needs {weight:.6g}, room {max(room, 0):.6g} (overflow=skip)"))
            continue
        added.append((symbol, weight))
        if capped:
            result.decisions.append(Decision(symbol, "capped_max_weight", weight, f"capped to max_weight {max_weight:.6g}"))

    if config.overflow == "scale" and added:
        room = max(room_total - used, 0.0)
        total = sum(w for _, w in added)
        if total > room + EPS:
            factor = room / total if total > 0 else 0.0
            added = [(s, w * factor) for s, w in added]
            for s, w in added:
                if desired[s].unweighed:
                    continue
                result.decisions.append(Decision(s, "scaled", w, f"scaled by {factor:.6g} to fit room {room:.6g}"))

    for symbol, weight in added:
        result.targets[symbol] = weight
        if desired[symbol].unweighed:
            result.decisions.append(Decision(symbol, "added", weight,
                                             "a share target with no price to weigh it: takes a slot, adds no weight"))
            continue
        if not any(d.symbol == symbol and d.status in ("capped_max_weight", "scaled") for d in result.decisions):
            result.decisions.append(Decision(symbol, "added", weight, "fits all limits"))
    return result


def target_shares(weight: float, *, equity: float, price: float) -> int:
    """Whole shares for a target weight: floor(weight × equity ÷ raw price)."""
    if not (price > 0 and math.isfinite(price)):
        raise AllocationError(f"price must be positive, got {price}")
    return int(math.floor(weight * equity / price + 1e-9))
