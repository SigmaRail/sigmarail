"""The run result rows, their checks and the load's statements (ADR 0162), on a synthetic record."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import date, datetime

import pytest

from sigmarail.artifact_codec import encode
from sigmarail.features import run_results as R
from sigmarail.sql_script import split_sql_statements

RUN = "run-1"
CREATED = 1_766_000_000


def _event(time, status, fill=0, price=0.0, fee=0.0, **more):
    return {
        "time": time,
        "processed_at": time,
        "status": status,
        "fill_quantity": fill,
        "fill_price": price,
        "fee": fee,
        "message": "",
        **more,
    }


def _record():
    """Five sessions from 10,000 in cash. AAA: 60 bought at 10 then 40 at 11 (a fee of 1 each), a
    dividend of 0.50 on 100 shares, a 2-for-1 split, then 200 sold at 6 (a fee of 2) by an order
    placed the day before the split. BBB is rejected, CCC expires, ZZZ pays shares never held, and
    the last session has no cash or equity."""
    return {
        "kind": "v3_sessions",
        "run_spec": {"cash": 10000.0},
        "decisions": [{"session": "2024-01-02", "rows": [{"a": "}]"}, 1]}],
        "slot_records": [{"x": [1, 2, {"y": None}]}, "text, with: marks"],
        "orders": [
            {
                "order_id": 1,
                "symbol": "AAA",
                "submitted_for": "2024-01-02",
                "status": "filled",
                "order_type": "moc",
                "quantity": 100,
                "setup": "a1",
                "tag": "v3:e1",
                "events": [
                    _event("2024-01-02T15:45:00", "pending"),
                    _event(
                        "2024-01-02T16:00:00",
                        "partially_filled",
                        60,
                        10.0,
                        1.0,
                        costs={"slippage": 0.5},
                    ),
                    _event("2024-01-03T16:00:00", "filled", 40, 11.0, 1.0),
                ],
            },
            {
                "order_id": 2,
                "symbol": "BBB",
                "submitted_for": "2024-01-02",
                "status": "rejected",
                "order_type": "moc",
                "quantity": 50,
                "setup": "a1",
                "tag": "v3:e2",
                "events": [_event("2024-01-02T15:45:00", "rejected")],
            },
            {
                "order_id": 3,
                "symbol": "CCC",
                "submitted_for": "2024-01-02",
                "status": "canceled",
                "order_type": "moc",
                "quantity": 10,
                "setup": "b2",
                "tag": "v3:e3",
                "expired": True,
                "cancel_requested": True,
                "events": [
                    _event("2024-01-02T15:45:00", "pending"),
                    _event("2024-01-04T16:00:00", "canceled"),
                ],
            },
            {
                "order_id": 4,
                "symbol": "AAA",
                "submitted_for": "2024-01-05",
                "status": "filled",
                "order_type": "moc",
                "quantity": -200,
                "setup": "a1",
                "tag": "v3:x1",
                "events": [
                    _event("2024-01-04T15:45:00", "pending"),
                    _event("2024-01-05T16:00:00", "filled", -200, 6.0, 2.0),
                ],
            },
        ],
        "corporate_actions": [
            {
                "session": "2024-01-04",
                "symbol": "AAA",
                "type": "dividend",
                "distribution": 0.5,
                "cash_after": 9008.0,
                "quantity_after": 100,
                "reference_price": 11.0,
            },
            {
                "session": "2024-01-04",
                "symbol": "ZZZ",
                "type": "dividend",
                "distribution": 2.0,
                "cash_after": 9008.0,
                "quantity_after": 0,
                "reference_price": 30.0,
            },
            {
                "session": "2024-01-05",
                "symbol": "AAA",
                "type": "split",
                "split_factor": 0.5,
                "cash_after": 9008.0,
                "quantity_after": 200,
                "reference_price": 12.0,
            },
        ],
        "sessions": [
            {
                "session": "2024-01-02",
                "cash": 9399.0,
                "equity": 9999.0,
                "positions": {"AAA": {"quantity": 60}},
            },
            {
                "session": "2024-01-03",
                "cash": 8958.0,
                "equity": 10058.0,
                "positions": {"AAA": {"quantity": 100}},
            },
            {
                "session": "2024-01-04",
                "cash": 9008.0,
                "equity": 10208.0,
                "positions": {"AAA": {"quantity": 100}},
            },
            {
                "session": "2024-01-05",
                "cash": 10206.0,
                "equity": 10206.0,
                "positions": {},
            },
            {"session": "2024-01-08", "cash": None, "equity": None, "positions": {}},
        ],
        "benchmark": {
            "symbol": "SPY",
            "price_basis": "raw",
            "closes": [
                {"session": "2024-01-02", "close": 100.0},
                {"session": "2024-01-03", "close": 101.0},
                {"session": "2024-01-04", "close": 102.0},
                {"session": "2024-01-05", "close": 51.5},
            ],
            "corporate_actions": [
                {
                    "session": "2024-01-04",
                    "type": "dividend",
                    "distribution": 1.5,
                    "reference_price": 101.0,
                },
                {
                    "session": "2024-01-05",
                    "type": "split",
                    "split_factor": 0.5,
                    "reference_price": 102.0,
                },
            ],
        },
    }


def _trade(entry, entry_price, quantity, profit):
    return {
        "symbols": [{"value": "AAA"}],
        "entryTime": f"{entry}T21:00:00Z",
        "exitTime": "2024-01-05T21:00:00Z",
        "entryPrice": entry_price,
        "exitPrice": 6.0,
        "direction": 0,
        "quantity": quantity,
        "profitLoss": profit,
        "totalFees": 2.0,
    }


def _lean():
    return {
        "tradeStatistics": {"totalNumberOfTrades": 2, "totalProfitLoss": "157.0"},
        "closedTrades": [
            _trade("2024-01-02", 10.0, 120.0, 118.5),
            _trade("2024-01-03", 11.0, 80.0, 38.5),
        ],
    }


def _order_row(seq, ref, time, ticker, status, **more):
    row = {
        "run_id": RUN,
        "seq": seq,
        "order_ref": ref,
        "time": datetime.fromisoformat(time),
        "session": date.fromisoformat(time[:10]),
        "submitted_for": date(2024, 1, 2),
        "ticker": ticker,
        "order_type": "moc",
        "status": status,
        "expired": 0,
        "quantity": 100,
        "fill_quantity": 0,
        "fill_price": None,
        "fee": 0.0,
        "slippage": None,
        "setup": "a1",
        "tag": "v3:e1",
        "BrokerId": [],
    }
    return {**row, **more}


def test_order_rows_are_numbered_and_carry_each_event():
    rows = R.project(_record(), _lean(), RUN)["run_order_event"]

    assert rows == [
        _order_row(1, 1, "2024-01-02T15:45:00", "AAA", "pending"),
        _order_row(
            2, 2, "2024-01-02T15:45:00", "BBB", "rejected", quantity=50, tag="v3:e2"
        ),
        _order_row(
            3,
            3,
            "2024-01-02T15:45:00",
            "CCC",
            "pending",
            quantity=10,
            setup="b2",
            tag="v3:e3",
        ),
        _order_row(
            4,
            1,
            "2024-01-02T16:00:00",
            "AAA",
            "partially_filled",
            fill_quantity=60,
            fill_price=10.0,
            fee=1.0,
            slippage=0.5,
        ),
        _order_row(
            6,
            1,
            "2024-01-03T16:00:00",
            "AAA",
            "filled",
            fill_quantity=40,
            fill_price=11.0,
            fee=1.0,
        ),
        # Placed the day before the split and filled on it: the shares ordered are not known.
        _order_row(
            9,
            9,
            "2024-01-04T15:45:00",
            "AAA",
            "pending",
            submitted_for=date(2024, 1, 5),
            quantity=None,
            tag="v3:x1",
        ),
        _order_row(
            10,
            3,
            "2024-01-04T16:00:00",
            "CCC",
            "canceled",
            expired=1,
            quantity=10,
            setup="b2",
            tag="v3:e3",
        ),
        _order_row(
            13,
            9,
            "2024-01-05T16:00:00",
            "AAA",
            "filled",
            submitted_for=date(2024, 1, 5),
            quantity=None,
            fill_quantity=-200,
            fill_price=6.0,
            fee=2.0,
            tag="v3:x1",
        ),
    ]


def test_cash_rows_keep_held_shares_only_and_closes_carry_the_benchmark():
    rows = R.project(_record(), _lean(), RUN)

    assert rows["run_cash_event"] == [
        {
            "run_id": RUN,
            "seq": 8,
            "session": date(2024, 1, 4),
            "ticker": "AAA",
            "type": "dividend",
            "amount": 50.0,
            "split_factor": None,
            "quantity_after": 100,
        },
        {
            "run_id": RUN,
            "seq": 12,
            "session": date(2024, 1, 5),
            "ticker": "AAA",
            "type": "split",
            "amount": 0.0,
            "split_factor": 0.5,
            "quantity_after": 200,
        },
    ]

    def close(day, seq, equity, cash, benchmark, paid=None, split=None):
        return {
            "run_id": RUN,
            "session": date(2024, 1, day),
            "seq": seq,
            "equity": equity,
            "cash": cash,
            "benchmark_closeunadj": benchmark,
            "benchmark_distribution": paid,
            "benchmark_split_factor": split,
        }

    assert rows["run_close"] == [
        close(2, 5, 9999.0, 9399.0, 100.0),
        close(3, 7, 10058.0, 8958.0, 101.0),
        close(4, 11, 10208.0, 9008.0, 102.0, paid=1.5),
        close(5, 14, 10206.0, 10206.0, 51.5, split=0.5),
        close(8, 15, None, None, None),
    ]


def test_a_benchmark_close_on_another_price_basis_is_not_stored():
    record = _record()
    record["benchmark"]["price_basis"] = "adjusted"

    assert [
        row["benchmark_closeunadj"]
        for row in R.project(record, _lean(), RUN)["run_close"]
    ] == [None] * 5


def test_trades_are_leans_and_point_at_their_fills():
    lean = _lean()
    lean["closedTrades"][1]["exitPrice"] = (
        7.0  # no fill at this price: the row stays, unlinked
    )

    assert R.project(_record(), lean, RUN)["run_trade"] == [
        {
            "run_id": RUN,
            "trade_index": 0,
            "ticker": "AAA",
            "quantity": 120.0,
            "entryPrice": 10.0,
            "exitPrice": 6.0,
            "profitLoss": 118.5,
            "totalFees": 2.0,
            "entry_session": date(2024, 1, 2),
            "exit_session": date(2024, 1, 5),
            "entry_seq": 4,
            "exit_seq": 13,
            "setup": "a1",
        },
        {
            "run_id": RUN,
            "trade_index": 1,
            "ticker": "AAA",
            "quantity": 80.0,
            "entryPrice": 11.0,
            "exitPrice": 7.0,
            "profitLoss": 38.5,
            "totalFees": 2.0,
            "entry_session": date(2024, 1, 3),
            "exit_session": date(2024, 1, 5),
            "entry_seq": 6,
            "exit_seq": None,
            "setup": "a1",
        },
    ]


def test_projecting_twice_gives_the_same_rows():
    record, lean = _record(), _lean()
    before = copy.deepcopy(record)

    assert R.project(record, lean, RUN) == R.project(record, lean, RUN)
    assert record == before


def test_a_midnight_sale_is_numbered_before_the_sessions_cash_events():
    """LEAN's own sale of a delisted holding is in the record's cash before the day's first cash
    event, so it is numbered first and its proceeds are not read as that event's amount."""
    record = {
        "run_spec": {"cash": 1000.0},
        "orders": [
            {
                "order_id": 1,
                "symbol": "AAA",
                "submitted_for": "2024-01-02",
                "status": "filled",
                "order_type": "moo",
                "quantity": 10,
                "events": [_event("2024-01-02T09:30:00", "filled", 10, 20.0, 0.0)],
            },
            {
                "order_id": 2,
                "symbol": "AAA",
                "submitted_for": "2024-01-03",
                "status": "filled",
                "order_type": None,
                "quantity": -10,
                "tag": "Liquidate from delisting",
                "events": [_event("2024-01-03T00:00:00", "filled", -10, 11.0, 0.0)],
            },
            {
                "order_id": 3,
                "symbol": "BBB",
                "submitted_for": "2024-01-03",
                "status": "filled",
                "order_type": "moo",
                "quantity": 5,
                "events": [_event("2024-01-03T09:30:00", "filled", 5, 10.0, 0.0)],
            },
        ],
        "corporate_actions": [
            {
                "session": "2024-01-03",
                "symbol": "ZZZ",
                "type": "dividend",
                "distribution": 1.0,
                "cash_after": 913.0,
                "quantity_after": 0,
            },
            {
                "session": "2024-01-03",
                "symbol": "YYY",
                "type": "dividend",
                "distribution": 1.0,
                "cash_after": 913.0,
                "quantity_after": 3,
            },
        ],
        "sessions": [
            {
                "session": "2024-01-02",
                "cash": 800.0,
                "equity": 1000.0,
                "positions": {"AAA": {"quantity": 10}},
            },
            {
                "session": "2024-01-03",
                "cash": 863.0,
                "equity": 913.0,
                "positions": {"BBB": {"quantity": 5}},
            },
        ],
    }
    lean = {
        "tradeStatistics": {"totalNumberOfTrades": 0, "totalProfitLoss": "0"},
        "closedTrades": [],
    }

    rows = R.project(record, lean, RUN)

    assert [
        (r["seq"], r["ticker"], r["order_type"], r["fill_quantity"])
        for r in rows["run_order_event"]
    ] == [(1, "AAA", "moo", 10), (3, "AAA", None, -10), (5, "BBB", "moo", 5)]
    assert [(r["seq"], r["ticker"], r["amount"]) for r in rows["run_cash_event"]] == [
        (4, "YYY", 3.0)
    ]
    assert [r["seq"] for r in rows["run_close"]] == [2, 6]
    # 800 + 110 from the sale + 3 paid - 50 for BBB is the record's 863.
    assert R.check(rows, record, lean) == ([], 0)


def test_the_checks_pass_and_count_the_session_without_cash():
    record, lean = _record(), _lean()

    assert R.check(R.project(record, lean, RUN), record, lean) == ([], 1)


def test_the_shares_check_names_the_session_and_ticker():
    record, lean = _record(), _lean()
    rows = R.project(record, lean, RUN)
    record["sessions"][1]["positions"]["AAA"]["quantity"] = 99

    assert R.check(rows, record, lean) == (
        ["shares on 2024-01-03: AAA is 100 from the rows, 99 in the record"],
        1,
    )


def test_the_shares_check_needs_the_split_reset():
    record, lean = _record(), _lean()
    rows = R.project(record, lean, RUN)
    rows["run_cash_event"][1]["quantity_after"] = 100

    assert R.check(rows, record, lean) == (
        [
            "shares on 2024-01-05: AAA is -100 from the rows, 0 in the record",
            "shares on 2024-01-08: AAA is -100 from the rows, 0 in the record",
        ],
        1,
    )


def test_the_cash_check_names_the_session_and_both_figures():
    record, lean = _record(), _lean()
    record["sessions"][1]["cash"] = 8950.0

    failures, unchecked = R.check(R.project(record, lean, RUN), record, lean)

    # The next session starts from the record's 8950.00, so its 50.00 dividend no longer reaches 9008.00.
    assert failures == [
        "cash on 2024-01-03: 8958.00 from the rows, 8950.00 in the record",
        "cash events on 2024-01-04: amounts sum to 50.00, the record's cash changed by 58.00",
        "cash on 2024-01-04: 9000.00 from the rows, 9008.00 in the record",
    ]
    assert unchecked == 1


def test_a_cash_event_with_no_amount_leaves_its_session_unchecked():
    record, lean = _record(), _lean()
    record["corporate_actions"][0]["distribution"] = None
    rows = R.project(record, lean, RUN)

    assert rows["run_cash_event"][0]["amount"] is None
    assert R.check(rows, record, lean) == ([], 2)


def _two_payers():
    """AAA (10 shares) and BBB (20) bought on the first session. On the second ZZZ, never held, is
    listed first, then AAA pays 0.50 and BBB 0.10; on the third BBB pays 0.10 and AAA's 1-for-20
    split leaves no share and 6.00 for the half share. Every event of a session carries the cash
    after all of them, as a backtest records it."""

    def paid(session, symbol, distribution, cash_after, shares):
        return {
            "session": session,
            "symbol": symbol,
            "type": "dividend",
            "distribution": distribution,
            "cash_after": cash_after,
            "quantity_after": shares,
        }

    record = {
        "run_spec": {"cash": 1000.0},
        "orders": [
            {
                "order_id": 1,
                "symbol": "AAA",
                "submitted_for": "2024-01-02",
                "status": "filled",
                "order_type": "moo",
                "quantity": 10,
                "events": [_event("2024-01-02T09:30:00", "filled", 10, 20.0, 0.0)],
            },
            {
                "order_id": 2,
                "symbol": "BBB",
                "submitted_for": "2024-01-02",
                "status": "filled",
                "order_type": "moo",
                "quantity": 20,
                "events": [_event("2024-01-02T09:30:00", "filled", 20, 5.0, 0.0)],
            },
        ],
        "corporate_actions": [
            paid("2024-01-03", "ZZZ", 3.0, 707.0, 0),
            paid("2024-01-03", "AAA", 0.5, 707.0, 10),
            paid("2024-01-03", "BBB", 0.1, 707.0, 20),
            paid("2024-01-04", "BBB", 0.1, 715.0, 20),
            {
                "session": "2024-01-04",
                "symbol": "AAA",
                "type": "split",
                "split_factor": 20.0,
                "cash_after": 715.0,
                "quantity_after": 0,
            },
        ],
        "sessions": [
            {
                "session": "2024-01-02",
                "cash": 700.0,
                "equity": 1000.0,
                "positions": {"AAA": {"quantity": 10}, "BBB": {"quantity": 20}},
            },
            {
                "session": "2024-01-03",
                "cash": 707.0,
                "equity": 1007.0,
                "positions": {"AAA": {"quantity": 10}, "BBB": {"quantity": 20}},
            },
            {
                "session": "2024-01-04",
                "cash": 715.0,
                "equity": 815.0,
                "positions": {"BBB": {"quantity": 20}},
            },
        ],
    }
    return record, {
        "tradeStatistics": {"totalNumberOfTrades": 0, "totalProfitLoss": "0"},
        "closedTrades": [],
    }


def test_two_payers_on_one_session_each_get_their_own_amount():
    record, lean = _two_payers()

    rows = R.project(record, lean, RUN)["run_cash_event"]

    assert [
        (
            r["seq"],
            r["session"].day,
            r["ticker"],
            r["type"],
            r["amount"],
            r["quantity_after"],
        )
        for r in rows
    ] == [
        (4, 3, "AAA", "dividend", 5.0, 10),
        (5, 3, "BBB", "dividend", 2.0, 20),
        (7, 4, "BBB", "dividend", 2.0, 20),
        (8, 4, "AAA", "split", 6.0, 0),
    ]


def test_a_split_that_leaves_no_share_still_resets_the_shares():
    record, lean = _two_payers()

    assert R.check(R.project(record, lean, RUN), record, lean) == ([], 0)


def test_two_splits_on_one_session_with_cash_left_have_no_amount():
    record, lean = _two_payers()
    record["corporate_actions"][3] = {
        "session": "2024-01-04",
        "symbol": "BBB",
        "type": "split",
        "split_factor": 2.0,
        "cash_after": 715.0,
        "quantity_after": 10,
    }
    record["sessions"][2]["positions"]["BBB"]["quantity"] = 10
    rows = R.project(record, lean, RUN)

    assert [(r["ticker"], r["amount"]) for r in rows["run_cash_event"][2:]] == [
        ("BBB", None),
        ("AAA", None),
    ]
    assert R.check(rows, record, lean) == ([], 1)


def test_a_dividend_of_a_ticker_that_splits_the_same_session_has_no_amount():
    record, lean = _two_payers()
    record["corporate_actions"][3]["symbol"] = "AAA"
    record["corporate_actions"][3]["quantity_after"] = 0
    rows = R.project(record, lean, RUN)

    assert [
        (r["ticker"], r["type"], r["amount"]) for r in rows["run_cash_event"][2:]
    ] == [("AAA", "dividend", None), ("AAA", "split", None)]


def test_the_cash_event_check_names_the_session_and_both_sums():
    record, lean = _record(), _lean()
    record["corporate_actions"][0]["distribution"] = (
        0.6  # 60.00 on 100 shares; the record's cash rose 50.00
    )

    failures, _ = R.check(R.project(record, lean, RUN), record, lean)

    assert failures == [
        "cash events on 2024-01-04: amounts sum to 60.00, the record's cash changed by 50.00",
        "cash on 2024-01-04: 9018.00 from the rows, 9008.00 in the record",
    ]


def test_the_numbering_check_names_the_count_and_the_highest_number():
    record, lean = _record(), _lean()
    rows = R.project(record, lean, RUN)
    del rows["run_order_event"][1]  # the rejected order's row, seq 2

    assert R.check(rows, record, lean) == (
        ["row numbers: 14 rows but the highest seq is 15"],
        1,
    )


def test_the_trade_checks_name_leans_figures():
    record, lean = _record(), _lean()
    rows = R.project(record, lean, RUN)

    lean["tradeStatistics"]["totalNumberOfTrades"] = 3
    assert R.check(rows, record, lean) == (
        ["trades: 2 rows but LEAN's totalNumberOfTrades is 3"],
        1,
    )
    lean["tradeStatistics"] = {"totalNumberOfTrades": 2, "totalProfitLoss": "150.0"}
    assert R.check(rows, record, lean) == (
        ["trades: profitLoss sums to 157.00 but LEAN's totalProfitLoss is 150.00"],
        1,
    )
    lean["tradeStatistics"] = {"totalNumberOfTrades": 2}
    assert R.check(rows, record, lean) == (
        [
            "trades: LEAN's totalNumberOfTrades or totalProfitLoss is missing from the result"
        ],
        1,
    )


def test_the_record_is_read_without_its_decisions_and_slot_records():
    record = _record()
    expected = {
        key: value
        for key, value in record.items()
        if key not in ("decisions", "slot_records")
    }

    assert R.parse_record(json.dumps(record)) == expected
    assert R.parse_record(json.dumps(record, indent=2, sort_keys=True)) == expected


def test_a_new_york_time_is_stored_as_its_instant():
    assert R._epoch(datetime(2024, 1, 2, 16, 0)) == 1_704_229_200  # 21:00 UTC in winter
    assert R._epoch(datetime(2024, 7, 2, 16, 0)) == 1_719_950_400  # 20:00 UTC in summer


def test_every_column_is_described_and_matches_the_insert_lists():
    statements = split_sql_statements(R.SCHEMA_FILE.read_text(encoding="utf-8"))
    found = {}
    for statement in statements:
        name = re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", statement).group(1)
        body = statement[statement.index("(") + 1 : statement.rindex("ENGINE")]
        columns = [
            line.strip() for line in body.splitlines() if re.match(r"\s+\w+\s+\S", line)
        ]
        assert all(re.search(r"COMMENT '.+'", line) for line in columns), name
        assert "ENGINE = ReplacingMergeTree(loaded_at)" in statement
        found[name] = tuple(line.split()[0] for line in columns)

    assert found == {
        name: (*columns, "loaded_at") for name, columns in R.COLUMNS.items()
    }


# ---------------------------------------------------------------------------------------------
# The load, against a client that records its statements.


class _Rows:
    def __init__(self, rows):
        self.result_rows = rows


class _Client:
    """Stands in for the database connection: answers the load's reads and keeps what it writes."""

    def __init__(
        self, record=None, lean=None, *, marker=None, tables=(*R.TABLES, R.MARKER)
    ):
        self.record, self.lean, self.marker, self.tables = (
            record,
            lean,
            marker,
            set(tables),
        )
        self.queries, self.writes, self.stored = [], [], {}

    def query(self, sql, parameters=None, settings=None):
        self.queries.append(sql)
        assert settings == R.READ
        if "system.tables" in sql:
            return _Rows([(name,) for name in sorted(self.tables)])
        if "FROM strategy_runs" in sql:
            return _Rows(
                [(date(2024, 1, 2), date(2024, 1, 8), 4)] if self.record else []
            )
        if "toString(artifact_type)" in sql:
            return _Rows(
                [("v3_sessions", CREATED), ("backtest_results", CREATED + 5)]
                if self.record
                else []
            )
        if "FROM run_result_load" in sql:
            return _Rows([self.marker] if self.marker else [])
        if "artifact_json" in sql:
            payload = (
                json.dumps(self.record)
                if "'v3_sessions'" in sql
                else json.dumps({"totalPerformance": self.lean})
            )
            return _Rows([(encode(payload, inline_bytes=1000),)])
        if "max(seq)" in sql:
            seqs = [
                row[R.COLUMNS[t].index("seq")]
                for t in R.NUMBERED
                for row in self.stored.get(t, [])
            ]
            return _Rows([(len(seqs), max(seqs, default=0))])
        if "FROM run_trade" in sql:
            return _Rows([(len(self.stored.get("run_trade", [])),)])
        raise AssertionError(sql)

    def command(self, sql, parameters=None, settings=None):
        created = re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", sql)
        if created:
            name = created.group(1)
            self.tables.add(name)
            self.writes.append(f"create {name}")
            return
        assert (
            sql.startswith("DELETE FROM")
            and parameters == {"run_id": RUN}
            and settings == R.DELETE
        ), sql
        table = sql.split()[2]
        self.stored.pop(table, None)
        self.writes.append(f"delete {table}")

    def insert(self, table, data, column_names=None):
        assert tuple(column_names) == R.COLUMNS[table]
        self.stored[table] = data
        self.writes.append(f"insert {table}")


def test_a_load_deletes_the_marker_first_and_writes_it_last(capsys):
    record = _record()
    client = _Client(record, _lean())

    assert R.main(["--run", RUN], client=client) == 0

    assert client.writes == [
        "delete run_result_load",
        "delete run_order_event",
        "delete run_cash_event",
        "delete run_close",
        "delete run_trade",
        "insert run_order_event",
        "insert run_cash_event",
        "insert run_close",
        "insert run_trade",
        "insert run_result_load",
    ]
    digest = hashlib.sha256(json.dumps(record).encode()).hexdigest()
    assert client.stored["run_result_load"] == [[RUN, 1, 15, 2, 1, CREATED, digest]]
    assert client.stored["run_order_event"][3] == [
        RUN,
        4,
        1,
        1_704_229_200,
        date(2024, 1, 2),
        date(2024, 1, 2),
        "AAA",
        "moc",
        "partially_filled",
        0,
        100,
        60,
        10.0,
        1.0,
        0.5,
        "a1",
        "v3:e1",
        [],
    ]
    assert capsys.readouterr().out.startswith(
        "run-1: pass; run_order_event 8, run_cash_event 2, run_close 5, run_trade 2; cash unchecked on 1 sessions;"
    )


def test_a_failed_check_leaves_no_rows_and_no_marker(capsys):
    lean = _lean()
    lean["tradeStatistics"]["totalProfitLoss"] = "150.0"
    client = _Client(_record(), lean, marker=(0, CREATED, 15, 2))

    assert R.main(["--run", RUN], client=client) == 1

    assert client.writes == [
        "delete run_result_load",
        "delete run_order_event",
        "delete run_cash_event",
        "delete run_close",
        "delete run_trade",
    ]
    out = capsys.readouterr().out
    assert out.startswith("run-1: FAILED;")
    assert out.endswith(
        "\n  - trades: profitLoss sums to 157.00 but LEAN's totalProfitLoss is 150.00\n"
    )


def test_rows_that_did_not_all_arrive_are_deleted_and_not_marked(capsys):
    client = _Client(_record(), _lean())
    stored = client.insert

    def lossy(table, data, column_names=None):
        stored(table, data[:-1] if table == "run_close" else data, column_names)

    client.insert = lossy

    assert R.main(["--run", RUN], client=client) == 1

    assert client.writes[-4:] == [
        "delete run_order_event",
        "delete run_cash_event",
        "delete run_close",
        "delete run_trade",
    ]
    assert "run_result_load" not in client.stored
    assert (
        "stored rows: 14 numbered rows with highest seq 14 and 2 trades, but 15 and 2 were built"
        in (capsys.readouterr().out)
    )


def test_a_database_error_fails_its_run_and_the_next_run_goes_on(capsys):
    client = _Client(_record(), _lean())
    stored, calls = client.insert, []

    def refused_once(table, data, column_names=None):
        calls.append(table)
        if len(calls) == 2:
            raise RuntimeError("Code: 241. Memory limit exceeded\nstack")
        stored(table, data, column_names)

    client.insert = refused_once

    assert R.main(["--run", RUN, "--run", RUN], client=client) == 1

    # The first run: its rows deleted again, no marker. The second: loaded whole.
    assert client.writes[5:12] == [
        "insert run_order_event",
        "delete run_result_load",
        "delete run_order_event",
        "delete run_cash_event",
        "delete run_close",
        "delete run_trade",
        "delete run_result_load",
    ]
    assert client.writes[-1] == "insert run_result_load" and len(client.writes) == 21
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("run-1: FAILED;")
    assert (
        out[1]
        == "  - the database refused a statement (RuntimeError: Code: 241. Memory limit exceeded)"
    )
    assert out[2].startswith("run-1: pass;")


def test_a_current_run_is_skipped_and_its_record_is_not_read(capsys):
    client = _Client(_record(), _lean(), marker=(R.PROJECTOR_VERSION, CREATED, 15, 2))

    assert R.main(["--run", RUN], client=client) == 0

    assert client.writes == []
    assert not any("artifact_json" in sql for sql in client.queries)
    assert capsys.readouterr().out.startswith(
        "run-1: skipped, already loaded: 15 rows, 2 trades"
    )


@pytest.mark.parametrize(
    "marker",
    [
        (R.PROJECTOR_VERSION, CREATED - 60, 15, 2),
        (R.PROJECTOR_VERSION + 1, CREATED, 15, 2),
    ],
)
def test_a_stale_run_is_loaded_again(marker):
    client = _Client(_record(), _lean(), marker=marker)

    assert R.main(["--run", RUN], client=client) == 0
    assert (
        client.writes[0] == "delete run_result_load"
        and client.writes[-1] == "insert run_result_load"
    )


def test_reload_loads_a_current_run_again():
    client = _Client(_record(), _lean(), marker=(R.PROJECTOR_VERSION, CREATED, 15, 2))

    assert R.main(["--run", RUN, "--reload"], client=client) == 0
    assert len(client.writes) == 10


def test_the_plan_writes_nothing_and_reads_no_record(capsys):
    client = _Client(_record(), _lean(), tables=())

    assert R.main(["--run", RUN, "--plan"], client=client) == 0

    assert client.writes == []
    assert not any("artifact_json" in sql for sql in client.queries)
    assert capsys.readouterr().out == (
        "Tables not created yet (run_cash_event, run_close, run_order_event, run_result_load, run_trade):"
        " a load creates them.\n"
        "run-1: not loaded (no marker); 2024-01-02 to 2024-01-08, 4 orders\n"
    )


def test_the_plan_names_a_stale_run_and_a_run_with_no_record(capsys):
    stale = _Client(
        _record(), _lean(), marker=(R.PROJECTOR_VERSION, CREATED - 60, 15, 2)
    )
    R.main(["--run", RUN, "--plan"], client=stale)
    R.main(["--run", RUN, "--plan"], client=_Client())

    assert capsys.readouterr().out == (
        "run-1: stale (its record was stored again since the load); 2024-01-02 to 2024-01-08, 4 orders\n"
        "run-1: can't be loaded (it has no v3_sessions and no backtest_results); not in strategy_runs\n"
    )


def test_a_dry_run_builds_and_checks_but_writes_nothing(capsys):
    client = _Client(_record(), _lean(), tables=())

    assert R.main(["--run", RUN, "--dry-run"], client=client) == 0

    assert client.writes == []
    assert capsys.readouterr().out.startswith(
        "run-1: pass; run_order_event 8, run_cash_event 2,"
    )


def test_a_load_creates_the_missing_tables_first(capsys):
    client = _Client(_record(), _lean(), tables=())

    assert R.main(["--run", RUN], client=client) == 0

    assert client.writes[:5] == [
        "create run_order_event",
        "create run_cash_event",
        "create run_close",
        "create run_trade",
        "create run_result_load",
    ]
    assert client.writes[5] == "delete run_result_load" and len(client.writes) == 15
    assert capsys.readouterr().out.startswith(
        "Created run_cash_event, run_close, run_order_event, run_result_load, run_trade.\n"
    )


# ---------------------------------------------------------------------------------------------
# An order event with an unknown fill quantity, status or symbol is refused, never filled in.


def _without(field):
    """The record with one unknown: AAA's first fill (order 1) has no ``fill_quantity`` or no
    ``status``, or order 1 has no ``symbol``."""
    record = _record()
    order = record["orders"][0]
    del (order if field == "symbol" else order["events"][1])[field]
    return record


@pytest.mark.parametrize(
    ("field", "why"),
    [
        (
            "fill_quantity",
            "order 1's event at 2024-01-02T16:00:00 has no readable fill_quantity",
        ),
        ("status", "order 1's event at 2024-01-02T16:00:00 has no readable status"),
        ("symbol", "order 1 has no readable symbol"),
    ],
)
def test_an_order_event_with_an_unknown_is_refused_and_names_the_order(
    field, why, capsys
):
    with pytest.raises(ValueError) as refused:
        R.project(_without(field), _lean(), RUN)
    assert str(refused.value) == why

    client = _Client(_without(field), _lean())
    assert R.main(["--run", RUN], client=client) == 1
    assert client.writes == [] and client.stored == {}
    assert capsys.readouterr().out == (
        "run-1: FAILED, can't be loaded: its record can't be turned into rows "
        f"(ValueError: {why})\n"
    )


@pytest.mark.parametrize(
    ("field", "value", "why"),
    [
        (
            "fill_quantity",
            "sixty",
            "order 1's event at 2024-01-02T16:00:00 has no readable fill_quantity",
        ),
        (
            "fill_quantity",
            60.5,
            "order 1's event at 2024-01-02T16:00:00 has no readable fill_quantity",
        ),
        (
            "status",
            None,
            "order 1's event at 2024-01-02T16:00:00 has no readable status",
        ),
        ("symbol", None, "order 1 has no readable symbol"),
        ("symbol", "", "order 1 has no readable symbol"),
    ],
)
def test_an_unreadable_value_is_refused_as_a_missing_one_is(field, value, why):
    record = _record()
    order = record["orders"][0]
    (order if field == "symbol" else order["events"][1])[field] = value
    with pytest.raises(ValueError) as refused:
        R.project(record, _lean(), RUN)
    assert str(refused.value) == why


def test_an_order_with_no_id_is_named_by_its_place_in_the_record():
    record = _record()
    del record["orders"][1]["order_id"]
    del record["orders"][1]["symbol"]
    with pytest.raises(ValueError) as refused:
        R.project(record, _lean(), RUN)
    assert str(refused.value) == "order number 2 has no readable symbol"


def test_an_event_that_fills_nothing_still_stores_zero_shares():
    rows = R.project(_record(), _lean(), RUN)["run_order_event"]
    assert [(r["seq"], r["status"], r["fill_quantity"]) for r in rows[:3]] == [
        (1, "pending", 0),
        (2, "rejected", 0),
        (3, "pending", 0),
    ]
