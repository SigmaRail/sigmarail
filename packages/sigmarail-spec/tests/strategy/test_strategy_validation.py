from __future__ import annotations

from sigmarail_spec.strategy import validate_pipeline_document


def _empty_document() -> dict:
    return {
        "schema_version": 2,
        "expression_dialect_version": 3,
        "slot_rules_version": 1,
        "strategy_name": "empty draft",
        "slots": {
            "universe": {"rules": []},
            "alpha": {"rules": []},
            "portfolio": {"rules": []},
            "risk": {"rules": []},
            "execution": {"rules": []},
        },
    }


def test_shared_validation_service_warns_for_each_empty_slot() -> None:
    result = validate_pipeline_document(_empty_document())

    assert result["valid"] is True
    assert result["runnable"] is False
    assert result["compile_supported"] is False
    assert result["catalog_digest"]
    assert {warning["slot"] for warning in result["warnings"]} == {
        "universe", "alpha", "portfolio", "risk", "execution",
    }
    assert all(item["severity"] == "warning" for item in result["diagnostics"])


def test_shared_validation_service_reports_configured_slots_as_runtime_errors() -> None:
    document = _empty_document()
    document["universe_query"] = {
        "version": 1,
        "from": "screener",
        "select": ["ticker", "close", "overall_score"],
        "where": {"type": "gte", "left": {"type": "col", "name": "close"}, "right": {"type": "lit", "value": 10}},
        "order_by": [{"field": "overall_score", "direction": "desc"}],
        "limit_per_day": 100,
    }
    document["slots"]["universe"]["rules"] = [{
        "id": "include-spy",
        "label": "Include SPY",
        "priority": 0,
        "once": False,
        "when": {"type": "in_tickers", "tickers": ["SPY"]},
        "then": [{"type": "include_candidate"}],
    }]

    result = validate_pipeline_document(document)

    assert result["valid"] is True
    assert result["runnable"] is False
    assert {item["slot"] for item in result["diagnostics"] if item["severity"] == "error"} == {"universe"}
    assert {item["slot"] for item in result["warnings"]} == {
        "alpha", "portfolio", "risk", "execution",
    }


def test_shared_validation_service_rejects_non_object_documents() -> None:
    result = validate_pipeline_document([])  # type: ignore[arg-type]

    assert result["valid"] is False
    assert result["code"] == "validation_failed"
    assert result["diagnostics"][0]["path"] == ""
