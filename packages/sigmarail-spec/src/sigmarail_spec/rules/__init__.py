"""SigmaRail rule engine, version 3 (ADR 0005, ADR 0006, design sections 4.5 and 4.6).

Rules are a three-valued condition plus ordered, pure actions that return typed effects.
One :class:`RuleSet` executor per slot returns a :class:`RuleTrace`. Built on
:mod:`sigmarail_spec.lang`; not yet consumed by the LEAN runtime or Studio.
"""

from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter

from .actions import (
    ACTION_TYPES,
    Action,
    ActionModel,
    CooldownAction,
    ExcludeAction,
    ExitAction,
    ExitFractionAction,
    ID_PATTERN,
    IncludeAction,
    InsightAction,
    NumericInput,
    OrderAction,
    PauseEntriesAction,
    RuleContext,
    SetStopAction,
    TargetQuantityAction,
    TargetWeightAction,
)
from .effects import (
    EFFECT_TYPES,
    Cooldown,
    Direction,
    Effect,
    Exclude,
    Exit,
    ExitFraction,
    Include,
    Insight,
    Order,
    OrderSession,
    OrderType,
    PauseEntries,
    SetStop,
    TargetQuantity,
    TargetWeight,
    TimeInForce,
    is_terminal,
)
from .rule import (
    ActionResult,
    OnceScope,
    OnceState,
    Rule,
    RuleResult,
    RuleSet,
    RuleStatus,
    RuleTrace,
    UnknownPart,
    unknown_parts,
)
from .slots import COMMON_NAMESPACES, NAMESPACE_TEXT, FixedBehaviour, SLOT_ACTIONS, SLOT_NAMESPACES, SLOT_RULES, SLOTS, Slot, SlotRules
from .validate import validate_rules

_ACTION_ADAPTER: TypeAdapter[ActionModel] = TypeAdapter(ActionModel)


def parse_rule(data: Any) -> Rule:
    """Validate JSON-compatible data into a :class:`Rule`."""
    return Rule.model_validate(data)


def parse_action(data: Any) -> Action:
    """Validate JSON-compatible data into an action."""
    return _ACTION_ADAPTER.validate_python(data)


__all__ = [
    "ACTION_TYPES",
    "COMMON_NAMESPACES",
    "EFFECT_TYPES",
    "FixedBehaviour",
    "SLOTS",
    "SLOT_ACTIONS",
    "SLOT_NAMESPACES",
    "SLOT_RULES",
    "Action",
    "ActionModel",
    "ActionResult",
    "Cooldown",
    "CooldownAction",
    "Direction",
    "Effect",
    "Exclude",
    "ExcludeAction",
    "Exit",
    "ExitAction",
    "ExitFraction",
    "ExitFractionAction",
    "ID_PATTERN",
    "Include",
    "IncludeAction",
    "Insight",
    "InsightAction",
    "NumericInput",
    "OnceScope",
    "OnceState",
    "Order",
    "OrderAction",
    "OrderSession",
    "OrderType",
    "PauseEntries",
    "PauseEntriesAction",
    "Rule",
    "RuleContext",
    "RuleResult",
    "RuleSet",
    "RuleStatus",
    "RuleTrace",
    "SetStop",
    "SetStopAction",
    "Slot",
    "SlotRules",
    "TargetQuantity",
    "TargetQuantityAction",
    "TargetWeight",
    "TargetWeightAction",
    "TimeInForce",
    "UnknownPart",
    "is_terminal",
    "parse_action",
    "parse_rule",
    "unknown_parts",
    "validate_rules",
]
