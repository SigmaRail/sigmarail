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


def pipeline_slot_warnings(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """Return one actionable warning for each unconfigured strategy slot.

    The function examines authored JSON before Pydantic fills model defaults so
    an implicit default cannot make an empty slot appear configured.
    """
    warnings: list[dict[str, str]] = []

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
    alpha_stage_modes = {"filter", "score", "signal", "confirm", "watch", "pyramid"}
    has_alpha_stage = any(
        isinstance(stage, Mapping) and stage.get("mode") in alpha_stage_modes
        for stage in (stages if isinstance(stages, list) else [])
    )
    alpha_ok = (
        isinstance(alpha, Mapping) and bool(alpha.get("mode"))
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
            or bool(risk.get("rules"))
            or risk.get("circuit_breaker") is not None
            or risk.get("time_stop_skip_if") is not None
        )
    if not risk_ok:
        exit_rules = any(
            isinstance(stage, Mapping)
            and stage.get("mode") == "exit"
            and (
                bool(stage.get("rules"))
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
    if not isinstance(execution, Mapping) or not execution.get("type"):
        warnings.append(_warning("execution", "Choose an execution method."))

    return warnings


def normalize_pipeline_document(document: Mapping[str, Any]) -> dict[str, Any]:
    """Materialize defaults inside selected slots without filling empty slots.

    Pydantic defaults become authored, serialized values for any slot the author
    selected. Missing top-level slots stay missing so draft diagnostics and run
    admission remain truthful.
    """
    from .pipeline import PipelineDocument

    normalized = PipelineDocument.model_validate(document).model_dump(
        mode="json", exclude_none=True
    )
    for slot in ("universe", "alpha", "sizing", "risk", "execution"):
        if slot not in document:
            normalized.pop(slot, None)
    return normalized


def _warning(slot: str, message: str) -> dict[str, str]:
    return {
        "code": "slot_unconfigured",
        "slot": slot,
        "label": SLOT_LABELS[slot],
        "message": message,
    }


__all__ = ["SLOT_LABELS", "normalize_pipeline_document", "pipeline_slot_warnings"]
