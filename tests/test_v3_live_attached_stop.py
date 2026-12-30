"""Paper rests a broker stop only for a position whose entry attached one (#919).

In a backtest a resting stop exists only when an entry carried ``attach_stop``; a stop set
only by ``set_stop`` is a price the author's Risk rule checks at the decision (ADR 0015;
ADR 0028 rule 3). ``set_stop`` moves an attached stop. Paper matches it: ``LiveDesk.stop_price``
is the position's stop only when an entry of the position attached one, and ``None`` otherwise.
The broker is ``tests.v3_fake_broker``; ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import types
from datetime import date

from sigmarail_lab.v3.state import StateBook
from sigmarail_lab.v3.state_store import book_from_json, book_to_json
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_live_restart import _restarted


def _book(*entries, set_stop=None):
    """A book holding AAA from ``entries``, each ``(shares, attach_stop)``; then Risk's
    ``set_stop``, if given."""
    book = StateBook(cash=10_000.0)
    book.begin_session(date(2025, 6, 3))
    for shares, attach in entries:
        book.order_submitted("AAA", shares, attach_stop=attach, attach_stop_rule="exec.entry" if attach else None)
        book.fill("AAA", shares, 50.0)
    if set_stop is not None:
        book.set_stop("AAA", set_stop, rule="risk.trail")
    return book


def _desk_on(harness, book):  # noqa: F811
    """A restarted process on ``book``, its broker holding the book's shares and no stop."""
    held = book.positions["AAA"].quantity
    algorithm = _restarted(harness, held=held)
    algorithm.broker._close(31)  # no stop rests: what protection does is the desk's to say
    algorithm._runtime = types.SimpleNamespace(book=book, records=[])
    return algorithm


def test_a_stop_set_only_by_set_stop_rests_no_broker_stop(harness):  # noqa: F811
    algorithm = _desk_on(harness, _book((10, None), set_stop=45.0))

    assert algorithm._live_protection().desk.stop_price("AAA") is None
    algorithm._protection_pass()
    assert algorithm.broker.stops() == []


def test_an_attached_stop_rests_at_the_price_set_stop_last_moved_it_to(harness):  # noqa: F811
    algorithm = _desk_on(harness, _book((10, 44.0), set_stop=46.0))

    assert algorithm._live_protection().desk.stop_price("AAA") == 46.0
    algorithm._protection_pass()
    assert [(shares, price) for _, shares, price in algorithm.broker.stops()] == [(10, 46.0)]


def test_an_add_that_attaches_a_stop_protects_the_whole_position(harness):  # noqa: F811
    # As the backtest's _protect: the add's stop covers every share held.
    algorithm = _desk_on(harness, _book((6, None), (4, 44.0)))

    assert algorithm._live_protection().desk.stop_price("AAA") == 44.0
    algorithm._protection_pass()
    assert [(shares, price) for _, shares, price in algorithm.broker.stops()] == [(10, 44.0)]


def test_a_position_reopened_without_an_attached_stop_has_none():
    book = _book((10, 44.0))
    book.order_submitted("AAA", -10)
    book.fill("AAA", -10, 47.0)  # closed: the attached stop went with it
    book.order_submitted("AAA", 5)
    book.fill("AAA", 5, 48.0)
    book.set_stop("AAA", 45.0, rule="risk.trail")

    assert book.positions["AAA"].stop_attached is False


def test_the_stored_state_keeps_whether_the_stop_is_attached():
    attached = book_from_json(book_to_json(_book((10, 44.0), set_stop=46.0)))
    risk_only = book_from_json(book_to_json(_book((10, None), set_stop=45.0)))

    assert attached.positions["AAA"].stop_attached is True
    assert risk_only.positions["AAA"].stop_attached is False



# ----- when an at_close entry's stop is sent (ADR 0098 rule 4) ------------------------------------


def _moc_filled(harness, at, close_hour=16):  # noqa: F811
    """A desk whose last entry, a market-on-close order for 2025-06-03, has a fill reported."""
    from datetime import datetime

    hours = types.SimpleNamespace(
        GetNextMarketClose=lambda t, extended: datetime(t.year, t.month, t.day, close_hour, 0))
    algorithm = types.SimpleNamespace(
        _anchor="SPY", Securities={"SPY": types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))},
        _orders={31: {"symbol": "AAA", "quantity": 10, "attach_stop": 44.0, "order_type": "moc",
                      "submitted_for": "2025-06-03"}},
        _fills_since_decision=[types.SimpleNamespace(order_id=31)], _now=lambda: at)
    return harness._LeanDesk(algorithm)


def test_an_at_close_entrys_stop_is_due_once_its_fill_is_reported_after_the_close(harness):  # noqa: F811
    # 0098 rule 4: sent after D's close, once the fill is reported; it works from D+1 (0096 rule 5).
    from datetime import datetime

    assert _moc_filled(harness, datetime(2025, 6, 3, 16, 0)).stop_due("AAA") is True
    assert _moc_filled(harness, datetime(2025, 6, 3, 16, 1)).stop_due("AAA") is True
    # Paper simulates the close fill and may report it early: a stop sent then would work in D's last minutes.
    assert _moc_filled(harness, datetime(2025, 6, 3, 15, 59)).stop_due("AAA") is False
    # An early close: due from that close.
    assert _moc_filled(harness, datetime(2025, 6, 3, 13, 0), close_hour=13).stop_due("AAA") is True
