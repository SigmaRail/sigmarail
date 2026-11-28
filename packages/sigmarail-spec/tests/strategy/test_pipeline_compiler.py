"""Unit tests for the pipeline compiler (no ClickHouse)."""

from __future__ import annotations

import json

import pytest

from sigmarail_spec.strategy import (
    PipelineDocument,
    compile_pipeline,
)
from sigmarail_spec.strategy.presets import get_preset, list_presets


def test_unversioned_pipeline_documents_bind_as_current_authoring_schema() -> None:
    doc = PipelineDocument.model_validate({"strategy_name": "Legacy"})
    assert doc.schema_version == 2
    assert doc.expression_dialect_version == 3


def _momentum_doc() -> PipelineDocument:
    return PipelineDocument.model_validate(
        {
            "strategy_name": "Momentum",
            "stages": [
                {
                    "name": "Filter",
                    "mode": "filter",
                    "filters": [
                        {"op": "gte", "left": "close", "right": 10},
                        {"op": "gte", "left": "rs_rating", "right": 70},
                    ],
                    "max_candidates": 101,
                },
                {
                    "name": "Rank",
                    "mode": "score",
                    "factors": [{"name": "momentum", "weight": 1.0}],
                    "selection": {"method": "top_n", "n": 10},
                },
            ],
        }
    )


def _leaf_count(nodes: list) -> int:
    return sum(
        _leaf_count(item["items"]) if item.get("type") in {"all", "any"} else 1
        for item in nodes
    )


def test_compile_momentum_single_factor() -> None:
    doc = _momentum_doc()
    spec = compile_pipeline(doc)
    assert spec["Kind"] == "SigmaRailStrategyV2"
    assert spec["SchemaVersion"] == 2
    assert spec["ExpressionDialectVersion"] == 3
    assert spec["Framework"]["Alpha"]["Type"] == "SigmaRailScreenerAlphaModel"
    universe = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]
    assert "rs_rating" in universe["select"]
    assert universe["where"]["type"] == "all"
    assert len(universe["where"]["items"]) == 2


def test_compiler_does_not_add_an_implicit_alpha_stop_or_cooldown() -> None:
    spec = compile_pipeline(_momentum_doc())
    alpha = spec["Framework"]["Alpha"]["Parameters"]
    # Exit policy belongs to the authored Risk slot. Keep the legacy Alpha
    # constructor from silently activating its historical defaults.
    assert alpha["stop_loss_pct"] == 0.0
    assert alpha["stop_cooldown_days"] == 0


def test_compile_composite_multi_factor() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Value Momentum",
            "stages": [
                {
                    "name": "Filter",
                    "mode": "filter",
                    "filters": [{"op": "gte", "left": "close", "right": 10}],
                    "max_candidates": 101,
                },
                {
                    "name": "Rank",
                    "mode": "score",
                    "factors": [
                        {"name": "momentum", "weight": 0.50},
                        {"name": "value", "weight": 0.50},
                    ],
                    "selection": {"method": "top_n", "n": 10},
                },
            ],
        }
    )
    spec = compile_pipeline(doc)
    alpha = spec["Framework"]["Alpha"]
    assert alpha["Type"] == "SigmaRailScreenerAlphaModel"
    # field_weights keys are physical L7 columns, not semantic factor names
    assert alpha["Parameters"]["field_weights"] == {
        "rs_rating": 0.50,
        "valuation_rating": 0.50,
    }
    universe = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]
    assert "rs_rating" in universe["select"]
    assert "valuation_rating" in universe["select"]


def test_compile_preserves_stage_documentation() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Documented",
            "stages": [
                {
                    "name": "Quality Filter",
                    "mode": "filter",
                    "filters": [{"op": "gte", "left": "close", "right": 10}],
                    "documentation": {
                        "purpose": "Keep liquid candidates",
                        "inputs": ["close", "volume"],
                        "expression": "close >= 10",
                        "confirmation": "At least one candidate remains",
                        "effect": "Narrows the universe",
                        "variables": {"min_price": "10"},
                        "notes": "Applied before ranking",
                    },
                },
                {
                    "name": "Momentum Rank",
                    "mode": "score",
                    "factors": [{"name": "momentum", "weight": 1.0}],
                    "documentation": {
                        "purpose": "Rank by momentum",
                        "variables": {"factor": "momentum"},
                    },
                },
            ],
        }
    )

    spec = compile_pipeline(doc)
    records = json.loads(spec["AlgorithmParameters"]["stage-documentation"])

    assert [record["mode"] for record in records] == ["filter", "score"]
    assert records[0]["name"] == "Quality Filter"
    assert records[0]["documentation"]["purpose"] == "Keep liquid candidates"
    assert records[1]["documentation"]["variables"] == {"factor": "momentum"}


def test_compile_passes_unknown_factor_as_raw_column() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Raw",
            "stages": [
                {
                    "name": "Rank",
                    "mode": "score",
                    "factors": [{"name": "not_a_real_factor", "weight": 1.0}],
                    "selection": {"method": "top_n", "n": 5},
                },
            ],
        }
    )
    spec = compile_pipeline(doc)
    # Unknown factor passes through as a raw physical column (flexible slots).
    assert spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["order_by"][0]["field"] == "not_a_real_factor"
def test_compile_pyramid_uses_pyramid_alpha() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Pyramid",
            "stages": [
                {
                    "name": "Filter",
                    "mode": "filter",
                    "filters": [{"op": "gte", "left": "close", "right": 10}],
                    "max_candidates": 50,
                },
                {
                    "name": "Rank",
                    "mode": "score",
                    "factors": [{"name": "momentum", "weight": 1.0}],
                    "selection": {"method": "top_n", "n": 10},
                },
                {
                    "name": "Scale In",
                    "mode": "pyramid",
                    "phases": [
                        {"name": "test", "size_pct": 0.50},
                        {"name": "full", "size_pct": 0.50},
                    ],
                },
            ],
        }
    )
    spec = compile_pipeline(doc)
    assert spec["Framework"]["Alpha"]["Type"] == "SigmaRailScreenerAlphaModel"
    pcm = spec["Framework"]["PortfolioConstruction"]["Parameters"]
    assert len(pcm["phases"]) == 2


def test_compile_exit_maps_to_progressive_risk() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Exit",
            "stages": [
                {
                    "name": "Filter",
                    "mode": "filter",
                    "filters": [{"op": "gte", "left": "close", "right": 10}],
                    "max_candidates": 50,
                },
                {
                    "name": "Sell",
                    "mode": "exit",
                    "tranches": [{"trigger_r": 2.5, "sell_pct": 0.20}],
                    "max_hold_days": 25,
                    "trailing_stop_pct": 0.15,
                },
            ],
        }
    )
    spec = compile_pipeline(doc)
    risk = spec["Framework"]["RiskManagement"]
    assert risk["Type"] == "SigmaRailRiskManagementModel"
    assert risk["Parameters"]["rules"][0]["kind"] == "progressive"
    assert risk["Parameters"]["rules"][0]["parameters"]["take_profit_r"] == 2.5
    assert risk["Parameters"]["rules"][0]["parameters"]["max_holding_days"] == 25


def test_compile_hedge_alone_does_not_write_dead_algorithm_param() -> None:
    """Hedge config without uses[] must not emit dead hedge-instruments blob."""
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Hedged",
            "stages": [
                {
                    "name": "Filter",
                    "mode": "filter",
                    "filters": [{"op": "gte", "left": "close", "right": 10}],
                    "max_candidates": 50,
                },
            ],
            "hedge": {"instruments": [{"ticker": "SH", "max_allocation": 0.25}]},
        }
    )
    spec = compile_pipeline(doc)
    assert "hedge-instruments" not in (spec.get("AlgorithmParameters") or {})


def test_circuit_breaker_is_compiled_in_risk_slot_and_round_trips() -> None:
    from sigmarail_spec.strategy import decompile_pipeline

    doc = PipelineDocument.model_validate({
        "strategy_name": "Circuit Breaker",
        "stages": [{
            "name": "Candidates",
            "mode": "filter",
            "filters": [{"op": "gte", "left": "close", "right": 1}],
            "max_candidates": 10,
        }],
        "risk": {"circuit_breaker": {
            "drawdown": 0.12,
            "pause_days": 15,
            "apply_to_always_long": True,
        }},
    })
    spec = compile_pipeline(doc)
    risk = spec["Framework"]["RiskManagement"]["Parameters"]
    assert risk["circuit_breaker"] == {
        "version": 1,
        "drawdown": 0.12,
        "pause_days": 15,
        "apply_to_always_long": True,
    }
    assert risk["signal_mode"] == "screen"
    assert not any("circuit_" in key for key in spec["Framework"]["Alpha"]["Parameters"])
    assert not any("circuit_" in key for key in (spec.get("AlgorithmParameters") or {}))
    restored = decompile_pipeline(spec)
    assert restored.risk.circuit_breaker.drawdown == 0.12
    assert restored.risk.circuit_breaker.pause_days == 15
    assert restored.risk.circuit_breaker.apply_to_always_long is True


def test_explicit_no_risk_selection_compiles_and_round_trips() -> None:
    from sigmarail_spec.strategy import decompile_pipeline

    doc = PipelineDocument.model_validate({
        "strategy_name": "No Risk Policy",
        "stages": [],
        "risk": {"mode": "none"},
    })
    spec = compile_pipeline(doc)
    assert spec["Framework"]["RiskManagement"]["Type"] == "SigmaRailRiskManagementModel"
    assert spec["Framework"]["RiskManagement"]["Parameters"]["rules"] == []
    assert "circuit_breaker" not in spec["Framework"]["RiskManagement"]["Parameters"]
    assert decompile_pipeline(spec).risk.mode == "none"


def test_explicit_no_risk_cannot_coexist_with_risk_controls() -> None:
    with pytest.raises(ValueError, match="cannot be combined"):
        PipelineDocument.model_validate({
            "strategy_name": "Conflicting Risk",
            "risk": {"mode": "none", "rules": [{"type": "trailing"}]},
        })


def test_empty_exit_stage_does_not_compile_implicit_progressive_risk() -> None:
    doc = PipelineDocument.model_validate({
        "strategy_name": "Empty exit stage",
        "stages": [{"name": "Exit rules", "mode": "exit"}],
    })
    spec = compile_pipeline(doc)
    risk = spec["Framework"]["RiskManagement"]
    assert risk["Parameters"].get("rules") == []
    assert risk["Parameters"].get("take_profit_r") is None
    assert risk["Parameters"].get("trailing_stop_pct") is None


def test_slot_readiness_warnings_distinguish_incomplete_draft_from_explicit_no_ops() -> None:
    from sigmarail_spec.strategy import normalize_pipeline_document, pipeline_slot_warnings

    assert [w["slot"] for w in pipeline_slot_warnings({"strategy_name": "Draft"})] == [
        "universe", "alpha", "portfolio", "risk", "execution",
    ]
    ready = {
        "universe": {"source": "manual", "symbols": ["SPY"]},
        "alpha": {"mode": "always_long"},
        "sizing": {"policy": "equal_weight"},
        "risk": {"mode": "none"},
        "execution": {"type": "market_order", "fill_session": "moo"},
    }
    assert pipeline_slot_warnings(ready) == []
    screen_without_rule = {**ready, "alpha": {"mode": "screen"}}
    assert "alpha" in {warning["slot"] for warning in pipeline_slot_warnings(screen_without_rule)}
    execution_without_session = {**ready, "execution": {"type": "market_order"}}
    assert "execution" in {warning["slot"] for warning in pipeline_slot_warnings(execution_without_session)}

    normalized = normalize_pipeline_document({
        "strategy_name": "Draft",
        "stages": [],
        "execution": {"type": "market_order"},
    })
    assert normalized["execution"] == {"type": "market_order"}
    assert "universe" not in normalized
    assert {warning["slot"] for warning in pipeline_slot_warnings(normalized)} == {
        "universe", "alpha", "portfolio", "risk", "execution",
    }


def test_canonical_runtime_diagnostics_do_not_confuse_authored_with_executable() -> None:
    from sigmarail_spec.strategy import pipeline_slot_runtime_diagnostics

    document = {
        "slot_rules_version": 1,
        "slots": {
            "universe": {"rules": [{"id": "u"}]},
            "alpha": {"rules": [{"id": "a"}]},
            "portfolio": {"rules": [{"id": "p"}]},
            "risk": {"mode": "no_risk", "rules": []},
            "execution": {"rules": [{"id": "e"}]},
        },
    }
    assert {item["slot"] for item in pipeline_slot_runtime_diagnostics(document)} == {
        "universe", "alpha", "portfolio", "risk", "execution",
    }
    assert pipeline_slot_runtime_diagnostics({"schema_version": 2}) == []


def test_exit_only_stage_does_not_satisfy_alpha_slot() -> None:
    from sigmarail_spec.strategy import pipeline_slot_warnings

    warnings = pipeline_slot_warnings({
        "stages": [{"mode": "exit", "rules": [{"type": "max_hold"}]}],
        "risk": {"rules": [{"type": "max_hold"}]},
    })
    assert "alpha" in {warning["slot"] for warning in warnings}


def test_empty_alpha_and_unfinished_risk_rule_do_not_satisfy_slots() -> None:
    from sigmarail_spec.strategy import pipeline_slot_warnings

    warnings = pipeline_slot_warnings({
        "universe": {"source": "manual", "symbols": ["SPY"]},
        "stages": [
            {"name": "Entry", "mode": "signal", "entry_triggers": []},
            {
                "name": "Exit",
                "mode": "exit",
                "rules": [{
                    "name": "unfinished",
                    "enabled": False,
                    "priority": 0,
                    "once": False,
                    "when": {"type": "bool", "value": False},
                    "then": [],
                }],
            },
        ],
        "sizing": {"policy": "equal_weight"},
        "execution": {"type": "market_order", "fill_session": "moo"},
    })
    assert {item["slot"] for item in warnings} == {"alpha", "risk"}


def _canonical_empty_slots_document() -> dict:
    return {
        "schema_version": 2,
        "expression_dialect_version": 3,
        "slot_rules_version": 1,
        "strategy_name": "Composable draft",
        "slots": {
            "universe": {"rules": []},
            "alpha": {"rules": []},
            "portfolio": {"rules": []},
            "risk": {"mode": None, "rules": []},
            "execution": {"rules": []},
        },
    }


def test_canonical_slot_document_is_strict_and_warns_for_every_empty_slot() -> None:
    from pydantic import ValidationError
    from sigmarail_spec.strategy import PipelineDocument, pipeline_slot_warnings

    raw = _canonical_empty_slots_document()
    doc = PipelineDocument.model_validate(raw)
    assert doc.slot_rules_version == 1
    slot_schema = PipelineDocument.model_json_schema()["allOf"]
    assert slot_schema[0]["then"]["required"] == ["slots"]
    assert "not" in slot_schema[0]["then"]
    assert slot_schema[1]["if"]["properties"]["slots"]["type"] == "object"
    assert [item["slot"] for item in pipeline_slot_warnings(raw)] == [
        "universe", "alpha", "portfolio", "risk", "execution",
    ]
    assert pipeline_slot_warnings({
        **raw,
        "slots": {**raw["slots"], "risk": {"mode": "no_risk", "rules": []}},
    }) == [
        {"code": "slot_unconfigured", "slot": slot, "label": label,
         "message": (
             "Configure the screener query and add a Universe membership rule."
             if slot == "universe"
             else f"Add a rule or explicit selection for {label}."
         )}
        for slot, label in (
            ("universe", "Universe"), ("alpha", "Alpha"),
            ("portfolio", "Portfolio"), ("execution", "Execution"),
        )
    ]

    with pytest.raises(ValidationError, match="cannot mix legacy behavior fields"):
        PipelineDocument.model_validate({**raw, "execution": {"fill_session": "moo"}})
    with pytest.raises(ValidationError, match="cannot mix legacy behavior fields"):
        PipelineDocument.model_validate({**raw, "universe": {"screen": []}})
    with pytest.raises(ValidationError, match="extra_forbidden"):
        PipelineDocument.model_validate({**raw, "slots": {**raw["slots"], "hedge": {"rules": []}}})
    with pytest.raises(ValidationError, match="risk rules require mode"):
        PipelineDocument.model_validate({
            **raw,
            "slots": {
                **raw["slots"],
                "risk": {"rules": [{
                    "id": "stop", "label": "Stop", "priority": 0, "once": False,
                    "when": {"type": "bool", "value": True},
                    "then": [{"type": "exit"}],
                }]},
            },
        })


def test_canonical_universe_query_is_separate_typed_ast_and_required_for_universe_readiness() -> None:
    from pydantic import ValidationError
    from sigmarail_spec.strategy import (
        PipelineDocument,
        normalize_pipeline_document,
        pipeline_slot_warnings,
        validate_pipeline_document,
    )

    raw = _canonical_empty_slots_document()
    query = {
        "version": 1,
        "from": "screener",
        "select": ["ticker", "close", "overall_score"],
        "where": {
            "type": "gte",
            "left": {"type": "col", "name": "close"},
            "right": {"type": "lit", "value": 10},
        },
        "order_by": [{"field": "overall_score", "direction": "desc"}],
        "limit_per_day": 100,
    }
    raw["universe_query"] = query
    document = PipelineDocument.model_validate(raw)
    assert document.universe_query is not None
    assert document.universe_query.where.type == "gte"
    normalized = document.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_unset=True)
    assert normalized["universe_query"] == query
    normalized_service = normalize_pipeline_document(raw)
    assert normalized_service["universe_query"] == query
    assert "from_" not in normalized_service["universe_query"]
    result = validate_pipeline_document(raw)
    assert result["valid"] is True
    assert result["normalized_document"]["universe_query"] == query
    assert pipeline_slot_warnings(raw)[0]["message"] == "Add a rule or explicit selection for Universe."

    raw["universe_query"] = {
        **{key: value for key, value in query.items() if key != "where"},
        "where_sql": "close > 10",
    }
    with pytest.raises(ValidationError, match="where_sql is unsupported"):
        PipelineDocument.model_validate(raw)


def test_canonical_rule_requires_typed_expression_actions_and_explicit_once_scope() -> None:
    from pydantic import ValidationError
    from sigmarail_spec.strategy import PipelineDocument

    raw = _canonical_empty_slots_document()
    rule = {
        "id": "alpha-long",
        "label": "Emit long insight",
        "priority": 10,
        "once": True,
        "when": {"type": "bool", "value": True},
        "then": [{"type": "host-approved-alpha-effect"}],
    }
    raw["slots"]["alpha"]["rules"] = [rule]
    incomplete_once = {k: v for k, v in rule.items() if k != "once"}
    with pytest.raises(ValidationError, match="once"):
        PipelineDocument.model_validate({
            **raw,
            "slots": {**raw["slots"], "alpha": {"rules": [incomplete_once]}},
        })
    with pytest.raises(ValidationError, match="once_scope"):
        PipelineDocument.model_validate(raw)
    rule["once_scope"] = "security"
    assert PipelineDocument.model_validate(raw).slots.alpha.rules[0].id == "alpha-long"
    with pytest.raises(ValidationError, match="typed action object"):
        PipelineDocument.model_validate({
            **raw,
            "slots": {
                **raw["slots"],
                "alpha": {"rules": [{**rule, "then": [{"parameter": 1}]}]},
            },
        })


def test_canonical_slot_document_cannot_compile_through_legacy_defaults() -> None:
    from sigmarail_spec.strategy import PipelineDocument

    doc = PipelineDocument.model_validate(_canonical_empty_slots_document())
    with pytest.raises(ValueError, match="five slot interpreters"):
        compile_pipeline(doc)


def test_presets_compile() -> None:
    for preset in list_presets():
        doc = get_preset(preset["id"])
        spec = compile_pipeline(doc)
        assert spec["Kind"] == "SigmaRailStrategyV2"
        assert spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["select"]


def test_spy_buy_and_hold_baseline_configures_all_five_slots_explicitly() -> None:
    from sigmarail_spec.strategy import pipeline_slot_warnings

    doc = get_preset("spy_buy_and_hold_baseline")
    authored = doc.model_dump(mode="json", exclude_none=True)
    assert pipeline_slot_warnings(authored) == []
    assert authored["universe"]["source"] == "manual"
    assert authored["universe"]["symbols"] == ["SPY"]
    assert authored["alpha"] == {"mode": "always_long", "insight_period_days": 1}
    assert authored["sizing"]["policy"] == "equal_weight"
    assert authored["risk"]["mode"] == "none"
    assert authored["execution"] == {"type": "market_order", "fill_session": "moo"}

    spec = compile_pipeline(doc)
    framework = spec["Framework"]
    where = framework["UniverseSelection"]["Parameters"]["query"]["where"]
    assert where["type"] == "any"
    assert where["items"][0]["right"]["value"] == "SPY"
    assert framework["Alpha"]["Parameters"]["signal_mode"] == "always_long"
    assert framework["PortfolioConstruction"]["Parameters"]["target_exposure"] == 0.95
    persisted = doc.model_dump(mode="json", exclude_none=True, exclude_unset=True)
    persisted.setdefault("schema_version", 2)
    persisted.setdefault("expression_dialect_version", 3)
    persisted.setdefault("stages", [])
    assert spec["SigmaRail"]["Pipeline"] == persisted
    assert framework["RiskManagement"]["Parameters"]["rules"] == []
    assert framework["Execution"]["Parameters"]["fill_session"] == "moo"


def test_minervini_preset_full_pipeline() -> None:
    from sigmarail_spec.strategy.setup_recipes import compose_minervini_sepa_with_setup

    doc = compose_minervini_sepa_with_setup()
    spec = compile_pipeline(doc)
    universe = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]
    assert universe["where"]["type"] == "all"
    where_blob = json.dumps(universe["where"])
    assert "vcp_atr_compression_5d_90d" not in where_blob
    assert "sma50d" in where_blob
    assert "code_33" not in where_blob
    assert "vcp_atr_compression_5d_90d" in universe["select"]
    assert "vcp_volume_dryup_5d_90d" in universe["select"]
    assert "ary_eps_growth_3y_cagr" in universe["select"] or "arq_eps_acceleration_q3" in universe["select"]
    alpha = spec["Framework"]["Alpha"]["Parameters"]
    assert alpha.get("setup_where")
    assert "vcp_atr_compression_5d_90d" in json.dumps(alpha["setup_where"])
    gate_ids = {g["id"] for g in alpha.get("gates") or []}
    assert "screen_1" in gate_ids
    assert "code_33" in gate_ids
    assert "screens_hit" in {c["alias"] for c in (universe.get("computed") or [])}
    assert spec["Framework"]["Alpha"]["Type"] == "SigmaRailScreenerAlphaModel"
    risk = spec["Framework"]["RiskManagement"]
    assert risk["Type"] == "SigmaRailRiskManagementModel"
    rules = risk["Parameters"]["rules"]
    assert not any(rule["kind"] == "hedge" for rule in rules)
    progressive = next(rule for rule in rules if rule["kind"] == "progressive")
    assert len(progressive["parameters"]["tranches"]) == 3
    assert "hedge-instruments" not in (spec.get("AlgorithmParameters") or {})
    assert "regime-gate" not in (spec.get("AlgorithmParameters") or {})
    assert any(s.get("name") == "regime" for s in spec["SigmaRail"]["DataSources"])
    assert spec["Framework"]["UniverseSelection"]["Type"] == "SigmaRailClickHouseUniverseSelection"
    assert spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["where"]["type"] == "all"
    assert "membership" not in spec["Framework"]["Alpha"]["Parameters"]


def test_compile_nested_group_lowers_to_all_and_any() -> None:
    """FilterGroup trees recurse into nested all/any (mirrors decompiler)."""
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Nested",
            "stages": [
                {
                    "name": "Filter",
                    "mode": "filter",
                    "max_candidates": 101,
                    "filters": [
                        {"op": "gte", "left": "close", "right": 5},
                        {
                            "logic": "or",
                            "conditions": [
                                {"op": "gte", "left": "rs_rating", "right": 90},
                                {
                                    "logic": "and",
                                    "conditions": [
                                        {"op": "eq", "left": "pullback_ready", "right": 1},
                                        {
                                            "op": "gte",
                                            "left": "close",
                                            "right": {
                                                "type": "formula",
                                                "op": "*",
                                                "args": [
                                                    {"type": "col", "name": "low_52w"},
                                                    {"type": "lit", "value": 1.30},
                                                ],
                                            },
                                            "right_kind": "formula",
                                        },
                                    ],
                                },
                            ],
                        },
                    ],
                },
            ],
        }
    )
    spec = compile_pipeline(doc)
    universe = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]
    where = universe["where"]
    assert where["type"] == "all"
    assert [item["type"] for item in where["items"]] == ["gte", "any"]
    any_group = where["items"][1]
    assert [item["type"] for item in any_group["items"]] == ["gte", "all"]
    nested_all = any_group["items"][1]
    formula = nested_all["items"][1]["right"]
    assert formula["type"] == "formula"
    assert formula["args"][0] == {"type": "col", "name": "low_52w"}
    # Formula-referenced columns must be projected for the compiled query.
    assert "low_52w" in universe["select"]


def test_stage_names_must_be_unique() -> None:
    with pytest.raises(ValueError, match="unique"):
        PipelineDocument.model_validate(
            {
                "strategy_name": "Dup",
                "stages": [
                    {"name": "A", "mode": "filter", "filters": []},
                    {"name": "A", "mode": "score", "factors": []},
                ],
            }
        )


def test_depends_on_must_reference_existing_stage() -> None:
    with pytest.raises(ValueError, match="depends_on"):
        PipelineDocument.model_validate(
            {
                "strategy_name": "BadDep",
                "stages": [
                    {"name": "A", "mode": "filter", "filters": []},
                    {"name": "B", "mode": "score", "factors": [], "depends_on": "missing"},
                ],
            }
        )


def test_signal_trigger_and_atr_columns_walked_into_select() -> None:
    """Entry triggers and ATR stop loss are walked into universe select."""
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "TriggerSelectTest",
            "stages": [
                {
                    "name": "Signal",
                    "mode": "signal",
                    "entry_triggers": [
                        {"type": "pivot_breakout", "lookback_days": 5, "volume_multiplier": 1.5}
                    ],
                    "stop_loss": {"type": "atr", "multiplier": 2.0},
                }
            ],
        }
    )
    spec = compile_pipeline(doc)
    select = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["select"]
    for expected in ("high", "high_90d", "volume", "avg_vol_50d", "breakout_signal", "atr_14_pct"):
        assert expected in select, f"{expected} missing from select"


def test_compile_merges_trigger_columns_into_skinny_select() -> None:
    """Skinny user select still receives trigger-required columns (auto-fill)."""
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "SkinnySelectFilled",
            "universe": {
                "source": "screener",
                "select": ["ticker", "close"],  # skinny select omitting high_90d
            },
            "stages": [
                {
                    "name": "Signal",
                    "mode": "signal",
                    "entry_triggers": [
                        {"type": "pivot_breakout", "lookback_days": 5, "volume_multiplier": 1.5}
                    ],
                }
            ],
        }
    )
    spec = compile_pipeline(doc)
    select = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["select"]
    assert "high_90d" in select
    assert "ticker" in select
    assert "close" in select


def test_neq_lowers_to_not_eq() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "Exclude Bio",
            "universe": {
                "source": "screener",
                "screen": [
                    {
                        "op": "neq",
                        "left": "industry",
                        "right": "Biotechnology",
                        "right_kind": "lit",
                    }
                ],
            },
            "stages": [
                {
                    "name": "Rank",
                    "mode": "score",
                    "factors": [{"name": "momentum", "weight": 1.0}],
                }
            ],
        }
    )
    spec = compile_pipeline(doc)
    where = spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["where"]
    assert where == {
        "type": "not",
        "item": {
            "type": "eq",
            "left": {"type": "col", "name": "industry"},
            "right": {"type": "lit", "value": "Biotechnology"},
        },
    }
    assert "industry" in spec["Framework"]["UniverseSelection"]["Parameters"]["query"]["select"]


def test_spy_buy_and_hold_uses_clickhouse_ast_and_full_exposure() -> None:
    doc = PipelineDocument.model_validate(
        {
            "strategy_name": "C01 SPY buy and hold",
            "stages": [],
            "universe": {
                "source": "screener",
                "screen": [{"op": "eq", "left": "ticker", "right": "SPY"}],
                "select": ["ticker", "close", "closeadj", "atr_14_pct"],
                "limit_per_day": 1,
            },
            "alpha": {"mode": "always_long", "insight_period_days": 730},
            "sizing": {
                "policy": "equal_weight",
                "max_positions": 1,
                "max_weight": 1.0,
                "target_exposure": 1.0,
                "max_total_exposure": 1.0,
                "exit_when_no_bars": False,
            },
            "execution": {"type": "market_order", "fill_session": "moo"},
        }
    )

    spec = compile_pipeline(doc)
    universe_slot = spec["Framework"]["UniverseSelection"]
    query = universe_slot["Parameters"]["query"]
    alpha = spec["Framework"]["Alpha"]
    pcm = spec["Framework"]["PortfolioConstruction"]["Parameters"]

    assert universe_slot["Type"] == "SigmaRailClickHouseUniverseSelection"
    assert query["spine"] == "screener_price_tech_daily"
    assert query["where"] == {
        "type": "eq",
        "left": {"type": "col", "name": "ticker"},
        "right": {"type": "lit", "value": "SPY"},
    }
    assert alpha["Type"] == "SigmaRailScreenerAlphaModel"
    assert alpha["Parameters"]["signal_mode"] == "always_long"
    assert alpha["Parameters"]["signal_duration_days"] == 730
    assert pcm["allocation_policy"] == "equal_weight"
    assert pcm["max_positions"] == 1
    assert pcm["max_weight"] == 1.0
    assert pcm["target_exposure"] == 1.0
    assert pcm["max_total_exposure"] == 1.0
    assert pcm["exit_when_no_bars"] is False


