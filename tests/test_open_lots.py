"""A run's open purchase lots are priced at the close in its final session record (#1494).

Synthetic records only. Every expected figure is worked by hand in the test's comment.
"""

from __future__ import annotations

import pytest

from sigmarail.features.open_lots import (
    NO_CLOSE,
    NO_SESSION_RECORDS,
    NO_SPLIT_RECORD,
    SPLIT_WHILE_HELD,
    price_open_lots,
)

UNKNOWN = {"last_close": None, "last_close_session": None, "on_last_session": None,
           "profit_loss": None, "return_pct": None, "is_win": None}


def _lot(symbol: str, day: str, price: float, quantity: float) -> dict:
    return {"symbol": symbol, "entry_time": f"{day}T21:00:00Z", "entry_price": price, "quantity": quantity}


def _position(close: float | None, close_session: str | None) -> dict:
    return {"quantity": 100, "average_price": 10.0, "close": close, "volume": 1000.0,
            "close_session": close_session, "value": 0.0}


def _record(positions: dict, *, actions: list | None = None, last: str = "2026-03-31") -> dict:
    """A run that recorded an early session and a last one; only the last one's closes count."""
    early = {"session": "2026-01-05", "positions": {symbol: _position(1.0, "2026-01-05") for symbol in positions}}
    return {"kind": "sigmarail.v3.sessions", "sessions": [early, {"session": last, "positions": positions}],
            "corporate_actions": [] if actions is None else actions}


def _split(symbol: str, session: str) -> dict:
    return {"session": session, "symbol": symbol, "type": "split", "split_factor": 0.5,
            "reference_price": 40.0, "quantity_after": 200, "cash_after": 0.0}


def test_a_lot_last_traded_long_before_the_end_takes_the_final_sessions_close() -> None:
    """100 AAA bought at $10 on 5 Jan and never traded again; the last session, 31 Mar, closed
    at $14.50. Gain (14.50 - 10) x 100 = $450.00, return 4.50 / 10 = 0.45, a win. The entry
    price and the early session's $1 close are not the price."""
    record = _record({"AAA": _position(14.5, "2026-03-31")})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [{
        "last_close": 14.5, "last_close_session": "2026-03-31", "on_last_session": True,
        "profit_loss": 450.0, "return_pct": 0.45, "is_win": True, "reason": None,
    }]


def test_a_lot_below_its_entry_is_a_loss() -> None:
    """40 AAA bought at $12.50; last close $11.00. (11 - 12.5) x 40 = -$60.00, -1.5 / 12.5 = -0.12."""
    record = _record({"AAA": _position(11.0, "2026-03-31")})
    priced = price_open_lots([_lot("AAA", "2026-02-02", 12.5, 40)], record)[0]
    assert (priced["profit_loss"], priced["return_pct"], priced["is_win"]) == (-60.0, -0.12, False)


def test_a_close_older_than_the_last_session_prices_the_lot_and_carries_its_date() -> None:
    """AAA had no bar after 12 Mar: the final record keeps that day's $13.00 close, which the
    run's equity uses. (13 - 10) x 100 = $300.00, 0.30; the date is served and it isn't the last session's."""
    record = _record({"AAA": _position(13.0, "2026-03-12")})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [{
        "last_close": 13.0, "last_close_session": "2026-03-12", "on_last_session": False,
        "profit_loss": 300.0, "return_pct": 0.3, "is_win": True, "reason": None,
    }]


@pytest.mark.parametrize(
    "positions",
    [
        {"AAA": _position(None, None)},  # the final record holds the symbol with no close
        {"ZZZ": _position(14.5, "2026-03-31")},  # the symbol isn't in the final record at all
        {},
    ],
)
def test_a_missing_close_is_unknown_never_zero_or_the_entry_price(positions: dict) -> None:
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], _record(positions)) == [{**UNKNOWN, "reason": NO_CLOSE}]


@pytest.mark.parametrize("record", [None, {}, {"kind": "sigmarail.v3.sessions", "sessions": [], "corporate_actions": []},
                                    {"orders": []}])
def test_a_run_with_no_session_record_prices_no_lot(record: dict | None) -> None:
    lots = [_lot("AAA", "2026-01-05", 10.0, 100), _lot("BBB", "2026-01-06", 20.0, 5)]
    assert price_open_lots(lots, record) == [{**UNKNOWN, "reason": NO_SESSION_RECORDS}] * 2


def test_a_split_while_the_lot_was_held_is_unknown_and_a_lot_bought_after_it_is_priced() -> None:
    """BBB split on 20 Jan. The lot of 3 bought at $748 on 5 Jan spans it: unknown. The lots bought
    on the split's own session and after it are on the new basis, at a last close of $20.00:
    10 at $19.00 -> (20 - 19) x 10 = $10.00, 1 / 19 = 0.0526; 4 at $25.00 -> (20 - 25) x 4 = -$20.00, -0.2."""
    record = _record({"BBB": _position(20.0, "2026-03-31")}, actions=[_split("BBB", "2026-01-20")])
    lots = [_lot("BBB", "2026-01-05", 748.0, 3), _lot("BBB", "2026-01-20", 19.0, 10), _lot("BBB", "2026-01-21", 25.0, 4)]
    spanning, on_the_day, after = price_open_lots(lots, record)
    assert spanning == {**UNKNOWN, "reason": SPLIT_WHILE_HELD}
    assert (on_the_day["last_close"], on_the_day["profit_loss"], on_the_day["return_pct"], on_the_day["reason"]) == (20.0, 10.0, 0.0526, None)
    assert (after["last_close"], after["profit_loss"], after["return_pct"], after["is_win"]) == (20.0, -20.0, -0.2, False)


def test_another_symbols_split_and_a_dividend_leave_a_lot_priced() -> None:
    """Only a split of the lot's own symbol changes its basis. (14.5 - 10) x 100 = $450.00."""
    actions = [_split("BBB", "2026-01-20"), {"session": "2026-02-10", "symbol": "AAA", "type": "dividend", "distribution": 0.5}]
    record = _record({"AAA": _position(14.5, "2026-03-31")}, actions=actions)
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record)[0]["profit_loss"] == 450.0


def test_a_split_after_an_older_close_still_makes_the_lot_unknown() -> None:
    """The close is from 12 Mar and the split from 20 Mar: the shares and the close are on different bases."""
    record = _record({"AAA": _position(13.0, "2026-03-12")}, actions=[_split("AAA", "2026-03-20")])
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [{**UNKNOWN, "reason": SPLIT_WHILE_HELD}]


def test_a_record_without_a_list_of_splits_prices_no_lot() -> None:
    """Whether a split happened isn't known, so a recorded close is still not a price for the lot."""
    record = _record({"AAA": _position(14.5, "2026-03-31")})
    del record["corporate_actions"]
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [{**UNKNOWN, "reason": NO_SPLIT_RECORD}]
