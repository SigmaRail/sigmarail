"""Core module query contracts and ClickHouse execution checks."""

from __future__ import annotations

from datetime import date
from unittest.mock import Mock

import pytest

from sigmarail_spec.data_query import DataQueryV1, QueryPredicate


def _field_id(table: str, column_name: str) -> str:
    from sigmarail.query import _core_tables

    table_row = _core_tables()[table]
    return next(column["id"] for column in table_row["columns"] if column["name"] == column_name)


def test_compile_query_uses_declared_ids_and_parameterized_values() -> None:
    from sigmarail.query import compile_query

    query = DataQueryV1(
        module_id="sigmarail.core",
        dataset_id="sigmarail.core.screener_price_tech_daily",
        select=[
            {"field_id": _field_id("screener_price_tech_daily", "ticker")},
            {"field_id": _field_id("screener_price_tech_daily", "close")},
        ],
        as_of_date=date(2024, 12, 31),
        where=QueryPredicate(op="eq", field_id=_field_id("screener_price_tech_daily", "ticker"), value="AAPL"),
    )

    sql, parameters = compile_query(query)

    assert "screener_price_tech_daily" in sql
    assert "`screener_price_tech_daily` AS d0 FINAL" in sql
    assert "AAPL" not in sql
    assert "AAPL" in parameters.values()
    assert parameters["as_of_date"] == "2024-12-31"


def test_compile_joined_query_places_clickhouse_alias_before_final() -> None:
    from sigmarail.query import _module_manifest, compile_query

    relation = next(
        row for row in _module_manifest()["joins"]
        if row["from_dataset"] == "sigmarail.core.screener_price_tech_daily"
        and row["to_dataset"] == "sigmarail.core.screener_fundamentals_daily"
    )
    query = DataQueryV1(
        module_id="sigmarail.core",
        dataset_id="sigmarail.core.screener_price_tech_daily",
        joins=[{"relationship_id": relation["id"]}],
        select=[
            {"field_id": _field_id("screener_price_tech_daily", "ticker")},
            {"field_id": _field_id("screener_fundamentals_daily", "mrt_roe"), "alias": "roe"},
        ],
        as_of_date=date(2024, 12, 31),
    )

    sql, _ = compile_query(query)

    assert "`screener_price_tech_daily` AS d0 FINAL" in sql
    assert "`screener_fundamentals_daily` AS d1 FINAL" in sql


def test_compile_query_rejects_undeclared_join() -> None:
    from sigmarail.query import compile_query

    query = DataQueryV1(
        module_id="sigmarail.core",
        dataset_id="sigmarail.core.screener_price_tech_daily",
        joins=[{"relationship_id": "sigmarail.core.join.not_declared"}],
        select=[{"field_id": _field_id("screener_price_tech_daily", "ticker")}],
        as_of_date=date(2024, 12, 31),
    )

    with pytest.raises(ValueError, match="not declared"):
        compile_query(query)


def test_query_dataset_returns_actionable_invalid_spec_code() -> None:
    from sigmarail.query import query_dataset

    result = query_dataset({})

    assert result["error_code"] == "INVALID_SPEC"
    assert result["code"] == "invalid_query"
    assert "sigmarail_core_query_schema" in result["action"]


def test_query_dataset_returns_actionable_runtime_failure_code() -> None:
    from sigmarail.query import query_dataset

    query = DataQueryV1(
        module_id="sigmarail.core",
        dataset_id="sigmarail.core.screener_price_tech_daily",
        select=[{"field_id": _field_id("screener_price_tech_daily", "ticker")}],
        as_of_date=date(2026, 11, 20),
    )
    client = Mock()
    client.query.side_effect = RuntimeError("private backend detail")

    result = query_dataset(query, client=client)

    assert result["error_code"] == "QUERY_FAILED"
    assert result["code"] == "query_failed"
    assert result["error"] == "The SigmaRail data query could not be completed."
    assert "private backend detail" not in str(result)


@pytest.mark.integration
def test_core_query_reads_synthetic_rows_and_declared_join(global_client) -> None:
    from sigmarail.query import _module_manifest, query_dataset

    relation = next(
        row for row in _module_manifest()["joins"]
        if row["from_dataset"] == "sigmarail.core.screener_price_tech_daily"
        and row["to_dataset"] == "sigmarail.core.screener_fundamentals_daily"
    )
    query = DataQueryV1(
        module_id="sigmarail.core",
        dataset_id="sigmarail.core.screener_price_tech_daily",
        joins=[{"relationship_id": relation["id"]}],
        select=[
            {"field_id": _field_id("screener_price_tech_daily", "ticker")},
            {"field_id": _field_id("screener_price_tech_daily", "date")},
            {"field_id": _field_id("screener_price_tech_daily", "close")},
            {"field_id": _field_id("screener_fundamentals_daily", "mrt_roe"), "alias": "roe"},
        ],
        as_of_date=date(2024, 12, 31),
        where=QueryPredicate(op="eq", field_id=_field_id("screener_price_tech_daily", "ticker"), value="AAPL"),
        limit=10,
    )

    result = query_dataset(query, client=global_client)

    assert "error" not in result, result
    assert result["row_count"] == 1
    assert result["rows"][0]["ticker"] == "AAPL"
    assert result["rows"][0]["date"] == "2024-12-31"
    assert result["rows"][0]["close"] is not None


def test_read_json_parses_once_and_reloads_when_the_file_changes(tmp_path, monkeypatch) -> None:
    """Issue #604: the manifest is parsed once per file version, not once per lookup."""
    import os

    from sigmarail import query

    monkeypatch.setattr(query, "_SPEC_DIR", tmp_path)
    monkeypatch.setattr(query, "_JSON_CACHE", {})
    target = tmp_path / "doc.json"
    target.write_text('{"v": 1}', encoding="utf-8")

    first = query._read_json("doc.json")
    assert first == {"v": 1}
    assert query._read_json("doc.json") is first

    target.write_text('{"v": 2}', encoding="utf-8")
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert query._read_json("doc.json") == {"v": 2}
