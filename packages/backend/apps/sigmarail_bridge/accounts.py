"""The stored brokerage accounts, as the Dashboard and the Accounts page read them (issue 1659).

Everything comes from the tables the account sync writes and from the stored daily prices; nothing
here calls the account provider. The reads use the base tables with ``FINAL``: the older views over
them turn a missing figure into 0, which this module never does. A figure that can't be worked out
from what is stored is ``None``.

Rules:

* Accounts: the ones the sync keeps up to date. A followed portfolio of someone else is left out.
  A paper account is marked, so the page keeps it out of real totals.
* Value per session: the daily values the brokerage itself reports. A value written at sync time
  is not a close and is left out. Only market sessions are kept.
* Deposits and withdrawals are taken out of a return; dividends, interest, fees and trades stay in
  it. An activity this module can't place makes that session's ``net_deposits`` ``None``, so the
  page reads that day's return as unknown: a kind it doesn't know, a transfer with no cash amount,
  an amount in another or no currency, or one whose sign contradicts its kind. ``_moved`` has the
  rule for each kind.
* Holdings: each account's newest snapshot only. A holding is valued at the stored close of the
  latest stored session, or at the brokerage's own price when no close is stored; ``price_source``
  and ``price_date`` say which and of when. An option, a holding in another or no stated currency,
  one with no price or one whose record can't be read has no value here.
* Cash: the brokerage's cash figure already contains cash-like funds, which are also holdings, so
  their value is taken out of it.
* Supported sessions: a stored daily value can be wrong for months, so each one is checked against
  the account's own records. The newest holdings and cash are walked back through every activity
  to the session, and the holdings are valued at that session's closes. The session is supported
  when the stored value is within 1% of that rebuilt value. It is not when a rebuilt holding is
  negative or has no price; a cash-like fund is valued at the price in its own records. The page
  works out no return across a session that is not supported. ``_supported`` has the rule.

The reads and the shaping import nothing from Django, so they run against any ClickHouse client.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from typing import Any

from sigmarail.broker_sync.normalize import EMPTY_SNAPSHOT_TICKER

#: Served when the person asking is not the owner of the workspace the accounts belong to.
OWNER_ONLY = "Only the owner of the workspace that these accounts belong to can see them."
#: Served when a read fails.
READ_FAILED = "Couldn't load the accounts. This doesn't mean there are none: the read failed. Try again."

#: ``price_source`` of a holding: SigmaRail's stored unadjusted close, or the brokerage's own price.
CLOSEUNADJ = "closeunadj"
BROKERAGE = "brokerage"
NEW_YORK = ZoneInfo("America/New_York")
BENCHMARK = "SPY"
MONEY = "USD"
#: Activity kinds whose money is part of the return.
IN_RETURN = ("BUY", "SELL", "DIVIDEND", "INTEREST", "REI", "FEE", "SERVICE FEE", "SPLIT", "STOCK SPLIT")
#: Activity kinds that move money into or out of the account.
FLOWS = (
    "CONTRIBUTION",
    "WITHDRAWAL",
    "TRANSFER",
    "DISTRIBUTION",
    "EXTERNAL_ASSET_TRANSFER_IN",
    "EXTERNAL_ASSET_TRANSFER_OUT",
)
#: Flows that only come in, and flows that only go out. A transfer may be either.
INWARD = ("CONTRIBUTION", "EXTERNAL_ASSET_TRANSFER_IN")
OUTWARD = ("WITHDRAWAL", "DISTRIBUTION", "EXTERNAL_ASSET_TRANSFER_OUT")
#: The two legs of one fund swapped for another inside the account: part of the return when no cash
#: moved and both legs are in the same account between the same two sessions. A leg alone is shares
#: that left or arrived, which would read as a loss or a gain.
SWAPS = ("EXCHANGE DELIVERED OUT", "EXCHANGE RECEIVED IN")
#: A kind the brokerage uses for several things, told apart by the description it gives.
ADJUSTMENT = "ADJUSTMENT"
ADJUSTMENT_DEPOSIT = "CHECK DEPOSIT"
ADJUSTMENT_IN_RETURN = "PAYMENT IN LIEU OF DIVIDEND"
#: Activity kinds that change how many shares are held, and the ones whose record has the price paid.
SHARES = ("BUY", "SELL", "REI", "SPLIT", "STOCK SPLIT", "TRANSFER", *SWAPS)
PRICED = ("BUY", "SELL", "REI")
#: How far a stored daily value may be from the rebuilt one, as a share of the rebuilt one.
TOLERANCE = 0.01
#: Fewer shares than this are what is left of rounding, not a holding.
DUST = 1e-3

#: The accounts the sync keeps up to date, without the followed portfolios of other people.
_KEPT = "sync_enabled = 1 AND tracked_portfolio_slug = '' AND execution_tier != 'simulated'"
_KEPT_IDS = f"SELECT id FROM broker_accounts FINAL WHERE {_KEPT}"

_ACCOUNTS = f"""
SELECT id, name, institution_name, is_paper = 1 OR execution_tier = 'broker_paper' AS paper,
       JSONExtract(balance, 'total', 'currency', 'Nullable(String)') AS money
FROM broker_accounts FINAL
WHERE {_KEPT}
ORDER BY name, id
"""
_VALUES = f"""
SELECT account_id, date, total_equity
FROM broker_equity_daily FINAL
WHERE account_id IN ({_KEPT_IDS}) AND source = 'balance_history'
ORDER BY account_id, date
"""
# A time of exactly midnight UTC is a date with no time; any other time is read in New York.
_ACTIVITIES = f"""
SELECT account_id, type, amount, description, currency,
       if(toStartOfDay(moment) = moment, toDate(moment), toDate(moment, 'America/New_York')) AS day,
       symbol, units, price
FROM
(
    SELECT account_id, type, amount, description, currency, symbol, units, price,
           coalesce(trade_date, settlement_date) AS moment
    FROM broker_activities FINAL
    WHERE account_id IN ({_KEPT_IDS})
)
"""
_POSITIONS = f"""
SELECT account_id, toUnixTimestamp(snapshot_at) AS synced, symbol, units, price, average_purchase_price,
       cash_equivalent, currency
FROM broker_positions FINAL
WHERE (account_id, snapshot_at) IN
(
    SELECT account_id, max(snapshot_at) FROM broker_positions
    WHERE account_id IN ({_KEPT_IDS}) GROUP BY account_id
)
"""
_BALANCES = f"""
SELECT account_id, toUnixTimestamp(snapshot_at) AS synced, currency, cash
FROM broker_balances FINAL
WHERE (account_id, snapshot_at) IN
(
    SELECT account_id, max(snapshot_at) FROM broker_balances
    WHERE account_id IN ({_KEPT_IDS}) GROUP BY account_id
)
"""
_BENCHMARK = """
SELECT date, close FROM daily_prices FINAL
WHERE ticker = {ticker:String} AND date >= {first:Date}
ORDER BY date
"""
_PRICES = """
SELECT ticker, date, close, closeunadj FROM daily_prices FINAL
WHERE ticker IN {tickers:Array(String)} AND date >= {first:Date}
"""


def accounts_client():
    """The ClickHouse client of every read here."""
    from .core_data import _clickhouse_client

    return _clickhouse_client(time_limit=20)


def may_read_accounts(tenant, user) -> bool:
    """Whether ``user`` owns the one workspace the stored accounts belong to.

    The stored rows carry no user or workspace, so they belong to the workspace named in
    ``SIGMARAIL_ACCOUNTS_TENANT_ID``. With that unset, nobody may read them.
    """
    from django.conf import settings

    from apps.multitenancy.constants import TenantUserRole
    from apps.multitenancy.models import TenantMembership

    owning = settings.SIGMARAIL_ACCOUNTS_TENANT_ID
    if not owning or str(tenant.pk) != owning:
        return False
    return TenantMembership.objects.filter(
        tenant=tenant, user=user, role=TenantUserRole.OWNER, is_accepted=True
    ).exists()


def stored_accounts(client) -> dict[str, Any]:
    """Every kept account with its value per session, cash and newest holdings.

    ``client`` is a ClickHouse client whose database has ``broker_accounts``, ``broker_equity_daily``,
    ``broker_activities``, ``broker_positions``, ``broker_balances`` and ``daily_prices``.
    """
    accounts = client.query(_ACCOUNTS).result_rows
    values = defaultdict(list)
    for account_id, day, value in client.query(_VALUES).result_rows:
        values[account_id].append((day, value))
    activities, records = defaultdict(list), defaultdict(list)
    for account_id, kind, amount, description, currency, day, symbol, units, price in client.query(
        _ACTIVITIES
    ).result_rows:
        if kind not in IN_RETURN:
            leg = kind if kind in SWAPS else None
            activities[account_id].append((_moved(kind, amount, description, currency), day, leg))
        records[account_id].append((day, kind, _traded(symbol), units or 0.0, amount or 0.0, price))
    positions, balances, synced, snapshot_day = defaultdict(list), defaultdict(list), {}, {}
    for account_id, at, *position in client.query(_POSITIONS).result_rows:
        positions[account_id].append(position)
        # The New York date of the snapshot the brokerage's prices came with.
        snapshot_day[account_id] = datetime.fromtimestamp(at, tz=NEW_YORK).date()
        synced[account_id] = max(at, synced.get(account_id, at))
    for account_id, at, *balance in client.query(_BALANCES).result_rows:
        balances[account_id].append(balance)
        synced[account_id] = max(at, synced.get(account_id, at))

    first = min((rows[0][0] for rows in values.values()), default=date(1970, 1, 1))
    benchmark = dict(client.query(_BENCHMARK, parameters={"ticker": BENCHMARK, "first": first}).result_rows)
    stored_sessions = sorted(benchmark)
    priced_on = stored_sessions[-1] if stored_sessions else None
    held = {_instrument(symbol)[0] for rows in positions.values() for symbol, *_ in rows} - {
        None,
        EMPTY_SNAPSHOT_TICKER,
    }
    # Every stock an account held on any of its sessions is priced on all of them.
    held |= {ticker for rows in records.values() for _, kind, ticker, *_ in rows if kind in SHARES and ticker}
    before = stored_sessions[-2] if len(stored_sessions) > 1 else None
    prices = {}
    if held and priced_on:
        asked = {"tickers": sorted(held), "first": min(first, before or priced_on) if values else before or priced_on}
        for ticker, day, close, closeunadj in client.query(_PRICES, parameters=asked).result_rows:
            prices[ticker, day] = (close, closeunadj)

    shaped = []
    for account_id, name, institution, paper, money in accounts:
        holdings = sorted(
            (
                _holding(position, prices, priced_on, before, snapshot_day[account_id])
                for position in positions[account_id]
                if _instrument(position[0])[0] != EMPTY_SNAPSHOT_TICKER
            ),
            key=lambda holding: holding["symbol"] or "",
        )
        cash = _cash(balances[account_id], holdings) if money == MONEY else None
        book = (records[account_id], positions[account_id], cash, prices)
        shaped.append(
            {
                "account_id": hashlib.sha256(account_id.encode()).hexdigest()[:16],
                "name": name,
                "institution_name": None if paper or not institution else institution,
                "paper": bool(paper),
                "snapshot_at": _moment(synced.get(account_id)),
                "sessions": (
                    _sessions(values[account_id], activities[account_id], benchmark, book) if money == MONEY else []
                ),
                "cash_outside_holdings": cash,
                "holdings": [{k: v for k, v in holding.items() if not k.startswith("_")} for holding in holdings],
            }
        )
    return {
        "snapshot_at": _moment(max(synced.values(), default=None)),
        "priced_on": priced_on.isoformat() if priced_on else None,
        "accounts": shaped,
    }


def _moment(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _code(currency) -> str | None:
    """A currency's code, from its name or from the brokerage's record of it."""
    if isinstance(currency, str):
        try:
            currency = json.loads(currency)
        except ValueError:
            return currency or None
    if isinstance(currency, dict):
        return currency.get("code") or None
    return currency if isinstance(currency, str) and currency else None


def _instrument(symbol: str) -> tuple[str | None, bool, str | None]:
    """A stored position's symbol, whether it is an option, and its own currency."""
    try:
        instrument = json.loads(symbol).get("symbol")
    except (ValueError, AttributeError):
        return None, False, None
    if not isinstance(instrument, dict):
        return None, False, None
    option = "option" in str(instrument.get("kind") or "").lower() or "option_symbol" in instrument
    ticker = instrument.get("symbol") or instrument.get("raw_symbol")
    # A symbol that is not text is a record this module can't read: the holding has no name and no value.
    return ticker if isinstance(ticker, str) else None, option, _code(instrument.get("currency"))


def _traded(symbol) -> str | None:
    """The symbol in an activity's record; ``None`` when it names none."""
    try:
        record = json.loads(symbol) if isinstance(symbol, str) else None
    except ValueError:
        return None
    while isinstance(record, dict):
        record = record.get("symbol") or record.get("raw_symbol")
    return record if isinstance(record, str) and record else None


def _moved(kind, amount, description, currency) -> float | None:
    """What an activity deposited (above 0) or withdrew (below 0); 0 when its money is part of the return.

    ``None`` when that can't be told, which makes its session's return unknown.
    """
    if kind in SWAPS:
        return 0.0 if amount == 0 else None
    words = (description or "").strip().upper()
    if kind == ADJUSTMENT:
        if ADJUSTMENT_IN_RETURN in words:
            return 0.0
        if words != ADJUSTMENT_DEPOSIT:
            return None
    elif kind not in FLOWS:
        return None
    # A flow with no cash amount moved shares, and one in another or no currency is not in dollars.
    if not amount or _code(currency) != MONEY:
        return None
    inward = kind in INWARD or kind == ADJUSTMENT
    if (inward and amount < 0) or (kind in OUTWARD and amount > 0):
        return None
    return amount


def _holding(position, prices, priced_on, before, snapshot_day) -> dict[str, Any]:
    symbol, units, broker_price, paid_each, cash_like, currency = position
    ticker, option, own_money = _instrument(symbol)
    money = _code(currency) or own_money
    close, closeunadj = prices.get((ticker, priced_on), (None, None))
    earlier = prices.get((ticker, before), (None, None))[0]
    # An option is not priced here. A stored close and a dollar total need a holding known to be in dollars.
    countable = ticker is not None and not option and money == MONEY
    if not countable:
        close = closeunadj = None
    # With no stored close, the brokerage's own price is used.
    price = closeunadj if closeunadj is not None else (broker_price if countable else None)
    countable = countable and units is not None
    value = units * price if countable and price is not None else None
    # Which price valued it, and of when. A holding with no value names neither.
    source = None if value is None else CLOSEUNADJ if closeunadj is not None else BROKERAGE
    priced = {CLOSEUNADJ: priced_on, BROKERAGE: snapshot_day}.get(source)
    return {
        "symbol": ticker,
        "value": value,
        "price_source": source,
        "price_date": priced.isoformat() if priced else None,
        "ret_1d": close / earlier - 1 if source == CLOSEUNADJ and close and earlier else None,
        "cost": units * paid_each if countable and paid_each is not None else None,
        # Not stored: the account does not say when a holding was bought or what it pays.
        "bought_on": None,
        "spy_close_at_buy": None,
        "yearly_dividends": None,
        "_inside_cash": (
            None
            if not cash_like
            else units * broker_price
            if None not in (units, broker_price) and money == MONEY
            else False
        ),
    }


def _cash(balances, holdings) -> float | None:
    """Cash outside every holding; ``None`` when a figure it needs is missing or in another currency."""
    dollars = [cash for currency, cash in balances if _code(currency) == MONEY]
    others = [cash for currency, cash in balances if _code(currency) != MONEY]
    if len(dollars) != 1 or dollars[0] is None or any(cash != 0 for cash in others):
        return None
    inside = [holding["_inside_cash"] for holding in holdings if holding["_inside_cash"] is not None]
    if any(value is False for value in inside):
        return None
    return dollars[0] - sum(inside)


def _supported(sessions, records, positions, cash, prices) -> list[bool]:
    """Whether each session's stored value agrees with the value rebuilt from the account's own records.

    ``sessions`` are ``(day, value)``, oldest first. The newest holdings and ``cash`` are walked back
    through ``records``: undoing an activity takes its money out of the cash and, for a kind in
    ``SHARES``, its shares out of the holding. A record that states no amount or no shares moved none.
    """
    held: dict[str, float] = defaultdict(float)
    own: dict[str, list] = defaultdict(list)
    funds = set()
    readable = cash is not None and all(day is not None for day, *_ in records)
    for symbol, units, broker_price, _, cash_like, currency in positions:
        ticker, option, own_money = _instrument(symbol)
        if ticker == EMPTY_SNAPSHOT_TICKER:
            continue
        if ticker is None or option or units is None or (_code(currency) or own_money) != MONEY:
            readable = False
            continue
        held[ticker] += units
        if cash_like:
            funds.add(ticker)
            if broker_price:
                own[ticker].append((date.max, broker_price))
    if not readable:
        return [False] * len(sessions)
    for day, kind, ticker, _, _, price in records:
        if kind in PRICED and ticker in funds and price:
            own[ticker].append((day, price))
    for marks in own.values():
        marks.sort()

    def own_price(ticker, day):
        # The fund's price in its newest record up to the session, or in its oldest record after it.
        marks = own.get(ticker)
        if not marks:
            return None
        return next((price for at, price in reversed(marks) if at <= day), marks[0][1])

    undone = sorted(records, key=lambda record: record[0], reverse=True)
    at, supported = 0, []
    for day, value in reversed(sessions):
        while at < len(undone) and undone[at][0] > day:
            _, kind, ticker, units, amount, _ = undone[at]
            at += 1
            cash -= amount
            if kind in SHARES and ticker:
                held[ticker] -= units
        rebuilt: float | None = cash
        for ticker, units in held.items():
            if abs(units) < DUST:
                continue
            price = prices.get((ticker, day), (None, None))[1] or own_price(ticker, day)
            if units < 0 or price is None:
                rebuilt = None
                break
            rebuilt += units * price
        supported.append(rebuilt is not None and value is not None and abs(value - rebuilt) <= TOLERANCE * abs(rebuilt))
    return supported[::-1]


def _sessions(values, activities, benchmark, book) -> list[dict[str, Any]]:
    """The account's value at each market session, with what was deposited minus withdrawn by then.

    ``book`` is the account's records, newest holdings, cash and the stored prices, as ``_supported`` takes them.
    """
    newest = max(benchmark, default=None)
    kept = [
        (day, value)
        for day, value in values
        if day in benchmark or ((newest is None or day > newest) and day.weekday() < 5)
    ]
    # Days before the account first held anything say nothing; an account that never did keeps its last day.
    start = next((index for index, (_, value) in enumerate(kept) if value != 0), len(kept) - 1)
    kept = kept[max(start, 0) :]
    supported = _supported(kept, *book)
    sessions = []
    for index, (day, value) in enumerate(kept):
        net: float | None = 0.0
        if index:
            earlier = kept[index - 1][0]
            legs = set()
            for amount, moved, leg in activities:
                if moved is not None and not earlier < moved <= day:
                    continue
                # An activity with no date could belong to any session.
                if moved is None or amount is None or net is None:
                    net = None
                else:
                    net += amount
                    legs.add(leg)
            # A swap's leg without the other is not a swap.
            if legs - {None} not in (set(), set(SWAPS)):
                net = None
        sessions.append(
            {
                "date": day.isoformat(),
                "total_equity": value,
                "net_deposits": net,
                "spy_close": benchmark.get(day),
                "supported": supported[index],
            }
        )
    return sessions
