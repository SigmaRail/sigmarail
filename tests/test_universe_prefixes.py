"""The Universe API reads the source-table prefixes from the Spec (ADR 0107 rule 9)."""

from __future__ import annotations

from sigmarail.universe import LEGACY_PREFIX_TABLE, source_list
from sigmarail_spec.lang.screener import SCREENER_TABLE_PREFIXES


def test_the_universe_prefixes_are_the_spec_prefixes():
    assert LEGACY_PREFIX_TABLE == SCREENER_TABLE_PREFIXES
    assert [(s["prefix"], s["table"]) for s in source_list()["sources"]] == [
        ("fd", "screener_fundamentals_daily"),
        ("ow", "screener_ownership_daily"),
        ("px", "screener_price_tech_daily"),
        ("rt", "screener_ratings_daily"),
        ("st", "screener_stage_weekly_daily"),
    ]
    assert source_list()["count"] == 5
