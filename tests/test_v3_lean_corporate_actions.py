"""Raw prices, a split and cash dividends in the real LEAN engine (issue #67).

ADR 0015: orders, fills and positions use raw (as traded) prices. The custom image's
ClickHouseDataProvider gives LEAN raw bars from Sharadar ``daily_prices`` (``closeunadj``,
with open/high/low/volume converted by the session's ``closeunadj / close``) and factor
files from Sharadar ``actions``; ``ClickHouseMapFileProvider`` gives map files from
``tickers``. With ``DataNormalizationMode.Raw`` LEAN applies the split to the position's
quantity and credits each dividend to cash itself.

The synthetic ticker SYNSD holds the SPY buy-and-hold document's rule (buy once with
95% of equity, then hold) through:

- a $1.00 cash dividend, ex-date D2, paid before the split. Sharadar restates dividend
  values to today's share basis, so ``actions`` stores 0.50;
- a 2-for-1 split, ex-date D4;
- a $0.30 cash dividend, ex-date D6 (stored twice, with an empty and an ``N/A`` contra
  ticker, as Sharadar does).

A second ticker, SYNPS, holds 949 shares through a 3-for-2 split: 1,423.5 shares, of which
LEAN keeps the 1,423 whole ones and pays the half share in cash (#1499).

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_corporate_actions.py``
and an image built from the Lean fork's ``fix/raw-prices-corporate-actions`` branch.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sigmarail_lab.v3.run_package import build_run_package, parse_run_package
from tests.support.lean_v3 import run_v3_package, seed_database, session_record, trade_at_the_open

pytestmark = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN corporate action test",
)

DATABASE = "sigmarail_v3_corporate_actions"
TICKER = "SYNSD"
SPY_DOCUMENT = Path(__file__).resolve().parents[1] / "packages" / "sigmarail-spec" / "examples" / "v3" / "spy-buy-and-hold.json"

D0, D1, D2, D3, D4, D5, D6, D7 = (
    "2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05",
    "2024-12-06", "2024-12-09", "2024-12-10", "2024-12-11",
)
SPLIT_DAY, SPLIT_RATIO = D4, 2
#: Raw (as traded) open and close per session, and shares traded.
RAW = {
    D0: (100.00, 100.00),
    D1: (101.00, 102.00),
    D2: (101.00, 101.50),
    D3: (102.00, 103.00),
    D4: (51.50, 52.00),
    D5: (52.00, 52.40),
    D6: (52.50, 53.00),
    D7: (53.00, 53.50),
}
RAW_VOLUME = 1_000_000.0
#: Cash dividends as paid per share on the ex-date.
DIVIDENDS = {D2: 1.00, D6: 0.30}

RUN_SPEC = {
    "start": D0,
    "end": D7,
    "cash": 100000.0,
    "benchmark": TICKER,
    "data_snapshot": f"clickhouse:{DATABASE}.daily_prices",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}


#: SYNPS: raw open and close per session around a 3-for-2 split on D3, and no dividend.
PART_SHARE_DATABASE = "sigmarail_v3_part_share"
PART_SHARE_TICKER = "SYNPS"
PART_SHARE_SPLIT_DAY, PART_SHARE_SPLIT_RATIO = D3, 1.5
PART_SHARE_RAW = {
    D0: (100.00, 100.00),
    D1: (101.00, 102.00),
    D2: (102.00, 103.50),
    D3: (69.00, 69.50),
    D4: (69.50, 70.00),
    D5: (70.00, 70.50),
}


def _sharadar_prices(
    ticker: str = TICKER, raw: dict | None = None, split_day: str = SPLIT_DAY, split_ratio: float = SPLIT_RATIO,
    dividends: dict | None = None,
) -> list[dict]:
    """SEP rows as Sharadar publishes them after the split.

    ``open``/``high``/``low``/``close`` and ``volume`` are split-adjusted to today's share
    basis, ``closeunadj`` is the traded close, and ``closeadj`` is also dividend-adjusted.
    """
    raw = RAW if raw is None else raw
    dividends = DIVIDENDS if dividends is None else dividends
    rows = []
    for day, (raw_open, raw_close) in raw.items():
        split = split_ratio if day < split_day else 1
        later_dividends = 1.0
        for ex_date, amount in dividends.items():
            if ex_date > day:
                previous = max(d for d in raw if d < ex_date)
                later_dividends *= 1 - amount / raw[previous][1]
        close = raw_close / split
        rows.append({
            "ticker": ticker, "date": day,
            "open": raw_open / split, "high": max(raw_open, raw_close) / split,
            "low": min(raw_open, raw_close) / split, "close": close,
            "volume": RAW_VOLUME * split, "closeadj": round(close * later_dividends, 3),
            "closeunadj": raw_close,
        })
    return rows


def _sharadar_actions() -> list[dict]:
    name = "Synthetic split and dividend"
    return [
        # $1.00 paid on the pre-split basis; Sharadar divides it by the later 2-for-1 split.
        {"date": D2, "action": "dividend", "ticker": TICKER, "name": name, "value": 0.50, "contraticker": "N/A"},
        {"date": D4, "action": "split", "ticker": TICKER, "name": name, "value": float(SPLIT_RATIO), "contraticker": "N/A"},
        {"date": D6, "action": "dividend", "ticker": TICKER, "name": name, "value": 0.30, "contraticker": ""},
        {"date": D6, "action": "dividend", "ticker": TICKER, "name": name, "value": 0.30, "contraticker": "N/A"},
    ]


def _buy_and_hold_package(ticker: str, days: list[str], run_spec: dict) -> tuple[dict, str]:
    """The SPY buy-and-hold document on one synthetic ticker, as a run package and its hash."""
    strategy = trade_at_the_open(json.loads(SPY_DOCUMENT.read_text(encoding="utf-8")))
    strategy["name"] = f"{ticker} buy and hold"
    strategy["universe"]["query"]["where"]["right"]["value"] = ticker
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
               "members": {day: [{"ticker": ticker}] for day in days[:-1]}}
    package = build_run_package(strategy, {"target": 0.95}, run_spec, capture)
    return package, parse_run_package(package).package_hash


def test_a_split_pays_the_part_share_it_leaves_at_the_price_after_the_split(pytestconfig, sigmarail_clickhouse_service, tmp_path):
    """#1499. $99,900 buys floor(0.95 x 99,900 / 100.00) = 949 SYNPS at D1's open of $101.00,
    leaving $4,051.00. The 3-for-2 split on D3 makes them 1,423.5: LEAN holds 1,423 and pays
    the half share at the last close before the split in the new shares, $103.50 x 2/3 = $69.00:
    0.5 x 69.00 = $34.50, so cash is $4,085.50."""
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    days = list(PART_SHARE_RAW)
    seed_database(
        ch, PART_SHARE_DATABASE,
        _sharadar_prices(PART_SHARE_TICKER, PART_SHARE_RAW, PART_SHARE_SPLIT_DAY, PART_SHARE_SPLIT_RATIO, {}),
        [{"date": PART_SHARE_SPLIT_DAY, "action": "split", "ticker": PART_SHARE_TICKER, "name": "Synthetic part share",
          "value": PART_SHARE_SPLIT_RATIO, "contraticker": "N/A"}],
        [{"table": "SEP", "permaticker": "SYN9002", "ticker": PART_SHARE_TICKER, "isdelisted": "N",
          "firstpricedate": days[0], "lastpricedate": days[-1]}],
    )
    run_spec = {**RUN_SPEC, "end": days[-1], "cash": 99900.0, "benchmark": PART_SHARE_TICKER,
                "data_snapshot": f"clickhouse:{PART_SHARE_DATABASE}.daily_prices"}
    package, package_hash = _buy_and_hold_package(PART_SHARE_TICKER, days, run_spec)
    artifact = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=PART_SHARE_DATABASE,
        package=package, package_hash=package_hash,
        job_id="sigmarail-v3-part-share", strategy_id="synps-buy-and-hold",
    ).artifact

    (order,) = artifact["orders"]
    assert (order["status"], order["submitted_for"], order["fill_quantity"]) == ("filled", D1, 949), order
    assert order["fill_price"] == pytest.approx(101.00, abs=1e-9)
    (split,) = artifact["corporate_actions"]
    assert (split["session"], split["type"]) == (PART_SHARE_SPLIT_DAY, "split"), split
    assert split["split_factor"] == pytest.approx(2 / 3, abs=1e-6)
    assert split["reference_price"] == pytest.approx(103.50, abs=1e-9)
    assert split["quantity_after"] == 1423
    assert split["cash_after"] == pytest.approx(4051.00 + 0.5 * 69.00, abs=0.005)
    before, after = session_record(artifact, D2), session_record(artifact, PART_SHARE_SPLIT_DAY)
    assert before["cash"] == pytest.approx(4051.00, abs=0.005)
    assert before["positions"][PART_SHARE_TICKER]["quantity"] == 949
    assert after["cash"] == pytest.approx(4085.50, abs=0.005)
    assert after["positions"][PART_SHARE_TICKER]["quantity"] == 1423


def test_raw_fills_split_and_dividends_in_lean(request, pytestconfig, sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(
        ch, DATABASE, _sharadar_prices(), _sharadar_actions(),
        [{"table": "SEP", "permaticker": "SYN9001", "ticker": TICKER, "isdelisted": "N",
          "firstpricedate": D0, "lastpricedate": D7}],
    )

    package, package_hash = _buy_and_hold_package(TICKER, list(RAW), RUN_SPEC)
    run = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE,
        package=package, package_hash=package_hash,
        job_id="sigmarail-v3-corporate-actions", strategy_id="synsd-buy-and-hold",
    )
    artifact, engine_text = run.artifact, run.engine_log

    # Provenance: raw bars and factor and map files came from the seeded database.
    assert f"db={DATABASE} table=daily_prices prices=raw" in engine_text, engine_text[-12000:]
    assert f"ClickHouseDataProvider.Load(): {TICKER} factor file" in engine_text, engine_text[-12000:]
    assert f"ClickHouseMapFileProvider: built 1 map files from {DATABASE}.tickers" in engine_text, engine_text[-12000:]
    assert [s["session"] for s in artifact["sessions"]] == list(RAW)

    # One buy at D1's raw open, sized on D0's raw close: floor(0.95 * 100000 / 100.00).
    orders = artifact["orders"]
    assert len(orders) == 1, orders
    order = orders[0]
    assert order["status"] == "filled", order
    assert order["submitted_for"] == D1
    assert order["fill_quantity"] == 950
    assert order["fill_price"] == pytest.approx(101.00, abs=1e-9)
    assert order["fees"] == 0.0

    # LEAN applied each corporate action itself.
    actions = artifact["corporate_actions"]
    assert [(a["session"], a["type"]) for a in actions] == [(D2, "dividend"), (D4, "split"), (D6, "dividend")], actions
    first_dividend, split, second_dividend = actions
    assert first_dividend["distribution"] == pytest.approx(1.00, abs=1e-9)
    assert first_dividend["reference_price"] == pytest.approx(102.00, abs=1e-9)
    assert first_dividend["cash_after"] == pytest.approx(4050.00 + 950 * 1.00, abs=0.005)
    assert split["split_factor"] == pytest.approx(0.5, abs=1e-12)
    assert split["reference_price"] == pytest.approx(103.00, abs=1e-9)
    assert split["quantity_after"] == 1900
    assert second_dividend["distribution"] == pytest.approx(0.30, abs=1e-9)
    assert second_dividend["reference_price"] == pytest.approx(52.40, abs=1e-9)
    assert second_dividend["cash_after"] == pytest.approx(5000.00 + 1900 * 0.30, abs=0.005)

    # Session state on the raw basis: (cash, quantity, average price, equity).
    expected = {
        D0: (100000.00, 0, 0.0, 100000.00),
        D1: (4050.00, 950, 101.00, 4050.00 + 950 * 102.00),
        D2: (5000.00, 950, 101.00, 5000.00 + 950 * 101.50),
        D3: (5000.00, 950, 101.00, 5000.00 + 950 * 103.00),
        D4: (5000.00, 1900, 50.50, 5000.00 + 1900 * 52.00),
        D5: (5000.00, 1900, 50.50, 5000.00 + 1900 * 52.40),
        D6: (5570.00, 1900, 50.50, 5570.00 + 1900 * 53.00),
        D7: (5570.00, 1900, 50.50, 5570.00 + 1900 * 53.50),
    }
    for day, (cash, quantity, average_price, equity) in expected.items():
        session = session_record(artifact, day)
        if quantity == 0:
            # Sessions list held positions only (#188).
            assert TICKER not in session["positions"], (day, session)
            assert session["cash"] == pytest.approx(cash, abs=0.005) and session["equity"] == pytest.approx(equity, abs=0.005)
            continue
        position = session["positions"][TICKER]
        assert position["close_session"] == day
        assert position["close"] == pytest.approx(RAW[day][1], abs=1e-9), (day, position)
        assert position["volume"] == pytest.approx(RAW_VOLUME, abs=0.5), (day, position)
        assert session["cash"] == pytest.approx(cash, abs=0.005), (day, session)
        assert position["quantity"] == quantity, (day, session)
        assert position["average_price"] == pytest.approx(average_price, abs=1e-9), (day, session)
        assert session["equity"] == pytest.approx(equity, abs=0.005), (day, session)
        assert session["total_fees"] == 0.0
        # Cash + position value reconciles to equity within $0.01, without balancing entries.
        assert abs(session["cash"] + position["quantity"] * position["close"] - session["equity"]) <= 0.01, (day, session)
