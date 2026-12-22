"""Portfolio allocation step for the v3 runtime (ADR 0013).

Portfolio rules return desired targets per symbol. This fixed framework step turns them
into final target weights under the document's limits:

1. holdings come first and keep their weight unless a rule set a new target or exited them;
   a target at or below a holding's weight is applied as asked, even above ``max_weight``,
   since allocation doesn't reduce holdings (ADR 0045 rule 3); an increase to a holding (an
   add, ADR 0044) comes with them, after the other holdings, ordered like candidates, and is
   capped by ``max_weight`` and the room left under ``max_exposure`` and ``cash_buffer``; a
   holding already at or above ``max_weight`` keeps its weight;
2. new candidates are ordered by the ``order_by`` expressions, then ``ticker`` ascending;
3. they are added while ``max_positions``, ``max_weight`` and ``max_exposure`` allow,
   leaving ``cash_buffer``;
4. when the next candidate does not fit the remaining exposure, ``overflow`` decides:
   ``skip`` skips it and every later candidate; ``scale`` scales the new weights down
   proportionally so they fit.

Group limits (``groups``, ADR 0045) cap positions and weight per value of a query field,
such as a sector. Holdings seed each group. An increase counts toward its group's weight
only and is capped by the group's room. A new candidate, after the per-name ``max_weight``
cap and before the steps above, is skipped when its group is at ``max_positions``; when it
would take the group past ``max_weight``, the limit's ``overflow`` skips it or clips it to
the room left. Either way the decision's limit is ``group_limit`` and later candidates are
still considered. A symbol whose group value is unknown is outside every group.

Every limit is an expression (so parameters can optimize it) and every field is required
except ``groups``.
The step reports why each candidate was added, capped, scaled or skipped.

A share target (``target_quantity``) is weighed here like any other; when its weight is
reduced, the runtime places the whole shares of the reduced weight (``reduced_shares``).

Interpretation recorded for review: a candidate whose desired weight exceeds
``max_weight`` is capped to ``max_weight`` (reason ``capped_max_weight``) rather than
skipped; ADR 0013 does not say which. A holding is never cut to ``max_weight`` (step 1).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from sigmarail_spec.lang import Node, evaluate, is_unknown, parse_expr

from .decision import whole_shares

EPS = 1e-12


class AllocationError(ValueError):
    """The allocation block is invalid or a limit cannot be evaluated."""


@dataclass(frozen=True)
class OrderKey:
    expr: Node
    direction: Literal["asc", "desc"]


@dataclass(frozen=True)
class GroupConfig:
    """A group limit (ADR 0045): at most ``max_positions`` and ``max_weight`` per value of ``row.<by>``."""

    by: str
    max_positions: Node
    max_weight: Node
    overflow: Literal["skip", "clip"]

    @classmethod
    def from_json(cls, data: Any, index: int) -> GroupConfig:
        keys = {"by", "max_positions", "max_weight", "overflow"}
        if not isinstance(data, dict) or set(data) != keys:
            raise AllocationError(f"allocation.groups[{index}] needs exactly: {', '.join(sorted(keys))}")
        if data["overflow"] not in ("skip", "clip"):
            raise AllocationError(f"allocation.groups[{index}].overflow must be 'skip' or 'clip'")
        if not isinstance(data["by"], str):
            raise AllocationError(f"allocation.groups[{index}].by must name a query field")
        return cls(data["by"], parse_expr(data["max_positions"]), parse_expr(data["max_weight"]), data["overflow"])


@dataclass(frozen=True)
class AllocationConfig:
    order_by: tuple[OrderKey, ...]
    max_positions: Node
    max_weight: Node
    max_exposure: Node
    cash_buffer: Node
    overflow: Literal["skip", "scale"]
    groups: tuple[GroupConfig, ...] = ()

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AllocationConfig:
        required = {"order_by", "max_positions", "max_weight", "max_exposure", "cash_buffer", "overflow"}
        missing = sorted(required - set(data))
        unknown = sorted(set(data) - required - {"groups"})
        if missing or unknown:
            raise AllocationError(
                "allocation: " + "; ".join(
                    ([f"missing {', '.join(missing)}"] if missing else [])
                    + ([f"unknown {', '.join(unknown)}"] if unknown else [])
                )
            )
        if data["overflow"] not in ("skip", "scale"):
            raise AllocationError("allocation.overflow must be 'skip' or 'scale'")
        groups = data.get("groups")
        if groups is not None and (not isinstance(groups, list) or not groups):
            raise AllocationError("allocation.groups must be a non-empty list; omit it for no group limits")
        bys = [g.get("by") if isinstance(g, dict) else None for g in groups or []]
        if len(set(bys)) != len(bys):
            raise AllocationError("allocation.groups: each by appears once")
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
            groups=tuple(GroupConfig.from_json(g, i) for i, g in enumerate(groups or [])),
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
                    "scaled", "skipped", "clipped"]
    weight: float
    reason: str
    #: ADR 0044, for an increase to a holding: its weight before and the target the rule asked for.
    held: float | None = None
    requested: float | None = None
    #: ADR 0045: ``group_limit`` when a group limit skipped or clipped it, with the group.
    limit: str | None = None
    group: dict[str, Any] | None = None
    #: For a share target the allocation reduced: the shares the rule asked for and the shares left.
    requested_quantity: int | None = None
    quantity: int | None = None


@dataclass
class AllocationResult:
    targets: dict[str, float]
    decisions: list[Decision] = field(default_factory=list)
    limits: dict[str, Any] = field(default_factory=dict)

    def record_quantity(self, symbol: str, *, requested: int, placed: int) -> None:
        """Put a reduced share target's two counts on the symbol's last decision, whose reason says why."""
        last = max(i for i, d in enumerate(self.decisions) if d.symbol == symbol)
        self.decisions[last] = replace(self.decisions[last], requested_quantity=requested, quantity=placed)


@dataclass
class _Group:
    """One group limit's evaluated caps and each group's positions and weight so far."""

    config: GroupConfig
    max_positions: int
    max_weight: float
    positions: dict[Any, int] = field(default_factory=dict)
    weight: dict[Any, float] = field(default_factory=dict)

    def value(self, rows: dict[str, dict[tuple[str, str], Any]], symbol: str) -> Any:
        """The symbol's group, or ``None`` when its ``by`` is unknown (outside every group)."""
        value = rows.get(symbol, {}).get(("row", self.config.by))
        return None if value is None or is_unknown(value) else value

    def add(self, value: Any, positions: int, weight: float) -> None:
        if value is not None:
            self.positions[value] = self.positions.get(value, 0) + positions
            self.weight[value] = self.weight.get(value, 0.0) + weight

    def room(self, value: Any) -> float:
        return self.max_weight - self.weight.get(value, 0.0)

    def label(self, value: Any) -> dict[str, Any]:
        return {"by": self.config.by, "value": value}


def _whole(value: float, name: str) -> int:
    if value != int(value):
        raise AllocationError(f"allocation.{name} must be a whole number, got {value}")
    return int(value)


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
    max_positions = _whole(_number(config.max_positions, params, "max_positions"), "max_positions")
    max_weight = _number(config.max_weight, params, "max_weight")
    max_exposure = _number(config.max_exposure, params, "max_exposure")
    cash_buffer = _number(config.cash_buffer, params, "cash_buffer")
    room_total = min(max_exposure, 1.0 - cash_buffer)
    result = AllocationResult(targets={}, limits={
        "max_positions": max_positions, "max_weight": max_weight,
        "max_exposure": max_exposure, "cash_buffer": cash_buffer, "room": room_total,
    })
    groups = [
        _Group(g, _whole(_number(g.max_positions, params, f"groups[{i}].max_positions"), f"groups[{i}].max_positions"),
               _number(g.max_weight, params, f"groups[{i}].max_weight"))
        for i, g in enumerate(config.groups)
    ]
    if groups:
        result.limits["groups"] = [{"by": g.config.by, "max_positions": g.max_positions, "max_weight": g.max_weight,
                                    "overflow": g.config.overflow} for g in groups]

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
        current = holdings[symbol]
        if want is not None and want.weight is not None and want.weight > current + EPS and max_weight > current + EPS:
            increases.append(symbol)
            weight = current
        elif want is not None and want.weight is not None and want.weight > current + EPS:
            # An increase is capped by max_weight (ADR 0044 rule 4); a holding already at or above
            # it is neither raised nor cut (#638), and keeps its weight as if no rule changed it.
            weight = current
            result.decisions.append(Decision(
                symbol, "capped_max_weight", weight,
                f"a Portfolio rule raised the target to {want.weight:.6g}; held at {current:.6g}, already at or "
                f"above max_weight {max_weight:.6g}, so it keeps its weight", held=current, requested=want.weight))
        elif want is not None and want.weight is not None:
            # A target at or below the current weight is applied as asked, even above max_weight:
            # allocation doesn't reduce holdings (ADR 0013, 0045 rule 3; #638).
            weight = want.weight
            result.targets[symbol] = weight
            result.decisions.append(Decision(symbol, "retargeted", weight, "a Portfolio rule set a new target"))
        else:
            weight = holdings[symbol]
            result.decisions.append(Decision(symbol, "kept", weight, "held; no rule changed it"))
        used += weight
        for g in groups:
            g.add(g.value(rows, symbol), 1, weight)

    # ADR 0044: increases to holdings, before new candidates, in candidate order. Each is
    # capped by max_weight and by the room left; an increase doesn't count against max_positions.
    increases.sort(key=lambda s: _sort_key(config, s, rows.get(s, {})))
    for symbol in increases:
        current, wanted = holdings[symbol], desired[symbol].weight
        weight = min(wanted, max_weight)
        room = room_total - used
        # ADR 0045: an increase adds no position, so only its group's weight room caps it.
        binding = min(((g.room(v), g, v) for g in groups if (v := g.value(rows, symbol)) is not None),
                      key=lambda t: t[0], default=None)
        if binding is not None and weight - current > binding[0] + EPS and binding[0] < room - EPS:
            group_room, g, value = binding
            weight = current + max(group_room, 0.0)
            result.decisions.append(Decision(
                symbol, "clipped", weight,
                f"increase from {current:.6g} to {min(wanted, max_weight):.6g} reduced to the room left "
                f"{max(group_room, 0.0):.6g} in {g.config.by} {value!r} under its max_weight {g.max_weight:.6g}",
                held=current, requested=wanted, limit="group_limit", group=g.label(value)))
        elif weight - current > room + EPS:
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
        for g in groups:
            g.add(g.value(rows, symbol), 0, weight - current)

    # 2. New candidates in order.
    candidates = [
        s for s, want in desired.items()
        if s not in holdings and not want.exit
        and (want.unweighed or (want.weight is not None and want.weight > EPS))
    ]
    candidates.sort(key=lambda s: _sort_key(config, s, rows.get(s, {})))

    added: list[tuple[str, float]] = []
    clipped: dict[str, Decision] = {}
    blocked = False
    for symbol in candidates:
        weight = desired[symbol].weight
        capped = weight > max_weight + EPS
        weight = min(weight, max_weight)
        if blocked:
            result.decisions.append(Decision(symbol, "skipped", 0.0, "an earlier candidate overflowed (overflow=skip)"))
            continue
        weight, refused = _group_check(groups, rows, symbol, weight)
        if isinstance(refused, Decision) and refused.status == "skipped":
            result.decisions.append(refused)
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
        for g in groups:
            g.add(g.value(rows, symbol), 1, weight)
        if isinstance(refused, Decision):
            result.decisions.append(refused)
        elif capped:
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
        if not any(d.symbol == symbol and d.status in ("capped_max_weight", "scaled", "clipped") for d in result.decisions):
            result.decisions.append(Decision(symbol, "added", weight, "fits all limits"))
    return result


def _group_check(groups: list[_Group], rows: dict[str, dict[tuple[str, str], Any]], symbol: str,
                 weight: float) -> tuple[float, Decision | None]:
    """A new candidate against each group limit (ADR 0045).

    Returns the weight it may take and, when a group limit decided, a ``skipped`` decision
    (it isn't added) or a ``clipped`` one (it is added at the returned weight if the other
    limits allow).
    """
    decision: Decision | None = None
    for g in groups:
        value = g.value(rows, symbol)
        if value is None:
            continue  # an unknown group is outside every group
        held = g.positions.get(value, 0)
        if held + 1 > g.max_positions:
            return weight, Decision(symbol, "skipped", 0.0,
                                    f"{g.config.by} {value!r} holds {held} of max_positions {g.max_positions}",
                                    limit="group_limit", group=g.label(value))
        room = g.room(value)
        if weight > room + EPS:
            if g.config.overflow == "skip" or room <= EPS:
                return weight, Decision(symbol, "skipped", 0.0,
                                        f"needs {weight:.6g}, room {max(room, 0.0):.6g} in {g.config.by} {value!r} "
                                        f"under its max_weight {g.max_weight:.6g} (overflow={g.config.overflow})",
                                        limit="group_limit", group=g.label(value))
            weight = room
            decision = Decision(symbol, "clipped", weight,
                                f"clipped to the room left {room:.6g} in {g.config.by} {value!r} under its "
                                f"max_weight {g.max_weight:.6g} (overflow=clip)", limit="group_limit",
                                group=g.label(value))
    return weight, decision


def target_shares(weight: float, *, equity: float, price: float) -> int:
    """Whole shares for a target weight: floor(weight × equity ÷ raw price)."""
    if not (price > 0 and math.isfinite(price)):
        raise AllocationError(f"price must be positive, got {price}")
    return int(math.floor(weight * equity / price + 1e-9))


def reduced_shares(authored: int, *, wanted: float, allowed: float, equity: float, price: float, held: int) -> int:
    """A share target after the allocation: ``authored``, or fewer when ``allowed`` is below ``wanted``.

    ``wanted`` is the weight of the authored shares at ``price``. An unreduced target returns
    ``authored`` without a round trip through its weight, which could lose a share. For the same
    reason an increase with no room left never goes below the ``held`` shares.
    """
    if allowed >= wanted - EPS:
        return authored
    return min(authored, max(whole_shares(allowed, equity, price), held))
