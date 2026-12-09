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


def _sharadar_prices() -> list[dict]:
    """SEP rows as Sharadar publishes them after the split.

    ``open``/``high``/``low``/``close`` and ``volume`` are split-adjusted to today's share
    basis, ``closeunadj`` is the traded close, and ``closeadj`` is also dividend-adjusted.
    """
    rows = []
    for day, (raw_open, raw_close) in RAW.items():
        split = SPLIT_RATIO if day < SPLIT_DAY else 1
        later_dividends = 1.0
        for ex_date, amount in DIVIDENDS.items():
            if ex_date > day:
                previous = max(d for d in RAW if d < ex_date)
                later_dividends *= 1 - amount / RAW[previous][1]
        close = raw_close / split
        rows.append({
            "ticker": TICKER, "date": day,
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


def test_raw_fills_split_and_dividends_in_lean(request, pytestconfig, sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(
        ch, DATABASE, _sharadar_prices(), _sharadar_actions(),
        [{"table": "SEP", "permaticker": "SYN9001", "ticker": TICKER, "isdelisted": "N",
          "firstpricedate": D0, "lastpricedate": D7}],
    )

    strategy = trade_at_the_open(json.loads(SPY_DOCUMENT.read_text(encoding="utf-8")))
    strategy["name"] = f"{TICKER} buy and hold"
    strategy["universe"]["query"]["where"]["right"]["value"] = TICKER
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
               "members": {day: [{"ticker": TICKER}] for day in list(RAW)[:-1]}}
    package = build_run_package(strategy, {"target": 0.95}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash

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
