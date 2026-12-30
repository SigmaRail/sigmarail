"""``stored_accounts``: the stored brokerage accounts as the Dashboard reads them (issue 1659).

The reads run on a ClickHouse server this file starts, on tables filled with made-up accounts
(skipped where the binary isn't installed; CI installs it). Who may read is in test_accounts_access.py.
"""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from contextlib import closing
from datetime import date, datetime, timezone

import clickhouse_connect
import pytest
from sigmarail.broker_sync.normalize import EMPTY_SNAPSHOT_TICKER

from apps.sigmarail_bridge.accounts import stored_accounts

#: These tests read ClickHouse only. The mark is for the price fixtures that run before every backend test and
#: write the Django database.
pytestmark = pytest.mark.django_db

SERVER_CONFIG = """<clickhouse>
  <logger><level>warning</level><console>1</console></logger>
  <listen_host>127.0.0.1</listen_host><http_port>{port}</http_port>
  <path>{folder}/data/</path><tmp_path>{folder}/tmp/</tmp_path>
  <mark_cache_size>5368709120</mark_cache_size>
  <user_directories><users_xml><path>{folder}/users.xml</path></users_xml></user_directories>
</clickhouse>"""
SERVER_USERS = """<clickhouse>
  <profiles><default/></profiles><quotas><default/></quotas>
  <users>
    <default><password/><networks><ip>127.0.0.1</ip></networks><profile>default</profile><quota>default</quota></default>
  </users>
</clickhouse>"""
#: The columns the account sync writes that the reader uses, typed as the stored tables type them.
TABLES = {
    "broker_accounts": """(id String, name String, number String, institution_name LowCardinality(String),
        is_paper UInt8, balance String, payload String, execution_tier LowCardinality(String),
        tracked_portfolio_slug LowCardinality(String), sync_enabled UInt8, updated_at DateTime64(3, 'UTC'))
        ENGINE = ReplacingMergeTree(updated_at) ORDER BY (id)""",
    "broker_equity_daily": """(account_id String, date Date, total_equity Float64, source LowCardinality(String),
        updated_at DateTime64(3, 'UTC')) ENGINE = ReplacingMergeTree(updated_at) ORDER BY (account_id, date)""",
    "broker_activities": """(account_id String, id String, type LowCardinality(String),
        trade_date Nullable(DateTime64(3, 'UTC')), settlement_date Nullable(DateTime64(3, 'UTC')),
        amount Nullable(Float64), description String, currency Nullable(String), symbol Nullable(String),
        units Nullable(Float64), price Nullable(Float64), updated_at DateTime64(3, 'UTC'))
        ENGINE = ReplacingMergeTree(updated_at) ORDER BY (account_id, id, coalesce(trade_date, updated_at))""",
    "broker_positions": """(account_id String, snapshot_at DateTime64(3, 'UTC'), symbol String,
        units Nullable(Float64), price Nullable(Float64), average_purchase_price Nullable(Float64),
        cash_equivalent UInt8, currency Nullable(String), updated_at DateTime64(3, 'UTC'))
        ENGINE = ReplacingMergeTree(updated_at) ORDER BY (account_id, snapshot_at, cityHash64(symbol))""",
    "broker_balances": """(account_id String, snapshot_at DateTime64(3, 'UTC'), currency String,
        cash Nullable(Float64), updated_at DateTime64(3, 'UTC'))
        ENGINE = ReplacingMergeTree(updated_at) ORDER BY (account_id, snapshot_at, cityHash64(currency))""",
    "daily_prices": """(ticker String, date Date, close Nullable(Float64), closeunadj Nullable(Float64),
        lastupdated DateTime DEFAULT now()) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date)""",
}

FRI, SAT, SUN = date(2026, 2, 27), date(2026, 2, 28), date(2026, 3, 1)
MON, TUE, WED, THU = date(2026, 3, 2), date(2026, 3, 3), date(2026, 3, 4), date(2026, 3, 5)
NEXT_FRI, NEXT_SAT = date(2026, 3, 6), date(2026, 3, 7)
#: The sync that wrote the newest holdings and cash, and one before it.
SYNCED = datetime(2026, 3, 6, 19, 45, 2, tzinfo=timezone.utc)
BEFORE = datetime(2026, 3, 5, 20, 0, 0, tzinfo=timezone.utc)


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    if shutil.which("clickhouse") is None:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("CI must have the clickhouse binary")
        pytest.skip("needs the clickhouse binary")
    folder = tmp_path_factory.mktemp("clickhouse")
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    (folder / "config.xml").write_text(SERVER_CONFIG.format(port=port, folder=folder))
    (folder / "users.xml").write_text(SERVER_USERS)
    with (folder / "server.log").open("w") as log:
        process = subprocess.Popen(  # noqa: S603
            [shutil.which("clickhouse"), "server", f"--config-file={folder}/config.xml"],
            cwd=folder,
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                try:
                    clickhouse_connect.get_client(host="127.0.0.1", port=port, username="default").close()
                    break
                except Exception:
                    if process.poll() is not None or time.monotonic() > deadline:
                        pytest.fail("ClickHouse didn't start: " + (folder / "server.log").read_text()[-2000:])
                    time.sleep(0.2)
            yield port
        finally:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=30)


class Store:
    def __init__(self, client):
        self.client = client

    def add(self, table, *rows):
        columns = list(dict.fromkeys(name for row in rows for name in row))
        self.client.insert(table, [[row.get(name) for name in columns] for row in rows], column_names=columns)

    def account(self, account_id, name, *, money="USD", written=SYNCED, **values):
        balance = {"total": {"amount": 1.0, "currency": money}} if money else {}
        row = {
            "id": account_id,
            "name": name,
            "number": f"NUMBER-{account_id}",
            "institution_name": "",
            "is_paper": 0,
            "balance": json.dumps(balance),
            "payload": json.dumps({"raw": f"RAW-{account_id}"}),
            "execution_tier": "production",
            "tracked_portfolio_slug": "",
            "sync_enabled": 1,
            "updated_at": written,
        }
        self.add("broker_accounts", {**row, **values})

    def values(self, account_id, by_day, *, source="balance_history", written=SYNCED):
        self.add(
            "broker_equity_daily",
            *(
                {"account_id": account_id, "date": day, "total_equity": value, "source": source, "updated_at": written}
                for day, value in by_day.items()
            ),
        )

    def activity(
        self, account_id, kind, amount, at, *, settled=None, words="", money="USD", symbol=None, units=None, price=None
    ):
        self.add(
            "broker_activities",
            {
                "account_id": account_id,
                "id": f"{account_id}-{kind}-{at or settled}",
                "type": kind,
                "trade_date": at,
                "settlement_date": settled,
                "amount": amount,
                "description": words,
                "currency": json.dumps({"code": money}) if money else None,
                "symbol": json.dumps({"symbol": symbol, "raw_symbol": symbol}) if symbol else None,
                "units": units,
                "price": price,
                "updated_at": SYNCED,
            },
        )

    def position(
        self, account_id, symbol, units, price, *, paid=None, at=SYNCED, cash_like=0, money="USD", **instrument
    ):
        self.add(
            "broker_positions",
            {
                "account_id": account_id,
                "snapshot_at": at,
                "symbol": json.dumps({"symbol": {"symbol": symbol, "kind": "etf", **instrument}}),
                "units": units,
                "price": price,
                "average_purchase_price": paid,
                "cash_equivalent": cash_like,
                "currency": json.dumps({"code": money}) if money else None,
                "updated_at": at,
            },
        )

    def cash(self, account_id, cash, *, at=SYNCED, money="USD"):
        self.add(
            "broker_balances",
            {
                "account_id": account_id,
                "snapshot_at": at,
                "currency": json.dumps({"code": money}),
                "cash": cash,
                "updated_at": at,
            },
        )

    def prices(self, ticker, by_day):
        self.add(
            "daily_prices",
            *(
                {"ticker": ticker, "date": day, "close": close, "closeunadj": closeunadj}
                for day, (close, closeunadj) in by_day.items()
            ),
        )


@pytest.fixture
def store(server):
    with closing(clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default")) as admin:
        admin.command("DROP DATABASE IF EXISTS accounts SYNC")
        admin.command("CREATE DATABASE accounts")
    client = clickhouse_connect.get_client(host="127.0.0.1", port=server, username="default", database="accounts")
    for table, columns in TABLES.items():
        client.command(f"CREATE TABLE {table} {columns}")
    with closing(client):
        found = Store(client)
        # SPY has a close on every weekday from FRI to THU, and none after.
        found.prices(
            "SPY",
            {FRI: (99.0, 99.0), MON: (100.0, 100.0), TUE: (102.0, 102.0), WED: (101.0, 101.0), THU: (104.0, 104.0)},
        )
        yield found


def read(store):
    return stored_accounts(store.client)


def one(store):
    (account,) = read(store)["accounts"]
    return account


def session(day, value, net_deposits, spy_close, supported=False):
    return {
        "date": day.isoformat(),
        "total_equity": value,
        "net_deposits": net_deposits,
        "spy_close": spy_close,
        "supported": supported,
    }


def supported(store):
    return [point["supported"] for point in one(store)["sessions"]]


def holding(symbol, value, ret_1d, cost, *, price_source=None, price_date=None):
    """A served holding. One with a value and no ``price_source`` named was valued at THU's stored close."""
    if value is not None and price_source is None:
        price_source, price_date = "closeunadj", THU.isoformat()
    return {
        "symbol": symbol,
        "value": value,
        "price_source": price_source,
        "price_date": price_date,
        "ret_1d": ret_1d,
        "cost": cost,
    }


# --- which accounts, and what is never returned -----------------------------------------------------------


def test_no_stored_account_is_an_empty_list_with_the_latest_priced_session(store):
    assert read(store) == {"snapshot_at": None, "priced_on": "2026-03-05", "accounts": []}


def test_only_accounts_the_sync_keeps_are_returned_and_never_a_number_or_raw_record(store):
    store.account("acct-b", "Brook Savings", institution_name="Northfield Brokerage")
    store.account("acct-a", "Old Name", written=BEFORE)
    store.account("acct-a", "Alder Growth")
    store.account("acct-p", "Practice", is_paper=1, institution_name="Northfield Brokerage")
    store.account("acct-q", "Practice Two", execution_tier="broker_paper")
    store.account(
        "followed", "Someone Else", tracked_portfolio_slug="someone", sync_enabled=0, execution_tier="simulated"
    )
    store.account("followed-2", "Someone Synced", tracked_portfolio_slug="someone")
    store.account("off", "Switched Off", sync_enabled=0)

    answer = read(store)

    assert [(a["name"], a["institution_name"], a["paper"]) for a in answer["accounts"]] == [
        ("Alder Growth", None, False),
        ("Brook Savings", "Northfield Brokerage", False),
        ("Practice", None, True),
        ("Practice Two", None, True),
    ]
    assert answer["accounts"][0] == {
        "account_id": hashlib.sha256(b"acct-a").hexdigest()[:16],
        "name": "Alder Growth",
        "institution_name": None,
        "paper": False,
        "snapshot_at": None,
        "sessions": [],
        "cash_outside_holdings": None,
        "holdings": [],
    }
    served = json.dumps(answer)
    assert "NUMBER-" not in served and "RAW-" not in served and "acct-" not in served


# --- value per session, deposits and withdrawals ----------------------------------------------------------


def test_sessions_keep_the_brokerage_closes_of_market_days_and_take_deposits_out(store):
    store.account("acct-a", "Alder Growth")
    store.values("acct-a", {TUE: 1.0}, written=BEFORE)
    # FRI is before the account held anything; SAT and SUN are no sessions; NEXT_FRI's is a value at sync time.
    store.values("acct-a", {FRI: 0.0, SAT: 0.0, SUN: 990.0, MON: 1000.0, TUE: 1600.0, WED: 1616.0, THU: 1500.0})
    store.values("acct-a", {NEXT_FRI: 1550.0}, source="snapshot")
    store.activity("acct-a", "CONTRIBUTION", 1000.0, utc(2026, 3, 2))
    store.activity("acct-a", "CONTRIBUTION", 500.0, utc(2026, 3, 3))
    store.activity("acct-a", "DIVIDEND", 16.0, utc(2026, 3, 4, 15, 0))
    # 02:30 UTC on Thursday is 21:30 on Wednesday in New York.
    store.activity("acct-a", "WITHDRAWAL", -100.0, utc(2026, 3, 5, 2, 30))
    store.activity("acct-a", "FEE", -2.0, utc(2026, 3, 5, 15, 0))

    assert one(store)["sessions"] == [
        session(MON, 1000.0, 0.0, 100.0),
        session(TUE, 1600.0, 500.0, 102.0),
        session(WED, 1616.0, -100.0, 101.0),
        session(THU, 1500.0, 0.0, 104.0),
    ]


def test_a_flow_on_a_day_with_no_value_counts_at_the_next_session_and_later_weekdays_have_no_spy(store):
    store.account("acct-d", "Dune Income")
    store.values("acct-d", {MON: 100.0, TUE: 110.0, THU: 130.0, NEXT_FRI: 140.0, NEXT_SAT: 150.0})
    store.activity("acct-d", "CONTRIBUTION", 7.0, utc(2026, 3, 4))
    store.activity("acct-d", "TRANSFER", 2.0, utc(2026, 3, 4))
    store.activity("acct-d", "DISTRIBUTION", -3.0, None, settled=utc(2026, 3, 6))

    assert one(store)["sessions"] == [
        session(MON, 100.0, 0.0, 100.0),
        session(TUE, 110.0, 0.0, 102.0),
        session(THU, 130.0, 9.0, 104.0),
        session(NEXT_FRI, 140.0, -3.0, None),
    ]


@pytest.mark.parametrize(
    ("kind", "amount"),
    [("JNLC", 5.0), ("ADJUSTMENT", 5.0), ("", 5.0), ("TRANSFER", 0.0), ("TRANSFER", None)],
    ids=["unknown kind", "another unknown kind", "no kind", "transfer of shares", "transfer with no amount"],
)
def test_an_activity_that_cannot_be_read_makes_only_its_session_unknown(store, kind, amount):
    store.account("acct-d", "Dune Income")
    store.values("acct-d", {MON: 100.0, TUE: 110.0, WED: 120.0})
    store.activity("acct-d", kind, amount, utc(2026, 3, 3))
    store.activity("acct-d", "CONTRIBUTION", 4.0, utc(2026, 3, 3, 15, 0))

    assert one(store)["sessions"] == [
        session(MON, 100.0, 0.0, 100.0),
        session(TUE, 110.0, None, 102.0),
        session(WED, 120.0, 0.0, 101.0),
    ]


def tuesday(store, kind, amount, **stored):
    """Tuesday's net deposits for an account with that activity and a deposit of 4 on the same day."""
    store.account("acct-d", "Dune Income")
    store.values("acct-d", {MON: 100.0, TUE: 110.0, WED: 120.0})
    store.activity("acct-d", kind, amount, utc(2026, 3, 3), **stored)
    store.activity("acct-d", "CONTRIBUTION", 4.0, utc(2026, 3, 3, 15, 0))
    return [point["net_deposits"] for point in one(store)["sessions"]]


OUT, IN = "EXCHANGE DELIVERED OUT", "EXCHANGE RECEIVED IN"


@pytest.mark.parametrize(
    ("legs", "nets"),
    [
        # Both legs between the same two sessions, with no cash moved.
        ([(OUT, 0.0, 3), (IN, 0.0, 3)], [0.0, 4.0, 0.0]),
        # A leg alone is shares that left or arrived.
        ([(OUT, 0.0, 3)], [0.0, None, 0.0]),
        ([(IN, 0.0, 3)], [0.0, None, 0.0]),
        # The legs on either side of a session are two lone legs.
        ([(OUT, 0.0, 3), (IN, 0.0, 4)], [0.0, None, None]),
        # Cash moved, or the amount is not stated.
        ([(OUT, -25.0, 3), (IN, 0.0, 3)], [0.0, None, 0.0]),
        ([(OUT, 0.0, 3), (IN, 25.0, 3)], [0.0, None, 0.0]),
        ([(OUT, 0.0, 3), (IN, None, 3)], [0.0, None, 0.0]),
    ],
    ids=["both legs", "delivered alone", "received alone", "different sessions", "cash out", "cash in", "no amount"],
)
def test_one_fund_swapped_for_another_is_part_of_the_return_only_with_both_legs_and_no_cash(store, legs, nets):
    store.account("acct-d", "Dune Income")
    store.values("acct-d", {MON: 100.0, TUE: 110.0, WED: 120.0})
    for kind, amount, day in legs:
        store.activity("acct-d", kind, amount, utc(2026, 3, day))
    store.activity("acct-d", "CONTRIBUTION", 4.0, utc(2026, 3, 3, 15, 0))

    assert [point["net_deposits"] for point in one(store)["sessions"]] == nets


def test_the_legs_of_a_swap_in_different_accounts_are_two_lone_legs(store):
    for account_id, name, kind in (("acct-a", "Alder Growth", OUT), ("acct-b", "Brook Income", IN)):
        store.account(account_id, name)
        store.values(account_id, {MON: 100.0, TUE: 110.0, WED: 120.0})
        store.activity(account_id, kind, 0.0, utc(2026, 3, 3))

    assert [[point["net_deposits"] for point in account["sessions"]] for account in read(store)["accounts"]] == [
        [0.0, None, 0.0],
        [0.0, None, 0.0],
    ]


@pytest.mark.parametrize(
    ("kind", "words", "net"),
    [
        ("ADJUSTMENT", "  check Deposit ", 9.0),
        ("ADJUSTMENT", "PAYMENT IN LIEU OF DIVIDEND ON 10 SHS", 4.0),
        ("ADJUSTMENT", "CHECK DEPOSIT RETURNED", None),
        ("ADJUSTMENT", "", None),
        ("JNLC", "CHECK DEPOSIT", None),
        ("JNLC", "PAYMENT IN LIEU OF DIVIDEND", None),
    ],
)
def test_an_adjustment_is_read_by_its_description(store, kind, words, net):
    assert tuesday(store, kind, 5.0, words=words) == [0.0, net, 0.0]


@pytest.mark.parametrize(
    ("kind", "amount", "net"),
    [
        ("WITHDRAWAL", 5.0, None),
        ("DISTRIBUTION", 5.0, None),
        ("CONTRIBUTION", -5.0, None),
        ("WITHDRAWAL", -5.0, -1.0),
        ("DISTRIBUTION", -5.0, -1.0),
        ("TRANSFER", 5.0, 9.0),
        ("TRANSFER", -5.0, -1.0),
    ],
)
def test_a_flow_whose_sign_contradicts_its_kind_makes_its_session_unknown(store, kind, amount, net):
    assert tuesday(store, kind, amount) == [0.0, net, 0.0]


def test_a_check_deposit_that_takes_money_out_makes_its_session_unknown(store):
    assert tuesday(store, "ADJUSTMENT", -5.0, words="CHECK DEPOSIT") == [0.0, None, 0.0]


@pytest.mark.parametrize("money", ["CAD", None])
def test_a_flow_in_another_or_no_currency_makes_its_session_unknown(store, money):
    assert tuesday(store, "CONTRIBUTION", 5.0, money=money) == [0.0, None, 0.0]


def test_a_holding_whose_symbol_is_not_text_reads_unknown_and_the_rest_are_read(store):
    store.prices("AAA", {WED: (40.0, 40.0), THU: (50.0, 50.0)})
    store.account("acct-a", "Alder Growth")
    store.position("acct-a", "AAA", 10.0, 51.0, paid=40.0)
    store.position("acct-a", {"symbol": "AAA", "exchange": "X"}, 3.0, 7.0, paid=6.0)

    assert one(store)["holdings"] == [holding(None, None, None, None), holding("AAA", 500.0, 0.25, 400.0)]


def test_a_holding_with_no_stated_currency_is_not_valued_in_dollars(store):
    store.prices("AAA", {WED: (40.0, 40.0), THU: (50.0, 50.0)})
    store.account("acct-a", "Alder Growth")
    store.position("acct-a", "AAA", 10.0, 51.0, paid=40.0, money=None)

    assert one(store)["holdings"] == [holding("AAA", None, None, None)]


def test_an_activity_with_no_date_makes_every_later_session_unknown(store):
    store.account("acct-d", "Dune Income")
    store.values("acct-d", {MON: 100.0, TUE: 110.0, WED: 120.0})
    store.activity("acct-d", "CONTRIBUTION", 4.0, None)

    assert [point["net_deposits"] for point in one(store)["sessions"]] == [0.0, None, None]


def test_an_account_that_never_held_anything_keeps_its_last_session_at_zero(store):
    store.account("acct-b", "Brook Savings")
    store.values("acct-b", {MON: 0.0, TUE: 0.0, WED: 0.0})
    store.position("acct-b", EMPTY_SNAPSHOT_TICKER, 0.0, 0.0)
    store.cash("acct-b", 0.0)

    account = one(store)

    # The stored value and the value rebuilt from its records are both zero.
    assert account["sessions"] == [session(WED, 0.0, 0.0, 101.0, supported=True)]
    assert account["holdings"] == []
    assert account["cash_outside_holdings"] == 0.0
    assert account["snapshot_at"] == "2026-03-06T19:45:02Z"


def test_an_account_in_another_currency_has_no_sessions_and_no_cash(store):
    store.account("acct-e", "Elm Abroad", money="CAD")
    store.account("acct-f", "Fir Unstated", money=None)
    for account_id in ("acct-e", "acct-f"):
        store.values(account_id, {MON: 100.0, TUE: 110.0})
        store.cash(account_id, 40.0)

    assert [(a["name"], a["sessions"], a["cash_outside_holdings"]) for a in read(store)["accounts"]] == [
        ("Elm Abroad", [], None),
        ("Fir Unstated", [], None),
    ]


# --- sessions the account's own records support ----------------------------------------------------------------


def book(store):
    """An account with 100 in cash and 10 AAA, which bought 2 of them for 104 on Wednesday.

    Rebuilt: Thursday 100 + 10 x 53 = 630 and Wednesday 100 + 10 x 52 = 620; before the purchase the cash was
    204 and the shares 8, so Tuesday is 204 + 8 x 51 = 612 and Monday 204 + 8 x 50 = 604.
    """
    store.account("acct-s", "Sorrel Growth")
    store.prices("AAA", {MON: (50.0, 50.0), TUE: (51.0, 51.0), WED: (52.0, 52.0), THU: (53.0, 53.0)})
    store.position("acct-s", "AAA", 10.0, 53.0)
    store.cash("acct-s", 100.0)
    store.activity("acct-s", "BUY", -104.0, utc(2026, 3, 4, 15, 0), symbol="AAA", units=2.0, price=52.0)


def test_a_value_that_is_off_for_a_stretch_and_then_right_again_is_unsupported_only_in_the_stretch(store):
    book(store)
    # Tuesday and Wednesday are stored 300 too high.
    store.values("acct-s", {MON: 604.0, TUE: 912.0, WED: 920.0, THU: 630.0})

    assert one(store)["sessions"] == [
        session(MON, 604.0, 0.0, 100.0, supported=True),
        session(TUE, 912.0, 0.0, 102.0),
        session(WED, 920.0, 0.0, 101.0),
        session(THU, 630.0, 0.0, 104.0, supported=True),
    ]


def test_a_latest_value_the_records_do_not_support_is_unsupported_after_supported_ones(store):
    book(store)
    store.values("acct-s", {MON: 604.0, TUE: 612.0, WED: 620.0, THU: 900.0})

    assert supported(store) == [True, True, True, False]


@pytest.mark.parametrize(
    ("stored", "agrees"),
    [(636.0, True), (624.0, True), (637.0, False), (623.0, False)],
    ids=["0.95% above", "0.95% below", "1.11% above", "1.11% below"],
)
def test_a_value_within_one_percent_of_the_rebuilt_630_is_supported(store, stored, agrees):
    book(store)
    store.values("acct-s", {THU: stored})

    assert supported(store) == [agrees]


def test_a_session_on_which_a_holding_has_no_stored_close_is_unsupported(store):
    book(store)
    # 5 BBB with a close on Thursday only. At 20 each Wednesday would be 720: nothing says it was 20 then.
    store.prices("BBB", {THU: (20.0, 20.0)})
    store.position("acct-s", "BBB", 5.0, 20.0)
    store.values("acct-s", {WED: 720.0, THU: 730.0})

    assert supported(store) == [False, True]


@pytest.mark.parametrize(("cash_like", "agrees"), [(1, True), (0, False)], ids=["cash-like fund", "another fund"])
def test_a_cash_like_fund_with_no_stored_close_is_priced_from_its_own_records(store, cash_like, agrees):
    # 20 units at 10 each, 5 of them bought for 50 on Wednesday: 300 on every session, 150 in cash before.
    store.account("acct-s", "Sorrel Growth")
    store.position("acct-s", "MMF", 20.0, 10.0, cash_like=cash_like, kind="mutualfund")
    # The brokerage's cash contains a cash-like fund.
    store.cash("acct-s", 300.0 if cash_like else 100.0)
    store.activity("acct-s", "BUY", -50.0, utc(2026, 3, 4, 15, 0), symbol="MMF", units=5.0, price=10.0)
    store.values("acct-s", {TUE: 300.0, WED: 300.0, THU: 300.0})

    assert supported(store) == [agrees] * 3


def test_a_session_whose_rebuilt_holding_is_negative_is_unsupported(store):
    store.account("acct-s", "Sorrel Growth")
    store.prices("AAA", {WED: (52.0, 52.0), THU: (53.0, 53.0)})
    store.position("acct-s", "AAA", 10.0, 53.0)
    store.cash("acct-s", 100.0)
    # The records say 15 were bought on Thursday, with 10 held now: 5 fewer than none on Wednesday.
    store.activity("acct-s", "BUY", -795.0, utc(2026, 3, 5, 15, 0), symbol="AAA", units=15.0, price=53.0)
    # 895 in cash less 5 x 52 is 635, and that is no value an account can have had.
    store.values("acct-s", {WED: 635.0, THU: 630.0})

    assert supported(store) == [False, True]


def test_no_session_is_supported_without_a_cash_figure_or_with_an_undated_record(store):
    store.account("acct-n", "Nettle No Cash")
    store.prices("AAA", {THU: (53.0, 53.0)})
    store.position("acct-n", "AAA", 10.0, 53.0)
    store.values("acct-n", {THU: 530.0})
    store.account("acct-u", "Umber Undated")
    store.position("acct-u", "AAA", 10.0, 53.0)
    store.cash("acct-u", 100.0)
    store.activity("acct-u", "DIVIDEND", 1.0, None)
    store.values("acct-u", {THU: 630.0})

    assert [[point["supported"] for point in a["sessions"]] for a in read(store)["accounts"]] == [[False], [False]]


# --- holdings and cash ----------------------------------------------------------------------------------------


def test_each_holding_names_the_price_that_valued_it_and_its_date(store):
    store.account("acct-a", "Alder Growth")
    # AAA has a stored close on THU, the latest stored session: 10 shares at 50, and 50 over WED's 40 is +25%.
    store.prices("AAA", {WED: (40.0, 40.0), THU: (50.0, 50.0)})
    # The snapshot is at 02:30 UTC on Saturday, which is 21:30 on Friday in New York.
    at = utc(2026, 3, 7, 2, 30)
    store.position("acct-a", "AAA", 10.0, 51.0, at=at)
    # FFF has no stored close: 3 shares at the brokerage's 7.
    store.position("acct-a", "FFF", 3.0, 7.0, at=at)
    # GGG has neither a stored close nor a brokerage price, so it has no value.
    store.position("acct-a", "GGG", 4.0, None, at=at)

    by_symbol = {held["symbol"]: held for held in one(store)["holdings"]}

    assert {
        symbol: (h["value"], h["price_source"], h["price_date"], h["ret_1d"]) for symbol, h in by_symbol.items()
    } == {
        "AAA": (500.0, "closeunadj", "2026-03-05", 0.25),
        "FFF": (21.0, "brokerage", "2026-03-06", None),
        "GGG": (None, None, None, None),
    }


def test_a_brokerage_price_is_dated_by_the_positions_snapshot_when_the_cash_snapshot_is_later(store):
    store.account("acct-a", "Alder Growth")
    # Positions were read at 14:45 on Friday 6 March in New York; cash at 10:00 on Monday 9 March.
    store.position("acct-a", "FFF", 3.0, 7.0)
    store.cash("acct-a", 40.0, at=utc(2026, 3, 9, 14, 0))

    account = one(store)

    assert account["holdings"] == [holding("FFF", 21.0, None, None, price_source="brokerage", price_date="2026-03-06")]
    assert account["snapshot_at"] == "2026-03-09T14:00:00Z"


def test_a_brokerage_price_has_no_one_day_return_though_adjusted_closes_are_stored(store):
    store.account("acct-a", "Alder Growth")
    # Adjusted closes on both sessions and no unadjusted close on THU: the brokerage's price values it.
    store.prices("HHH", {WED: (40.0, 40.0), THU: (50.0, None)})
    store.position("acct-a", "HHH", 2.0, 49.0)

    assert one(store)["holdings"] == [
        holding("HHH", 98.0, None, None, price_source="brokerage", price_date="2026-03-06")
    ]


def test_holdings_are_the_newest_snapshot_valued_at_the_stored_close(store):
    store.account("acct-a", "Alder Growth")
    store.prices("AAA", {WED: (40.0, 40.0), THU: (50.0, 50.0)})
    # BBB has split since: its close is adjusted, and the shares held are worth the unadjusted close.
    store.prices("BBB", {WED: (80.0, 160.0), THU: (100.0, 200.0)})
    store.prices("CCC", {WED: (20.0, 20.0), THU: (25.0, 25.0)})
    store.prices("DDD", {WED: (90.0, 90.0), THU: (99.0, 99.0)})
    store.prices("GGG", {THU: (12.0, 12.0)})
    store.position("acct-a", "AAA", 99.0, 51.0, paid=1.0, at=BEFORE)
    store.position("acct-a", "ZZZ", 1.0, 1.0, at=BEFORE)
    store.position("acct-a", "AAA", 10.0, 51.0, paid=40.0)
    store.position("acct-a", "BBB", 2.5, 201.0)
    store.position("acct-a", "CCC", -4.0, 26.0, paid=30.0)
    store.position("acct-a", "DDD", 5.0, 10.0, paid=9.0, money="CAD")
    store.position("acct-a", "EEE", 3.0, 7.0, paid=6.0, money=None)
    store.position("acct-a", "FFF", 3.0, 7.0)
    store.position("acct-a", "GGG", None, 12.5, paid=11.0)
    store.position("acct-a", "MMF", 300.0, 1.0, paid=1.0, cash_like=1, kind="mutualfund")
    store.position("acct-a", "OPT", 2.0, 3.5, paid=1.0, kind="option")
    store.cash("acct-a", 9999.0, at=BEFORE)
    store.cash("acct-a", 450.0)

    answer = read(store)
    (account,) = answer["accounts"]

    assert account["holdings"] == [
        holding("AAA", 500.0, 0.25, 400.0),
        holding("BBB", 500.0, 0.25, None),
        holding("CCC", -100.0, 0.25, -120.0),
        # Another currency: its value and cost are unknown, though a symbol of that name has a stored close.
        holding("DDD", None, None, None),
        # No stated currency: nothing about it is counted in dollars.
        holding("EEE", None, None, None),
        # No stored close: the brokerage's own price, in dollars.
        holding("FFF", 21.0, None, None, price_source="brokerage", price_date="2026-03-06"),
        # The brokerage gives no number of shares.
        holding("GGG", None, None, None),
        holding("MMF", 300.0, None, 300.0, price_source="brokerage", price_date="2026-03-06"),
        holding("OPT", None, None, None),
    ]
    # The brokerage's cash of 450 already contains the 300 in the cash-like fund.
    assert account["cash_outside_holdings"] == 150.0
    assert account["snapshot_at"] == "2026-03-06T19:45:02Z"
    assert (answer["snapshot_at"], answer["priced_on"]) == ("2026-03-06T19:45:02Z", "2026-03-05")


def test_cash_is_unknown_when_a_figure_it_needs_is_missing(store):
    store.account("acct-a", "Alder Cash In Two Currencies")
    store.cash("acct-a", 50.0)
    store.cash("acct-a", 20.0, money="CAD")
    store.account("acct-b", "Brook Fund Without Price")
    store.cash("acct-b", 50.0)
    store.position("acct-b", "MMF", 300.0, None, cash_like=1)
    store.account("acct-c", "Cedar No Cash Figure")
    store.cash("acct-c", None)
    store.account("acct-d", "Dune Borrowed")
    store.cash("acct-d", -75.5)
    store.cash("acct-d", 0.0, money="CAD")

    assert [(a["name"], a["cash_outside_holdings"]) for a in read(store)["accounts"]] == [
        ("Alder Cash In Two Currencies", None),
        ("Brook Fund Without Price", None),
        ("Cedar No Cash Figure", None),
        ("Dune Borrowed", -75.5),
    ]


def test_with_one_priced_session_a_holding_has_a_value_and_no_return(store):
    store.client.command("TRUNCATE TABLE daily_prices")
    store.prices("SPY", {THU: (104.0, 104.0)})
    store.prices("AAA", {WED: (40.0, 40.0), THU: (50.0, 50.0)})
    store.account("acct-a", "Alder Growth")
    store.position("acct-a", "AAA", 10.0, 51.0)

    assert one(store)["holdings"] == [holding("AAA", 500.0, None, None)]
