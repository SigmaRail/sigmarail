from __future__ import annotations

import pytest

from sigmarail_spec import migrate_pipeline_document, migrate_strategy_v1_to_v2


def test_unversioned_pipeline_migration_is_deterministic_and_reports_source_hash() -> None:
    source = {"strategy_name": "Legacy", "stages": []}
    migrated, report = migrate_pipeline_document(source)
    migrated_again, report_again = migrate_pipeline_document(source)
    assert migrated == migrated_again
    assert report == report_again
    assert migrated["schema_version"] == 2
    assert migrated["expression_dialect_version"] == 3
    assert report.source_hash_sha256
    assert source == {"strategy_name": "Legacy", "stages": []}
    current, current_report = migrate_pipeline_document(migrated)
    assert current == migrated
    assert current_report.target_schema_version == 2


def test_pipeline_migration_does_not_mutate_nested_source_expressions() -> None:
    source = {
        "schema_version": 1,
        "expression_dialect_version": 1,
        "stages": [{"when": {"type": "gte", "left": {"type": "col", "name": "close", "offset": -1}}}],
    }
    migrated, report = migrate_pipeline_document(source)
    assert source["stages"][0]["when"]["left"]["offset"] == -1
    assert migrated["stages"][0]["when"]["left"]["offset"] == 1
    assert any("converted legacy offset" in item for item in report.operations)


def test_compiled_strategy_migration_preserves_payload_and_translates_prior_offset() -> None:
    source = {
        "SchemaVersion": 3,
        "Kind": "SigmaRailStrategyV1",
        "Framework": {
            "Alpha": {"Parameters": {"where": {
                "type": "gte",
                "left": {"type": "col", "name": "close", "offset": -1},
                "right": {"type": "lit", "value": 10},
            }}}
        },
    }
    migrated, report = migrate_strategy_v1_to_v2(source)
    assert migrated["Kind"] == "SigmaRailStrategyV2"
    assert migrated["SchemaVersion"] == 2
    assert migrated["ExpressionDialectVersion"] == 3
    assert migrated["Framework"]["Alpha"]["Parameters"]["where"]["left"]["offset"] == 1
    assert source["Framework"]["Alpha"]["Parameters"]["where"]["left"]["offset"] == -1
    assert report.source_hash_sha256
    assert any("converted legacy offset" in item for item in report.operations)


def test_compiled_strategy_schema_one_migrates_to_current_schema_and_is_idempotent() -> None:
    source = {
        "SchemaVersion": 1,
        "Kind": "SigmaRailStrategyV2",
        "ExpressionDialectVersion": 2,
        "Framework": {},
    }
    current, report = migrate_strategy_v1_to_v2(source)
    current_again, report_again = migrate_strategy_v1_to_v2(current)
    assert current["SchemaVersion"] == 2
    assert current["ExpressionDialectVersion"] == 3
    assert current_again == current
    assert report.target_schema_version == 2
    assert report_again.operations == ("already at current compiled schema and dialect",)


def test_strategy_migration_keeps_universe_query_offsets_in_its_own_dialect() -> None:
    source = {
        "SchemaVersion": 3,
        "Kind": "SigmaRailStrategyV1",
        "Framework": {
            "UniverseSelection": {"Parameters": {"query": {
                "version": 1,
                "select": [{"type": "col", "name": "close", "offset": 2}],
            }}}
        },
    }
    migrated, report = migrate_strategy_v1_to_v2(source)
    assert migrated["Framework"]["UniverseSelection"]["Parameters"]["query"]["select"][0]["offset"] == 2
    assert not any("offset" in operation for operation in report.operations)


@pytest.mark.parametrize("offset", [1, -1.5])
def test_compiled_strategy_migration_refuses_future_or_invalid_offsets(offset) -> None:
    source = {
        "SchemaVersion": 3,
        "Kind": "SigmaRailStrategyV1",
        "Framework": {"Alpha": {"Parameters": {"expr": {"type": "col", "name": "close", "offset": offset}}}},
    }
    with pytest.raises(ValueError, match="offset"):
        migrate_strategy_v1_to_v2(source)


def test_compiled_strategy_migration_refuses_ambiguous_numeric_and_empty_logic() -> None:
    base = {"SchemaVersion": 3, "Kind": "SigmaRailStrategyV1", "Framework": {}}
    for expression in (
        {"type": "lit", "value": "12"},
        {"type": "all", "items": []},
    ):
        with pytest.raises(ValueError):
            migrate_strategy_v1_to_v2({**base, "Framework": {"Alpha": {"Parameters": {"expr": expression}}}})
