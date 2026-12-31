"""Members after the Universe rules for the document as edited (ADR 0097, #812)."""

import copy
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from graphql_relay import to_global_id
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.sigmarail_bridge.graphql import Query
from apps.sigmarail_bridge.universe_preview import ONCE_REFUSED, TOO_LONG, universe_after_rules

from .v3_examples import example

# The backend's autouse fixtures (the free plan's price) write to the database.
pytestmark = pytest.mark.django_db

INFO = SimpleNamespace(context=SimpleNamespace(user=object()))
FIELDS = ("ticker", "rs_rating", "atr_14_pct", "closeunadj", "breakout_signal", "price_above_sma50d")


def _row(ticker, rs, close=50.0):
    return {"ticker": ticker, "rs_rating": rs, "atr_14_pct": 3.0, "closeunadj": close,
            "breakout_signal": True, "price_above_sma50d": True}


#: The query's rows per data date: AAA stays strong; BBB weakens; CCC has no RS (unknown).
ROWS = {
    "2025-06-02": [_row("AAA", 99), _row("BBB", 97), _row("CCC", None)],
    "2025-06-03": [_row("AAA", 99), _row("BBB", 94), _row("CCC", None)],
    "2025-06-04": [_row("AAA", 98), _row("BBB", 90)],
}
MARKET = {
    "2025-06-02": {"s_ma200_macro": 1.0}, "2025-06-03": {"s_ma200_macro": 0.0}, "2025-06-04": {"s_ma200_macro": 0.0},
}


class _Client:
    """Every table of the screener holds a row on each of ``loaded``."""
    closed = 0
    loaded = tuple(ROWS)

    def query(self, sql, parameters):
        assert sql.startswith("SELECT DISTINCT date FROM "), sql
        days = [date.fromisoformat(d) for d in self.loaded]
        return SimpleNamespace(result_rows=[(d,) for d in days if parameters["first"] <= d <= parameters["last"]])

    def close(self):
        _Client.closed += 1


def _with_exclude(doc, below=95):
    doc = copy.deepcopy(doc)
    doc["universe"]["rules"].append({
        "id": "u2", "label": "Leave out RS below the bar",
        "when": {"type": "lt", "left": {"type": "ref", "ns": "row", "field": "rs_rating"}, "right": {"type": "lit", "value": below}},
        "then": [{"type": "exclude"}]})
    return doc


def _preview(doc, start="2025-06-02", end="2025-06-04", **kwargs):
    sessions = [d for d in ROWS if start <= d <= end]
    with patch("sigmarail.universe_v3_results.sessions_between", lambda s, e, client: sessions), \
            patch("sigmarail.universe_v3.execute_universe_query",
                  lambda q, d, params, client=None: {"rows": copy.deepcopy(ROWS[d]), "sql_hash": "sha256:x"}), \
            patch("sigmarail.v3_capture.market_rows", lambda dates, client: {d: MARKET[d] for d in dates}):
        return universe_after_rules(doc, start, end, client_factory=_Client, **kwargs)


def test_every_session_is_evaluated_and_a_matched_exclude_wins():
    result = _preview(_with_exclude(example("trend-template-breakout")))
    # CCC's RS is unknown, so u2 doesn't match it and u1 keeps it (ADR 0003).
    assert [p["members_after_rules"] for p in result["points"]] == [3, 2, 1]
    assert [p["query_members"] for p in result["points"]] == [3, 3, 2]
    assert result["bucket"] == "session" and result["series_label"] == "mean over sessions"
    rows = {r["ticker"]: r for r in result["members"]["rows"]}
    assert result["members"]["as_of"] == "2025-06-04"
    assert rows["AAA"]["included"] and rows["AAA"]["matched"] == [{"id": "u1", "effects": ["include"]}]
    # BBB: both rules matched; the exclude wins, and both are named, with no "deciding" rule.
    assert not rows["BBB"]["included"]
    assert rows["BBB"]["matched"] == [{"id": "u1", "effects": ["include"]}, {"id": "u2", "effects": ["exclude"]}]
    assert rows["BBB"]["row"]["rs_rating"] == 90


def test_a_session_a_needed_table_lacks_is_left_out():
    """A price table a day behind would show that day's members as none (#1682)."""
    def held(query, sessions, run, params):
        return {date(2025, 6, 4): ("screener_split_prices_daily", date(2025, 6, 4))}

    with patch("sigmarail.universe_v3_results.unloaded_sessions", held):
        result = _preview(_with_exclude(example("trend-template-breakout")))
    assert [p["last_session"] for p in result["points"]] == ["2025-06-02", "2025-06-03"]
    assert result["members"]["as_of"] == "2025-06-03"


def test_an_unknown_condition_doesnt_match():
    result = _preview(_with_exclude(example("trend-template-breakout")), as_of="2025-06-02")
    ccc = next(r for r in result["members"]["rows"] if r["ticker"] == "CCC")
    assert ccc["included"]  # u1 includes it; u2's RS comparison is unknown, so it excludes nothing
    assert {"id": "u2", "status": "unknown"} in ccc["statuses"]


def test_buckets_carry_the_mean_min_and_max_over_their_sessions():
    point, = _preview(_with_exclude(example("trend-template-breakout")), bucket="week")["points"]
    assert (point["bucket_start"], point["bucket_end"], point["last_session"], point["sessions"]) == (
        "2025-06-02", "2025-06-08", "2025-06-04", 3)
    assert point["members_after_rules"] == pytest.approx(2)
    assert (point["members_after_rules_min"], point["members_after_rules_max"]) == (1, 3)


def test_a_once_rule_is_refused_with_its_reason():
    doc = _with_exclude(example("trend-template-breakout"))
    doc["universe"]["rules"][1]["once"] = "symbol"
    assert _preview(doc)["refused"] == {"code": "once_rule", "reason": ONCE_REFUSED, "problems": []}


def test_a_window_over_260_sessions_is_refused():
    many = [date.fromordinal(date(2024, 1, 1).toordinal() + i).isoformat() for i in range(261)]
    with (patch("sigmarail.universe_v3_results.sessions_between", lambda s, e, client: many),
          patch.object(_Client, "loaded", tuple(many))):
        result = universe_after_rules(example("trend-template-breakout"), many[0], many[-1], client_factory=_Client)
    assert result["refused"]["reason"] == TOO_LONG


def test_universe_problems_come_back_as_check_problems():
    doc = _with_exclude(example("trend-template-breakout"))
    doc["universe"]["rules"][1]["when"] = {"type": "ref", "ns": "regime", "field": "on"}  # no regime block
    refused = _preview(doc)["refused"]
    assert refused["code"] == "check_problems" and refused["problems"]


def _regime_doc():
    doc = example("trend-template-breakout")
    doc["regime"] = {"weights": {"s_ma200_macro": 1.0}, "threshold": 0.5, "confirm_on": 1, "confirm_off": 2,
                     "missing": "block"}
    doc["universe"]["rules"].append({"id": "u2", "label": "Only in an uptrend",
                                     "when": {"type": "not", "item": {"type": "ref", "ns": "regime", "field": "on"}},
                                     "then": [{"type": "exclude"}]})
    return doc


def test_the_regime_replays_from_the_window_start():
    result = _preview(_regime_doc())
    # On from 2 June; one off day isn't enough to switch off (confirm_off 2); the second is.
    assert [p["members_after_rules"] for p in result["points"]] == [3, 3, 0]
    assert result["members"]["regime"] == {"score": 0.0, "on": False}
    # confirm_on 1: the first session's own score settles the regime, whatever came before.
    assert result["regime_note"] == (
        "The regime is replayed from 2025-06-02, as a backtest over this range starts. Its first session "
        "already confirms the regime, so a run that started earlier reads the same.")


def test_the_regime_note_names_the_first_session_that_settles_it():
    doc = _regime_doc()
    doc["regime"]["confirm_on"] = 2
    # 2 June is one session on (not enough to switch on); 3 and 4 June are two off: settled on 4 June.
    assert "can read a different regime before 2025-06-04" in _preview(doc)["regime_note"]
    doc["regime"]["confirm_off"] = 3
    assert "throughout" in _preview(doc)["regime_note"]


def test_a_date_that_isnt_a_session_reads_the_latest_session_before_it():
    members = _preview(example("trend-template-breakout"), end="2025-06-05", as_of="2025-06-05")["members"]
    assert (members["as_of"], members["requested_as_of"]) == ("2025-06-04", "2025-06-05")
    assert "requested_as_of" not in _preview(example("trend-template-breakout"), as_of="2025-06-03")["members"]


def test_a_reversed_window_or_a_date_outside_it_is_an_error():
    with pytest.raises(ValueError, match="on or before endDate"):
        _preview(example("trend-template-breakout"), start="2025-06-04", end="2025-06-02")
    with pytest.raises(ValueError, match="from startDate to endDate"):
        _preview(example("trend-template-breakout"), as_of="2025-06-09")


def test_the_preview_and_a_run_agree_on_the_same_document_date_and_rows():
    """ADR 0097: the preview is the run's Universe step, not a second implementation."""
    from sigmarail_lab.v3.decision import Bar, DecisionContext
    from sigmarail_lab.v3.runtime import Capture, StrategyRuntime

    doc = _with_exclude(example("trend-template-breakout"))
    doc["schedule"] = {"decide": "before_open", "minutes": 30}
    for rule in doc["execution"]["rules"]:
        for action in rule["then"]:
            if action.get("type") == "order" and action.get("session") == "close":
                action["session"] = "open"
    day = "2025-06-03"
    capture = Capture.from_json({"kind": "sigmarail.universe_capture", "version": 1, "fields": list(FIELDS),
                                 "members": {day: ROWS[day]}})
    runtime = StrategyRuntime(doc, {}, capture, initial_cash=100_000.0)
    through = date.fromisoformat(day)
    runtime.decide(DecisionContext(
        session=date(2025, 6, 4), data_through=through, strategy=doc, params={}, cash=100_000.0, equity=100_000.0,
        bars={r["ticker"]: Bar(through, 50.0, 50.0, 50.0, 50.0, 1e6) for r in ROWS[day]},
        positions={}, open_orders=(), last_orders={}))
    run_trace = {t["symbol"]: t for t in runtime.records[-1]["universe"]}

    preview = _preview(doc, start=day, end=day)["members"]["rows"]
    assert {r["ticker"]: r["included"] for r in preview} == {s: t["included"] for s, t in run_trace.items()}
    assert {r["ticker"]: r["statuses"] for r in preview} == {
        s: [{"id": x["id"], "status": x["status"]} for x in t["rules"]] for s, t in run_trace.items()}


def test_the_resolver_checks_dates_and_returns_refusals():
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=object()):
        with pytest.raises(ValidationError, match="ISO dates"):
            Query.resolve_sigmarail_universe_after_rules(None, INFO, {}, "2025-13-01", "2025-06-04", "t")
        doc = example("trend-template-breakout")
        doc["universe"]["query"] = None
        result = Query.resolve_sigmarail_universe_after_rules(None, INFO, doc, "2025-06-02", "2025-06-04", "t")
    assert result["refused"]["code"] == "check_problems"


AFTER_RULES = """
  query AfterRules($tenantId: ID!, $document: GenericScalar!) {
    sigmarailUniverseAfterRules(tenantId: $tenantId, document: $document, startDate: "2025-06-02", endDate: "2025-06-04")
  }
"""


def _ask(tenant, user=None):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    variables = {"tenantId": to_global_id("TenantType", tenant.id), "document": example("trend-template-breakout")}
    return client.post("/api/graphql/", {"query": AFTER_RULES, "variables": variables}, format="json").json()


def test_the_query_needs_a_signed_in_member_of_the_tenant(user, tenant):
    with patch("apps.sigmarail_bridge.universe_preview.universe_after_rules") as preview:
        for body in (_ask(tenant), _ask(tenant, user)):  # signed out; signed in but not a member
            assert body.get("errors") and not (body.get("data") or {}).get("sigmarailUniverseAfterRules")
    preview.assert_not_called()
