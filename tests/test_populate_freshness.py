"""Unit tests for sigmarail.populate freshness edge cases (no ClickHouse required)."""
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from sigmarail.populate import DataPopulator
from sigmarail.transform_sql import parse_transform


def test_resolve_transform_start_date_uses_explicit():
    pop = DataPopulator.__new__(DataPopulator)
    sql = Path("01-daily-metrics.sql")
    assert pop._resolve_transform_start_date(sql, "2026-01-01", False) == "2026-01-01"


def test_resolve_transform_start_date_force_refresh_default():
    pop = DataPopulator.__new__(DataPopulator)
    sql = Path("01-daily-metrics.sql")
    assert pop._resolve_transform_start_date(sql, None, True) == DataPopulator.FULL_HISTORY_START
    assert DataPopulator.FULL_HISTORY_START <= "1997-12-31"


@pytest.mark.parametrize("source", ["tickers", "security_type_map", "actions"])
def test_get_freshness_skips_non_temporal_source(source):
    """The ticker list and the gate's two other tables date no session of a target (ADR 0135 rule 1)."""
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    assert (
        pop._get_freshness_start_date_for_source(source, "daily_prices")
        is None
    )
    pop.client.query.assert_not_called()


def test_get_freshness_skips_when_target_timestamp_none():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    assert (
        pop._get_freshness_start_date_for_source(
            "sep", "daily_price_sequence", target_timestamp_col="none"
        )
        is None
    )
    pop.client.query.assert_not_called()


_SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"


def test_chunk_sql_params_names_only_the_chunk_dates_for_an_unscoped_view():
    pop = DataPopulator.__new__(DataPopulator)
    pop._work = None
    sql = "SELECT 1 WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}"
    assert pop._chunk_sql_params(sql, "2026-06-01", "2026-06-12") == {
        "chunk_start_date": "2026-06-01",
        "chunk_end_date": "2026-06-12",
    }


def test_daily_fundamentals_takes_no_force_refresh():
    """ADR 0127 rule 8: the view keeps no freshness switch; the work table decides."""
    pop = DataPopulator.__new__(DataPopulator)
    pop._work = None
    sql = (_SCHEMA / "15-schema-daily_fundamentals.sql").read_text(encoding="utf-8")
    spec = parse_transform(sql, name="daily-fundamentals")
    assert "force_refresh" not in spec.param_names
    params = pop._chunk_sql_params(spec, "2024-02-01", "2024-02-29")
    assert "force_refresh" not in params


def test_chunk_sql_params_adds_the_work_chunk_for_a_scoped_view():
    pop = DataPopulator.__new__(DataPopulator)
    spec = parse_transform(
        (_SCHEMA / "212-schema-ema_daily.sql").read_text(encoding="utf-8"), name="ema-daily"
    )
    assert "work_chunk" in spec.param_names
    pop._work = {"work_build": "b1", "work_target": "ema_daily", "work_round": 1,
                 "work_chunk": 3, "work_parts": 2, "work_part": 1}
    assert pop._chunk_sql_params(spec, "2026-06-01", "2026-06-12") == {
        "chunk_start_date": "2026-06-01",
        "chunk_end_date": "2026-06-12",
        "work_build": "b1", "work_target": "ema_daily", "work_round": 1,
        "work_chunk": 3, "work_parts": 2, "work_part": 1,
    }


def test_chunk_sql_params_refuses_a_scoped_view_outside_a_planned_chunk():
    pop = DataPopulator.__new__(DataPopulator)
    pop._work = None
    spec = parse_transform(
        (_SCHEMA / "212-schema-ema_daily.sql").read_text(encoding="utf-8"), name="ema-daily"
    )
    with pytest.raises(ValueError, match="lineage_work"):
        pop._chunk_sql_params(spec, "2026-06-01", "2026-06-12")


def test_transform_can_scope_partition_local_final_setting():
    pop = DataPopulator.__new__(DataPopulator)
    sql = (
        Path(__file__).resolve().parents[1]
        / "src" / "sigmarail" / "sql"
        / "schema"
        / "83-schema-stage_analysis.sql"
    ).read_text(encoding="utf-8")
    spec = parse_transform(sql, name="stage-analysis")

    settings = pop._populate_query_settings(spec)

    assert settings["do_not_merge_across_partitions_select_final"] == 1


def test_transform_rejects_invalid_partition_local_final_setting():
    pop = DataPopulator.__new__(DataPopulator)
    spec = parse_transform(
        """CREATE OR REPLACE VIEW xform_test COMMENT '{\"order\": 1, \"target\": \"test\", \"sources\": [], \"chunk_size\": \"1m\", \"do_not_merge_across_partitions_select_final\": 2}' AS SELECT 1""",
        name="test",
    )

    with pytest.raises(ValueError, match="must be 0 or 1"):
        pop._populate_query_settings(spec)




def test_get_freshness_for_transform_skips_sep_when_target_has_no_timestamp():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    sql = Path(__file__).resolve().parents[1] / "src/sigmarail/sql/schema/06-schema-daily_price-sequence.sql"
    with patch.object(pop, "_parse_transform_config") as mock_cfg:
        mock_cfg.return_value = {
            "sources": ["sep", "sfp"],
            "target": "daily_price_sequence",
            "source_timestamp_column": "lastupdated",
            "target_timestamp_column": "none",
        }
        assert pop._get_freshness_start_date_for_transform(sql) is None
    pop.client.query.assert_not_called()


def test_screener_price_tech_coverage_guard_accepts_complete_latest_session():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    pop.client.query.return_value.result_rows = [
        ("2026-11-20", "2026-11-20", 12000, 12000, 0, 0)
    ]

    pop._verify_screener_price_tech_coverage("2026-11-23")

    assert pop.client.query.call_args.kwargs["parameters"] == {"end_date": "2026-11-23"}


def test_screener_price_tech_coverage_guard_rejects_stale_or_partial_session():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    pop.client.query.return_value.result_rows = [
        ("2026-11-20", "2026-11-19", 12000, 11696, 304, 0)
    ]

    with pytest.raises(RuntimeError, match="stale or incomplete.*missing_tickers=304"):
        pop._verify_screener_price_tech_coverage("2026-11-23")


def test_screener_price_tech_coverage_guard_rejects_no_source_session():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    pop.client.query.return_value.result_rows = [
        ("1970-01-01", "1970-01-01", 0, 0, 0, 0)
    ]

    with pytest.raises(RuntimeError, match="No daily_price_sequence session"):
        pop._verify_screener_price_tech_coverage("2026-11-23")


def test_a_ticker_scoped_run_checks_coverage_for_its_own_tickers():
    """A --tickers run over a subset can't cover the whole table; it answers for its scope (#382)."""
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    pop.client.query.return_value.result_rows = [
        ("2026-11-20", "2026-11-20", 2, 2, 0, 0)
    ]

    pop._verify_screener_price_tech_coverage("2026-11-23", tickers=["AAA", "BBB"])

    call = pop.client.query.call_args
    assert call.kwargs["parameters"] == {"end_date": "2026-11-23", "tickers": ["AAA", "BBB"]}
    sql = call.args[0]
    assert sql.count("has({tickers:Array(String)}, ticker)") == 6, "every ticker subquery is scoped"
    assert "{end_date:Date}" in sql


def test_a_whole_table_run_keeps_the_full_coverage_check():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    pop.client.query.return_value.result_rows = [
        ("2026-11-20", "2026-11-20", 12000, 12000, 0, 0)
    ]

    pop._verify_screener_price_tech_coverage("2026-11-23")

    assert "has(" not in pop.client.query.call_args.args[0]


def test_a_scoped_run_missing_its_own_tickers_still_fails():
    pop = DataPopulator.__new__(DataPopulator)
    pop.client = MagicMock()
    pop.client.query.return_value.result_rows = [
        ("2026-11-20", "2026-11-20", 1000, 990, 10, 0)
    ]

    with pytest.raises(RuntimeError, match="missing_tickers=10"):
        pop._verify_screener_price_tech_coverage("2026-11-23", tickers=[f"T{i}" for i in range(1000)])
