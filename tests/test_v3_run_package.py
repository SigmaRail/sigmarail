"""Run package contract and the SPY reference decision hook, without LEAN."""

from __future__ import annotations

import copy
import hashlib
import json
import tracemalloc
from datetime import date

import pytest

from sigmarail_lab.v3.decision import (
    Bar,
    DecisionContext,
    OrderState,
    Position,
    spy_reference_decide,
    whole_shares,
)
from sigmarail_lab.v3.run_package import (
    RunPackageError,
    build_run_package,
    canonical_json,
    content_hash,
    load_run_package,
    parse_run_package,
    resolve_package_path,
)

RUN_SPEC = {
    "start": "2024-12-02",
    "end": "2024-12-05",
    "cash": 100000.0,
    "benchmark": "SPY",
    "data_snapshot": "clickhouse:test.daily_metrics",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}
STRATEGY = {"kind": "sigmarail.strategy", "version": 3, "name": "SPY buy and hold"}
CAPTURE = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
           "members": {"2024-12-02": [{"ticker": "SPY"}]}}


def _package() -> dict:
    return build_run_package(STRATEGY, {"target": 0.95}, RUN_SPEC, CAPTURE)


def test_package_round_trips_and_hashes_canonical_json():
    package = _package()
    parsed = parse_run_package(json.loads(json.dumps(package)))
    assert parsed.package_hash == package["hashes"]["package"]
    assert parsed.hashes["strategy"] == content_hash(STRATEGY)
    assert parsed.run_spec.costs.commission_minimum == 0.0
    # Key order does not change the hash.
    reordered = dict(reversed(list(STRATEGY.items())))
    assert content_hash(reordered) == content_hash(STRATEGY)


@pytest.mark.parametrize("field", sorted(RUN_SPEC))
def test_every_run_spec_field_is_required(field):
    spec = {k: v for k, v in RUN_SPEC.items() if k != field}
    with pytest.raises(RunPackageError, match=field):
        build_run_package(STRATEGY, {}, spec, CAPTURE)


def test_capture_is_part_of_the_run_identity():
    package = _package()
    other = build_run_package(STRATEGY, {"target": 0.95}, RUN_SPEC, {**CAPTURE, "members": {}})
    assert other["hashes"]["capture"] != package["hashes"]["capture"]
    assert other["hashes"]["package"] != package["hashes"]["package"]
    tampered = json.loads(json.dumps(package))
    tampered["capture"]["members"] = {}
    with pytest.raises(RunPackageError, match="capture"):
        parse_run_package(tampered)


def test_unknown_and_invalid_fields_are_rejected():
    with pytest.raises(RunPackageError, match="unknown fields"):
        build_run_package(STRATEGY, {}, {**RUN_SPEC, "slippage": 1}, CAPTURE)
    with pytest.raises(RunPackageError, match="commission_minimum is required"):
        build_run_package(STRATEGY, {}, {**RUN_SPEC, "costs": {"commission_per_share": 0, "slippage_bps": 0}}, CAPTURE)
    with pytest.raises(RunPackageError, match="before"):
        build_run_package(STRATEGY, {}, {**RUN_SPEC, "end": "2024-12-01"}, CAPTURE)


def test_tampered_content_or_wrong_identity_fails_verification():
    package = _package()
    tampered = copy.deepcopy(package)
    tampered["params"]["target"] = 1.0
    with pytest.raises(RunPackageError, match="params"):
        parse_run_package(tampered)
    with pytest.raises(RunPackageError, match="run identity"):
        parse_run_package(package, expected_package_hash="sha256:" + "0" * 64)


def test_loader_requires_identity_and_stays_in_project(tmp_path):
    path = tmp_path / "run-package.json"
    path.write_text(json.dumps(_package()), encoding="utf-8")
    with pytest.raises(RunPackageError, match="sigmarail-run-package-sha256"):
        load_run_package(path, expected_package_hash="")
    assert load_run_package(path, expected_package_hash=_package()["hashes"]["package"])
    with pytest.raises(RunPackageError, match="not set"):
        resolve_package_path(tmp_path, "")
    with pytest.raises(RunPackageError, match="outside"):
        resolve_package_path(tmp_path, "../escape.json")


#: Deeper than the pieces are walked, with an empty dict and list, a tuple, integer keys and
#: a character outside ASCII; its canonical text, written out by hand.
NESTED = {"b": {"z": [1, 2.5, (3, "\u00e9")], "a": {}}, "a": [{"y": {"deep": [True, None]}, "x": []}],
          "n": {2: "two", 1: "one"}}
NESTED_CANONICAL = '{"a":[{"x":[],"y":{"deep":[true,null]}}],"b":{"a":{},"z":[1,2.5,[3,"\u00e9"]]},"n":{"1":"one","2":"two"}}'


def test_canonical_pieces_join_to_the_canonical_text_and_hash_its_bytes():
    from sigmarail_lab.v3.run_package import canonical_json_pieces

    pieces = list(canonical_json_pieces(NESTED))
    assert len(pieces) > 1
    assert "".join(pieces) == NESTED_CANONICAL
    assert content_hash(NESTED) == "sha256:" + hashlib.sha256(NESTED_CANONICAL.encode("utf-8")).hexdigest()


def _wide_capture(dates=200, tickers=200) -> dict:
    """A capture shaped like a wide run's: few members, many held others on every date."""
    days = [f"2008-{1 + d // 28:02d}-{1 + d % 28:02d}" for d in range(dates)]
    row = lambda t, d: {"ticker": f"T{t:04d}", "close": 10.0 + t + d / 100, "rank": t, "in_universe": False}
    return {"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "close", "rank"],
            "members": {day: [row(0, d)] for d, day in enumerate(days)},
            "others": {day: {f"T{t:04d}": row(t, d) for t in range(1, tickers)} for d, day in enumerate(days)},
            "query_sql_hash": "sha256:q"}


def _peak_bytes(call) -> tuple[object, int]:
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        result = call()
        return result, tracemalloc.get_traced_memory()[1] - base
    finally:
        tracemalloc.stop()


def test_hashing_a_capture_holds_one_date_of_text_not_the_whole_capture():
    """Issue #1234: the hash was over one string of the whole capture and its encoded copy."""
    capture = _wide_capture()
    text = canonical_json(capture)
    assert len(text) > 2_500_000
    digest, peak = _peak_bytes(lambda: content_hash(capture))
    assert digest == "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert peak < len(text) // 10


def test_a_written_package_is_its_canonical_text_and_loads_with_its_hashes(tmp_path):
    from sigmarail_lab.v3.run_package import write_run_package

    package = build_run_package(STRATEGY, {"target": 0.95}, RUN_SPEC, _wide_capture())
    path = tmp_path / "run-package.json"
    _, peak = _peak_bytes(lambda: write_run_package(path, package))
    text = path.read_text(encoding="utf-8")
    assert text == canonical_json(package)
    assert peak < len(text) // 10
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    assert dict(loaded.hashes) == package["hashes"]
    assert loaded.capture == json.loads(json.dumps(package["capture"]))


def _context(*, session, close, equity, quantity=0, orders=()):
    return DecisionContext(
        session=session,
        data_through=date(session.year, session.month, session.day - 1),
        strategy=STRATEGY,
        params={"target": 0.95},
        cash=equity,
        equity=equity,
        bars={"SPY": Bar(session=session, open=close, high=close, low=close, close=close, volume=1)},
        positions={"SPY": Position(symbol="SPY", quantity=quantity, average_price=0.0)},
        open_orders=tuple(o for o in orders if o.is_pending),
        last_orders={o.symbol: o for o in orders},
    )


def test_reference_rule_case_1_quantities():
    assert whole_shares(0.95, 100000.0, 500.0) == 190
    intents = spy_reference_decide(_context(session=date(2024, 12, 3), close=500.0, equity=100000.0))
    assert [(i.symbol, i.quantity, i.order_type) for i in intents] == [("SPY", 190, "moo")]
    held = _context(session=date(2024, 12, 4), close=505.0, equity=100570.0, quantity=190)
    assert spy_reference_decide(held) == []


def test_reference_rule_waits_while_pending_and_retries_after_rejection():
    pending = OrderState(1, "SPY", 190, "moo", "pending", date(2024, 12, 3))
    ctx = _context(session=date(2024, 12, 4), close=505.0, equity=100000.0, orders=(pending,))
    assert spy_reference_decide(ctx) == []
    # Case 2: the D1 order was rejected, so D2 buys floor(0.95 * 100,000 / 505) = 188.
    rejected = OrderState(1, "SPY", 190, "moo", "rejected", date(2024, 12, 3))
    ctx = _context(session=date(2024, 12, 4), close=505.0, equity=100000.0, orders=(rejected,))
    assert [i.quantity for i in spy_reference_decide(ctx)] == [188]


def test_a_different_limit_parameter_is_a_different_run():
    """#273: the parameter values are part of the package, so two limits never share an identity."""
    small = build_run_package(STRATEGY, {"max_names": 100}, RUN_SPEC, CAPTURE)
    large = build_run_package(STRATEGY, {"max_names": 200}, RUN_SPEC, CAPTURE)
    assert small["hashes"]["params"] != large["hashes"]["params"]
    assert small["hashes"]["package"] != large["hashes"]["package"]


# ----- ADR 0099 rule 5 (amended): a paper deployment's run spec -------------------------------------

PAPER_SPEC = {
    "mode": "paper",
    "start": "2026-12-14",
    "cash": 25000.0,
    "benchmark": "SPY",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 5},
    "brokerage": {"model": "alpaca", "account_type": "cash"},
}
PAPER_CAPTURE = {"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"], "members": {}}


def test_a_paper_spec_has_a_start_and_no_end_or_snapshot():
    document = build_run_package(STRATEGY, {}, PAPER_SPEC, PAPER_CAPTURE)
    package = parse_run_package(json.loads(json.dumps(document)))
    spec = package.run_spec
    assert (spec.mode, spec.is_paper, spec.end, spec.data_snapshot) == ("paper", True, None, None)
    assert spec.brokerage.model == "alpaca"
    assert spec.to_dict() == PAPER_SPEC


@pytest.mark.parametrize("change, problem", [
    ({"end": "2027-01-01"}, "unknown fields end"),
    ({"data_snapshot": "clickhouse:x"}, "unknown fields data_snapshot"),
    ({"mode": "backtest"}, "a backtest spec has no mode"),
    ({"mode": "live"}, "a backtest spec has no mode"),
])
def test_a_paper_spec_has_one_spelling(change, problem):
    with pytest.raises(RunPackageError, match=problem):
        build_run_package(STRATEGY, {}, {**PAPER_SPEC, **change}, PAPER_CAPTURE)


def test_a_backtest_spec_carries_no_mode_and_keeps_its_hash():
    """Every existing backtest spec parses as before: the hashes are those the code gave before paper."""
    assert _package()["hashes"]["package"] == (
        "sha256:17d56b7c3139fbfe12dacfb912fe4aa03eaa44600d1461e1647d8a4448d57705")
    with pytest.raises(RunPackageError, match="a backtest spec has no mode"):
        build_run_package(STRATEGY, {}, {**RUN_SPEC, "mode": "backtest"}, CAPTURE)
    without_end = {k: v for k, v in RUN_SPEC.items() if k != "end"}
    with pytest.raises(RunPackageError, match="missing end"):
        build_run_package(STRATEGY, {}, without_end, CAPTURE)


def test_the_alpaca_brokerage_is_known_and_others_are_refused():
    alpaca = {**RUN_SPEC, "brokerage": {"model": "alpaca", "account_type": "margin"}}
    assert parse_run_package(build_run_package(STRATEGY, {}, alpaca, CAPTURE)).run_spec.brokerage.model == "alpaca"
    with pytest.raises(RunPackageError, match="brokerage.model"):
        build_run_package(STRATEGY, {}, {**RUN_SPEC, "brokerage": {"model": "ibkr", "account_type": "cash"}}, CAPTURE)
