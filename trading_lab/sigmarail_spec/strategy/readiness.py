"""Draft readiness checks for the fixed five-slot strategy contract.

Incomplete strategies remain valid editable documents. Readiness diagnostics are
warnings at authoring time and become hard admission errors before execution.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


SLOT_LABELS = {
    "universe": "Universe",
    "alpha": "Alpha",
    "portfolio": "Portfolio",
    "risk": "Risk",
    "execution": "Execution",
}


def pipeline_slot_runtime_diagnostics(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """Report configured canonical slots that the active LEAN host cannot execute.

    This is intentionally separate from :func:`pipeline_slot_warnings`: a
    populated slot is authored, but it is not runnable until its LEAN adapter
    is registered. The supported set stays empty until real slot adapters and
    their execution tests land; authoring capability alone is not runtime
    capability.
    """
    if document.get("slot_rules_version") != 1:
        return []
    slots = document.get("slots")
    if not isinstance(slots, Mapping):
        return []
    diagnostics: list[dict[str, str]] = []
    for slot in SLOT_LABELS:
        config = slots.get(slot)
        configured = isinstance(config, Mapping) and (
            (isinstance(config.get("rules"), list) and bool(config.get("rules")))
            or (slot == "risk" and config.get("mode") == "no_risk")
        )
        if configured:
            diagnostics.append({
                "code": "slot_runtime_unavailable",
                "slot": slot,
                "path": f"slots.{slot}",
                "severity": "error",
                "message": f"The {slot} slot has no canonical LEAN interpreter yet.",
            })
    return diagnostics


def pipeline_slot_warnings(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """Return one actionable warning for each unconfigured strategy slot.

    The function examines authored JSON before Pydantic fills model defaults so
    an implicit default cannot make an empty slot appear configured.
    """
    warnings: list[dict[str, str]] = []

    # Canonical authoring has exactly one source of behavior. Do not inspect
    # legacy fields or Pydantic defaults once the slot-rule version is set.
    if document.get("slot_rules_version") == 1:
        slots = document.get("slots")
        if not isinstance(slots, Mapping):
            return [_warning(slot, "Configure this slot before running the strategy.") for slot in SLOT_LABELS]
        for slot in SLOT_LABELS:
            config = slots.get(slot)
            configured = False
            if isinstance(config, Mapping):
                rules = config.get("rules")
                configured = isinstance(rules, list) and bool(rules)
                if slot == "risk" and config.get("mode") == "no_risk":
                    configured = isinstance(rules, list) and not rules
                if slot == "universe":
                    # Candidate production is part of Universe configuration,
                    # but the query envelope stays separate from membership
                    # rules in the authored document.
                    configured = configured and isinstance(
                        document.get("universe_query"), Mapping
                    )
            if not configured:
                message = f"Add a rule or explicit selection for {SLOT_LABELS[slot]}."
                if slot == "universe" and not isinstance(document.get("universe_query"), Mapping):
                    message = "Configure the screener query and add a Universe membership rule."
                warnings.append(_warning(slot, message))
        return warnings

    universe = document.get("universe")
    universe_ok = isinstance(universe, Mapping) and bool(universe.get("source"))
    if universe_ok and universe.get("source") == "manual":
        universe_ok = bool(universe.get("symbols"))
    if not universe_ok:
        warnings.append(_warning("universe", "Choose a universe source and its selection."))

    alpha = document.get("alpha")
    stages = document.get("stages")
    # Pipeline stages are a legacy shared representation. Only stages consumed
    # by the Alpha compiler can satisfy this slot; an exit or hedge stage must
    # not make an otherwise empty Alpha slot look configured.
    has_alpha_stage = any(
        _alpha_stage_is_configured(stage)
        for stage in (stages if isinstance(stages, list) else [])
    )
    # Selecting the generic `screen` adapter is not itself an Alpha rule. The
    # adapter needs an authored predicate/score/signal stage before it can emit
    # an insight. `always_long` is a complete, explicit signal action.
    alpha_ok = (
        isinstance(alpha, Mapping) and alpha.get("mode") == "always_long"
    ) or has_alpha_stage
    if not alpha_ok:
        warnings.append(_warning("alpha", "Choose an Alpha mode or add an Alpha rule."))

    sizing = document.get("sizing")
    if not isinstance(sizing, Mapping) or not sizing.get("policy"):
        warnings.append(_warning("portfolio", "Choose a portfolio construction and sizing policy."))

    risk = document.get("risk")
    risk_ok = False
    if isinstance(risk, Mapping):
        risk_ok = (
            risk.get("mode") == "none"
            or _has_legacy_risk_rules(risk.get("rules"))
            or risk.get("circuit_breaker") is not None
            or risk.get("time_stop_skip_if") is not None
        )
    if not risk_ok:
        exit_rules = any(
            isinstance(stage, Mapping)
            and stage.get("mode") == "exit"
            and (
                _has_executable_rule(stage.get("rules"))
                or bool(stage.get("tranches"))
                or any(
                    stage.get(field) is not None
                    for field in (
                        "init_stop",
                        "stop_loss",
                        "trailing_stop_pct",
                        "max_hold_days",
                        "atr_stop_multiplier",
                        "max_stop_loss_pct",
                        "use_atr_stops",
                        "breakeven_time_stop_days",
                        "breakeven_r_trigger",
                    )
                )
            )
            for stage in (stages if isinstance(stages, list) else [])
        )
        risk_ok = exit_rules
    if not risk_ok:
        warnings.append(_warning("risk", "Choose risk rules or explicitly select no risk rules."))

    execution = document.get("execution")
    execution_ok = isinstance(execution, Mapping) and bool(execution.get("type"))
    if execution_ok and execution.get("type") == "market_order":
        # The LEAN adapter cannot infer whether the strategy means next-open or
        # next-close. Do not let the Pydantic MOO default mask that omission.
        execution_ok = execution.get("fill_session") in {"moo", "moc"}
    if not execution_ok:
        warnings.append(_warning("execution", "Choose an execution method."))

    return warnings


def pipeline_run_admission(document: Any) -> dict[str, Any]:
    """Return the shared fail-closed admission result used before every run.

    Draft validation warnings remain warnings in the authoring API. At a run
    boundary, missing slots become errors, and configured canonical slots are
    rejected until the active LEAN host registers their interpreters.
    """
    if not isinstance(document, Mapping):
        message = "Compiled strategy has no authored PipelineDocument source and cannot be verified."
        return {
            "ready": False,
            "code": "authored_source_missing",
            "message": message,
            "diagnostics": [{
                "code": "authored_source_missing",
                "path": "",
                "severity": "error",
                "message": message,
            }],
        }

    warnings = pipeline_slot_warnings(document)
    if warnings:
        diagnostics = [
            {
                **warning,
                "code": "strategy_slot_unconfigured",
                "path": f"slots.{warning['slot']}",
                "severity": "error",
            }
            for warning in warnings
        ]
        labels = ", ".join(item["label"] for item in warnings)
        return {
            "ready": False,
            "code": "strategy_slots_incomplete",
            "message": f"Strategy has unconfigured slots: {labels}.",
            "diagnostics": diagnostics,
        }

    runtime_errors = pipeline_slot_runtime_diagnostics(document)
    if runtime_errors:
        slots = ", ".join(item["slot"] for item in runtime_errors)
        return {
            "ready": False,
            "code": "slot_runtime_unavailable",
            "message": f"Canonical five-slot rules cannot run until slot interpreters are registered: {slots}.",
            "diagnostics": runtime_errors,
        }

    return {"ready": True, "code": None, "message": None, "diagnostics": []}


def normalize_pipeline_document(document: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a draft without turning omitted fields into authored choices.

    Preserve only fields the author actually supplied. Pydantic defaults are
    useful for parsing legacy documents, but serializing them here would turn an
    omitted choice (for example, market-on-open) into apparent author intent.
    Missing and partially configured slots therefore remain visible to
    readiness checks after save/reload.
    """
    from .pipeline import PipelineDocument

    normalized = PipelineDocument.model_validate(document).model_dump(
        mode="json", by_alias=True, exclude_none=True, exclude_unset=True
    )
    # Schema identifiers are contract metadata, not behavior choices. Persist
    # them even when older authoring clients omitted them.
    normalized["schema_version"] = 2
    normalized["expression_dialect_version"] = 3
    return normalized


def _warning(slot: str, message: str) -> dict[str, str]:
    return {
        "code": "slot_unconfigured",
        "slot": slot,
        "label": SLOT_LABELS[slot],
        "message": message,
    }


def _has_executable_rule(rules: Any) -> bool:
    """A visible but unfinished/disabled rule does not configure a slot."""
    return isinstance(rules, list) and any(
        isinstance(rule, Mapping)
        and rule.get("enabled", True) is not False
        and isinstance(rule.get("when"), Mapping)
        and isinstance(rule.get("then"), list)
        and bool(rule["then"])
        for rule in rules
    )


def _has_legacy_risk_rules(rules: Any) -> bool:
    """Legacy typed risk choices are configured records, not generic rule envelopes."""
    if not isinstance(rules, list):
        return False
    return any(
        isinstance(rule, Mapping)
        and bool(rule.get("type"))
        and rule.get("enabled", True) is not False
        for rule in rules
    )


def _alpha_stage_is_configured(stage: Any) -> bool:
    if not isinstance(stage, Mapping):
        return False
    mode = stage.get("mode")
    if _has_executable_rule(stage.get("rules")):
        return mode in {"filter", "score", "signal", "confirm", "watch", "pyramid"}
    if mode in {"filter", "confirm"}:
        return bool(stage.get("filters"))
    if mode in {"score", "watch"}:
        return bool(stage.get("factors")) and isinstance(stage.get("selection"), Mapping)
    if mode == "signal":
        return bool(stage.get("entry_triggers"))
    if mode == "pyramid":
        return bool(stage.get("phases")) or stage.get("add_trigger_pct") is not None
    return False


__all__ = ["SLOT_LABELS", "normalize_pipeline_document", "pipeline_slot_warnings"]
