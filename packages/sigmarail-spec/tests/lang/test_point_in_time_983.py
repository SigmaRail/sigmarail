"""ADR 0105 and 0106 (#983): named readers on the point-in-time list, and the verdicts the
rebuilt fundamentals and ratings must get.

Until the rebuilt views ship in ``data/transforms.json``, the expected verdicts run against
:func:`after_983`: today's shipped transforms with the two records' changes applied.
"""

from __future__ import annotations

import copy

import pytest
from sigmarail_spec.lang.point_in_time import POINT_IN_TIME, column_verdict, shipped_transforms

LISTED = {"sep.*": "session rows", "tickers.ticker": "the key"}


def t(target, inputs, reads=None, lookahead=0):
    return {"target": target, "inputs": inputs, "reads": reads or {}, "lookahead_sessions": lookahead}


def graph(*transforms):
    return {x["target"]: x for x in transforms}


# --- An entry that names its readers (ADR 0106 rule 2) -------------------------------------

READERS = graph(
    t("ratings", ["daily", "sep"], {"daily": ["pe"], "sep": ["close"]}),
    t("valuation", ["daily"], {"daily": ["pe"]}),
    t("ratings_daily", ["ratings"], {"ratings": ["valuation_rating"]}),
    t("valuation_daily", ["valuation"], {"valuation": ["pe"]}),
    t("both_daily", ["ratings", "valuation"], {"ratings": ["valuation_rating"], "valuation": ["pe"]}),
)
HELD = {**LISTED, "daily.pe for ratings": "read from the session before the data date"}


def test_a_named_reader_entry_holds_for_that_reader():
    v = column_verdict("ratings_daily", "valuation_rating", READERS, HELD)
    assert v.passes and "daily.pe" in v.reached


def test_the_same_column_fails_from_another_reader():
    v = column_verdict("valuation_daily", "pe", READERS, HELD)
    assert (v.passes, v.failed_on, v.failed_source) == (False, "daily.pe", "daily")


def test_without_the_entry_the_named_reader_fails_too():
    assert column_verdict("ratings_daily", "valuation_rating", READERS, LISTED).failed_on == "daily.pe"


def test_an_entry_can_name_several_readers():
    held = {**LISTED, "daily.pe for ratings, valuation": "stated"}
    assert column_verdict("valuation_daily", "pe", READERS, held).passes
    assert column_verdict("ratings_daily", "valuation_rating", READERS, held).passes


def test_a_delivery_view_is_a_reader_too():
    g = graph(t("view", ["daily"], {"daily": ["pe"]}))
    assert column_verdict("view", "pe", g, {**LISTED, "daily.pe for view": "stated"}).passes
    assert not column_verdict("view", "pe", g, {**LISTED, "daily.pe for other": "stated"}).passes


def test_a_transform_entry_can_name_its_readers_whatever_the_order_of_the_walk():
    g = graph(
        t("mid", ["sf1"], {"sf1": ["revenue"]}),
        t("a", ["mid"], {"mid": ["x"]}),
        t("b", ["mid"], {"mid": ["x"]}),
        t("view", ["a", "b"], {"a": ["p"], "b": ["q"]}),
    )
    for readers in ("a", "b"):
        held = {**LISTED, f"mid for {readers}": "stated"}
        assert not column_verdict("view", "neither", g, held).passes  # the other reader still reaches sf1
    assert column_verdict("view", "neither", g, {**LISTED, "mid for a, b": "stated"}).passes


def test_no_shipped_entry_names_a_reader_that_is_not_a_transform():
    for key in POINT_IN_TIME:
        _, named, readers = key.partition(" for ")
        for reader in (r.strip() for r in readers.split(",") if named):
            assert reader in shipped_transforms(), key


# --- The verdicts after the rebuild (0105 rules 5 and 6, 0106 rules 1 to 5) ----------------

LIST_AFTER_983 = {
    **POINT_IN_TIME,
    "arq": "as-reported quarters, one row per filing",
    "ary": "as-reported years, one row per filing",
    "art": "as-reported trailing years, one row per filing",
    "ticker_classification_daily": "labels as of the data date (ADR 0047)",
    "daily.pe for screener_ratings": "read from the session before the data date",
    "daily.pb for screener_ratings": "read from the session before the data date",
    "daily.ps for screener_ratings": "read from the session before the data date",
}
FACTS = [f"{dim}_{fact}" for dim in ("arq", "ary", "art") for fact in ("datekey", "filings")]
ART_INPUTS = ["art_roe", "art_currentratio", "art_grossmargin", "art_netmargin"]
LABELS = {"company_name", "sector", "industry"}


def restated(column: str) -> bool:
    """0105 rule 5: MR-dimension columns, the AR ranks, ``art_cash_posture_disagree`` and today's labels."""
    return (column.startswith(("mrq_", "mry_", "mrt_")) or column.endswith(("_industry_rank", "_sector_rank"))
            or column == "art_cash_posture_disagree" or column in LABELS)


def after_983() -> dict[str, dict]:
    g = copy.deepcopy(dict(shipped_transforms()))
    if "daily_fundamentals_restated" in g:  # the rebuilt views have shipped: test them as they are
        return g
    labels = {"tickers": ["industry", "sector", "ticker"]}
    for dim in ("arq", "ary", "art"):  # 0105 rules 1 and 6
        g[dim]["lookahead_sessions"] = 0
        derived = g[f"{dim}_derived"]  # rule 3: only its own dimension's table
        derived["inputs"] = [dim]
        derived["reads"] = {dim: derived["reads"][dim]}
    g["ary_derived_restated"] = t("ary_derived_restated", ["ary", "tickers"], {"ary": ["netmargin"], **labels})
    g["art_derived_restated"] = t("art_derived_restated", ["art", "mrt_derived", "tickers"],
                                  {"art": ["capex"], "mrt_derived": ["cash_posture"], **labels})

    df = g["daily_fundamentals"]
    keep = ["arq", "arq_derived", "art", "art_derived", "ary", "ary_derived", "daily_metrics"]
    moved = {s: df["reads"][s] for s in df["inputs"] if s not in keep}
    df["inputs"], df["reads"] = keep, {s: df["reads"][s] for s in keep}
    g["daily_fundamentals_restated"] = t(
        "daily_fundamentals_restated",
        sorted([*moved, "ary_derived_restated", "art_derived_restated", "daily_metrics"]),
        {**moved, "daily_metrics": []},
    )

    view = g["screener_fundamentals_daily"]
    columns = view["reads"]["daily_fundamentals"]
    view["inputs"] = ["daily_fundamentals", "daily_fundamentals_restated"]
    view["reads"] = {
        "daily_fundamentals": sorted([c for c in columns if not restated(c)] + FACTS),
        "daily_fundamentals_restated": sorted(c for c in columns if restated(c)),
    }

    ratings = g["screener_ratings"]  # 0106 rules 1 to 4
    ratings["inputs"] = ["daily", "daily_fundamentals", "daily_metrics_derived", "industry_group_strength",
                         "stage_analysis", "technical_ratings", "ticker_classification_daily"]
    reads = ratings["reads"]
    ratings["reads"] = {
        "daily": ["pb", "pe", "ps"],
        "daily_fundamentals": sorted([c for c in reads["daily_fundamentals"] if not c.startswith("mrt_")]
                                     + ART_INPUTS),
        "ticker_classification_daily": ["sicindustry"],
        **{s: reads[s] for s in ("daily_metrics_derived", "industry_group_strength", "stage_analysis",
                                 "technical_ratings")},
    }
    delivered = g["screener_ratings_daily"]
    delivered["inputs"] = sorted([*delivered["inputs"], "market_regime_signals_daily"])
    delivered["reads"] = {
        **delivered["reads"],
        "screener_ratings": [c for c in delivered["reads"]["screener_ratings"] if c != "is_bull_market"],
        "market_regime_signals_daily": ["weekly_allocation_fraction"],
    }
    return g


@pytest.fixture(scope="module")
def rebuilt():
    return after_983()


def test_every_daily_fundamentals_column_passes_and_every_restated_one_fails(rebuilt):
    reads = rebuilt["screener_fundamentals_daily"]["reads"]
    kept, moved = reads["daily_fundamentals"], reads["daily_fundamentals_restated"]
    assert set(FACTS) <= set(kept) and len(moved) == 90 and not set(kept) & set(moved)
    for column in kept:
        v = column_verdict("screener_fundamentals_daily", column, rebuilt, LIST_AFTER_983)
        assert v.passes, (column, v.failed_on)
    for column in moved:
        v = column_verdict("screener_fundamentals_daily", column, rebuilt, LIST_AFTER_983)
        assert not v.passes and v.through == ("daily_fundamentals_restated",), column


def test_23_ratings_columns_pass_and_is_bull_market_fails_on_the_market(rebuilt):
    columns = rebuilt["screener_ratings_daily"]["reads"]["screener_ratings"]
    assert len(columns) == 23 and "high_growth_momentum_rating" in columns
    for column in columns:
        v = column_verdict("screener_ratings_daily", column, rebuilt, LIST_AFTER_983)
        assert v.passes, (column, v.failed_on)
    flag = column_verdict("screener_ratings_daily", "is_bull_market", rebuilt, LIST_AFTER_983)
    assert not flag.passes and "market_regime_signals_daily" in flag.through
    # It fails on the market lineage alone (broad-market membership by today's labels, and
    # market_regime_signals' lookahead 5; #1012): with that one source held, it would pass.
    assert flag.failed_on == "tickers.category"
    held = {**LIST_AFTER_983, "market_regime_signals_daily": "for this test only"}
    assert column_verdict("screener_ratings_daily", "is_bull_market", rebuilt, held).passes


def test_daily_pe_fails_from_daily_valuation(rebuilt):
    g = {**rebuilt, "valuation_view": t("valuation_view", ["daily_valuation"], {"daily_valuation": ["pe"]})}
    v = column_verdict("valuation_view", "pe", g, LIST_AFTER_983)
    assert not v.passes and v.failed_on.startswith("daily.") and v.failed_source == "daily"


@pytest.mark.parametrize("column", ["arq_revenue", "ary_revenue", "art_revenue"])
def test_the_fundamentals_still_fail_without_the_as_reported_entries(rebuilt, column):
    unlisted = {k: v for k, v in POINT_IN_TIME.items() if k not in ("arq", "ary", "art")}
    v = column_verdict("screener_fundamentals_daily", column, rebuilt, unlisted)
    assert not v.passes and v.failed_source == "sf1"
