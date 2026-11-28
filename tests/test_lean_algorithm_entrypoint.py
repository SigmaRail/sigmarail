"""Static contract checks for the LEAN adapter without loading the LEAN engine."""

from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_lean_entrypoint_imports_sigmarail_algorithm() -> None:
    entrypoint = ast.parse((ROOT / "trading_lab" / "main.py").read_text(encoding="utf-8"))
    imports = [node for node in entrypoint.body if isinstance(node, ast.ImportFrom)]
    assert any(
        node.module == "sigmarail_lab.lean.algorithm"
        and any(
            alias.name == "ClickHouseUniverseAlgorithm"
            and alias.asname == "_SigmaRailAlgorithm"
            for alias in node.names
        )
        for node in imports
    )
    assert any(
        isinstance(node, ast.ClassDef)
        and node.name == "ClickHouseUniverseAlgorithm"
        and any(
            isinstance(base, ast.Name) and base.id == "_SigmaRailAlgorithm"
            for base in node.bases
        )
        for node in entrypoint.body
    )


def test_qcalgorithm_uses_shared_five_slot_interpreter() -> None:
    algorithm_path = ROOT / "src" / "sigmarail_lab" / "lean" / "algorithm.py"
    tree = ast.parse(algorithm_path.read_text(encoding="utf-8"))
    algorithm = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ClickHouseUniverseAlgorithm"
    )
    assert any(isinstance(base, ast.Name) and base.id == "QCAlgorithm" for base in algorithm.bases)

    calls = [
        node
        for node in ast.walk(algorithm)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "wire_framework_bundle_v1"
    ]
    assert len(calls) == 1
    call = calls[0]
    assert len(call.args) >= 2
    assert isinstance(call.args[0], ast.Name) and call.args[0].id == "self"
    assert isinstance(call.args[1], ast.Name) and call.args[1].id == "fb"
    assert any(keyword.arg == "store" for keyword in call.keywords)


def test_store_backed_rebalance_uses_compiled_execution_slot_type() -> None:
    algorithm_path = ROOT / "src" / "sigmarail_lab" / "lean" / "algorithm.py"
    tree = ast.parse(algorithm_path.read_text(encoding="utf-8"))
    algorithm = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ClickHouseUniverseAlgorithm"
    )
    assignments = [
        node
        for node in ast.walk(algorithm)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Attribute)
            and target.attr == "_use_store_manual_rebalance"
            for target in node.targets
        )
    ]
    assert len(assignments) == 1
    assert ast.unparse(assignments[0].value) == (
        "fb.execution.type in STORE_BACKED_EXECUTION_TYPES"
    )


def test_qcalgorithm_checks_authored_five_slot_pipeline_before_wiring() -> None:
    algorithm_path = ROOT / "src" / "sigmarail_lab" / "lean" / "algorithm.py"
    tree = ast.parse(algorithm_path.read_text(encoding="utf-8"))
    algorithm = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ClickHouseUniverseAlgorithm"
    )
    initialize = next(
        node for node in algorithm.body
        if isinstance(node, ast.FunctionDef) and node.name == "Initialize"
    )
    guard = next(
        call for call in ast.walk(initialize)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "require_authored_pipeline"
    )
    wire = next(
        call for call in ast.walk(initialize)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "wire_framework_bundle_v1"
    )
    assert guard.lineno < wire.lineno


def test_runtime_pipeline_admission_rejects_empty_or_missing_slots() -> None:
    import pytest

    from sigmarail_lab.runtime.lean_framework_interpreter import (
        LeanFrameworkInterpreterError,
        require_authored_pipeline,
    )

    with pytest.raises(LeanFrameworkInterpreterError, match="no authored PipelineDocument"):
        require_authored_pipeline(None)
    with pytest.raises(LeanFrameworkInterpreterError, match="Universe.*Alpha.*Portfolio.*Risk.*Execution"):
        require_authored_pipeline({"strategy_name": "Empty"})

    ready = {
        "universe": {"source": "manual", "symbols": ["SPY"]},
        "alpha": {"mode": "always_long"},
        "sizing": {"policy": "equal_weight"},
        "risk": {"mode": "none"},
        "execution": {"type": "market_order", "fill_session": "moo"},
    }
    assert require_authored_pipeline(ready) is ready


def test_runtime_pipeline_admission_rejects_configured_canonical_slots_without_interpreters() -> None:
    import pytest

    from sigmarail_lab.runtime.lean_framework_interpreter import (
        LeanFrameworkInterpreterError,
        require_authored_pipeline,
    )

    canonical = {
        "schema_version": 2,
        "expression_dialect_version": 3,
        "slot_rules_version": 1,
        "strategy_name": "Explicit but unsupported",
        "universe_query": {
            "version": 1,
            "from": "screener",
            "select": ["ticker"],
            "limit_per_day": 100,
        },
        "slots": {
            "universe": {"rules": [{"id": "u", "label": "Include", "priority": 0, "once": False, "when": {"type": "bool", "value": True}, "then": [{"type": "include_candidate"}]}]},
            "alpha": {"rules": [{"id": "a", "label": "Signal", "priority": 0, "once": False, "when": {"type": "bool", "value": True}, "then": [{"type": "emit_insight", "direction": "up", "period_days": 1}]}]},
            "portfolio": {"rules": [{"id": "p", "label": "Target", "priority": 0, "once": False, "when": {"type": "bool", "value": True}, "then": [{"type": "enter"}]}]},
            "risk": {"mode": "no_risk", "rules": []},
            "execution": {"rules": [{"id": "e", "label": "Market", "priority": 0, "once": False, "when": {"type": "bool", "value": True}, "then": [{"type": "market_order", "session": "moo"}]}]},
        },
    }
    with pytest.raises(LeanFrameworkInterpreterError, match="interpreters are registered.*universe.*alpha.*portfolio.*risk.*execution"):
        require_authored_pipeline(canonical)


def test_compiler_resolver_binder_preserves_authored_pipeline_for_admission() -> None:
    """The LEAN startup guard must receive source through the real bind path."""
    import json
    import pytest

    from sigmarail_spec.strategy import compile_pipeline
    from sigmarail_spec.strategy.presets import get_preset
    from sigmarail_lab.ir.resolver import parse_algorithm_spec_for_main_py
    from sigmarail_lab.runtime.lean_framework_interpreter import (
        LeanFrameworkInterpreterError,
        require_authored_pipeline,
    )

    compiled = compile_pipeline(get_preset("spy_buy_and_hold_baseline"))
    bound = parse_algorithm_spec_for_main_py(json.dumps(compiled))
    authored = bound.sigmarail_base.pipeline
    assert authored["strategy_name"] == "SPY Buy and Hold (Baseline)"
    assert require_authored_pipeline(authored) is authored

    incomplete = dict(compiled)
    incomplete["SigmaRail"] = {**compiled["SigmaRail"], "Pipeline": {"strategy_name": "Draft"}}
    incomplete_bound = parse_algorithm_spec_for_main_py(json.dumps(incomplete))
    with pytest.raises(LeanFrameworkInterpreterError, match="Universe.*Alpha.*Portfolio.*Risk.*Execution"):
        require_authored_pipeline(incomplete_bound.sigmarail_base.pipeline)
