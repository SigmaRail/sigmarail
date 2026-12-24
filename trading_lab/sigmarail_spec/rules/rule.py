"""One rule model and one executor (ADR 0005, design section 4.5).

A :class:`Rule` is a three-valued condition plus ordered actions. A :class:`RuleSet`
evaluates the rules of one slot for one symbol and returns a :class:`RuleTrace`: every
rule's result, the unknown parts of its condition (ADR 0003), the effects produced and
why any rule or action was skipped. Evaluation is pure; ``once`` bookkeeping is passed in
as an immutable :class:`OnceState` and the updated state is returned in the trace.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..lang import UNKNOWN, EvalContext, EvaluationError, Expr, Node, Ref
from . import effects as fx
from .actions import ID_PATTERN, ActionModel, RuleContext, text
from .slots import Slot

OnceScope = Literal["symbol", "position", "strategy"]
RuleStatus = Literal["matched", "false", "unknown", "skipped"]

_ID = ID_PATTERN


class Rule(BaseModel):
    """``when`` is true, do ``then``. Only an exactly true condition matches (ADR 0003)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_ID, **text(
        "Rule id", "text", "A short name unique in the strategy, such as r0. Traces and trades name the rule by it."))
    label: str = Field(min_length=1, **text("Label", "text", "A plain name for the rule, such as Stopped out."))
    when: Expr = Field(**text(
        "When", "bool",
        "The condition. The rule acts only when it is exactly true: false and unknown both mean it does nothing."))
    then: list[ActionModel] = Field(min_length=1, **text(
        "Then", "text", "One or more actions the rule takes, each one its slot allows."))
    priority: int = Field(default=0, **text(
        "Priority", "ratio",
        "Within a slot, rules run from the highest number down; equal priorities run in the order written. A "
        "terminal action stops the rules below it for that stock at this decision."))
    once: OnceScope | None = Field(default=None, **text(
        "Once", "text",
        "How often the rule may fire: once per position (a partial sale doesn't reset it), once per symbol or "
        "once per strategy in the run. Left out, it fires every time it matches."))

    def describe(self) -> str:
        actions = "; ".join(a.describe() for a in self.then)
        return f"when {self.when.describe()}: {actions}"


# --- once bookkeeping -----------------------------------------------------------------


@dataclass(frozen=True)
class OnceState:
    """Which ``once`` rules have fired, keyed by scope, rule id and symbol.

    A ``strategy`` scope entry has no symbol. The caller owns this value: it passes the
    current state in and keeps the state returned in the trace. A full close of a position
    clears that symbol's ``position`` entries (ADR 0012) via :meth:`clear_position`.
    """

    fired: frozenset[tuple[OnceScope, str, str | None]] = frozenset()

    @staticmethod
    def key(scope: OnceScope, rule_id: str, symbol: str) -> tuple[OnceScope, str, str | None]:
        return (scope, rule_id, None if scope == "strategy" else symbol)

    def has_fired(self, scope: OnceScope, rule_id: str, symbol: str) -> bool:
        return self.key(scope, rule_id, symbol) in self.fired

    def mark(self, scope: OnceScope, rule_id: str, symbol: str) -> OnceState:
        return OnceState(self.fired | {self.key(scope, rule_id, symbol)})

    def clear_position(self, symbol: str) -> OnceState:
        return OnceState(frozenset(k for k in self.fired if not (k[0] == "position" and k[2] == symbol)))


# --- trace ----------------------------------------------------------------------------


@dataclass(frozen=True)
class UnknownPart:
    """The origin of an unknown result: an unknown field, or a node such as division by zero."""

    path: str
    description: str
    field: str | None = None


@dataclass(frozen=True)
class ActionResult:
    index: int
    type: str
    effects: tuple[fx.Effect, ...]
    unknown_inputs: tuple[str, ...] = ()
    """Numeric inputs that were unknown, which is why no effect was produced."""
    dropped_reason: str | None = None
    """Why the action was not run; set only for a second Portfolio target in one rule (ADR 0094)."""


@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    status: RuleStatus
    unknown: tuple[UnknownPart, ...] = ()
    actions: tuple[ActionResult, ...] = ()
    skipped_reason: str | None = None

    @property
    def effects(self) -> tuple[fx.Effect, ...]:
        return tuple(e for a in self.actions for e in a.effects)


@dataclass(frozen=True)
class RuleTrace:
    """Everything one ``RuleSet.evaluate`` call decided, and why."""

    slot: Slot
    symbol: str
    rules: tuple[RuleResult, ...]
    once_state: OnceState = field(default_factory=OnceState)
    stopped_by: str | None = None
    """Id of the rule whose terminal effect stopped later rules, if any."""

    @property
    def effects(self) -> tuple[fx.Effect, ...]:
        return tuple(e for r in self.rules for e in r.effects)

    @property
    def matched(self) -> tuple[str, ...]:
        return tuple(r.rule_id for r in self.rules if r.status == "matched")

    @property
    def no_match(self) -> bool:
        """True when no rule matched; its meaning is the slot's ``no_match`` (ADR 0006)."""
        return not self.matched

    def result(self, rule_id: str) -> RuleResult:
        for r in self.rules:
            if r.rule_id == rule_id:
                return r
        raise KeyError(rule_id)


def unknown_parts(node: Node, ctx: EvalContext, path: str = "$") -> tuple[UnknownPart, ...]:
    """The deepest sub-expressions that make ``node`` unknown.

    A node is reported when it evaluates to ``UNKNOWN`` and none of its children do, so an
    unknown field is reported as itself and ``x / 0`` is reported as the division.
    Returns an empty tuple when ``node`` is known.
    """

    def value(n: Node) -> Any:
        try:
            return n.evaluate(ctx)
        except EvaluationError:
            return None  # not supplied; evaluating the whole rule already raised or skipped it

    if value(node) is not UNKNOWN:
        return ()
    found: list[UnknownPart] = []
    for part, child in node.children():
        found.extend(unknown_parts(child, ctx, f"{path}.{part}"))
    if found:
        return tuple(found)
    ref = f"{node.ns}.{node.field}" if isinstance(node, Ref) else None
    return (UnknownPart(path, node.describe(), ref),)


# --- executor -------------------------------------------------------------------------

_SECOND_TARGET = "an earlier action in this rule already set the target"


class RuleSet(BaseModel):
    """The rules of one slot. Validate with :func:`sigmarail_spec.rules.validate_rules`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot: Slot
    rules: list[Rule]

    @model_validator(mode="after")
    def _unique_ids(self) -> RuleSet:
        seen: set[str] = set()
        for rule in self.rules:
            if rule.id in seen:
                raise ValueError(f"duplicate rule id {rule.id!r}")
            seen.add(rule.id)
        return self

    def ordered(self) -> list[Rule]:
        """Priority descending, then authored order."""
        indexed = sorted(enumerate(self.rules), key=lambda pair: (-pair[1].priority, pair[0]))
        return [rule for _, rule in indexed]

    def evaluate(
        self,
        symbol: str,
        values: dict[tuple[str, str], Any],
        once_state: OnceState | None = None,
    ) -> RuleTrace:
        """Evaluate every rule for ``symbol``. ``None`` values are unknown (ADR 0003).

        A field that a rule reads but ``values`` does not supply raises
        :class:`~sigmarail_spec.lang.EvaluationError`; that is a caller error, not unknown.
        """
        ctx = RuleContext(values, symbol)
        state = once_state or OnceState()
        results: list[RuleResult] = []
        stopped_by: str | None = None
        for rule in self.ordered():
            if stopped_by is not None:
                results.append(RuleResult(rule.id, "skipped", skipped_reason=f"stopped by terminal effect of rule {stopped_by!r}"))
                continue
            if rule.once is not None and state.has_fired(rule.once, rule.id, symbol):
                results.append(RuleResult(rule.id, "skipped", skipped_reason=f"once per {rule.once}: already fired"))
                continue
            outcome = rule.when.evaluate(ctx)
            if outcome is UNKNOWN:
                results.append(RuleResult(rule.id, "unknown", unknown=unknown_parts(rule.when, ctx)))
                continue
            if outcome is not True:
                results.append(RuleResult(rule.id, "false"))
                continue
            actions: list[ActionResult] = []
            terminal = False
            rule_ctx = ctx.for_rule(rule.id)
            for index, action in enumerate(rule.then):
                if terminal and self.slot == "portfolio":
                    # ADR 0094 rule 1: one target per symbol, so the rule's first target stands.
                    actions.append(ActionResult(index, action.type, (), dropped_reason=_SECOND_TARGET))
                    continue
                produced = tuple(action.effects(rule_ctx))
                missing = () if produced else action.unknown_inputs(rule_ctx)
                actions.append(ActionResult(index, action.type, produced, missing))
                terminal = terminal or any(fx.is_terminal(e) for e in produced)
            result = RuleResult(rule.id, "matched", actions=tuple(actions))
            results.append(result)
            if rule.once is not None and result.effects:
                state = state.mark(rule.once, rule.id, symbol)
            if terminal:
                stopped_by = rule.id
        return RuleTrace(self.slot, symbol, tuple(results), state, stopped_by)


__all__ = [
    "ActionResult",
    "OnceScope",
    "OnceState",
    "Rule",
    "RuleResult",
    "RuleSet",
    "RuleStatus",
    "RuleTrace",
    "UnknownPart",
    "unknown_parts",
]
