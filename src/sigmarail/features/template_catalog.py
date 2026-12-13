"""Git-versioned template catalog (C-TEMPLATE-CATALOG-V1).

Two kinds:

- ``screener`` — version 3 queries, JSON package data in sigmarail/templates/screens
  (ADR 0113 rule 4, #1142). A built-in screen whose version 1 or 2 body didn't convert is
  retired: listed nowhere and not served; stage 4 (#1144) deletes its body.
- ``strategy`` — ``PipelineDocument`` from ``strategy.presets`` with catalog
  metadata (tags, why/how, status, embedded screener id).

ClickHouse ``vera_templates`` is the user overlay table; this module is the
system catalog. Status ``deprecated`` means keep-but-hide from default pickers;
Phase 2 hard-deletes those ids.
"""

from __future__ import annotations

from typing import Any, Literal

from .screen_templates import list_template_ids, load_template_json

Kind = Literal["screener", "strategy"]
Status = Literal["active", "deprecated", "draft"]

_ACTIVE = "active"
_DEPRECATED = "deprecated"

# Short ids used by Studio / MCP that resolve onto a canonical catalog id.
_ALIASES: dict[str, str] = {
    "minervini": "minervini_trend_template",
    "canslim": "canslim_template",
    "fair_value": "fair_value_discount_compounders",
    "kullamagi": "kullamagi_breakout_momentum",
    "weinstein": "weinstein_stage_2_breakout",
    "breakouts": "breakout_quality_setups",
    "swing": "swing_pullback_sma20",
    "bull_flag": "bull_flag_breakouts",
    "squeeze": "volatility_squeeze_breakout",
    "pocket_pivot": "pocket_pivot_high_rs",
    "dividends": "dividend_growth_compounders",
    # julian_komar is the preset's own id (screen_preset_ir), so it is never an alias (#991).
    "komar": "julian_komar",
    "komar_growth": "julian_komar_growth_leaders",
}


def _meta(
    title: str,
    *,
    tags: list[str],
    description: str,
    why: str,
    how: str,
    status: Status = _ACTIVE,
    screener_template_id: str = "",
) -> dict[str, Any]:
    return {
        "title": title,
        "tags": tags,
        "description": description,
        "why": why,
        "how": how,
        "status": status,
        "screener_template_id": screener_template_id,
    }


_SCREENER_META: dict[str, dict[str, Any]] = {
    "minervini_trend_template": _meta(
        "Minervini Trend Template",
        tags=["minervini", "trend-template", "stage-2"],
        description="Price above the 50-, 150- and 200-day averages, stacked in that order, with the 200-day rising over 30 days; the day's high within 25% of the 52-week high and the price at least 30% above the 52-week low; relative strength rating at least 70, setup quality and growth momentum ratings at least 70 and 60; average volume at least 100,000 shares.",
        why="Primary Stage-2 gate. Most SEPA work should start here, not the 1m/5m forks.",
        how="Sorted by technical rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "vcp_triad_coiling": _meta(
        "Volatility Contraction (VCP) Coiling",
        tags=["vcp", "minervini", "coiling"],
        description="Stocks in Stage 2 whose 5-day range has shrunk to 40% or less of its 90-day range, whose 5-day average volume is 70% or less of its 90-day average, and whose price is within 10% of the 90-day high; relative strength rating at least 70; priced at least $5 (adjusted).",
        why="Continuous VCP suite is more selective than consolidation-day counts (~98% pass).",
        how="Sorted by setup quality rating, highest first, then relative strength rating; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "setup_quality_leaders": _meta(
        "Setup Quality Leaders",
        tags=["setup-quality", "leaders", "vcp"],
        description="Stocks in Stage 2 with a setup quality rating of at least 70 and a relative strength rating of at least 80, priced at least $5 (adjusted).",
        why="setup_quality already bakes VCP triad + tightness on L2; use it when you want the scored composite.",
        how="Sorted by setup quality rating, highest first, then relative strength rating; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "pocket_pivot_high_rs": _meta(
        "Pullback to the 10-day average in leaders",
        tags=["pocket-pivot", "leaders"],
        description="Price between 2% below and 5% above the 10-day average, above the 50-day average, with the 50-day above the 200-day, relative strength rating at least 75, average volume at least 250,000 shares.",
        why="SEPA add/entry on leaders that coiled without breaking the 50-day.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "canslim_template": _meta(
        "CANSLIM Leaders",
        tags=["canslim", "oneil", "growth"],
        description="Stocks passing the quarterly earnings, annual earnings and quarterly sales growth checks, with a relative strength rating of at least 80.",
        why="Finds the growth leaders CANSLIM looks for: earnings and sales growing, and a price outrunning most stocks. It doesn't check the market's direction.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "julian_komar": _meta(
        "Julian Komar Best Winners",
        tags=["komar", "momentum", "growth", "asymmetric"],
        description="At least 70% above the 52-week low, average true range at least 4.5% of price, 3- and 6-month returns above 0%, price above the 50-day average and the 10-day at or above the 20-day, priced at least $1, and the close times 30-day average volume at least $10 million.",
        why="Small hunting ground of exceptional growth and momentum stocks with asymmetric upside.",
        how="Sorted by 3-month return, highest first, then relative strength rating; ties by ticker, A to Z. At most 50 stocks.",
    ),
    # The same screen as julian_komar, listed under the id it was always served by (#991).
    "julian_komar_best_winners": _meta(
        "Julian Komar Best Winners",
        tags=["komar", "momentum", "growth", "asymmetric"],
        description="The same screen as Julian Komar Best Winners, under its earlier id.",
        why="Small hunting ground of exceptional growth and momentum stocks with asymmetric upside.",
        how="Sorted by 3-month return, highest first, then relative strength rating; ties by ticker, A to Z. At most 50 stocks.",
    ),
    # Listed with no body, as it always was: it has no definition yet (#991; the owner decides).
    "julian_komar_growth_leaders": _meta(
        "Julian Komar Growth Leaders",
        tags=["komar", "growth", "earnings", "momentum"],
        description="This screen has no conditions yet, so it can't be run or used in a strategy.",
        why="Planned as Julian Komar Best Winners with growth conditions added. Until they are written, use Julian Komar Best Winners.",
        how="It has no conditions yet.",
    ),
    "weinstein_stage_2_breakout": _meta(
        "Weinstein Stage 2",
        tags=["weinstein", "stage-2"],
        description="Stage 2A or 2B, price above the 50-day average and the 50-day above the 200-day, 200-day rising over 30 days, relative strength rating at least 70, average volume at least 200,000 shares.",
        why="Stage-2 is the advancing phase; this is the weekly-stage companion to daily TT.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "leaders": _meta(
        "Leaders",
        tags=["leaders", "rs"],
        description="Relative strength rating at least 80 and overall score at least 70, priced at least $5 (adjusted).",
        why="Simple MCP leaders preset used in daily scans.",
        how="Sorted by overall score, highest first, then relative strength rating; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "high_rs": _meta(
        "High Relative Strength",
        tags=["rs", "leaders"],
        description="Relative strength rating at least 90, priced at least $5 (adjusted).",
        why="IBD-style RS leadership cut; IR previously used 85 and drifted from MCP.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "minervini_tt": _meta(
        "Minervini Trend Template, single check",
        tags=["minervini", "trend-template"],
        description="Stocks that pass every Trend Template condition as one stored yes-or-no value, priced at least $5 (adjusted).",
        why="Fast MCP equivalent of the standard trend template flag.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "inst_accumulating": _meta(
        "Institutions adding",
        tags=["ownership", "institutions"],
        description="The number of institutional holders rose by at least 3 since the prior quarter, counting only complete quarterly filings.",
        why="Sponsorship confirmation, not a standalone entry.",
        how="Sorted by change in institutional holders since the prior quarter, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "inst_accumulating_strong": _meta(
        "Institutions adding, strong",
        tags=["ownership", "institutions"],
        description="The number of institutional holders rose by at least 10 since the prior quarter, counting only complete quarterly filings.",
        why="Stricter sponsorship gate.",
        how="Sorted by change in institutional holders since the prior quarter, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "insider_cluster_buy": _meta(
        "Insider cluster buy",
        tags=["ownership", "insiders"],
        description="Clustered officer/open-market buys.",
        why="Informed-flow confirmation.",
        how="insider_cluster_buy_flag=1.",
    ),
    "insider_net_buy": _meta(
        "Insider net buying",
        tags=["ownership", "insiders"],
        description="Insiders were net buyers over the last 90 days, with at least one purchase by an officer.",
        why="Officer buying is higher quality than generic insider flow.",
        how="Sorted by 90-day net insider purchase value, highest first; ties by ticker, A to Z. At most 50 stocks.",
    ),
    "capex_reinvesting": _meta(
        "Capex reinvesting",
        tags=["fundamentals", "capex"],
        description="MRT cash posture = reinvesting with CapEx present.",
        why="Growth companies putting cash back into the business.",
        how="mrt_cash_posture=2.",
    ),
    "capex_disciplined": _meta(
        "Capex disciplined",
        tags=["fundamentals", "capex"],
        description="MRT cash posture = disciplined with FCF/OCF ≥ 0.5.",
        why="Quality compounders that convert operating cash.",
        how="mrt_cash_posture=1 AND mrt_fcf_to_ocf≥0.5.",
    ),
    "minervini_trend_template_5m": _meta(
        "Minervini Trend Template, strict",
        tags=["minervini", "deprecated"],
        description="The same moving-average stack with the 200-day average rising over 150 days, and no setup or growth rating floors. Use Minervini Trend Template instead.",
        why="Unlabeled duplicate of the standard template; use minervini_trend_template.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "minervini_trend_template_1m": _meta(
        "Minervini Trend Template, early",
        tags=["minervini", "deprecated"],
        description="The same moving-average stack, at least 25% above the 52-week low and a relative strength rating of at least 60, with no setup or growth rating floors. Use Minervini Trend Template instead.",
        why="Unlabeled duplicate; keep as a variant only if you explicitly want earlier turns.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "vcp_tight": _meta(
        "VCP tight (has_vcp_setup flag)",
        tags=["vcp", "deprecated"],
        description="Legacy flag screen on has_vcp_setup. Prefer vcp_triad_coiling.",
        why="The old flag was consolidation-days≥5 (~98% pass). Ratings now use the triad, but this id is a duplicate.",
        how="has_vcp_setup=1 AND closeadj>sma50d.",
        status=_DEPRECATED,
    ),
    "minervini_vcp_breakout": _meta(
        "Stage 2 setups, older version",
        tags=["vcp", "deprecated"],
        description="Stage 2A or 2B, setup quality rating at least 70, relative strength rating at least 70, above the 50- and 200-day averages, average volume at least 100,000 shares. Use Volatility Contraction (VCP) Coiling or Weinstein Stage 2 instead.",
        why="Consol-day / stage mix without the continuous triad.",
        how="Sorted by setup quality rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "piotroski_undervalued_compounders": _meta(
        "Piotroski Quality (misnamed)",
        tags=["value", "deprecated"],
        description="Misnamed value screen; not a Piotroski F-score implementation.",
        why="Name promised F-score quality; predicates do not compute it.",
        how="Do not use; Phase 2 hard-delete.",
        status=_DEPRECATED,
    ),
    "fair_value_discount_compounders": _meta(
        "Fair Value Discount Compounders",
        tags=["valuation", "deprecated"],
        description="Forecast/fair-value compounder screen (not an MCP screen_stocks preset).",
        why="Studio orphaned this as fair_value_discount; keep JSON, drop adapter-only alias.",
        how="Fair-value discount + growth + RS floors in the JSON file.",
        status=_DEPRECATED,
    ),
    "composite_alpha_breakout": _meta(
        "Volume surge above the 20-day average",
        tags=["breakout", "deprecated"],
        description="The day's volume more than 1.5 times its 20-day average, price above the 20-day average, 50-day above the 200-day, relative strength rating at least 80.",
        why="Kept so strategies that already use it still run. No other built-in screen compares the day's volume with its 20-day average.",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 25 stocks.",
        status=_DEPRECATED,
    ),
    "insider_selling": _meta(
        "Insider selling",
        tags=["ownership", "insiders"],
        description="A risk watch, not an entry screen. Insiders were net sellers over the last 90 days, or made at least 2 open-market sales.",
        why="Risk/distribution watch, not an entry screen.",
        how="Sorted by 90-day count of insider open-market sales, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "capex_mrt_art_disagree": _meta(
        "Capex MRT/ART disagree",
        tags=["fundamentals", "capex", "deprecated"],
        description="Diagnostic disagreement between MRT and ART cash posture.",
        why="Research diagnostic, not a tradable universe.",
        how="art_cash_posture_disagree=1.",
        status=_DEPRECATED,
    ),
    "minervini_momentum_leaders": _meta(
        "Minervini Momentum Leaders",
        tags=[],
        description="Stocks passing the light Trend Template check, with a relative strength rating of at least 85, the day's high within 15% of the 52-week high and average volume of at least 150,000 shares.",
        why="",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "minervini_high_tight_flag": _meta(
        "High Tight Flag",
        tags=[],
        description="At least 70% above the 52-week low, the day's high within 15% of the 52-week high, above the 50-day average, relative strength rating at least 80, average volume at least 100,000 shares.",
        why="",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "swing_pullback_sma20": _meta(
        "Pullback to the 20-day average",
        tags=[],
        description="Price below the 10-day average but at or above the 20-day, with the 20-, 50- and 200-day averages stacked; relative strength rating at least 70; average volume at least 200,000 shares.",
        why="",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "kullamagi_breakout_momentum": _meta(
        "Breakout momentum",
        tags=[],
        description="A 1-month return of at least 20%, the day's high within 15% of the 52-week high, above the 50-day average, relative strength rating at least 80, average volume at least 250,000 shares.",
        why="",
        how="Sorted by 1-month return, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "near_52w_high_breakout": _meta(
        "Near the 52-week high",
        tags=[],
        description="The day's high within 5% of the 52-week high, above the 50-day average with the 50-day above the 200-day, relative strength rating at least 80, average volume at least 250,000 shares.",
        why="",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "bull_flag_breakouts": _meta(
        "Bull flag",
        tags=[],
        description="The day's high within 12% of the 52-week high, setup quality rating at least 65, above the 50-day average, with the 50-day above the 200-day, relative strength rating at least 70, average volume at least 200,000 shares.",
        why="",
        how="Sorted by setup quality rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "breakout_quality_setups": _meta(
        "Breakout quality setups",
        tags=[],
        description="Technical and setup quality ratings both at least 70, price at least $15, average volume at least 300,000 shares.",
        why="",
        how="Sorted by setup quality rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "unusual_volume_breakouts": _meta(
        "Unusual volume",
        tags=[],
        description="The day's volume more than 2 times average volume, the day's high within 15% of the 52-week high, above the 50-day average, relative strength rating at least 65, average volume at least 200,000 shares.",
        why="",
        how="Sorted by relative strength rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "volatility_squeeze_breakout": _meta(
        "Volatility squeeze",
        tags=[],
        description="Average true range at most 3.5% of price, setup quality rating at least 65, above the 50-day average, with the 50-day above the 200-day, relative strength rating at least 65, average volume at least 300,000 shares.",
        why="",
        how="Sorted by setup quality rating, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
    "high_trend_intensity_volume": _meta(
        "Strong trend",
        tags=[],
        description="Price above the 20-day average and the 20-, 50- and 200-day stacked, 200-day rising over 30 days, 3-month return at least 25%, relative strength rating at least 75, average volume at least 300,000 shares.",
        why="",
        how="Sorted by 3-month return, highest first; ties by ticker, A to Z. At most 50 stocks.",
        status=_DEPRECATED,
    ),
}

_JSON_DEFAULT_DEPRECATED = {
    "minervini_momentum_leaders",
    "minervini_fundamental_growth",
    "minervini_high_tight_flag",
    "garp_minervini_forecast_template",
    "breakout_quality_setups",
    "strong_growth_technical_setups",
    "kullamagi_breakout_momentum",
    "unusual_volume_breakouts",
    "swing_pullback_sma20",
    "near_52w_high_breakout",
    "bull_flag_breakouts",
    "affordable_growth_compounders",
    "volatility_squeeze_breakout",
    "high_trend_intensity_volume",
    "dividend_growth_compounders",
}

_STRATEGY_META: dict[str, dict[str, Any]] = {
    "minervini_sepa": _meta(
        "Minervini SEPA",
        tags=["minervini", "sepa", "vcp"],
        description="Screen (NYSE/NASDAQ + $5 + 100k avg vol + book MTT) then ChartMill boolean screens, setup signal, pyramid.",
        why="Canonical Champion / SEPA strategy template. Universe is hygiene AND membership; Code 33 is an Alpha gate.",
        how="Universe ALL = hygiene AND named membership (book MTT). Screens 1–4 + Code 33 are as_gate boolean ASTs (count, min_screens=2). Setup filters are empty by default — apply setup_recipes (champion_setup_or) via Studio Measures or compose_minervini_sepa_with_setup(); then pyramid.",
        screener_template_id="minervini_trend_template",
    ),
    "minervini_sepa_eps_beat": _meta(
        "Minervini SEPA + EPS Beat",
        tags=["minervini", "sepa", "estimates", "policy"],
        description="Champion SEPA plus street EPS surprise gate (eps_beat) assigned to pcm_allow_entry.",
        why="Worked example of signal → policy rule without changing base Champion shortlist math.",
        how="Same as minervini_sepa (setup unseeded); adds as_gate eps_beat on eps_last_surprise_pct≥5% (not count_as_signal); pcm_allow_entry requires eps_beat. Apply champion_setup_or via compose for full SEPA setup_pass.",
        screener_template_id="minervini_trend_template",
    ),
    "minervini_sepa_eps_beat_override": _meta(
        "Minervini SEPA EPS Beat + Override",
        tags=["minervini", "sepa", "estimates", "policy", "override"],
        description="EPS beat gate plus PolicyOverride: when eps_beat → risk_per_trade_pct=1%.",
        why="Worked example of when→set geometry without forking Champion knobs permanently.",
        how="Same as minervini_sepa_eps_beat; policy_overrides size-up to 1% risk when eps_beat=1 (last-wins).",
        screener_template_id="minervini_trend_template",
    ),
    "minervini_sepa_weighted": _meta(
        "Minervini SEPA Weighted",
        tags=["minervini", "sepa", "weighted"],
        description="Champion SEPA with Screen 1 weighted 2× in screens_hit_w; eligibility still on screens_hit.",
        why="Opt-in weighted shortlist without changing base minervini_sepa count rank.",
        how="signal_weight=2 on screen_1; computed screens_hit_w; alpha_rank screens_hit_w→rs_rating; min_screens floor on unweighted screens_hit.",
        screener_template_id="minervini_trend_template",
    ),
    "momentum": _meta(
        "Momentum",
        tags=["momentum", "starter"],
        description="Liquid RS names ranked by momentum.",
        why="Minimal strategy template for compiler/runtime smoke.",
        how="close/volume/RS filter then momentum score top-N.",
        screener_template_id="high_rs",
    ),
    "value_momentum": _meta(
        "Value Momentum",
        tags=["momentum", "value", "deprecated"],
        description="Momentum + value + ROE blend. Redundant with momentum for most work.",
        why="Kept as a starter; prefer one momentum template unless you need the value mix.",
        how="Liquidity filter then 40/20/20/20 factor mix.",
        status=_DEPRECATED,
        screener_template_id="leaders",
    ),
    "minervini_breakout": _meta(
        "Minervini Breakout",
        tags=["minervini", "breakout", "deprecated"],
        description="TT + fundamentals + pivot-only setup. Prefer minervini_sepa.",
        why="Unlabeled subset of SEPA without VCP/pocket-pivot OR.",
        how="Same TT/fundamentals, breakout setup only.",
        status=_DEPRECATED,
        screener_template_id="minervini_trend_template",
    ),
    "minervini_pullback": _meta(
        "Minervini Pullback",
        tags=["minervini", "pullback", "deprecated"],
        description="TT + fundamentals + pullback/pocket-pivot setup. Prefer minervini_sepa.",
        why="Unlabeled subset of SEPA.",
        how="Same TT/fundamentals, pullback_ready OR pocket_pivot_score.",
        status=_DEPRECATED,
        screener_template_id="pocket_pivot_high_rs",
    ),
}


def _humanize(tid: str) -> str:
    return tid.replace("_", " ").title()


def _screener_meta_for(tid: str) -> dict[str, Any]:
    resolved = _ALIASES.get(tid, tid)
    if resolved in _SCREENER_META:
        return _SCREENER_META[resolved]
    if tid in _SCREENER_META:
        return _SCREENER_META[tid]
    return _meta(
        _humanize(tid),
        tags=["unlabeled", "deprecated"],
        description="This built-in screen has no description yet.",
        why="Unlabeled or redundant; Phase 2 hard-delete unless promoted.",
        how="See the JSON file in sigmarail/templates/screens.",
        status=_DEPRECATED,
    )


# The built-in screens retired in stage 2 because their version 1 or 2 body can't be written as a
# version 3 query (ADR 0113 rule 4, #1142). Kept after stage 4 deletes their bodies, so a request
# for one is told it was retired rather than that it never existed. The retired body ``canslim``
# isn't here: that name has always resolved to ``canslim_template``, which converts.
RETIRED_SCREENS: frozenset[str] = frozenset(
    {
        "affordable_growth_compounders",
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


def is_retired_screen(template_id: str) -> bool:
    """True for a retired built-in screen, by its id or an older short name (``fair_value``)."""
    tid = (template_id or "").strip().lower()
    return tid in RETIRED_SCREENS or _ALIASES.get(tid) in RETIRED_SCREENS


# A listed id whose body is another id's: the same screen under an older served name (#991).
_SAME_BODY: dict[str, str] = {"julian_komar_best_winners": "julian_komar"}


def _is_v3_query(body: Any) -> bool:
    return isinstance(body, dict) and body.get("type") == "query" and body.get("version") == 3


# Listed with no body, as it always was: it has no definition yet (#991; the owner decides).
_NO_DEFINITION = frozenset({"julian_komar_growth_leaders"})


def _screener_body(tid: str) -> dict[str, Any]:
    """The template's version 3 query; ``{}`` for the one id with no definition.

    Raises ``ValueError`` for an unknown id and for a retired one, whose body is not version 3.
    """
    if tid in _NO_DEFINITION:
        return {}
    body_id = _SAME_BODY.get(tid, tid)
    if body_id not in set(list_template_ids()):
        raise ValueError(f"unknown template {tid!r}")
    body = load_template_json(body_id)
    if not _is_v3_query(body):
        raise ValueError(f"template {tid!r} is retired: it isn't a version 3 query")
    return body


def _record(
    *,
    template_id: str,
    kind: Kind,
    meta: dict[str, Any],
    body: dict[str, Any],
    source: str = "system",
) -> dict[str, Any]:
    return {
        "id": template_id,
        "kind": kind,
        "title": meta["title"],
        "tags": list(meta["tags"]),
        "description": meta["description"],
        "why": meta["why"],
        "how": meta["how"],
        "status": meta["status"],
        "screener_template_id": meta.get("screener_template_id") or "",
        "body": body,
        "source": source,
    }


def _all_screener_ids() -> list[str]:
    """Every served screener id: each version 3 body, its older names, and the one with none."""
    ids = set(_NO_DEFINITION)
    for tid in set(list_template_ids()) | set(_SAME_BODY):
        try:
            _screener_body(tid)
        except ValueError:
            continue
        ids.add(tid)
    return sorted(ids)


def list_templates(
    *,
    kind: Kind | None = None,
    status: Status | None = None,
    include_body: bool = False,
) -> list[dict[str, Any]]:
    """List catalog rows. Default includes deprecated so callers can filter."""
    rows: list[dict[str, Any]] = []
    if kind in (None, "screener"):
        for tid in _all_screener_ids():
            meta = _screener_meta_for(tid)
            body = _screener_body(tid) if include_body else {}
            rows.append(_record(template_id=tid, kind="screener", meta=meta, body=body))
    if kind in (None, "strategy"):
        from .strategy.presets import PRESETS, get_preset

        for tid, raw in PRESETS.items():
            meta = _STRATEGY_META.get(
                tid,
                _meta(
                    str(raw.get("strategy_name") or tid),
                    tags=["strategy"],
                    description="",
                    why="",
                    how="",
                    status=_DEPRECATED,
                ),
            )
            body = get_preset(tid).model_dump(mode="json") if include_body else {}
            rows.append(_record(template_id=tid, kind="strategy", meta=meta, body=body))
    if status:
        rows = [r for r in rows if r["status"] == status]
    if not include_body:
        for row in rows:
            row.pop("body", None)
    return rows


def resolve_template_id(template_id: str) -> str:
    tid = (template_id or "").strip()
    return _ALIASES.get(tid, tid)


def get_template(template_id: str) -> dict[str, Any]:
    """Load one catalog record (alias-aware) including body."""
    tid = resolve_template_id(template_id)
    if not tid:
        raise ValueError("template id is required")
    from .strategy.presets import PRESETS, get_preset

    if tid in PRESETS:
        meta = _STRATEGY_META.get(
            tid,
            _meta(tid, tags=["strategy"], description="", why="", how="", status=_DEPRECATED),
        )
        rec = _record(
            template_id=tid,
            kind="strategy",
            meta=meta,
            body=get_preset(tid).model_dump(mode="json"),
        )
        rec["requested_id"] = template_id
        return rec

    if tid in _all_screener_ids():
        meta = _screener_meta_for(tid)
        rec = _record(template_id=tid, kind="screener", meta=meta, body=_screener_body(tid))
        rec["requested_id"] = template_id
        return rec

    known = sorted(set(_all_screener_ids()) | set(PRESETS) | set(_ALIASES))
    raise ValueError(f"unknown template {template_id!r}; choose from: {', '.join(known)}")


def summary_row(record: dict[str, Any]) -> dict[str, Any]:
    """Picker-friendly subset (id/label plus catalog fields)."""
    return {
        "id": record["id"],
        "label": record["title"],
        "kind": record["kind"],
        "tags": record.get("tags") or [],
        "description": record.get("description") or "",
        "why": record.get("why") or "",
        "how": record.get("how") or "",
        "status": record["status"],
        "screener_template_id": record.get("screener_template_id") or "",
    }


__all__ = [
    "get_template",
    "list_templates",
    "resolve_template_id",
    "summary_row",
]
