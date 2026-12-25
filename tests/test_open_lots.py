"""A run's open purchase lots are priced at the close in its final session record (#1494).

Synthetic records only. Every expected figure is worked by hand in the test's comment.
"""

from __future__ import annotations

import pytest

from sigmarail.features.open_lots import (
    NO_CLOSE,
    NO_ENTRY_PRICE,
    NO_SESSION_RECORDS,
    NO_SPLIT_RECORD,
    SHARES_NOT_MATCHED,
    SPLIT_WHILE_HELD,
    price_open_lots,
    part_share_at_split,
    recorded_splits,
)

UNKNOWN = {"last_close": None, "last_close_session": None, "on_last_session": None,
           "profit_loss": None, "return_pct": None, "is_win": None}


def _unknown(reason: str) -> dict:
    """A lot with no price: the reason is also why it has no gain."""
    return {**UNKNOWN, "reason": reason, "gain_reason": reason}


def _lot(symbol: str, day: str, price: float | None, quantity: float) -> dict:
    return {"symbol": symbol, "entry_time": f"{day}T21:00:00Z", "entry_price": price, "quantity": quantity}


def _position(close: float | None, close_session: str | None, quantity: object = 100) -> dict:
    return {"quantity": quantity, "average_price": 10.0, "close": close, "volume": 1000.0,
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
        "profit_loss": 450.0, "return_pct": 0.45, "is_win": True, "reason": None, "gain_reason": None,
    }]


def test_a_lot_below_its_entry_is_a_loss() -> None:
    """40 AAA bought at $12.50; last close $11.00. (11 - 12.5) x 40 = -$60.00, -1.5 / 12.5 = -0.12."""
    record = _record({"AAA": _position(11.0, "2026-03-31", 40)})
    priced = price_open_lots([_lot("AAA", "2026-02-02", 12.5, 40)], record)[0]
    assert (priced["profit_loss"], priced["return_pct"], priced["is_win"]) == (-60.0, -0.12, False)


def test_a_close_older_than_the_last_session_prices_the_lot_and_carries_its_date() -> None:
    """AAA had no bar after 12 Mar: the final record keeps that day's $13.00 close, which the
    run's equity uses. (13 - 10) x 100 = $300.00, 0.30; the date is served and it isn't the last session's."""
    record = _record({"AAA": _position(13.0, "2026-03-12")})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [{
        "last_close": 13.0, "last_close_session": "2026-03-12", "on_last_session": False,
        "profit_loss": 300.0, "return_pct": 0.3, "is_win": True, "reason": None, "gain_reason": None,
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
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], _record(positions)) == [_unknown(NO_CLOSE)]


@pytest.mark.parametrize("record", [None, {}, {"kind": "sigmarail.v3.sessions", "sessions": [], "corporate_actions": []},
                                    {"orders": []}])
def test_a_run_with_no_session_record_prices_no_lot(record: dict | None) -> None:
    lots = [_lot("AAA", "2026-01-05", 10.0, 100), _lot("BBB", "2026-01-06", 20.0, 5)]
    assert price_open_lots(lots, record) == [_unknown(NO_SESSION_RECORDS)] * 2


def test_a_lot_bought_on_a_splits_session_or_after_it_is_priced() -> None:
    """BBB split on 20 Jan, before the run bought any. Both lots are in the new shares and add up
    to the 14 the run held, at a last close of $20.00:
    10 at $19.00 -> (20 - 19) x 10 = $10.00, 1 / 19 = 0.0526; 4 at $25.00 -> (20 - 25) x 4 = -$20.00, -0.2."""
    record = _record({"BBB": _position(20.0, "2026-03-31", 14)}, actions=[_split("BBB", "2026-01-20")])
    on_the_day, after = price_open_lots([_lot("BBB", "2026-01-20", 19.0, 10), _lot("BBB", "2026-01-21", 25.0, 4)], record)
    assert (on_the_day["last_close"], on_the_day["profit_loss"], on_the_day["return_pct"], on_the_day["reason"]) == (20.0, 10.0, 0.0526, None)
    assert (after["last_close"], after["profit_loss"], after["return_pct"], after["is_win"]) == (20.0, -20.0, -0.2, False)


def test_a_lot_that_spans_a_split_keeps_the_split_reason_and_its_symbols_other_lots_dont_match() -> None:
    """BBB split 2-for-1 on 20 Jan. The 3 bought on 5 Jan became 6, so the run held 6 + 10 + 4 = 20
    while the lots hold 3 + 10 + 4 = 17. The first lot spans the split; the two bought after it
    are not priced either, because the symbol's shares don't match."""
    record = _record({"BBB": _position(20.0, "2026-03-31", 20)}, actions=[_split("BBB", "2026-01-20")])
    lots = [_lot("BBB", "2026-01-05", 748.0, 3), _lot("BBB", "2026-01-20", 19.0, 10), _lot("BBB", "2026-01-21", 25.0, 4)]
    assert price_open_lots(lots, record) == [_unknown(SPLIT_WHILE_HELD), _unknown(SHARES_NOT_MATCHED), _unknown(SHARES_NOT_MATCHED)]


def test_lots_that_dont_add_up_to_the_shares_the_run_held_are_unknown_and_another_symbol_is_priced() -> None:
    """100 BBB at $40, a 2-for-1 split, 100 at $21, 150 sold: the replay leaves one lot of 50
    bought after the split, and the run held 150. (25 - 21) x 50 = $200.00 is not its gain.
    AAA's one lot of 100 matches its 100: (14.5 - 10) x 100 = $450.00."""
    record = _record({"BBB": _position(25.0, "2026-03-31", 150), "AAA": _position(14.5, "2026-03-31", 100)},
                     actions=[_split("BBB", "2026-01-20")])
    bbb, aaa = price_open_lots([_lot("BBB", "2026-01-21", 21.0, 50), _lot("AAA", "2026-01-05", 10.0, 100)], record)
    assert bbb == _unknown(SHARES_NOT_MATCHED)
    assert (aaa["profit_loss"], aaa["reason"]) == (450.0, None)


def test_a_symbols_lots_are_added_together_before_they_are_compared() -> None:
    """Two lots of 60 and 40 are the 100 the run held, so both are priced at $14.50:
    (14.5 - 10) x 60 = $270.00 and (14.5 - 12) x 40 = $100.00. One of them alone would not match."""
    record = _record({"AAA": _position(14.5, "2026-03-31", 100)})
    lots = [_lot("AAA", "2026-01-05", 10.0, 60), _lot("AAA", "2026-01-06", 12.0, 40)]
    assert [p["profit_loss"] for p in price_open_lots(lots, record)] == [270.0, 100.0]
    assert price_open_lots(lots[:1], record) == [_unknown(SHARES_NOT_MATCHED)]


@pytest.mark.parametrize("quantity", [None, "100", True])
def test_a_recorded_quantity_that_is_no_number_cant_be_checked_so_the_lot_is_unknown(quantity: object) -> None:
    record = _record({"AAA": _position(14.5, "2026-03-31", quantity)})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [_unknown(SHARES_NOT_MATCHED)]
    del record["sessions"][-1]["positions"]["AAA"]["quantity"]
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [_unknown(SHARES_NOT_MATCHED)]


def test_a_missing_close_is_named_before_shares_that_dont_match() -> None:
    record = _record({"AAA": _position(None, None, 150)})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [_unknown(NO_CLOSE)]


@pytest.mark.parametrize("close", [0, 0.0, -3.5, float("nan"), float("inf")])
def test_a_close_that_is_no_price_above_zero_is_no_close(close: float) -> None:
    record = _record({"AAA": _position(close, "2026-03-31")})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [_unknown(NO_CLOSE)]


@pytest.mark.parametrize("entry_price", [0.0, None])
def test_a_lot_with_no_entry_price_keeps_its_close_and_has_no_gain_with_its_own_reason(entry_price: float | None) -> None:
    """The close is known, so the lot has no reason for a missing close; only the gain has one."""
    record = _record({"AAA": _position(14.5, "2026-03-31")})
    assert price_open_lots([_lot("AAA", "2026-01-05", entry_price, 100)], record) == [{
        "last_close": 14.5, "last_close_session": "2026-03-31", "on_last_session": True,
        "profit_loss": None, "return_pct": None, "is_win": None, "reason": None, "gain_reason": NO_ENTRY_PRICE,
    }]


def test_a_close_with_no_recorded_date_prices_the_lot_and_claims_no_session() -> None:
    """(14.5 - 10) x 100 = $450.00; which session the close is from isn't known."""
    record = _record({"AAA": _position(14.5, None)})
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [{
        "last_close": 14.5, "last_close_session": None, "on_last_session": None,
        "profit_loss": 450.0, "return_pct": 0.45, "is_win": True, "reason": None, "gain_reason": None,
    }]


def test_symbols_are_matched_whatever_their_case() -> None:
    """A lot of "aaa" is priced from the record's "AAA" and a record's "bbb" prices a lot of "BBB";
    a split recorded for "ccc" is a split of "CCC". (14.5 - 10) x 100 = $450.00; (20 - 16) x 5 = $20.00."""
    record = _record({"AAA": _position(14.5, "2026-03-31"), "bbb": _position(20.0, "2026-03-31", 5),
                      "CCC": _position(7.0, "2026-03-31", 10)}, actions=[_split("ccc", "2026-02-02")])
    aaa, bbb, ccc = price_open_lots(
        [_lot("aaa", "2026-01-05", 10.0, 100), _lot("BBB", "2026-01-05", 16.0, 5), _lot("CCC", "2026-01-05", 30.0, 5)], record)
    assert (aaa["profit_loss"], bbb["profit_loss"]) == (450.0, 20.0)
    assert ccc == _unknown(SPLIT_WHILE_HELD)


def test_another_symbols_split_and_a_dividend_leave_a_lot_priced() -> None:
    """Only a split of the lot's own symbol changes its basis. (14.5 - 10) x 100 = $450.00."""
    actions = [_split("BBB", "2026-01-20"), {"session": "2026-02-10", "symbol": "AAA", "type": "dividend", "distribution": 0.5}]
    record = _record({"AAA": _position(14.5, "2026-03-31")}, actions=actions)
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record)[0]["profit_loss"] == 450.0


def test_a_split_after_an_older_close_still_makes_the_lot_unknown() -> None:
    """The close is from 12 Mar and the split from 20 Mar: the shares and the close are on different bases."""
    record = _record({"AAA": _position(13.0, "2026-03-12")}, actions=[_split("AAA", "2026-03-20")])
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [_unknown(SPLIT_WHILE_HELD)]


def test_a_record_without_a_list_of_splits_prices_no_lot() -> None:
    """Whether a split happened isn't known, so a recorded close is still not a price for the lot."""
    record = _record({"AAA": _position(14.5, "2026-03-31")})
    del record["corporate_actions"]
    assert price_open_lots([_lot("AAA", "2026-01-05", 10.0, 100)], record) == [_unknown(NO_SPLIT_RECORD)]


def test_recorded_splits_are_read_by_symbol_oldest_first_with_the_factor_as_recorded() -> None:
    """#1499. A 2-for-1 is recorded as 0.5 and a 1-for-10 reverse split as 10. A dividend is no
    split; a split whose factor is missing, 0 or text has no known size."""
    actions = [
        {"session": "2026-02-10", "symbol": "bbb", "type": "split", "split_factor": 10},
        _split("BBB", "2026-01-20"),
        {"session": "2026-02-10", "symbol": "AAA", "type": "dividend", "distribution": 0.5},
        {"session": "2026-03-02", "symbol": "CCC", "type": "split"},
        {"session": "2026-03-03", "symbol": "CCC", "type": "split", "split_factor": 0},
        {"session": "2026-03-04", "symbol": "CCC", "type": "split", "split_factor": "0.5"},
    ]
    unsaid = {"quantity_after": None, "reference_price": None}
    assert recorded_splits(_record({}, actions=actions)) == {
        "BBB": [{"session": "2026-01-20", "split_factor": 0.5, "quantity_after": 200.0, "reference_price": 40.0},
                {"session": "2026-02-10", "split_factor": 10.0, **unsaid}],
        "CCC": [{"session": "2026-03-02", "split_factor": None, **unsaid}, {"session": "2026-03-03", "split_factor": None, **unsaid},
                {"session": "2026-03-04", "split_factor": None, **unsaid}],
    }


def test_recorded_splits_carry_the_shares_held_after_and_the_price_before() -> None:
    """#1499. LEAN holds whole shares after a split and pays the part share in cash, so the
    record's count is the holding. A count or price that is text, or a price of 0, isn't known."""
    actions = [
        {"session": "2026-01-20", "symbol": "FFF", "type": "split", "split_factor": 0.5, "reference_price": 31.5,
         "quantity_after": 10, "cash_after": 5000.0},
        {"session": "2026-02-10", "symbol": "FFF", "type": "split", "split_factor": 0.5, "reference_price": 0,
         "quantity_after": "20"},
        {"session": "2026-03-10", "symbol": "FFF", "type": "split", "split_factor": 0.5, "reference_price": "9",
         "quantity_after": 0},
    ]
    assert recorded_splits(_record({}, actions=actions))["FFF"] == [
        {"session": "2026-01-20", "split_factor": 0.5, "quantity_after": 10.0, "reference_price": 31.5},
        {"session": "2026-02-10", "split_factor": 0.5, "quantity_after": None, "reference_price": None},
        {"session": "2026-03-10", "split_factor": 0.5, "quantity_after": 0.0, "reference_price": None},
    ]


def test_the_part_share_a_split_leaves_is_what_the_fills_make_less_the_recorded_count() -> None:
    """#1499. 7 shares at a 3-for-2 are 10.5 and the run recorded 10: half a share. A count the
    fills make exactly, or but for float dust, leaves none. 100 shares at 0.33333333333333337
    are 299.99999999999994 and LEAN recorded 299: that is the part share, not a mismatch."""
    assert part_share_at_split(10.5, 10) == 0.5
    assert part_share_at_split(200.0, 200) == 0.0
    assert part_share_at_split(60.00000000000001, 60) == 0.0
    assert part_share_at_split(100 / 0.33333333333333337, 299) == 299.99999999999994 - 299
    assert part_share_at_split(0.5, 0) == 0.5


def test_a_recorded_count_the_fills_dont_make_is_no_part_share() -> None:
    """#1499. More held than the fills make, a whole share or more fewer, or no count."""
    assert part_share_at_split(200.0, 201) is None
    assert part_share_at_split(200.0, 199) is None
    assert part_share_at_split(10.5, 9) is None
    assert part_share_at_split(200.0, None) is None


def test_a_record_with_no_list_of_splits_has_no_recorded_splits() -> None:
    record = _record({})
    assert recorded_splits(record) == {}
    del record["corporate_actions"]
    assert recorded_splits(record) is None
    assert recorded_splits(None) is None


def test_a_lot_restated_for_a_split_lets_its_symbols_other_lots_match() -> None:
    """#1499. BBB split 2-for-1 on 20 Jan: the 3 bought on 5 Jan are 6 shares now, so the lots are
    6 + 10 + 4 = 20, the 20 the run held. The first lot still spans the split; the two bought
    after it are priced at $20.00: (20 - 19) x 10 = $10.00, (20 - 25) x 4 = -$20.00."""
    record = _record({"BBB": _position(20.0, "2026-03-31", 20)}, actions=[_split("BBB", "2026-01-20")])
    lots = [{**_lot("BBB", "2026-01-05", 748.0, 3), "shares": 6.0}, _lot("BBB", "2026-01-20", 19.0, 10),
            _lot("BBB", "2026-01-21", 25.0, 4)]
    spanning, on_the_day, after = price_open_lots(lots, record)
    assert spanning == _unknown(SPLIT_WHILE_HELD)
    assert (on_the_day["profit_loss"], after["profit_loss"]) == (10.0, -20.0)


def test_a_lot_whose_shares_now_arent_known_leaves_its_symbols_lots_unmatched() -> None:
    """The split's size wasn't recorded, so what the first lot is now isn't known and the symbol's
    shares can't be added up, whatever the run held."""
    record = _record({"BBB": _position(20.0, "2026-03-31", 16)}, actions=[_split("BBB", "2026-01-20")])
    lots = [{**_lot("BBB", "2026-01-05", 748.0, 3), "shares": None}, _lot("BBB", "2026-01-21", 19.0, 10)]
    assert price_open_lots(lots, record) == [_unknown(SPLIT_WHILE_HELD), _unknown(SHARES_NOT_MATCHED)]
