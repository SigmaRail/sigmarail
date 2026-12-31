"""A paper deployment's capture grows one data date per session, from hashed files (ADR 0099 rules 2–3)."""

from __future__ import annotations

import hashlib
import json
from datetime import date

import pytest

from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.runtime import Capture, CaptureFileError, StrategyRuntime
from tests.test_v3_pyramiding import _pyramid_doc

FIELDS = ["ticker", "closeunadj"]


def _empty(**extra):
    return Capture.from_json({"kind": "sigmarail.universe_capture", "version": 2, "fields": FIELDS,
                              "members": {}, **extra})


def _file(as_of="2026-12-11", **extra) -> bytes:
    document = {"kind": "sigmarail.universe_capture", "version": 2, "fields": FIELDS,
                "members": {as_of: [{"ticker": "SPY", "closeunadj": 600.0}]},
                "others": {as_of: {"QQQ": {"ticker": "QQQ", "closeunadj": 500.0}}},
                "classification": {as_of: {"rows": 1, "not_pit": 0}}, **extra}
    return json.dumps(document, sort_keys=True).encode()


def _sha(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def test_a_date_file_adds_its_rows_and_returns_its_hash():
    capture, raw = _empty(), _file()
    assert capture.add_date_file(raw, data_date=date(2026, 12, 11), sha256=_sha(raw)) == _sha(raw)
    assert [r["ticker"] for r in capture.rows(date(2026, 12, 11))] == ["SPY"]
    assert capture.other(date(2026, 12, 11), "QQQ")["closeunadj"] == 500.0
    assert capture.classification == {"2026-12-11": {"rows": 1, "not_pit": 0}}


def test_market_and_cost_rows_are_read_per_date():
    capture = _empty(market={}, cost_fields=["adv20"])
    raw = _file(market={"2026-12-11": {"breadth": 0.6}}, cost_fields=["adv20"],
                cost_rows={"2026-12-11": {"SPY": {"adv20": 1e9}}})
    capture.add_date_file(raw, data_date=date(2026, 12, 11), sha256=_sha(raw))
    assert capture.market_row(date(2026, 12, 11)) == {"breadth": 0.6}
    assert capture.cost_row("2026-12-11", "SPY") == {"adv20": 1e9}
    assert capture.cost_row("2026-12-11", "QQQ") == {"adv20": None}


def test_a_files_bars_are_read_as_traded_and_unknown_values_stay_unknown():
    day, known = date(2026, 12, 11), {"open": 599, "high": 603.5, "low": 598, "closeunadj": 601, "volume": 7e6}
    raw = _file(bars={"2026-12-11": {"SPY": known, "QQQ": {**known, "open": None, "high": None, "low": None},
                                     "IWM": None, "DIA": {**known, "closeunadj": None}}},
                actions={"2026-12-11": {"SPY": [{"action": "split", "value": 2.0}]}},
                benchmark={"2026-12-11": {"ticker": "SPY", "closeunadj": 601.0, "actions": []}})
    capture = _empty()
    capture.add_date_file(raw, data_date=day, sha256=_sha(raw))
    assert capture.bar(day, "SPY") == Bar(day, 599.0, 603.5, 598.0, 601.0, 7e6)  # its split is in it already
    assert capture.bar(day, "QQQ") == Bar(day, None, None, None, 601.0, 7e6)
    assert [capture.bar(day, t) for t in ("IWM", "DIA", "XYZ")] == [None, None, None]
    assert capture.bar(date(2026, 12, 10), "SPY") is None
    assert capture.benchmark == {"2026-12-11": {"ticker": "SPY", "closeunadj": 601.0, "actions": []}}


@pytest.mark.parametrize("change, problem", [
    ({"raw": _file(bars={"2026-12-10": {}})}, "the one date 2026-12-11"),
    ({"raw": _file(benchmark={"2026-12-10": {}})}, "the one date 2026-12-11"),
    ({"raw": _file(bars={"2026-12-11": {"SPY": {"closeunadj": 601.0}}})}, "is not a capture"),
    ({"sha256": "sha256:" + "0" * 64}, "but the index says"),
    ({"raw": _file(fields=["ticker"])}, "not the run's"),
    ({"raw": _file(cost_fields=["adv20"])}, "cost fields"),
    ({"raw": _file(others={"2026-12-10": {}})}, "the one date 2026-12-11"),
    ({"raw": _file(as_of="2026-12-10")}, "the one date 2026-12-11"),
    ({"raw": b"{not json"}, "is not a capture"),
])
def test_a_file_that_isnt_what_the_index_says_is_refused(change, problem):
    raw = change.get("raw", _file())
    with pytest.raises(CaptureFileError, match=problem):
        _empty().add_date_file(raw, data_date=date(2026, 12, 11), sha256=change.get("sha256", _sha(raw)))


def test_a_date_is_added_once():
    capture, raw = _empty(), _file()
    capture.add_date_file(raw, data_date=date(2026, 12, 11), sha256=_sha(raw))
    with pytest.raises(CaptureFileError, match="already part of the run"):
        capture.add_date_file(raw, data_date=date(2026, 12, 11), sha256=_sha(raw))


def test_the_runtime_counts_added_and_skipped_dates_and_keeps_them_across_a_restart():
    doc = _pyramid_doc(max_entries=3, max_exposure=0.95)
    rt = StrategyRuntime(doc, {}, _empty(), initial_cash=10_000.0)
    first, third = _file("2026-12-10"), _file("2026-12-14")
    rt.add_capture_file(first, data_date=date(2026, 12, 10), sha256=_sha(first))
    rt.note_skipped_data_date(date(2026, 12, 11))
    rt.add_capture_file(third, data_date=date(2026, 12, 14), sha256=_sha(third))
    assert rt._sessions_between(date(2026, 12, 10), date(2026, 12, 14)) == 2

    restarted = StrategyRuntime(doc, {}, _empty(), initial_cash=10_000.0)
    restarted.restore(json.loads(json.dumps(rt.snapshot())))
    assert restarted._sessions_between(date(2026, 12, 10), date(2026, 12, 14)) == 2


# --- the data area's producer format (3c73ca4f) ------------------------------------------------


def test_a_producer_file_with_its_marker_and_statement_hash_is_read():
    capture = _empty(market={}, query_sql_hash="sha256:q1")
    raw = _file(market={}, loaded={"screener_price_tech_daily": "fp1"}, query_sql_hash="sha256:q1")
    capture.add_date_file(raw, data_date=date(2026, 12, 11), sha256=_sha(raw))
    assert [r["ticker"] for r in capture.rows(date(2026, 12, 11))] == ["SPY"]
    assert capture.market_row(date(2026, 12, 11)) is None  # an empty market is missing, as in backtests


def test_a_file_queried_with_another_statement_is_refused():
    raw = _file(query_sql_hash="sha256:q2")
    with pytest.raises(CaptureFileError, match="queried with sha256:q2, not the run's sha256:q1"):
        _empty(query_sql_hash="sha256:q1").add_date_file(raw, data_date=date(2026, 12, 11), sha256=_sha(raw))


def test_the_deployments_initial_capture_is_the_data_areas():
    from sigmarail.v3_capture import initial_capture as data_initial_capture
    from sigmarail_lab.live.project import initial_capture
    from tests.test_v3_pyramiding import _pyramid_doc

    document = _pyramid_doc(max_entries=1, max_exposure=0.95)
    costs = {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 5}
    capture = initial_capture(document, {}, costs)
    assert capture == data_initial_capture(document, {}) and capture["query_sql_hash"].startswith("sha256:")
    assert Capture.from_json(capture).query_sql_hash == capture["query_sql_hash"]


def test_the_initial_capture_matches_the_strategy_as_the_package_file_holds_it(tmp_path):
    from sigmarail.v3_capture import initial_capture as data_initial_capture
    from sigmarail_lab.live.project import build_package
    from sigmarail_lab.v3.run_package import write_run_package
    from tests.test_paper_runner import APPROVAL

    document = _pyramid_doc(max_entries=1, max_exposure=0.95)
    fields = document["universe"]["query"]["fields"]
    # Field names in an order that isn't alphabetical, as an author may list them.
    document["universe"]["query"]["fields"] = {name: fields[name] for name in sorted(fields, reverse=True)}
    assert len(fields) > 1
    package = build_package(document, {}, APPROVAL, cash=1.0, account_type="cash", today=date(2026, 12, 30))
    path = tmp_path / "package.json"
    write_run_package(path, package)
    read = json.loads(path.read_text(encoding="utf-8"))

    from_file = data_initial_capture(read["strategy"], read["params"])
    assert read["capture"]["fields"] == from_file["fields"]
    assert read["capture"]["query_sql_hash"] == from_file["query_sql_hash"]
