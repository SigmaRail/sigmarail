"""Every listed built-in screen checks and compiles as its stored version 3 query (#381, #1142)."""

from __future__ import annotations

import pytest

from sigmarail.features import screen_templates
from sigmarail.features.template_catalog import list_templates
from sigmarail.universe_v3 import compile_universe_query

SERVED_IDS = frozenset(
    {
        "breakout_quality_setups",
        "bull_flag_breakouts",
        "canslim_template",
        "composite_alpha_breakout",
        "high_rs",
        "high_trend_intensity_volume",
        "insider_net_buy",
        "insider_selling",
        "inst_accumulating",
        "inst_accumulating_strong",
        "julian_komar",
        "julian_komar_best_winners",
        "kullamagi_breakout_momentum",
        "leaders",
        "minervini_high_tight_flag",
        "minervini_momentum_leaders",
        "minervini_trend_template",
        "minervini_trend_template_1m",
        "minervini_trend_template_5m",
        "minervini_tt",
        "minervini_vcp_breakout",
        "near_52w_high_breakout",
        "pocket_pivot_high_rs",
        "setup_quality_leaders",
        "swing_pullback_sma20",
        "unusual_volume_breakouts",
        "vcp_triad_coiling",
        "volatility_squeeze_breakout",
        "weinstein_stage_2_breakout",
    }
)
RETIRED_IDS = frozenset(
    {
        "affordable_growth_compounders",
        "canslim",
        "capex_disciplined",
        "capex_mrt_art_disagree",
        "capex_reinvesting",
        "dividend_growth_compounders",
        "fair_value_discount_compounders",
        "garp_minervini_forecast_template",
        "insider_cluster_buy",
        "minervini_fundamental_growth",
        "piotroski_undervalued_compounders",
        "strong_growth_technical_setups",
        "vcp_tight",
    }
)
# Listed, but its definition was never written, so it has no query to compile (#991).
NO_QUERY_ID = "julian_komar_growth_leaders"

ROWS = list_templates(kind="screener", include_body=True)
BODIES = {row["id"]: row["body"] for row in ROWS if row["body"]}


def test_templates_exist() -> None:
    assert set(BODIES) == SERVED_IDS
    assert {row["id"] for row in ROWS} == SERVED_IDS | {NO_QUERY_ID}
    assert not {row["id"] for row in ROWS} & RETIRED_IDS


def test_every_stored_file_is_a_served_screen_unchanged() -> None:
    stored = screen_templates.list_template_ids()
    assert set(stored) <= SERVED_IDS
    for template_id in stored:
        assert screen_templates.load_template_json(template_id) == BODIES[template_id], template_id


@pytest.mark.parametrize("template_id", sorted(SERVED_IDS))
def test_template_has_no_caller_joins(template_id: str) -> None:
    assert "joins" not in BODIES[template_id]


@pytest.mark.parametrize("template_id", sorted(SERVED_IDS))
def test_template_compiles_as_stored(template_id: str) -> None:
    body = BODIES[template_id]
    assert (body["type"], body["version"], body["from"]) == ("query", 3, "screener")

    query, sql, values = compile_universe_query(body, "2026-12-10")

    assert list(query.fields) == list(body["fields"])
    assert sql.startswith('SELECT s.ticker AS "ticker", ')
    assert all(f' AS "{name}"' in sql for name in body["fields"])
    assert " WHERE s.date = {as_of: DATE}" in sql
    assert values["as_of"] == "2026-12-10"
    assert values["row_limit"] == body["limit"]["value"]
