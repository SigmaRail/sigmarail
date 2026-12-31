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


_RATES = "sigmarail.field.ext_macro_rates_daily"


def test_list_and_describe_serve_the_macro_rates_dataset_beside_core() -> None:
    from sigmarail.query import describe_dataset, list_datasets

    listing = list_datasets()
    macro_rows = [row for row in listing["datasets"] if row["module_id"] == "sigmarail.macro"]
    assert macro_rows == [
        {
            "module_id": "sigmarail.macro",
            "dataset_id": "sigmarail.macro.ext_macro_rates_daily",
            "table": "ext_macro_rates_daily",
            "kind": "external_extension",
            "frequency": "daily",
            "entity_grain": ["series_id", "date"],
            "column_count": 5,
            "lineage_roots": ["fred"],
        }
    ]
    assert listing["count"] == len(listing["datasets"])
    assert listing["module_id"] == "sigmarail.core"

    assert describe_dataset("sigmarail.macro.ext_macro_rates_daily") == {
        "module_id": "sigmarail.macro",
        "dataset_id": "sigmarail.macro.ext_macro_rates_daily",
        "table": "ext_macro_rates_daily",
        "frequency": "daily",
        "entity_grain": ["series_id", "date"],
        "time_key": "date",
        "as_of_semantics": "observation_time",
        "available_key": "available_date",
        "direct_inputs": [],
        "lineage_roots": ["fred"],
        "fields": [
            {"field_id": f"{_RATES}.date.date", "name": "date", "type": "Date32",
             "description": "Observation date: the day the yield is for. FRED observation_date (CSV) or date (API).",
             "classification": "fred_source", "lineage_roots": ["fred"]},
            {"field_id": f"{_RATES}.series_id.series_id", "name": "series_id", "type": "LowCardinality(String)",
             "description": "FRED series ID, for example DGS2 (2-year Treasury constant-maturity yield). FRED series_id.",
             "classification": "fred_source", "lineage_roots": ["fred"]},
            {"field_id": f"{_RATES}.value.value", "name": "value", "type": "Float64",
             "description": "Yield in percent, as FRED publishes it. FRED value (API) or the series column (CSV)."
             " Days without a value are not stored.",
             "classification": "fred_source", "lineage_roots": ["fred"]},
            {"field_id": f"{_RATES}.available_date.available_date", "name": "available_date", "type": "Date32",
             "description": "First weekday after date on which FRED lists a value for the series. The Federal"
             " Reserve has posted this row's value by 4:15 pm ET on this day, after the close, so a decision on a"
             " session reads only rows whose available_date is before that session.",
             "classification": "fred_derived", "lineage_roots": ["fred"]},
            {"field_id": f"{_RATES}.loaded_at.loaded_at", "name": "loaded_at", "type": "DateTime",
             "description": "Time this row was loaded. Of two rows for the same series and date, the later load is kept.",
             "classification": "operational_metadata",
             "lineage_roots": []},
        ],
    }


def test_compile_macro_rates_query_reads_one_series_over_a_date_range() -> None:
    from sigmarail.query import compile_query

    sql, parameters = compile_query(
        DataQueryV1(
            module_id="sigmarail.macro",
            dataset_id="sigmarail.macro.ext_macro_rates_daily",
            select=[{"field_id": f"{_RATES}.date.date"}, {"field_id": f"{_RATES}.value.value"}],
            start_date=date(2025, 7, 3),
            end_date=date(2025, 7, 10),
            where=QueryPredicate(op="eq", field_id=f"{_RATES}.series_id.series_id", value="DGS2"),
            order_by=[{"field_id": f"{_RATES}.date.date"}],
        )
    )

    assert sql == (
        "SELECT d0.`date` AS `date`, d0.`value` AS `value` FROM `ext_macro_rates_daily` AS d0 FINAL"
        " WHERE d0.`date` BETWEEN toDate(%(start_date)s) AND toDate(%(end_date)s)"
        " AND (d0.`series_id` = %(p2)s) ORDER BY d0.`date` ASC LIMIT 100"
    )
    assert parameters == {"start_date": "2025-07-03", "end_date": "2025-07-10", "p2": "DGS2"}


def test_compile_query_keeps_each_module_to_its_own_datasets() -> None:
    from sigmarail.query import compile_query

    with pytest.raises(ValueError, match=r"^unknown dataset 'sigmarail.core.market_context_daily' in module 'sigmarail.macro'$"):
        compile_query(
            DataQueryV1(
                module_id="sigmarail.macro",
                dataset_id="sigmarail.core.market_context_daily",
                select=[{"field_id": "sigmarail.field.market_context_daily.date.date"}],
                as_of_date=date(2025, 7, 3),
            )
        )
    with pytest.raises(ValueError, match=r"is not available in the selected dataset scope"):
        compile_query(
            DataQueryV1(
                module_id="sigmarail.macro",
                dataset_id="sigmarail.macro.ext_macro_rates_daily",
                select=[{"field_id": "sigmarail.field.market_context_daily.date.date"}],
                as_of_date=date(2025, 7, 3),
            )
        )
    with pytest.raises(ValueError, match=r"^unknown query module 'sigmarail.nosuch'$"):
        compile_query(
            DataQueryV1(
                module_id="sigmarail.nosuch",
                dataset_id="sigmarail.nosuch.anything",
                select=[{"field_id": f"{_RATES}.date.date"}],
                as_of_date=date(2025, 7, 3),
            )
        )


_AS_OF_REFUSAL = (
    "This dataset's values are published after the date they are for, so an as-of date would return values"
    " not known on that date. Use start_date and end_date, and filter available_date to dates before your"
    " decision date."
)


def test_as_of_date_on_the_macro_rates_dataset_is_refused() -> None:
    """ADR 0120: a FRED value for a date is posted after the close of its available_date."""
    from sigmarail.query import compile_query

    with pytest.raises(ValueError) as refused:
        compile_query(
            DataQueryV1(
                module_id="sigmarail.macro",
                dataset_id="sigmarail.macro.ext_macro_rates_daily",
                select=[{"field_id": f"{_RATES}.date.date"}, {"field_id": f"{_RATES}.value.value"}],
                as_of_date=date(2025, 7, 3),
                where=QueryPredicate(op="eq", field_id=f"{_RATES}.series_id.series_id", value="DGS2"),
            )
        )
    assert str(refused.value) == _AS_OF_REFUSAL


def test_macro_point_in_time_read_is_a_date_range_with_an_available_date_filter() -> None:
    """The read the refusal points to compiles as before: the range on date, the filter as written."""
    from sigmarail.query import compile_query

    sql, parameters = compile_query(
        DataQueryV1(
            module_id="sigmarail.macro",
            dataset_id="sigmarail.macro.ext_macro_rates_daily",
            select=[{"field_id": f"{_RATES}.date.date"}, {"field_id": f"{_RATES}.value.value"}],
            start_date=date(2025, 6, 26),
            end_date=date(2025, 7, 3),
            where={
                "op": "all",
                "items": [
                    {"op": "eq", "field_id": f"{_RATES}.series_id.series_id", "value": "DGS2"},
                    {"op": "lt", "field_id": f"{_RATES}.available_date.available_date", "value": "2025-07-03"},
                ],
            },
        )
    )

    assert sql == (
        "SELECT d0.`date` AS `date`, d0.`value` AS `value` FROM `ext_macro_rates_daily` AS d0 FINAL"
        " WHERE d0.`date` BETWEEN toDate(%(start_date)s) AND toDate(%(end_date)s)"
        " AND ((d0.`series_id` = %(p2)s) AND (d0.`available_date` < %(p3)s)) LIMIT 100"
    )
    assert parameters == {"start_date": "2025-06-26", "end_date": "2025-07-03", "p2": "DGS2", "p3": "2025-07-03"}


def test_describe_serves_the_available_key_only_where_a_module_declares_it() -> None:
    from sigmarail.query import describe_dataset

    assert describe_dataset("sigmarail.macro.ext_macro_rates_daily")["available_key"] == "available_date"
    assert "available_key" not in describe_dataset("sigmarail.core.screener_price_tech_daily")


def test_core_as_of_query_compiles_as_before() -> None:
    from sigmarail.query import compile_query

    sql, parameters = compile_query(
        DataQueryV1(
            module_id="sigmarail.core",
            dataset_id="sigmarail.core.screener_price_tech_daily",
            select=[
                {"field_id": "sigmarail.field.screener_price_tech_daily.ticker.ticker"},
                {"field_id": "sigmarail.field.screener_price_tech_daily.close.close"},
            ],
            as_of_date=date(2024, 12, 31),
            where=QueryPredicate(
                op="eq", field_id="sigmarail.field.screener_price_tech_daily.ticker.ticker", value="AAPL"
            ),
        )
    )

    assert sql == (
        "SELECT d0.`ticker` AS `ticker`, d0.`close` AS `close` FROM `screener_price_tech_daily` AS d0 FINAL"
        " WHERE d0.`date` = toDate(%(as_of_date)s) AND (d0.`ticker` = %(p1)s) LIMIT 100"
    )
    assert parameters == {"as_of_date": "2024-12-31", "p1": "AAPL"}


def test_module_catalog_refuses_an_available_key_that_names_no_column(monkeypatch) -> None:
    import copy

    from sigmarail import query

    real = query._read_json

    def manifest_with_bad_key(name, base=None):
        document = real(name, base)
        if name == "macro/manifest.json":
            document = copy.deepcopy(document)
            document["datasets"][0]["available_key"] = "published_on"
        return document

    monkeypatch.setattr(query, "_read_json", manifest_with_bad_key)
    with pytest.raises(RuntimeError) as refused:
        query.describe_dataset("sigmarail.macro.ext_macro_rates_daily")
    assert str(refused.value) == (
        "module 'macro' gives available_key 'published_on', which is not a column of ext_macro_rates_daily"
    )


@pytest.mark.parametrize("table", ["screener_core_daily", "screener_split_prices_daily"])
def test_the_id_a_table_is_keyed_by_is_not_offered_as_a_field(table) -> None:
    """ADR 0071 rule 5: there ``permaticker`` joins tables. Elsewhere the name still finds the ID as a field."""
    from sigmarail.query import _column_index, describe_dataset, list_datasets

    described = describe_dataset(f"sigmarail.core.{table}")
    names = [field["name"] for field in described["fields"]]
    assert "permaticker" not in names and names[:2] == ["ticker", "date"]
    listed = next(row for row in list_datasets()["datasets"] if row["table"] == table)
    assert listed["column_count"] == len(names)
    assert _field_id(table, "permaticker") not in _column_index()
    assert _column_index()["permaticker"][:2] == ("sigmarail.core.sp500_membership_periods", "permaticker")
