"""LEAN's own paper broker in the pinned image, with no price feed (ADR 0150; issue #1572).

The image starts in live mode straight from its launcher, without the LEAN CLI, a broker key or
a network. ``data-queue-handler`` is empty: the algorithm (``tests/support/lean_paper_broker.py``)
makes up one-minute bars and hands them to the security. The copied market hours file opens a
session a minute or two after the start, on every day of the week, in a time zone where the
start falls between 12:00 and 13:00, so no run crosses midnight.

* The seed price is 20.00. The market-on-open buy of 100 is sent before the open.
* First bar of the session: opens at 20.10, where the buy fills. Then two stops are placed: sell
  10 at 19.70 and sell 40 at 19.50.
* Second bar: starts before the stops were placed and ends after. Its low is 19.60, so LEAN sells
  the 10 at 19.70. Third bar: opens at 19.80, low 19.40, so it sells the 40 at 19.50.
* Each fill costs 1. Cash: 10,000 - 2,010 - 3 = 7,987. The sales' 197 + 780 = 977 is unsettled.
* A buy of 440 at the last price, 19.45, needs 8,558 + 1 for the fee: more than the settled cash.

A second start is given that account as ``live-cash-balance`` and ``live-holdings``. This test adds
the unsettled 977 to the cash itself.

**Limits.** The ticker is subscribed daily, as our algorithm subscribes it, but the fills come from
LEAN's default equity fill model. ``SigmaRailDailyFillModel``, which our algorithm sets, is not run
here, so this says nothing about how our own stops, limits or market orders fill. Dividends aren't
tested.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest tests/test_v3_lean_paper_broker.py``.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from tests.support.lean_v3 import LEAN_DATA

lean = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN paper broker test",
)

ALGORITHM = Path(__file__).resolve().parent / "support" / "lean_paper_broker.py"
TICKER = "SYNPB"
MARKET_HOURS = Path("data", "market-hours", "market-hours-database.json")
EQUITY_HOURS = "Equity-usa-[*]"
DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")
MINUTE = timedelta(minutes=1)
#: LEAN must load and send the market-on-open order within this time, or LEAN refuses the order.
LEAD = timedelta(seconds=75)

LIVE = {
    "live-mode": True,
    "live-mode-brokerage": "PaperBrokerage",
    "data-queue-handler": [],
    "setup-handler": "QuantConnect.Lean.Engine.Setup.BrokerageSetupHandler",
    "result-handler": "QuantConnect.Lean.Engine.Results.LiveTradingResultHandler",
    "data-feed-handler": "QuantConnect.Lean.Engine.DataFeeds.LiveTradingDataFeed",
    "real-time-handler": "QuantConnect.Lean.Engine.RealTime.LiveTradingRealTimeHandler",
    "transaction-handler": "QuantConnect.Lean.Engine.TransactionHandlers.BacktestingTransactionHandler",
    "history-provider": ["SubscriptionDataReaderHistoryProvider"],
}


def noon_zone(now: datetime) -> tuple[str, timedelta]:
    """The whole-hour time zone where ``now`` (UTC) falls between 12:00 and 13:00, and its offset."""
    hours = 12 - now.hour  # -11 to 12
    # tzdb writes these zones with the sign reversed: Etc/GMT-5 is five hours ahead of UTC.
    return ("Etc/GMT" if hours == 0 else f"Etc/GMT{-hours:+d}"), timedelta(hours=hours)


def next_open(now: datetime) -> datetime:
    """The first whole minute at least ``LEAD`` after ``now``."""
    earliest = now + LEAD
    floor = earliest.replace(second=0, microsecond=0)
    return floor if floor == earliest else floor + MINUTE


def write_market_hours(path: Path, zone: str, opens: datetime, end: str = "20:00:00") -> None:
    """Open every US equity at ``opens`` (exchange time) until ``end``, on all seven days, no holidays."""
    hours = json.loads(path.read_text())
    session = {"start": opens.strftime("%H:%M:%S"), "end": end, "state": "market"}
    hours["entries"][EQUITY_HOURS] = {
        "dataTimeZone": zone, "exchangeTimeZone": zone, **{day: [session] for day in DAYS},
        "holidays": [], "earlyCloses": {},
    }
    path.write_text(json.dumps(hours))


@dataclass(frozen=True)
class Start:
    """One finished container: what the algorithm recorded, and LEAN's log."""

    records: list[dict[str, Any]]
    log: str
    opens: datetime  # exchange time
    opens_utc: datetime

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [r for r in self.records if r["kind"] == kind]

    def one(self, kind: str, **match: Any) -> dict[str, Any]:
        found = [r for r in self.of(kind) if all(r[k] == v for k, v in match.items())]
        assert len(found) == 1, f"{kind} {match}: {found}\n{self.log[-12000:]}"
        return found[0]


def start_lean(work: Path, stage: str, cash: float, holdings: list[dict[str, Any]], limit: int) -> Start:
    (work / "project").mkdir(parents=True)
    shutil.copy(ALGORITHM, work / "project" / "main.py")
    copy_data(work)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    zone, offset = noon_zone(now)
    opens = next_open(now + offset)
    write_market_hours(work / MARKET_HOURS, zone, opens)
    records, log = launch(work, suite="paper-broker", stage=stage, type_name="PaperBrokerProof",
                          parameters={"stage": stage, "ticker": TICKER, "time_zone": zone},
                          cash=cash, holdings=holdings, limit=limit)
    return Start(records, log, opens, opens - offset)


def copy_data(work: Path) -> None:
    shutil.copytree(LEAN_DATA, work / "data", ignore=shutil.ignore_patterns("README.md"))


def launch(work: Path, *, suite: str, stage: str, type_name: str, parameters: dict[str, str], cash: float,
           holdings: list[dict[str, Any]], limit: int) -> tuple[list[dict[str, Any]], str]:
    """Run the image once on ``work``'s project and data; the algorithm's records and LEAN's log."""
    image = os.environ["SIGMARAIL_LEAN_IMAGE"]
    for name in ("results", "storage"):
        (work / name).mkdir()
    config = {
        "environment": "paper",
        "environments": {"paper": LIVE},
        "algorithm-id": f"{suite}-{stage}",
        "algorithm-type-name": type_name,
        "algorithm-language": "Python",
        "algorithm-location": "/LeanCLI/main.py",
        "parameters": parameters,
        "live-cash-balance": json.dumps([{"Amount": cash, "Currency": "USD"}]),
        "live-holdings": json.dumps(holdings),
        "data-folder": "/Lean/Data",
        "results-destination-folder": "/Results",
        "object-store-root": "/Storage",
        "composer-dll-directory": ".",
        "close-automatically": True,
        "debugging": False,
        "debugging-method": "LocalCmdline",
        "job-user-id": "0",
        "api-access-token": "",
        "log-handler": "QuantConnect.Logging.CompositeLogHandler",
        "messaging-handler": "QuantConnect.Messaging.Messaging",
        "job-queue-handler": "QuantConnect.Queues.JobQueue",
        "api-handler": "QuantConnect.Api.Api",
        "map-file-provider": "QuantConnect.Data.Auxiliary.LocalDiskMapFileProvider",
        "factor-file-provider": "QuantConnect.Data.Auxiliary.LocalDiskFactorFileProvider",
        "data-provider": "QuantConnect.Lean.Engine.DataFeeds.DefaultDataProvider",
        "data-channel-provider": "DataChannelProvider",
        "object-store": "QuantConnect.Lean.Engine.Storage.LocalObjectStore",
        "data-aggregator": "QuantConnect.Lean.Engine.DataFeeds.AggregationManager",
    }
    (work / "config.json").write_text(json.dumps(config, indent=1))

    name = container_name(suite)
    command = docker_command(name, suite=suite, image=image, limit=limit, options=[
        "-e", "PYTHONPATH=/LeanCLI", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "-v", f"{work / 'project'}:/LeanCLI:ro", "-v", f"{work / 'results'}:/Results",
        "-v", f"{work / 'data'}:/Lean/Data", "-v", f"{work / 'storage'}:/Storage",
        "-v", f"{work / 'config.json'}:/Lean/Launcher/config.json:ro",
    ], arguments=["--config", "/Lean/Launcher/config.json"])
    return run_lean(command, name, stage=stage, limit=limit, work=work, results=work / "results")


def container_name(suite: str) -> str:
    return f"sigmarail-test-{suite}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def docker_command(name: str, *, suite: str, image: str, limit: int, options: Sequence[str],
                   arguments: Sequence[str]) -> list[str]:
    """A test container with no network. ``limit`` (seconds) ends LEAN inside it, whatever happens
    here; ``arguments`` are the launcher's."""
    return [
        "docker", "run", "--rm", "--name", name, "--network", "none",
        "--label", "org.sigmarail.purpose=test", "--label", f"org.sigmarail.suite={suite}",
        *options,
        # The image's own entrypoint is `dotnet QuantConnect.Lean.Launcher.dll`.
        "--entrypoint", "timeout", image, "--kill-after=10", str(limit),
        "dotnet", "QuantConnect.Lean.Launcher.dll", *arguments,
    ]


def run_lean(command: list[str], name: str, *, stage: str, limit: int, work: Path,
             results: Path) -> tuple[list[dict[str, Any]], str]:
    """Run the container to its end; the algorithm's records from ``results``, and LEAN's log."""
    log_file = work / "lean-backtest.log"  # the name CI uploads after a failure
    try:
        with log_file.open("w") as out:
            code = subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, timeout=limit + 60).returncode
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
    log = log_file.read_text(errors="replace")
    records_file = results / "records.jsonl"
    records = [json.loads(line) for line in records_file.read_text().splitlines()] if records_file.exists() else []
    print(f"\n{stage} start: exit {code}")
    for record in records:
        if record["kind"] != "tick":
            print(json.dumps(record))
    # `timeout` exits 124 when it had to stop LEAN; the account is the algorithm's last record.
    finished = code != 124 and any(r["kind"] == "account" for r in records)
    assert finished, f"LEAN exited {code} before the end; last records: {records[-5:]}\n{log[-12000:]}"
    return records, log


@pytest.fixture(scope="module")
def traded(tmp_path_factory: pytest.TempPathFactory) -> Start:
    return start_lean(tmp_path_factory.mktemp("paper-trade"), "trade", 10_000.0, [], limit=480)


@pytest.fixture(scope="module")
def restarted(traded: Start, tmp_path_factory: pytest.TempPathFactory) -> Start:
    account = traded.one("account")
    holding = {
        "symbol": {"value": TICKER, "id": traded.one("start")["symbol_id"]},
        "a": account["average_price"], "q": account["shares"], "p": 19.45,
    }
    cash = account["cash"] + account["unsettled"]  # our sum: LEAN's setting has no unsettled cash
    return start_lean(tmp_path_factory.mktemp("paper-restart"), "restart", cash, [holding], limit=180)


def when(record: dict[str, Any], key: str = "clock") -> datetime:
    return datetime.fromisoformat(record[key])


def fills(start: Start) -> list[dict[str, Any]]:
    return [e for e in start.of("order event") if e["quantity"] != 0]


def spend_statuses(start: Start) -> list[str]:
    """What LEAN answered to the buy that needs 8,559."""
    order = start.one("order", name="spend")
    return [e["status"] for e in start.of("order event") if e["id"] == order["id"]]


@pytest.mark.parametrize("hour", range(24))
def test_the_session_never_crosses_midnight(hour: int) -> None:
    now = datetime(2026, 12, 27, hour, 59, 30)
    zone, offset = noon_zone(now)
    assert now + offset == now.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).replace(tzinfo=None)
    assert (now + offset).hour == 12
    assert next_open(now + offset).time().isoformat() == "13:01:00"


@lean
def test_lean_runs_its_own_paper_broker_without_a_feed(traded: Start) -> None:
    def handler(name: str) -> str:
        return re.search(rf"^\s*{name}:\s+(\S+)", traded.log, re.M).group(1)

    assert handler("Brokerage") == "QuantConnect.Brokerages.Paper.PaperBrokerage"
    assert handler("Transactions") == LIVE["transaction-handler"]
    assert handler("DataFeed") == LIVE["data-feed-handler"]
    assert "FakeDataQueue" not in traded.log
    assert when(traded.one("start"), "next_open") == traded.opens


@lean
def test_scheduled_events_and_the_clock_run_with_no_price_arriving(traded: Start) -> None:
    """From the seed price to the first bar, over a minute after the open, no price arrives."""
    quiet_from = when(traded.one("bar", name="seed"), "wall")
    quiet_to = when(traded.one("bar", name="first"), "wall")
    quiet = [t for t in traded.of("tick") if quiet_from < when(t, "wall") < quiet_to]
    print(f"\n{len(quiet)} scheduled events in {quiet_to - quiet_from} with no price")
    assert quiet_to - quiet_from >= MINUTE
    # An event is due every 5 seconds. Allow a slow machine to miss a few, not to stop.
    assert len(quiet) >= math.floor((quiet_to - quiet_from).total_seconds() / 5 * 0.7)
    clocks = [when(t) for t in quiet]
    assert clocks == sorted(set(clocks))
    # LEAN's clock follows the real one.
    assert all(abs(when(t, "wall") - when(t)) < timedelta(seconds=10) for t in quiet)


@lean
@pytest.mark.parametrize("name", ["traded", "restarted"])
def test_a_daily_ticker_stays_subscribed_and_tradable_without_a_feed(
    name: str, request: pytest.FixtureRequest
) -> None:
    """Live LEAN adds a minute feed of its own beside a daily one, and keeps both with no feed."""
    start = request.getfixturevalue(name)
    ticks = start.of("tick")
    assert len(ticks) >= 3
    assert [t for t in ticks if not t["tradable"]] == []
    # [resolution, whether LEAN added it for itself]
    both = [["DAILY", False], ["MINUTE", True]]
    assert [t for t in ticks if t["subscriptions"] != both] == []
    assert start.of("removed") == []


@lean
def test_the_market_on_open_order_fills_once_at_the_open(traded: Start) -> None:
    order = traded.one("order", name="open")
    assert when(order, "wall") < traded.opens_utc
    mine = [f for f in fills(traded) if f["id"] == order["id"]]
    assert [(f["quantity"], f["price"], f["fee"]) for f in mine] == [(100.0, 20.10, 1.0)]
    # The session was open for a minute with only the old seed price: that must not fill it.
    assert when(mine[0], "wall") >= when(traded.one("bar", name="first"), "wall")


@lean
def test_the_stop_fills_once_at_its_price(traded: Start) -> None:
    order = traded.one("order", name="stop")
    mine = [f for f in fills(traded) if f["id"] == order["id"]]
    assert [(f["quantity"], f["price"], f["fee"]) for f in mine] == [(-40.0, 19.50, 1.0)]
    # The bar before stayed above the stop.
    assert when(mine[0], "wall") >= when(traded.one("bar", name="third"), "wall")
    assert len(fills(traded)) == 3


@lean
def test_lean_fills_a_stop_on_a_bar_that_started_before_it(traded: Start) -> None:
    """LEAN's default model asks only that the bar ends after the order. ADR 0150 rule 3 is
    stricter, a bar that starts after the order, so our own fill rules must check it."""
    order = traded.one("order", name="higher stop")
    bar = traded.one("bar", name="second")
    bar_start = when(bar, "start") + (traded.opens_utc - traded.opens)
    assert bar_start < when(order) < bar_start + MINUTE
    mine = [f for f in fills(traded) if f["id"] == order["id"]]
    assert [(f["quantity"], f["price"], f["fee"]) for f in mine] == [(-10.0, 19.70, 1.0)]
    assert when(bar, "wall") <= when(mine[0], "wall") < when(traded.one("bar", name="third"), "wall")


@lean
def test_the_sales_are_unsettled_cash_that_lean_will_not_spend(traded: Start) -> None:
    account = traded.one("account")
    assert (account["cash"], account["unsettled"]) == (7_987.0, 977.0)
    assert (account["shares"], account["average_price"]) == (50.0, 20.10)
    assert spend_statuses(traded) == ["INVALID"]
    refusal = traded.one("order event", id=traded.one("order", name="spend")["id"])
    assert "Insufficient buying power" in refusal["message"]


@lean
def test_a_second_start_can_spend_all_the_cash_it_was_given(restarted: Start) -> None:
    """LEAN takes the cash and shares it is given, and treats all that cash as settled: it accepts
    the buy that the first start refused. The order waits; it isn't filled here."""
    account = restarted.one("account")
    assert (account["shares"], account["average_price"]) == (50.0, 20.10)
    assert (account["cash"], account["unsettled"]) == (8_964.0, 0.0)
    assert spend_statuses(restarted) == ["SUBMITTED"]
    assert len(restarted.of("order event")) == 1
