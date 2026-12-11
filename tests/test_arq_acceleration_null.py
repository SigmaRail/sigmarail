"""Acceleration flags are NULL when the QoQ window is incomplete."""

from __future__ import annotations

from pathlib import Path

SQL_PATH = (
    Path(__file__).resolve().parents[1]
    / "src" / "sigmarail" / "sql"
    / "schema"
    / "167-schema-arq_derived.sql"
)


def test_arq_derived_acceleration_null_when_window_incomplete() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    assert "THEN NULL" in sql
    # Incomplete history must not collapse to 0 (looks like "not accelerating"): the
    # step is unknown when either quarter's growth is. Behaviour: test_fundamentals_filing_date.
    assert "WHEN eps_growth_qoq_calc IS NULL OR eps_qoq_1 IS NULL" in sql
    assert "WHEN revenue_growth_qoq_calc IS NULL OR revenue_qoq_1 IS NULL" in sql
