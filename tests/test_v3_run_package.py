"""Run package contract and the SPY reference decision hook, without LEAN."""

from __future__ import annotations

import copy
import hashlib
import json
import tracemalloc
from datetime import date
from pathlib import Path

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
from sigmarail_lab.v3.runtime import Capture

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


# ----- reading a long run's package (issue #1331) ---------------------------------------------------

def _written(tmp_path, capture, spec=RUN_SPEC):
    from sigmarail_lab.v3.run_package import write_run_package

    package = build_run_package(STRATEGY, {"target": 0.95}, spec, capture)
    path = tmp_path / "run-package.json"
    write_run_package(path, package)
    return path, package


def _no_whole_file(monkeypatch):
    """Reading the whole file into memory, the way packages with other spacing are read, fails."""
    def read_text(self, *args, **kwargs):
        raise AssertionError("the whole package was read into memory")

    monkeypatch.setattr(Path, "read_text", read_text)


def test_loading_a_wide_package_holds_one_date_of_rows_not_the_whole_capture(tmp_path):
    """LEAN read the text whole, then every row as Python objects: about 18 GB for 2008-2026."""
    path, package = _written(tmp_path, _wide_capture(dates=300, tickers=400))
    size = path.stat().st_size
    assert size > 7_500_000
    loaded, peak = _peak_bytes(
        lambda: load_run_package(path, expected_package_hash=package["hashes"]["package"]))
    assert peak < size // 10
    assert dict(loaded.hashes) == package["hashes"]
    members, others = loaded.capture["members"], loaded.capture["others"]
    assert (len(members), len(others)) == (300, 300)
    # Day 299 (from 0) is the 20th of the 11th month; T0399 closes at 10 + 399 + 2.99.
    assert members["2008-11-20"] == [{"ticker": "T0000", "close": 12.99, "rank": 0, "in_universe": False}]
    assert others["2008-11-20"]["T0399"] == {"ticker": "T0399", "close": 411.99, "rank": 399, "in_universe": False}


#: Every kind of value a capture holds, with a character that is two bytes in UTF-8.
SMALL_CAPTURE = {
    "kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker", "name", "close"],
    "members": {"2024-11-29": [{"ticker": "B", "name": "Caf\u00e9 \"B\"", "close": 2.5}, {"ticker": "A", "name": None, "close": 1}],
                "2024-12-02": []},
    "others": {"2024-12-02": {"A": {"ticker": "A", "name": "a}],{", "close": -1e-07}}},
    "cost_fields": ["adv"], "cost_rows": {"2024-12-02": {"A": {"adv": 1e+20}}},
    "classification": {"2024-11-29": {"rows": 2, "not_pit": 1}, "2024-12-02": {"rows": 0, "not_pit": 0}},
    "query_sql_hash": "sha256:q",
}


@pytest.mark.parametrize("chunk", [1, 7, 65536])
def test_a_canonical_package_is_read_piece_by_piece_with_the_same_content(tmp_path, monkeypatch, chunk):
    from sigmarail_lab.v3 import package_reader

    path, package = _written(tmp_path, SMALL_CAPTURE)
    _no_whole_file(monkeypatch)
    monkeypatch.setattr(package_reader, "CHUNK", chunk)
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    # The hashes this package had when captures were held and read whole, before issue #1331.
    assert loaded.hashes["capture"] == "sha256:6a6bc039503540d14554ea216b6dab43b88e65605b09dd9a9bd63d5e38050638"
    assert loaded.hashes["package"] == "sha256:24add504cd6ce9275cab623282265e14221e2e203ec50776c2d969d1ba25e2c3"
    assert loaded.capture == SMALL_CAPTURE
    assert (loaded.strategy, loaded.params, dict(loaded.hashes)) == (STRATEGY, {"target": 0.95}, package["hashes"])
    # Written again from the rows on disk, it is the same file.
    assert canonical_json(loaded.to_dict()).encode("utf-8") == path.read_bytes()


@pytest.mark.parametrize("spacing", [
    {"indent": 2}, {}, {"separators": (",", ":"), "sort_keys": False}, {"separators": (", ", ":")}])
def test_a_package_with_older_spacing_still_loads(tmp_path, spacing):
    package = build_run_package(STRATEGY, {"target": 0.95}, RUN_SPEC, SMALL_CAPTURE)
    path = tmp_path / "run-package.json"
    path.write_text(json.dumps(package, **{"sort_keys": True, **spacing}), encoding="utf-8")
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    assert loaded.capture == SMALL_CAPTURE
    assert dict(loaded.hashes) == package["hashes"]


@pytest.mark.parametrize("old, new, problem", [
    (b'"close":2.5', b'"close":2.6', "do not match its content: capture, package"),
    (b'"adv":1e+20', b'"adv":1e+21', "do not match its content: capture, package"),
    (b'"target":0.95', b'"target":0.96', "do not match its content: package, params"),
    (b'"close":2.5', b'"close":NaN', "is not JSON"),
    (b'Caf\xc3\xa9', b'Caf\xff\xa9', "is not JSON"),
])
def test_a_canonical_package_with_a_changed_byte_is_refused_without_a_second_try(tmp_path, monkeypatch, old, new, problem):
    path, package = _written(tmp_path, SMALL_CAPTURE)
    data = path.read_bytes()
    assert data.count(old) == 1
    path.write_bytes(data.replace(old, new))
    _no_whole_file(monkeypatch)
    with pytest.raises(RunPackageError, match=problem):
        load_run_package(path, expected_package_hash=package["hashes"]["package"])


def test_a_canonical_package_cut_short_is_refused_wherever_it_ends(tmp_path, monkeypatch):
    path, package = _written(tmp_path, SMALL_CAPTURE)
    data = path.read_bytes()
    _no_whole_file(monkeypatch)
    for end in range(len(b'{"capture":{"'), len(data)):
        path.write_bytes(data[:end])
        with pytest.raises(RunPackageError, match="is not JSON"):
            load_run_package(path, expected_package_hash=package["hashes"]["package"])


def test_a_paper_package_keeps_ordinary_mappings(tmp_path):
    """A deployment's capture gains a date per session (ADR 0099), which rows on disk can't."""
    path, package = _written(tmp_path, SMALL_CAPTURE, PAPER_SPEC)
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    assert loaded.capture == SMALL_CAPTURE
    assert [type(loaded.capture[name]) for name in ("members", "others", "cost_rows")] == [dict, dict, dict]


def test_lean_opens_a_wide_capture_one_date_at_a_time(tmp_path):
    """The runtime copied every date's rows as it opened the package, whatever the loader held."""
    path, package = _written(tmp_path, _wide_capture(dates=300, tickers=400))
    size = path.stat().st_size
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    capture, peak = _peak_bytes(lambda: Capture.from_json(loaded.capture))
    assert peak < size // 10
    assert capture.other(date(2008, 11, 20), "T0399") == {"ticker": "T0399", "close": 411.99, "rank": 399, "in_universe": False}


def test_the_runtime_reads_the_same_values_from_a_package_on_disk(tmp_path):
    path, package = _written(tmp_path, SMALL_CAPTURE)
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    for capture in (Capture.from_json(SMALL_CAPTURE), Capture.from_json(loaded.capture)):
        assert capture.rows(date(2024, 11, 29)) == (
            {"ticker": "B", "name": "Caf\u00e9 \"B\"", "close": 2.5}, {"ticker": "A", "name": None, "close": 1})
        assert capture.rows(date(2024, 12, 2)) == ()
        assert capture.rows(date(2024, 12, 3)) is None
        assert capture.other(date(2024, 12, 2), "A") == {"ticker": "A", "name": "a}],{", "close": -1e-07}
        assert capture.other(date(2024, 12, 2), "B") is None
        assert capture.other(date(2024, 11, 29), "A") is None
        assert capture.cost_row("2024-12-02", "A") == {"adv": 1e+20}
        assert capture.cost_row("2024-11-29", "A") == {"adv": None}
        assert capture.tickers() == {"A", "B"}
        assert sorted(capture.members) == ["2024-11-29", "2024-12-02"]
    # LEAN counts the classification from the package itself, and only from a plain dict.
    assert type(loaded.capture) is dict
    assert loaded.capture["classification"] == SMALL_CAPTURE["classification"]


@pytest.mark.parametrize("section, rows, problem", [
    ("members", [{"ticker": "A", "name": "a", "close": 1}, {"ticker": "B"}], r"capture 2024-12-02: row lacks fields \['close', 'name'\]"),
    ("others", {"A": {"ticker": "A", "close": 1}}, r"capture 2024-12-02: row lacks fields \['name'\]"),
])
def test_a_row_without_a_field_is_refused_the_same_way_from_disk(tmp_path, section, rows, problem):
    bad = {**SMALL_CAPTURE, section: {**SMALL_CAPTURE[section], "2024-12-02": rows}}
    path, package = _written(tmp_path, bad)
    loaded = load_run_package(path, expected_package_hash=package["hashes"]["package"])
    for capture in (bad, loaded.capture):
        with pytest.raises(ValueError, match=problem):
            Capture.from_json(capture)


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
