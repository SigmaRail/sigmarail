"""Canonical rule/action AST and capability metadata for SigmaRail slots.

Risk action set (Phase 1 — position lifecycle):
- Exit(fraction: float) — terminal
- Trim(fraction: float) — terminal
- RatchetStop(to: Operand, mode: Literal["max", "set"] = "max") — non-terminal
- CapWeight(to: Operand) — non-terminal, deprecated (PCM owns concentration)
- ArmCooldown(days: int) — non-terminal
- SetFlag(flag: str) — non-terminal; sets a per-position flag visible to later
  rules as ``__position.<flag>`` (e.g. tranche1_taken, runner_active). This is how
  rules declare their own bookkeeping instead of the runtime keying off rule
  names.

PCM action set (allocation decisions — see the action docstrings):
- Enter(size_scale?) — terminal; emits a buy target, consumes a slot
- Add(size_scale?) — terminal; advances the pyramid phase, emits an add target
- Skip() — terminal; suppresses the unit today
- Resize(to: Operand) — terminal; absolute weight target (0 = flatten)
- Displace(...) — non-terminal; flattens the weakest qualifying incumbent

``validate_rules(slot=...)`` enforces the per-slot vocabulary: risk actions in
a PCM rule (and vice versa) fail validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Any, Literal, Optional, Protocol, Union

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SerializeAsAny, TypeAdapter, model_validator

from sigmarail_spec.expr import (
    BoolExprItem,
    Operand,
)


def _wrap_literal(v: Any) -> Any:
    """Coerce a bare number into ``{"type": "lit", "value": v}`` — numeric
    action args are operands (EXPRESSION_SURFACE §11); literals stay accepted
    for stored-spec compatibility."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return {"type": "lit", "value": v}
    return v


# Operand children are resolved by the active implementation catalog. ``Any``
# is intentional here: a host-approved operand extension must be usable as an
# action argument without being added to this module's static Pydantic union.
CoercedOperand = Annotated[SerializeAsAny[Operand], BeforeValidator(_wrap_literal)]


class ActionBase(BaseModel):
    """Shared base for the bounded effect vocabulary.

    ``v`` pins the effect semantics a stored spec was authored against — the
    registry (:data:`ACTION_REGISTRY`) carries the current version; when an
    action's engine implementation changes in a way that alters outcomes, its
    ``version`` bumps and older ``v`` values replay against the pinned
    semantics (or lint warns). Every other field is an operand — literals
    only for enums/modes/names.
    """

    model_config = ConfigDict(extra="forbid")

    v: int = Field(default=1, ge=1)

    def apply(self, context: "ActionExecutionContext") -> Any:
        raise NotImplementedError(f"{self.type!r} has no execution implementation")


class ActionExecutionContext(Protocol):
    """Site adapter primitives used by typed action implementations.

    The action resolves and interprets its own parameters. The host context
    supplies only the effect primitives appropriate to its runtime.
    """

    def number(self, operand: Any) -> float | None: ...
    def exit(self, fraction: float | None) -> Any: ...
    def trim(self, fraction: float | None) -> Any: ...
    def ratchet_stop(self, value: float | None, mode: str) -> Any: ...
    def cap_weight(self, value: float | None) -> Any: ...
    def arm_cooldown(self, days: int | None) -> Any: ...
    def set_flag(self, flag: str) -> Any: ...
    def enter(self, size_scale: float | None) -> Any: ...
    def add(self, size_scale: float | None) -> Any: ...
    def skip(self) -> Any: ...
    def resize(self, value: float | None) -> Any: ...
    def displace(self, action: "Displace") -> Any: ...
    def include_candidate(self) -> Any: ...
    def emit_insight(
        self, direction: str, period_days: int | None, weight: float | None
    ) -> Any: ...
    def set_market_order(self, session: str) -> Any: ...
    def set_target(self, weight: float | None) -> Any: ...


class Exit(ActionBase):
    type: Literal["exit"] = "exit"
    fraction: CoercedOperand

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.exit(context.number(self.fraction))


class Trim(ActionBase):
    type: Literal["trim"] = "trim"
    fraction: CoercedOperand

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.trim(context.number(self.fraction))


class RatchetStop(ActionBase):
    type: Literal["ratchet_stop"] = "ratchet_stop"
    to: CoercedOperand
    mode: Literal["max", "set"] = "max"

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.ratchet_stop(context.number(self.to), self.mode)


class CapWeight(ActionBase):
    """DEPRECATED — kept so stored specs with a max_weight_cap rule still
    validate and evaluate. Concentration control moved to the PCM
    (max_position_weight drift scan in RiskBudgetedPortfolioConstructionModel);
    the generated ladder no longer emits this action."""

    type: Literal["cap_weight"] = "cap_weight"
    to: CoercedOperand

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.cap_weight(context.number(self.to))


class ArmCooldown(ActionBase):
    type: Literal["arm_cooldown"] = "arm_cooldown"
    days: CoercedOperand

    def apply(self, context: ActionExecutionContext) -> Any:
        value = context.number(self.days)
        return context.arm_cooldown(None if value is None else int(value))


class SetFlag(ActionBase):
    type: Literal["set_flag"] = "set_flag"
    flag: str = Field(min_length=1)

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.set_flag(self.flag)


class IncludeCandidate(ActionBase):
    """Include the current universe candidate after its rule predicate matches."""

    type: Literal["include_candidate"] = "include_candidate"

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.include_candidate()


class EmitInsight(ActionBase):
    """Emit one bounded directional LEAN insight for the current Alpha candidate."""

    type: Literal["emit_insight"] = "emit_insight"
    direction: Literal["up", "down", "flat"]
    period_days: CoercedOperand
    weight: CoercedOperand | None = None

    def apply(self, context: ActionExecutionContext) -> Any:
        period = context.number(self.period_days)
        weight = None if self.weight is None else context.number(self.weight)
        if period is None or not float(period).is_integer() or period < 1:
            raise ValueError("emit_insight period_days must resolve to a positive whole number")
        if self.weight is not None and (weight is None or not 0.0 <= weight <= 1.0):
            raise ValueError("emit_insight weight must resolve to a value in [0, 1]")
        return context.emit_insight(
            self.direction,
            int(period),
            weight,
        )


class MarketOrder(ActionBase):
    """Set the execution intent for matching targets to a market session."""

    type: Literal["market_order"] = "market_order"
    session: Literal["moo", "moc"]

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.set_market_order(self.session)


class SetTarget(ActionBase):
    """Set an explicit portfolio target weight for the current candidate."""

    type: Literal["set_target"] = "set_target"
    weight: CoercedOperand

    def apply(self, context: ActionExecutionContext) -> Any:
        weight = context.number(self.weight)
        if weight is None or not -1.0 <= weight <= 1.0:
            raise ValueError("set_target weight must resolve to a value in [-1, 1]")
        return context.set_target(weight)


# --- PCM actions (PortfolioConstruction decision units) ---
#
# PCM rules run one unified pass per rebalance over decision units — Alpha
# insights (cand.*) and insight-quiet holdings (hold.*) — in rank order with
# shared acct.* counters. Sizing is an Operand AST (``size_expr``); these
# actions decide *whether* a unit produces a target, and ``size_scale``
# multiplies the computed size (e.g. ``ref{pyr.entry_frac}`` for phase sizing).


class Enter(ActionBase):
    """Emit a buy target for the unit: size_expr × size_scale; consumes a slot."""

    type: Literal["enter"] = "enter"
    size_scale: SerializeAsAny[Operand] | None = None

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.enter(1.0 if self.size_scale is None else context.number(self.size_scale))


class Add(ActionBase):
    """Pyramid add: advance the phase state, then size_expr × size_scale."""

    type: Literal["add"] = "add"
    size_scale: SerializeAsAny[Operand] | None = None

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.add(1.0 if self.size_scale is None else context.number(self.size_scale))


class Skip(ActionBase):
    """Pass on this unit today — no target emitted. Terminal."""

    type: Literal["skip"] = "skip"

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.skip()


class Resize(ActionBase):
    """Emit an absolute weight target for the unit's symbol (0 = flatten)."""

    type: Literal["resize"] = "resize"
    to: CoercedOperand

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.resize(context.number(self.to))


class Displace(ActionBase):
    """Flatten the weakest qualifying incumbent to free a slot (non-terminal).

    The rule's ``when`` qualifies the *challenger*; these args qualify the
    *incumbent* the engine pairs with it — lowest open_r first by default, or
    lowest ``incumbent_score`` when that operand is authored (evaluated with
    ``hold.*`` bound to the incumbent). After firing, ``acct.slots_remaining``
    increments so a later ``enter`` rule can consume it. Threshold args are
    operands evaluated on the challenger unit's context — e.g.
    ``cooldown_days: cond(regime.on=0, 21, 7)`` is legal.
    """

    type: Literal["displace"] = "displace"
    min_incumbent_days: CoercedOperand = Field(
        default={"type": "lit", "value": 5}, validate_default=True
    )
    max_incumbent_r: CoercedOperand = Field(
        default={"type": "lit", "value": 1.0}, validate_default=True
    )
    immune_rs: CoercedOperand = Field(
        default={"type": "lit", "value": 95.0}, validate_default=True
    )
    cooldown_days: CoercedOperand = Field(
        default={"type": "lit", "value": 14}, validate_default=True
    )
    max_per_day: CoercedOperand = Field(
        default={"type": "lit", "value": 2}, validate_default=True
    )
    incumbent_score: Optional[SerializeAsAny[Operand]] = None

    def apply(self, context: ActionExecutionContext) -> Any:
        return context.displace(self)


ActionNode = Annotated[
    Union[
        Exit,
        Trim,
        RatchetStop,
        CapWeight,
        ArmCooldown,
        SetFlag,
        IncludeCandidate,
        EmitInsight,
        MarketOrder,
        Enter,
        Add,
        Skip,
        Resize,
        Displace,
    ],
    Field(discriminator="type"),
]


@dataclass(frozen=True)
class ActionSpec:
    """One entry in the bounded effect vocabulary — the ``then`` contract.

    ``version`` pins semantics (stored specs carry ``v``); ``operand_args``
    are evaluated through the site's slot evaluator with the unit/position
    context; ``literal_args`` are enums/modes/names that are *not* evaluated;
    ``state_effect`` names the engine state the action mutates.
    """

    version: int
    terminal: bool
    slots: frozenset[str]  # one or more of the five canonical strategy slots
    operand_args: frozenset[str]
    literal_args: frozenset[str]
    state_effect: str
    label: str
    description: str
    timing: str
    example: dict[str, Any]
    backends: frozenset[str] = frozenset({"python"})
    authoring_contracts: frozenset[str] = frozenset({"legacy_rule", "slot_rules_v1"})


ACTION_REGISTRY: dict[str, ActionSpec] = {
    "include_candidate": ActionSpec(1, True, frozenset({"universe"}), frozenset(), frozenset(), "universe_membership", "Include candidate", "Include this universe row when the rule condition is true. Later lower-priority membership rules are not evaluated for the row.", "Universe candidate evaluation", {"type": "include_candidate"}),
    "emit_insight": ActionSpec(1, True, frozenset({"alpha"}), frozenset({"period_days", "weight"}), frozenset({"direction"}), "lean_insight", "Emit insight", "Emit a directional insight for the current eligible candidate for the configured number of days.", "Alpha evaluation after universe membership", {"type": "emit_insight", "direction": "up", "period_days": 1, "weight": 1.0}),
    "market_order": ActionSpec(1, True, frozenset({"execution"}), frozenset(), frozenset({"session"}), "order_intent", "Market order", "Apply a market-on-open or market-on-close intent to matching portfolio targets using prior completed data.", "Execution of a portfolio target", {"type": "market_order", "session": "moo"}),
    "set_target": ActionSpec(1, True, frozenset({"portfolio"}), frozenset({"weight"}), frozenset(), "portfolio_target", "Set target weight", "Set the current eligible candidate's signed target portfolio weight. The weight is an expression operand from -1 (full short) through 0 (flat) to 1 (full long).", "Portfolio construction for each eligible candidate", {"type": "set_target", "weight": 0.1}, authoring_contracts=frozenset({"slot_rules_v1"})),
    "exit": ActionSpec(1, True, frozenset({"risk"}), frozenset({"fraction"}), frozenset(), "position_target", "Exit", "Sell the configured fraction of a holding; a full exit closes it and stops lower-priority rule evaluation.", "Risk rule evaluation for each open position", {"type": "exit", "fraction": 1.0}),
    "trim": ActionSpec(1, True, frozenset({"risk"}), frozenset({"fraction"}), frozenset(), "position_target", "Trim", "Sell the configured fraction of a holding, retain the remainder, and stop lower-priority rule evaluation for this position.", "Risk rule evaluation for each open position", {"type": "trim", "fraction": 0.25}),
    "ratchet_stop": ActionSpec(1, False, frozenset({"risk"}), frozenset({"to"}), frozenset({"mode"}), "stop_state", "Move stop", "Update the position stop. `max` only tightens it; `set` replaces it.", "Risk rule evaluation before exit checks", {"type": "ratchet_stop", "to": {"type": "col", "name": "sma50d"}, "mode": "max"}),
    "cap_weight": ActionSpec(1, False, frozenset({"risk"}), frozenset({"to"}), frozenset(), "position_target (deprecated)", "Cap position weight", "Legacy action retained for replay; new concentration limits belong in Portfolio Construction.", "Risk rule evaluation; legacy only", {"type": "cap_weight", "to": 0.1}, authoring_contracts=frozenset({"legacy_rule"})),
    "arm_cooldown": ActionSpec(1, False, frozenset({"risk", "pcm"}), frozenset({"days"}), frozenset(), "cooldown_state", "Arm cooldown", "Prevent the slot from repeating an eligible action for the configured number of calendar days.", "Immediately after the matching rule action", {"type": "arm_cooldown", "days": 10}),
    "set_flag": ActionSpec(1, False, frozenset({"risk", "pcm"}), frozenset(), frozenset({"flag"}), "flag_state", "Set position flag", "Store a named per-position flag for later rules to inspect.", "Immediately after the matching rule action", {"type": "set_flag", "flag": "runner_active"}),
    "enter": ActionSpec(1, True, frozenset({"pcm"}), frozenset({"size_scale"}), frozenset(), "order+slot+pyramid", "Enter position", "Emit a new position target using the legacy slot sizing expression multiplied by this scale.", "Legacy Portfolio Construction pass for each eligible candidate", {"type": "enter", "size_scale": 1.0}, authoring_contracts=frozenset({"legacy_rule"})),
    "add": ActionSpec(1, True, frozenset({"pcm"}), frozenset({"size_scale"}), frozenset(), "order+pyramid", "Add to position", "Advance the legacy configured pyramid phase and emit the sized add target.", "Legacy Portfolio Construction pass for an invested candidate", {"type": "add", "size_scale": 0.5}, authoring_contracts=frozenset({"legacy_rule"})),
    "skip": ActionSpec(1, True, frozenset({"pcm"}), frozenset(), frozenset(), "none", "Skip candidate", "Emit no target for this candidate in the current portfolio construction pass.", "Portfolio Construction pass for each candidate", {"type": "skip"}),
    "resize": ActionSpec(1, True, frozenset({"pcm"}), frozenset({"to"}), frozenset(), "order", "Set target weight", "Set the symbol's absolute target portfolio weight; zero exits the position.", "Legacy Portfolio Construction pass for each candidate or holding", {"type": "resize", "to": 0.1}, authoring_contracts=frozenset({"legacy_rule"})),
    "displace": ActionSpec(
        1, False, frozenset({"pcm"}),
        frozenset({"min_incumbent_days", "max_incumbent_r", "immune_rs", "cooldown_days", "max_per_day", "incumbent_score"}),
        frozenset(),
        "order+slot+cooldown",
        "Displace weaker holding",
        "Free a position slot by exiting a qualifying incumbent that ranks below the current challenger.",
        "Portfolio Construction pass after candidate qualification",
        {"type": "displace", "min_incumbent_days": 5, "max_incumbent_r": 1.0, "cooldown_days": 14, "max_per_day": 2},
        authoring_contracts=frozenset({"legacy_rule"}),
    ),
}
ACTION_REGISTRY = MappingProxyType(ACTION_REGISTRY)

ACTION_TERMINAL: dict[str, bool] = {
    name: spec.terminal for name, spec in ACTION_REGISTRY.items()
}
ACTION_TERMINAL = MappingProxyType(ACTION_TERMINAL)

# Per-slot action vocabularies — derived from the registry. Shared actions
# (arm_cooldown/set_flag) appear in both; the rest are slot-specific — a risk
# action in a PCM rule (or vice versa) is an authoring error worth failing loudly.
RISK_ACTIONS: frozenset[str] = frozenset(
    name for name, spec in ACTION_REGISTRY.items() if "risk" in spec.slots
)
PCM_ACTIONS: frozenset[str] = frozenset(
    name for name, spec in ACTION_REGISTRY.items() if "pcm" in spec.slots
)

UNIVERSE_ACTIONS: frozenset[str] = frozenset(
    name for name, spec in ACTION_REGISTRY.items() if "universe" in spec.slots
)
ALPHA_ACTIONS: frozenset[str] = frozenset(
    name for name, spec in ACTION_REGISTRY.items() if "alpha" in spec.slots
)
EXECUTION_ACTIONS: frozenset[str] = frozenset(
    name for name, spec in ACTION_REGISTRY.items() if "execution" in spec.slots
)


def _slot_actions(slot: str) -> frozenset[str]:
    normalized = slot.lower().replace("_", "")
    canonical = {
        "universeselection": "universe",
        "alphamodel": "alpha",
        "portfolioconstruction": "portfolio",
        "pcm": "portfolio",
        "riskmanagement": "risk",
        "executionmodel": "execution",
    }.get(normalized, normalized)
    if canonical not in {"universe", "alpha", "portfolio", "risk", "execution"}:
        raise ValueError(f"unknown strategy slot: {slot!r}")
    return frozenset(
        name for name, spec in ACTION_REGISTRY.items() if canonical in spec.slots or (
            canonical == "portfolio" and "pcm" in spec.slots
        )
    )


def action_vocabulary() -> dict[str, list[str]]:
    return {name: sorted(type_cls.model_fields) for name, type_cls in _ACTION_CLASSES.items()}


def action_catalog() -> list[dict[str, Any]]:
    """Return the human- and agent-readable action contract from the registry."""
    catalog: list[dict[str, Any]] = []
    for name, spec in sorted(ACTION_REGISTRY.items()):
        model = _ACTION_CLASSES[name]
        json_schema = model.model_json_schema()
        properties = json_schema.get("properties", {})
        parameters = []
        for field_name, field in model.model_fields.items():
            if field_name in {"type", "v"}:
                continue
            field_schema = dict(properties.get(field_name, {}))
            kind = "operand" if field_name in spec.operand_args else "literal"
            # The operand AST's full schema is already published once in the
            # expression-node catalog. Duplicating its recursive $defs for
            # every action argument made the generated capability document
            # needlessly large. Action parameters only need the editor-facing
            # type contract; Pydantic remains the validation authority.
            parameter_schema = (
                {"type": "expression", "result_type": "number"}
                if kind == "operand"
                else {
                    key: field_schema[key]
                    for key in ("type", "enum", "minimum", "maximum", "minLength", "maxLength", "pattern")
                    if key in field_schema
                }
            )
            parameters.append(
                {
                    "name": field_name,
                    "kind": kind,
                    "required": field.is_required(),
                    "label": field_schema.get("title") or field_name.replace("_", " ").title(),
                    "description": field_schema.get("description", ""),
                    "schema": parameter_schema,
                }
            )
        catalog.append({
            "id": name,
            "version": spec.version,
            "slots": sorted(spec.slots),
            "backends": sorted(spec.backends),
            "authoring_contracts": sorted(spec.authoring_contracts),
            "terminal": spec.terminal,
            "operand_args": sorted(spec.operand_args),
            "literal_args": sorted(spec.literal_args),
            "state_effect": spec.state_effect,
            "label": spec.label,
            "description": spec.description,
            "timing": spec.timing,
            "example": dict(spec.example),
            "parameters": parameters,
        })
    return catalog


_ACTION_CLASSES: dict[str, type[BaseModel]] = {
    "include_candidate": IncludeCandidate,
    "emit_insight": EmitInsight,
    "market_order": MarketOrder,
    "set_target": SetTarget,
    "exit": Exit,
    "trim": Trim,
    "ratchet_stop": RatchetStop,
    "cap_weight": CapWeight,
    "arm_cooldown": ArmCooldown,
    "set_flag": SetFlag,
    "enter": Enter,
    "add": Add,
    "skip": Skip,
    "resize": Resize,
    "displace": Displace,
}
_ACTION_CLASSES = MappingProxyType(_ACTION_CLASSES)


class Phase(BaseModel):
    """One progressive-entry phase (PCM pyramid geometry).

    ``trigger`` gates *advancing into* this phase: a bool AST evaluated on the
    unit context (``cand``/``hold``/``acct``/``pyr``/``regime`` + T-1 row) at
    ``add``-apply time. Phase 0's trigger is ignored — entry is owned by
    ``enter`` rules. ``extra="forbid"`` — a silently-dropped key is exactly
    the dead-config residue the typed model exists to catch.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    size_pct: float = Field(gt=0.0, le=1.0)
    trigger: BoolExprItem | None = None
    # Generation-side field declared by the canonical PyramidPhase schema
    # (sigmarail_query_core.strategy.pipeline): the phase's share of the risk
    # budget. Emitted as null across the stored corpus and not yet consumed
    # by the runtime — declared here so stored specs still parse while
    # extra="forbid" keeps catching real typos.
    risk_pct: float | None = Field(default=None, gt=0.0, le=1.0)


_PHASE_ADAPTER = TypeAdapter(list[Phase])


def validate_phases(phases: list[dict] | None) -> list[dict]:
    """Validate a ``phases`` list; returns normalized dicts (trigger ASTs kept
    as dicts — engines read raw JSON)."""
    if not phases:
        return []
    return [p.model_dump(exclude_none=True) for p in _PHASE_ADAPTER.validate_python(phases)]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    enabled: bool = True
    priority: int = 0
    once: bool = False
    when: BoolExprItem
    then: list[ActionNode] = Field(default_factory=list)
    tag: str | None = None
    description: str | None = Field(
        default=None,
        description=(
            "Human-readable intent for the rule — what it is supposed to do in "
            "the model. Display-only; never affects evaluation."
        ),
    )

    @model_validator(mode="after")
    def _once_needs_name(self) -> Rule:
        if self.once and not self.name:
            raise ValueError("once=true requires a non-empty name")
        if self.enabled and not self.then:
            raise ValueError("enabled rules require at least one action")
        return self

    def execute(self, context: "RuleExecutionContext") -> "RuleExecutionResult":
        """Evaluate this typed rule and execute actions in authored order."""
        if not self.enabled:
            return RuleExecutionResult(False, False, skipped="disabled")
        if self.once and context.rule_has_fired(self.name):
            return RuleExecutionResult(False, False, skipped="once")
        if self.when.evaluate(context.expression_context()) is not True:
            return RuleExecutionResult(False, False)
        terminal = False
        for action in self.then:
            action.apply(context.action_context())
            terminal = terminal or ACTION_TERMINAL.get(action.type, False)
        context.mark_rule_fired(self.name)
        return RuleExecutionResult(True, terminal)


class RuleExecutionContext(ActionExecutionContext, Protocol):
    def expression_context(self) -> Any: ...
    def action_context(self) -> ActionExecutionContext: ...
    def rule_has_fired(self, name: str) -> bool: ...
    def mark_rule_fired(self, name: str) -> None: ...


@dataclass(frozen=True)
class RuleExecutionResult:
    matched: bool
    terminal: bool
    skipped: str | None = None


def validate_rules(
    rules: list[dict] | None,
    *,
    slot: str,
    catalog: Any | None = None,
) -> list[Any]:
    """Validate and parse a list of rule dicts.

    Raises ``ValueError`` on the first failure so the caller can surface it as
    E202/E203/E204 at spec-save time.
    """
    if not rules:
        return []
    if not isinstance(rules, list):
        raise ValueError(f"{slot}: rules must be a list, got {type(rules).__name__}")
    if catalog is not None:
        # The catalog path is intentionally open to any of the five fixed
        # slots. A host may inject a trusted action implementation for Alpha,
        # Universe, or Execution without adding it to this module's built-in
        # Risk/Portfolio action union.
        catalog_slot = _canonical_catalog_slot(slot)
        out = []
        seen: set[str] = set()
        for idx, raw in enumerate(rules):
            if not isinstance(raw, dict):
                raise ValueError(f"{slot}[{idx}]: rule must be a dict, got {type(raw).__name__}")
            name = str(raw.get("name") or f"rule_{idx}")
            if name in seen:
                raise ValueError(f"{slot}: duplicate rule name {name!r}")
            seen.add(name)
            try:
                out.append(catalog.bind_rule({**raw, "name": name}, slot=catalog_slot))
            except Exception as exc:
                raise ValueError(f"{slot}[{idx}] ({name}): {exc}") from exc
        return out
    # The static Pydantic union remains the compatibility path for built-in
    # actions. It cannot execute injected actions and is intentionally limited
    # to slots whose action vocabulary is part of that union.
    allowed = _slot_actions(slot)
    out: list[Rule] = []
    seen_names: set[str] = set()
    for idx, raw in enumerate(rules):
        if not isinstance(raw, dict):
            raise ValueError(f"{slot}[{idx}]: rule must be a dict, got {type(raw).__name__}")
        name = str(raw.get("name") or f"rule_{idx}")
        if name in seen_names:
            raise ValueError(f"{slot}: duplicate rule name {name!r}")
        seen_names.add(name)
        when = raw.get("when")
        if not isinstance(when, dict):
            raise ValueError(f"{slot}[{idx}] ({name}): 'when' must be a bool AST dict")
        then = raw.get("then")
        enabled = raw.get("enabled", True)
        if type(enabled) is not bool:
            raise ValueError(f"{slot}[{idx}] ({name}): 'enabled' must be a boolean")
        if not isinstance(then, list) or (enabled and not then):
            raise ValueError(f"{slot}[{idx}] ({name}): enabled rule 'then' must be a non-empty list of actions")
        try:
            rule = Rule.model_validate(
                {
                    "name": name,
                    "enabled": raw.get("enabled", True),
                    "priority": raw.get("priority", 0),
                    "once": raw.get("once", False),
                    "when": when,
                    "then": then,
                    "tag": raw.get("tag"),
                    "description": raw.get("description"),
                }
            )
        except Exception as exc:
            raise ValueError(f"{slot}[{idx}] ({name}): {exc}") from exc
        for action in rule.then:
            if action.type not in allowed:
                raise ValueError(
                    f"{slot}[{idx}] ({name}): action {action.type!r} is not valid "
                    f"in this slot — allowed: {sorted(allowed)}"
                )
        out.append(rule)
    return out


def _canonical_catalog_slot(slot: str) -> str:
    normalized = slot.strip().lower().replace("_", "")
    aliases = {
        "universeselection": "universe",
        "portfolioconstruction": "portfolio",
        "pcm": "portfolio",
        "riskmanagement": "risk",
    }
    canonical = aliases.get(normalized, normalized)
    if canonical not in {"universe", "alpha", "portfolio", "risk", "execution"}:
        raise ValueError(f"unknown strategy slot {slot!r}")
    return canonical


# Re-export the action classes for convenience.
__all__ = [
    "ACTION_REGISTRY",
    "ACTION_TERMINAL",
    "ActionBase",
    "ActionSpec",
    "ALPHA_ACTIONS",
    "CoercedOperand",
    "EXECUTION_ACTIONS",
    "IncludeCandidate",
    "EmitInsight",
    "MarketOrder",
    "PCM_ACTIONS",
    "RISK_ACTIONS",
    "UNIVERSE_ACTIONS",
    "ActionNode",
    "Add",
    "ArmCooldown",
    "CapWeight",
    "Displace",
    "Enter",
    "Phase",
    "RatchetStop",
    "Resize",
    "Rule",
    "SetFlag",
    "Skip",
    "Trim",
    "action_vocabulary",
    "action_catalog",
    "validate_phases",
    "validate_rules",
]
