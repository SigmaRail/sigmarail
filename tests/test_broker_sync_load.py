"""``sigmarail.broker_sync load``: only what the tables lack is added (issue #1659).

The ClickHouse client is a stand-in that keeps rows in lists and answers the loader's own SELECTs.
"""

from __future__ import annotations

import copy
import io
import json
import re
import time
from datetime import date, datetime, timezone

import pytest

from sigmarail import database
from sigmarail.broker_sync import cli, load

FETCHED = datetime(2026, 12, 29, 21, 30, 0, 123000, tzinfo=timezone.utc)
EARLIER = datetime(2026, 11, 13, 21, 0, tzinfo=timezone.utc)
KEYS = {
    "broker_accounts": ("id",),
    "broker_activities": ("account_id", "id", "trade_date"),
    "broker_positions": ("account_id", "snapshot_at", "symbol"),
    "broker_balances": ("account_id", "snapshot_at", "currency"),
    "broker_orders": ("account_id", "brokerage_order_id", "time_placed"),
    "broker_equity_daily": ("account_id", "date"),
}


class ClickHouse:
    """Keeps the newest row of each sort key, as ``FINAL`` reads a ReplacingMergeTree. It has no way to delete."""

    def __init__(self, **tables):
        self.tables = {table: list(tables.get(table, [])) for table in KEYS}
        self.inserts = []

    def current(self, table):
        rows = {}
        for row in self.tables[table]:
            key = tuple(row.get(name) for name in KEYS[table])
            if key not in rows or row["updated_at"] >= rows[key]["updated_at"]:
                rows[key] = row
        return list(rows.values())

    def query(self, sql, parameters):
        newest = re.fullmatch(
            r"SELECT account_id, max\(snapshot_at\) FROM (\w+) WHERE account_id IN \{ids:Array\(String\)\} GROUP BY account_id",
            sql,
        )
        if newest:
            found = {}
            for row in self.tables[newest[1]]:
                if row["account_id"] in parameters["ids"]:
                    found[row["account_id"]] = max(row["snapshot_at"], found.get(row["account_id"], row["snapshot_at"]))
            return type("Result", (), {"result_rows": list(found.items())})
        columns, table, key = re.fullmatch(
            r"SELECT (.+) FROM (\w+) FINAL WHERE (\w+) IN \{ids:Array\(String\)\}", sql
        ).groups()
        rows = [
            tuple(row.get(name) for name in columns.split(", "))
            for row in self.current(table)
            if row[key] in parameters["ids"]
        ]
        return type("Result", (), {"result_rows": rows})

    def insert(self, table, rows, column_names, settings):
        self.inserts.append(table)
        self.tables[table] += [dict(zip(column_names, row)) for row in rows]


def _account(account_id="acct-1", total=1500.0, **fields):
    return {
        "id": account_id,
        "name": "Private name",
        "number": "99-77",
        "institution_name": "Broker",
        "balance": {"total": {"amount": total, "currency": "USD"}},
        **fields,
    }


def _bundle(*accounts, fetched_at=FETCHED, **answers):
    """A fetch in which every account gives the same answers. An answer of None is a failed request."""
    given = {
        "activities": [{"id": "a1", "type": "BUY", "trade_date": "2026-12-01T00:00:00Z", "amount": -500.0}],
        "positions": [
            {
                "instrument": {"kind": "stock", "symbol": "XYZ"},
                "units": "10",
                "price": "120",
                "cost_basis": "100",
                "currency": "USD",
            }
        ],
        "balances": [{"currency": {"code": "USD"}, "cash": 300.0, "buying_power": 600.0}],
        "orders": [
            {
                "brokerage_order_id": "o1",
                "status": "FILLED",
                "total_quantity": "10",
                "time_placed": "2026-12-01T15:00:00.123456Z",
            }
        ],
        "balance_history": [{"date": "2026-12-24", "total_value": "1400.5"}],
        **answers,
    }
    saved = {
        name: {"status": "failed", "error": "ApiException 500"} if rows is None else {"status": "ok", "rows": rows}
        for name, rows in given.items()
    }
    accounts = accounts or (_account(),)
    return {
        "version": 2,
        "fetched_at": fetched_at.isoformat(),
        "accounts": {"status": "ok", "rows": list(accounts)},
        "by_account": {account["id"]: copy.deepcopy(saved) for account in accounts},
    }


def _load(client, bundle):
    made = load.plan(client, bundle)
    load.insert(client, made, new_accounts=made.new_accounts)
    return made


def _stored_account(**fields):
    labels = {name: "" for name in load.KEPT}
    return {"id": "acct-1", "institution_name": "Broker", **labels, "sync_enabled": 1, "updated_at": EARLIER, **fields}


def _value(day, total, source, updated_at=EARLIER):
    return {"account_id": "acct-1", "date": day, "total_equity": total, "source": source, "updated_at": updated_at}


def test_a_first_load_fills_every_table():
    client = ClickHouse()

    made = _load(client, _bundle())

    assert not made.failures
    account = client.tables["broker_accounts"][0]
    assert (account["account_source"], account["execution_tier"], account["management_kind"]) == (
        "snaptrade",
        "production",
        "manual",
    )
    assert account["sync_enabled"] == 1 and account["updated_at"] == FETCHED
    activity = client.tables["broker_activities"][0]
    assert (activity["account_id"], activity["id"], activity["amount"]) == ("acct-1", "a1", -500.0)
    assert activity["trade_date"] == datetime(2026, 12, 1, tzinfo=timezone.utc)
    position = client.tables["broker_positions"][0]
    assert json.loads(position["symbol"]) == {"symbol": {"kind": "stock", "symbol": "XYZ"}}
    assert (position["units"], position["price"], position["average_purchase_price"]) == (10.0, 120.0, 100.0)
    assert (position["open_pnl"], position["cash_equivalent"], position["currency"]) == (200.0, 0, '{"code":"USD"}')
    balance = client.tables["broker_balances"][0]
    assert (balance["cash"], balance["buying_power"], balance["snapshot_at"]) == (300.0, 600.0, FETCHED)
    order = client.tables["broker_orders"][0]
    assert (order["brokerage_order_id"], order["status"], order["total_quantity"]) == ("o1", "FILLED", "10")
    assert order["time_placed"] == datetime(2026, 12, 1, 15, 0, 0, 123000, tzinfo=timezone.utc)
    assert client.tables["broker_equity_daily"] == [
        {
            "account_id": "acct-1",
            "date": date(2026, 12, 24),
            "total_equity": 1400.5,
            "cash": None,
            "invested_value": None,
            "source": "balance_history",
            "updated_at": FETCHED,
        },
        {
            "account_id": "acct-1",
            "date": date(2026, 12, 29),
            "total_equity": 1500.0,
            "cash": 300.0,
            "invested_value": 1200.0,
            "source": "snapshot",
            "updated_at": FETCHED,
        },
    ]


@pytest.mark.parametrize("answers", [{}, {"positions": [], "balances": []}])
def test_loading_the_same_fetch_twice_adds_nothing(answers):
    client = ClickHouse()
    _load(client, _bundle(**answers))
    client.inserts.clear()

    made = _load(client, _bundle(**answers))

    assert {table: len(rows) for table, rows in made.rows.items()} == dict.fromkeys(KEYS, 0)
    assert client.inserts == []


def test_times_read_back_without_a_zone_are_utc():
    client = ClickHouse()
    _load(client, _bundle())
    for rows in client.tables.values():
        for row in rows:
            row.update({k: v.replace(tzinfo=None) for k, v in row.items() if isinstance(v, datetime)})

    assert not any(load.plan(client, _bundle()).rows.values())


def test_a_stored_past_day_is_never_replaced():
    stored = [
        _value(date(2026, 12, 23), 1.0, "balance_history"),
        _value(date(2026, 12, 24), 2.0, "snapshot"),
    ]
    history = [{"date": f"2026-12-{day}", "total_value": "9"} for day in (22, 23, 24)]
    client = ClickHouse(broker_equity_daily=stored)

    made = _load(client, _bundle(balance_history=history))

    assert [(row["date"].day, row["total_equity"]) for row in made.rows["broker_equity_daily"]] == [(22, 9.0), (29, 1500.0)]


def test_the_fetch_day_takes_its_snapshot_and_not_its_history_value():
    history = [{"date": "2026-12-29", "total_value": "7"}]

    rows = load.plan(ClickHouse(), _bundle(balance_history=history)).rows["broker_equity_daily"]

    assert [(row["date"], row["total_equity"], row["source"]) for row in rows] == [(date(2026, 12, 29), 1500.0, "snapshot")]


@pytest.mark.parametrize(
    "source, updated_at, replaced",
    [
        ("snapshot", datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc), True),
        ("snapshot", datetime(2026, 12, 29, 23, 0, tzinfo=timezone.utc), False),
        ("balance_history", datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc), False),
    ],
)
def test_a_snapshot_replaces_only_an_earlier_snapshot_of_its_day(source, updated_at, replaced):
    client = ClickHouse(broker_equity_daily=[_value(date(2026, 12, 29), 3.0, source, updated_at)])

    _load(client, _bundle(balance_history=[]))

    assert [row["total_equity"] for row in client.current("broker_equity_daily")] == [1500.0 if replaced else 3.0]


def test_an_evening_fetch_belongs_to_the_new_york_day():
    evening = datetime(2026, 12, 30, 1, 0, tzinfo=timezone.utc)

    rows = load.plan(ClickHouse(), _bundle(fetched_at=evening, balance_history=[])).rows["broker_equity_daily"]

    assert [row["date"] for row in rows] == [date(2026, 12, 29)]


@pytest.mark.parametrize("total", [None, 0])
def test_a_total_snaptrade_does_not_give_is_not_stored(total):
    rows = load.plan(ClickHouse(), _bundle(_account(total=total), balance_history=[])).rows

    assert rows["broker_equity_daily"] == []


def test_amounts_in_two_currencies_are_not_added_up():
    balances = [{"currency": {"code": code}, "cash": 100.0} for code in ("USD", "CAD")]

    (row,) = load.plan(ClickHouse(), _bundle(balances=balances, balance_history=[])).rows["broker_equity_daily"]

    assert (row["total_equity"], row["cash"], row["invested_value"]) == (1500.0, None, None)


def test_only_activities_not_stored_for_that_account_are_added():
    client = ClickHouse(broker_activities=[{"account_id": "acct-1", "id": "a1", "amount": 1.0, "updated_at": EARLIER}])
    activities = [{"id": "a1", "amount": 2.0}, {"id": "a2"}, {"id": "a2"}]

    made = load.plan(client, _bundle(_account(), _account("acct-2"), activities=activities))

    assert [(row["account_id"], row["id"]) for row in made.rows["broker_activities"]] == [
        ("acct-1", "a2"),
        ("acct-2", "a1"),
        ("acct-2", "a2"),
    ]


def test_a_stored_account_keeps_its_labels_and_its_institution():
    labels = {name: f"kept {name}" for name in load.KEPT if name != "sync_enabled"}
    client = ClickHouse(broker_accounts=[_stored_account(**labels)])

    _load(client, _bundle(_account(name="Renamed", institution_name=None)))

    (row,) = client.current("broker_accounts")
    assert {name: row[name] for name in labels} == labels
    assert (row["sync_enabled"], row["name"], row["institution_name"], row["updated_at"]) == (1, "Renamed", "Broker", FETCHED)


def test_an_account_whose_sync_is_off_is_left_alone():
    client = ClickHouse(broker_accounts=[_stored_account(sync_enabled=0)])

    made = _load(client, _bundle(activities=None))

    assert client.inserts == []
    assert (made.disabled_accounts, dict(made.failures)) == (1, {})


def _order(**fields):
    return {"brokerage_order_id": "o1", "status": "OPEN", "total_quantity": "10", **fields}


def test_an_order_is_added_again_only_when_its_state_changed():
    placed = "2026-12-01T15:00:00Z"
    client = ClickHouse()
    _load(client, _bundle(orders=[_order(time_placed=placed)], fetched_at=EARLIER))

    same = _load(client, _bundle(orders=[_order(time_placed=placed, total_quantity="10.0")]))
    assert same.rows["broker_orders"] == []

    _load(client, _bundle(orders=[_order(time_placed="2026-12-01T15:00:01Z", status="FILLED")]))
    assert [(row["status"], row["time_placed"].second) for row in client.current("broker_orders")] == [("FILLED", 0)]

    older = _load(client, _bundle(orders=[_order(time_placed=placed)], fetched_at=EARLIER))
    assert older.rows["broker_orders"] == []


def test_a_changed_order_keeps_its_stored_time_where_the_clock_is_not_utc(monkeypatch):
    # The driver reads stored times without a zone, and writes a time without one as local time.
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        placed = "2026-12-01T15:00:00Z"
        client = ClickHouse()
        _load(client, _bundle(orders=[_order(time_placed=placed)], fetched_at=EARLIER))
        for rows in client.tables.values():
            for row in rows:
                row.update({k: v.replace(tzinfo=None) for k, v in row.items() if isinstance(v, datetime)})

        made = load.plan(client, _bundle(orders=[_order(time_placed=placed, status="FILLED")]))
    finally:
        monkeypatch.undo()
        time.tzset()

    (order,) = made.rows["broker_orders"]
    assert order["time_placed"] == datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    assert len(made.rows["broker_accounts"]) == 1
    times = [value for rows in made.rows.values() for row in rows for value in row.values() if isinstance(value, datetime)]
    assert {value.tzinfo for value in times} == {timezone.utc}


def test_an_order_without_a_placed_time_is_compared_with_its_newest_state():
    stored = [
        {**dict.fromkeys(load.ORDER_STATE), "account_id": "acct-1", "brokerage_order_id": "o1", "action": "", "order_type": "",
         "time_in_force": "", "total_quantity": "10", "status": status, "updated_at": at}
        for status, at in (("FILLED", datetime(2026, 12, 2, tzinfo=timezone.utc)), ("OPEN", EARLIER))
    ]  # fmt: skip
    client = ClickHouse()
    # ClickHouse keeps both: with no placed time the sort key holds updated_at.
    client.current = lambda table: stored if table == "broker_orders" else []

    assert load.plan(client, _bundle(orders=[_order(status="FILLED")])).rows["broker_orders"] == []


def test_an_empty_account_is_stored_as_empty():
    client = ClickHouse()

    _load(client, _bundle(_account(total=0), positions=[], balances=[], balance_history=[]))

    (row,) = client.tables["broker_positions"]
    # The live views leave out exactly this ticker.
    assert json.loads(row["symbol"])["symbol"]["symbol"] == "__VERA_EMPTY_SNAPSHOT__"
    assert (row["units"], row["price"], row["snapshot_at"]) == (0.0, 0.0, FETCHED)
    assert client.tables["broker_balances"] == []
    (value,) = client.tables["broker_equity_daily"]
    assert (value["total_equity"], value["cash"], value["invested_value"]) == (0.0, None, None)


@pytest.mark.parametrize(
    "failed, left_out",
    [
        ("activities", {"broker_activities"}),
        ("positions", {"broker_positions"}),
        ("balances", {"broker_balances"}),
        ("orders", {"broker_orders"}),
        ("balance_history", {"broker_equity_daily"}),
    ],
)
def test_a_failed_request_leaves_out_that_accounts_table_only(failed, left_out):
    bundle = _bundle(_account(), _account("acct-2"))
    bundle["by_account"]["acct-1"][failed] = {"status": "failed", "error": "ApiException 500"}

    made = load.plan(ClickHouse(), bundle)

    def tables(account_id):
        return {table for table, rows in made.rows.items() for row in rows if account_id in (row.get("account_id"), row.get("id"))}

    assert tables("acct-1") == set(KEYS) - left_out
    assert tables("acct-2") == set(KEYS)
    values = [row["source"] for row in made.rows["broker_equity_daily"] if row["account_id"] == "acct-1"]
    if failed in ("positions", "balances"):  # without them only the day's own value is left out
        assert values == ["balance_history"]
        left_out = left_out | {"broker_equity_daily"}
    assert {table for table, _ in made.failures} == left_out


@pytest.mark.parametrize("is_stored", [True, False])
def test_an_out_of_date_balance_is_never_stored_as_this_fetchs(is_stored):
    bundle = _bundle()
    for request in ("positions", "balances"):
        bundle["by_account"]["acct-1"][request] = {"status": "failed", "error": "the connection is disabled"}

    made = load.plan(ClickHouse(broker_accounts=[_stored_account()] if is_stored else []), bundle)

    # A stored row stays as it is. A new account is stored without a balance.
    rows = made.rows["broker_accounts"]
    assert [(row["id"], row["balance"], json.loads(row["payload"])["balance"]) for row in rows] == (
        [] if is_stored else [("acct-1", "{}", None)]
    )
    assert len(made.rows["broker_activities"]) == 1


def test_out_of_date_holdings_are_counted():
    bundle = _bundle(_account(), _account("acct-2"))
    for request in ("positions", "balances"):
        bundle["by_account"]["acct-1"][request] = {"status": "failed", "error": "the connection is disabled"}

    made = load.plan(ClickHouse(), bundle)

    assert "accounts whose holdings are out of date: 1" in load.summary(made, written=False)
    assert [(row["account_id"], row["source"]) for row in made.rows["broker_equity_daily"]] == [
        ("acct-1", "balance_history"),
        ("acct-2", "balance_history"),
        ("acct-2", "snapshot"),
    ]


@pytest.mark.parametrize(
    "answers, table, reason",
    [
        ({"activities": [{"id": "a1", "amount": "12x"}]}, "broker_activities", "amount is not a number"),
        ({"activities": [{"id": "a1", "trade_date": "soon"}]}, "broker_activities", "trade_date is not a date"),
        ({"balances": [{"currency": {"code": "USD"}}] * 2}, "broker_balances", "two rows have the same currency"),
    ],
)
def test_a_value_that_cannot_be_read_is_a_failure_and_not_a_blank(answers, table, reason):
    made = load.plan(ClickHouse(), _bundle(**answers))

    assert made.rows[table] == []
    assert made.failures[(table, reason)] == 1


def _command(monkeypatch, client, bundle, *arguments):
    monkeypatch.setattr(database, "get_client", lambda: client)
    monkeypatch.setattr("sys.stdin", io.StringIO(bundle if isinstance(bundle, str) else json.dumps(bundle)))
    return cli.main(["load", "--from", "-", *arguments])


def test_the_command_is_a_dry_run_that_shows_only_counts_and_dates(monkeypatch, capsys):
    client = ClickHouse()

    assert _command(monkeypatch, client, _bundle()) == 0

    assert client.inserts == []
    assert capsys.readouterr() == (
        "Dry run: nothing was written. Add --write to write.\n"
        "broker_accounts: 1 rows to add\n"
        "broker_activities: 1 rows to add, 2026-12-01 to 2026-12-01\n"
        "broker_positions: 1 rows to add, 2026-12-29 to 2026-12-29\n"
        "broker_balances: 1 rows to add, 2026-12-29 to 2026-12-29\n"
        "broker_orders: 1 rows to add, 2026-12-01 to 2026-12-01\n"
        "broker_equity_daily: 2 rows to add, 2026-12-24 to 2026-12-29\n"
        "accounts not stored before: 1\n"
        "accounts skipped because their sync is off: 0\n"
        "accounts whose holdings are out of date: 0\n"
        "A write would be refused. 1 account(s) are not stored yet. An account that was connected again has a new id, "
        "and its history would be stored twice. If they are new, add --new-accounts 1.\n",
        "",
    )


@pytest.mark.parametrize("confirmed", [(), ("--new-accounts", "1"), ("--new-accounts", "3")])
def test_accounts_not_stored_before_stop_the_write_unless_their_number_is_given(monkeypatch, capsys, confirmed):
    client = ClickHouse(broker_accounts=[_stored_account()])
    bundle = _bundle(_account(), _account("acct-2"), _account("acct-3"))

    assert _command(monkeypatch, client, bundle, "--write", *confirmed) == 1

    assert client.inserts == []
    assert capsys.readouterr() == (
        "",
        "Nothing was written. 2 account(s) are not stored yet. An account that was connected again has a new id, "
        "and its history would be stored twice. If they are new, add --new-accounts 2.\n",
    )

    assert _command(monkeypatch, client, bundle, "--write", "--new-accounts", "2") == 0
    assert client.inserts == list(KEYS)


def test_stored_accounts_need_no_confirmation(monkeypatch):
    client = ClickHouse(broker_accounts=[_stored_account()])

    assert _command(monkeypatch, client, _bundle(), "--write") == 0


def test_write_adds_the_rows_and_a_failed_request_still_exits_with_1(monkeypatch, capsys):
    client = ClickHouse()

    assert _command(monkeypatch, client, _bundle(orders=None), "--write", "--new-accounts", "1") == 1

    assert client.inserts == [table for table in KEYS if table != "broker_orders"]
    out = capsys.readouterr().out
    assert "broker_orders: 0 rows added\n" in out
    assert "broker_orders: left out for 1 account(s) (the orders request failed)\n" in out


def test_a_folder_is_read_as_the_fetch_left_it(monkeypatch, tmp_path):
    (tmp_path / "broker-sync.json").write_text(json.dumps(_bundle()))
    client = ClickHouse()
    monkeypatch.setattr(database, "get_client", lambda: client)

    assert cli.main(["load", "--from", str(tmp_path), "--write", "--new-accounts", "1"]) == 0

    assert client.inserts == list(KEYS)


@pytest.mark.parametrize(
    "bundle, message",
    [
        ("", "The fetch file is empty or cut short. Nothing was loaded.\n"),
        (json.dumps(_bundle())[:-9], "The fetch file is empty or cut short. Nothing was loaded.\n"),
        ({"version": 1}, "This is not a fetch file this version can read. Nothing was loaded.\n"),
        (
            {**_bundle(), "accounts": {"status": "failed", "error": "ApiException 410"}},
            "The fetch could not list the accounts. Nothing was loaded.\n",
        ),
    ],
)
def test_an_unusable_file_loads_nothing(monkeypatch, capsys, bundle, message):
    client = ClickHouse()

    assert _command(monkeypatch, client, bundle, "--write") == 1

    assert client.inserts == []
    assert capsys.readouterr() == ("", message)


def test_a_clickhouse_error_shows_its_code_and_not_its_text(monkeypatch, capsys):
    from clickhouse_connect.driver.exceptions import DatabaseError

    client = ClickHouse()

    def refuse(*args, **kwargs):
        raise DatabaseError("Received ClickHouse exception, code: 252, Private name acct-1 1500.0")

    client.insert = refuse

    assert _command(monkeypatch, client, _bundle(), "--write", "--new-accounts", "1") == 1

    assert capsys.readouterr() == ("", "Stopped: DatabaseError (code 252)\n")
