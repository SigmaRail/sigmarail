"""Our paper algorithm on one-minute prices, in the pinned LEAN image (ADR 0150, ADR 0156; #1579).

``test_v3_lean_paper_broker.py`` shows what LEAN's paper broker does with LEAN's own fills. This
runs ours: the real ``Initialize``, schedule, fill model, protective stop, close step and records
(``tests/support/lean_paper_minutes.py``), with made-up prices and no network. The project, LEAN's
settings, the environment and the mounts are the ones the paper runner makes for a person's start,
so a mistake there fails here; ``make_it_the_proof`` lists what is changed. A session of four
minutes, M1 to M4, opens a minute or two after the start, in New York time. Cash is 10,000, each
fill costs 1, and there is no slippage. It runs once with a cash account and once with margin.

What is expected:

* **SYNB**, buy 100 at the open with a stop at 19.00: fills at M1's open, 20.10, and the recorded
  time is M1's end. The stop is placed during M2, whose low of 18.90 must not fill it. M4's low of
  18.95 does, at 19.00: LEAN fills it after the exchange has closed, and the record says the close.
* **SYNN**, buy 10 at the open: no price ever comes. It expires after the close, with its index line
  and its alert.
* **SYNW**, buy 450 at a limit of 19.00, needs 8,551. LEAN accepts it while cash is 10,000. After
  SYNB's buy 7,989 is left: LEAN's buying-power check, which runs before the fill model, ends it
  at the next scan. The money would come back only with SYNB's stop sale. Recorded as rejected.
* **SYNR**, the same order placed then: refused at once. Recorded as rejected.
* **Money.** Sale: 100 x 19.00 = 1,900. Settled: 10,000 - 2,010 - 1 - 1 = 7,988. In a cash account
  the 1,900 stays unsettled at 05:59 New York time on the next day and is spendable at 06:00
  (9,888). In a margin account it is spendable at once.
* **Time.** ``UtcTime`` has a time zone, ``Time`` has none, the image has New York's time zone data,
  and LEAN's clock runs with no price feed.

**A restart (#1580).** A third run, with a cash account, is two containers one after the other on one
output folder (``tests/support/lean_paper_restart.py``), in a session of twelve minutes:

* The first buys 100 SYNB at 20.10 with a stop at 15.00, which nothing reaches, and 100 SYNC at 10.00
  with a stop at 9.00, which sells it. SYNW, buy 10 at a limit of 19.00, waits. The process then ends
  at once. Settled: 10,000 - 2,010 - 1 - 1,000 - 1 - 1 = 6,987. Unsettled: 100 x 9.00 = 900.
* The runner starts the second from the saved account. LEAN must have the same cash, unsettled cash
  and holding, and exactly two orders: SYNB's stop and SYNW's, each with its original time. SYNW then
  falls to its limit and fills once: 6,987 - 190 - 1 = 6,796.

**Limits.** LEAN's live clock is the real one and can't be set, so the run ends before the money
settles by itself. The test calls the account's settlement model for 05:59 and 06:00 of the next day:
it shows the model's rule, not that LEAN calls it. From LEAN's source, its main loop does that at
the start of every hour (``AlgorithmManager``). ClickHouse isn't reached, so its map file
provider isn't tested, and neither is a decision or its capture file.

CI's ``lean-paper-minutes`` job runs it, and a skipped test fails that job. By hand:
``SIGMARAIL_LEAN_SMOKE=1 SIGMARAIL_LEAN_IMAGE=<image> pytest -s tests/test_v3_lean_paper_minutes.py``.
It takes about 30 minutes. A run that would cross midnight in New York waits until midnight has passed.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from sigmarail_lab.live.alpaca import Keys
from sigmarail_lab.live.engine import ClickHouse, EngineLaunch
from sigmarail_lab.live.paper_runner import Deployment, PaperRunner, Produced, Settings
from sigmarail_lab.live.project import DeploymentFolder, deployment_folder
from sigmarail_lab.v3.account_file import ACCOUNT_FILE, write_account
from sigmarail_lab.v3.morning_splits import MorningList, write_list
from sigmarail_lab.v3.run_package import LEAN_PARAMETER_PATH, LEAN_PARAMETER_SHA256, load_run_package
from tests.support.lean_v3 import trade_at_the_open
from tests.support.paper_minutes_feed import RESTART_BARS, RESTART_SESSION, SESSION, latest_bars
from tests.test_paper_runner import FakeDocker, FakeStore, FakeTime
from tests.test_v3_lean_paper_broker import (
    MARKET_HOURS, Start, container_name, copy_data, docker_command, lean, next_open, run_lean, when,
    write_market_hours)

ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ROOT / "tests" / "support"
NEW_YORK = ZoneInfo("America/New_York")
MINUTE = timedelta(minutes=1)
#: From the start to the last step, with room: the open, the session, and the wait after the close.
RUN = timedelta(minutes=15)
#: Seconds until LEAN is ended inside the container.
LIMIT = 780
#: The same for each of the restart's two containers: neither runs for a whole session.
RESTART_LIMIT = 600


#: Made up, and unlike any other text, so the test can look for them in LEAN's log.
KEYS = Keys("MADE-UP-KEY-ID", "MADE-UP-SECRET-KEY")


def wait_before_start(now: datetime) -> timedelta:
    """How long a run waits at ``now`` (UTC): until midnight in New York when it would cross it, else
    nothing. One minute more than ``RUN``, for staging the project."""
    local = now.astimezone(NEW_YORK).replace(tzinfo=None)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time())
    return midnight - local if local + RUN + MINUTE >= midnight else timedelta(0)


def session_times(now: datetime, length: timedelta = SESSION) -> tuple[datetime, datetime]:
    """The session's open and close in New York time (no zone attached), for a start at ``now`` (UTC)."""
    local = now.astimezone(NEW_YORK).replace(tzinfo=None)
    if (local + RUN).date() != local.date():
        raise RuntimeError("this run would cross midnight in New York: start it after midnight there")
    opens = next_open(local)
    return opens, opens + length


def start(work: Path, account_type: str, *, again: bool = False) -> tuple[DeploymentFolder, EngineLaunch]:
    """What the paper runner stages and asks Docker for when a person starts this deployment, or
    ``again``, when it finds the running deployment's container gone."""
    document = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
    deployment = Deployment(
        deployment_id=f"paper-minutes-{account_type}", requested_action="start", runner_status="running" if again else "",
        account_profile_id="none", document=trade_at_the_open(document), params={},
        approval_spec={"benchmark": "SPY",
                       "costs": {"commission_per_share": 0, "commission_minimum": 1, "slippage_bps": 0}},
        starting_cash=10_000.0, account_type=account_type)
    settings = Settings(
        root=work / "deployments", tmp_root=work / "engine", repo_root=ROOT,
        lean_config=ROOT / "trading_lab" / "lean_config_template.json",
        image=os.environ.get("SIGMARAIL_LEAN_IMAGE", "no-image"), data_folder=work / "data",
        clickhouse=ClickHouse("none", 8123, "none", "none", ""), data_keys=KEYS,
        price_source="alpaca_iex", monitor_root=work / "monitor")
    now = datetime.now(timezone.utc)
    docker = FakeDocker()  # records the container it is asked for, and starts none
    PaperRunner(store=FakeStore([deployment]), docker=docker, settings=settings, broker_for=None,
                produce=lambda folder, package: Produced(), time_source=FakeTime(at=lambda: now),
                splits=lambda since, through: (),
                now=lambda: now).tick()
    (launch,) = docker.launches
    return deployment_folder(settings.root, deployment.deployment_id), launch


def make_it_the_proof(folder: DeploymentFolder, config: Path, algorithm: str = "lean_paper_minutes.py") -> None:
    """All that differs from a person's deployment, besides the container's name, labels and network:
    the entry point, which runs our algorithm on made-up prices, LEAN's own files for the map files, as
    there is no ClickHouse here, and the morning's list of splits, which the runner writes only from
    09:00 on a weekday: this session opens whenever the test runs."""
    today = datetime.now(NEW_YORK).date()
    write_list(folder.project, today, today - timedelta(days=1), MorningList())
    shutil.copyfile(SUPPORT / algorithm, folder.project / "main.py")
    for name in ("lean_paper_minutes.py", "paper_minutes_feed.py"):
        shutil.copyfile(SUPPORT / name, folder.project / name)
    settings = json.loads(config.read_text())
    settings["map-file-provider"] = "QuantConnect.Data.Auxiliary.LocalDiskMapFileProvider"
    config.write_text(json.dumps(settings))


def command_of(launch: EngineLaunch, name: str) -> list[str]:
    """The runner's container as a test container: its mounts, environment and command, no network."""
    asked = launch.run_kwargs()
    options = [part for key, value in asked["environment"].items() for part in ("-e", f"{key}={value}")]
    for host, mount in asked["volumes"].items():
        options += ["-v", f"{host}:{mount['bind']}:{mount['mode']}"]
    return docker_command(name, suite="paper-minutes", image=launch.image, limit=LIMIT, options=options,
                          arguments=asked["command"])


@dataclass(frozen=True)
class Session(Start):
    index: list[dict[str, Any]]  # sessions/index.json
    alerts: list[dict[str, Any]]  # alerts.jsonl
    account_type: str

    def order(self, symbol: str, order_type: str) -> dict[str, Any]:
        return self.one("order", symbol=symbol, order_type=order_type)


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def wait_for_midnight(stage: str) -> None:
    """Before each run, not once: each starts about ten minutes after the one before it."""
    while wait := wait_before_start(datetime.now(timezone.utc)):
        print(f"\n{stage}: waiting {wait} for midnight in New York to pass", flush=True)
        sleep(wait.total_seconds())


@pytest.fixture(scope="module", params=["cash", "margin"])
def session(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Session:
    wait_for_midnight(request.param)
    work = tmp_path_factory.mktemp(f"paper-minutes-{request.param}")
    copy_data(work)
    folder, launch = start(work, request.param)
    make_it_the_proof(folder, launch.config)
    opens, closes = session_times(datetime.now(timezone.utc))
    write_market_hours(work / MARKET_HOURS, "America/New_York", opens, closes.strftime("%H:%M:%S"))
    name = container_name("paper-minutes")
    records, log = run_lean(command_of(launch, name), name, stage=request.param, limit=LIMIT, work=work,
                            results=folder.output)
    return Session(records, log, opens, opens.replace(tzinfo=NEW_YORK).astimezone(timezone.utc),
                   lines(folder.output / "sessions" / "index.json"), lines(launch.monitor / "alerts.jsonl"),
                   request.param)


@lean
def test_the_clock_has_its_zones_and_runs_without_a_price_feed(session: Session) -> None:
    time = session.one("time")
    assert (time["utc_offset"], time["local_has_zone"]) == (0.0, False)
    assert abs(when(time, "local") - when(time, "new_york")) < timedelta(seconds=5)
    assert datetime.fromisoformat(time["opens"]) == session.opens_utc
    assert datetime.fromisoformat(time["closes"]) == session.opens_utc + timedelta(minutes=4)
    ticks = session.of("tick")
    assert all(abs(when(tick, "wall") - when(tick)) < timedelta(seconds=5) for tick in ticks)
    assert when(ticks[-1]) - when(ticks[0]) > timedelta(minutes=5)


@lean
def test_fills_are_recorded_at_the_end_of_their_minute_and_one_after_the_close(session: Session) -> None:
    buy, stop = session.order("SYNB", "moo"), session.order("SYNB", "protective_stop")
    closes, day = session.opens + timedelta(minutes=4), session.opens.date().isoformat()
    fills = [line for line in session.index if line["kind"] == "fill"]
    assert [(f["order_id"], f["time"], f["fill_price"], f["fill_quantity"], f["fee"], f["status"], f["session"])
            for f in fills] == [
        (buy["order_id"], (session.opens + MINUTE).isoformat(), 20.10, 100, 1.0, "filled", day),
        (stop["order_id"], closes.isoformat(), 19.00, -100, 1.0, "filled", day),
    ]
    assert session.opens + MINUTE < when(fills[0], "processed_at") < session.opens + 2 * MINUTE
    assert closes < when(fills[1], "processed_at") < closes + MINUTE


@lean
def test_an_order_no_price_came_for_expires_with_its_line_and_alert(session: Session) -> None:
    day = session.opens.date().isoformat()
    order = session.order("SYNN", "moo")
    assert (order["status"], order["fill_quantity"]) == ("canceled", 0)
    (line,) = [line for line in session.index if line["kind"] == "expired"]
    assert (line["order_id"], line["symbol"], line["quantity"], line["session"], line["status"]) == (
        order["order_id"], "SYNN", 10, day, "canceled")
    assert when(line, "processed_at") >= session.opens + timedelta(minutes=6)  # the close and the two-minute wait
    assert [a["message"] for a in session.alerts if a["kind"] == "never_filled"] == [
        f"SYNN: the order to buy 10 shares at the open on {day} was never filled, and it expired at the close. "
        "SigmaRail got no live price for SYNN during that session. The order isn't carried over: the strategy's "
        "next decision decides whether to place a new one. You don't need to do anything."]
    assert not [a for a in session.alerts if a["kind"] in ("price_source", "never_filled_failing")]


@lean
def test_a_purchase_that_needs_an_unfilled_sales_money_is_recorded_as_rejected(session: Session) -> None:
    bought = when(session.order("SYNB", "moo")["events"][-1], "processed_at")
    waiting, refused = session.order("SYNW", "limit_day"), session.order("SYNR", "limit_day")
    assert waiting["events"][0]["status"] == "pending"  # LEAN accepted it before the open
    for order in (waiting, refused):
        assert (order["status"], order["fill_quantity"]) == ("rejected", 0)
        assert "Insufficient buying power" in order["events"][-1]["message"]
        assert when(order["events"][-1], "processed_at") >= bought


@lean
def test_a_sales_money_is_spendable_when_the_account_type_says(session: Session) -> None:
    money = {m["at"]: (m["cash"], m["unsettled"]) for m in session.of("money")}
    model = session.one("money", at="after the close")["model"]
    if session.account_type == "cash":
        assert model == "DelayedSettlementModel"
        assert money == {"after the close": (7_988.0, 1_900.0), "05:59": (7_988.0, 1_900.0), "06:00": (9_888.0, 0.0)}
    else:
        assert model == "ImmediateSettlementModel"
        assert money == dict.fromkeys(("after the close", "05:59", "06:00"), (9_888.0, 0.0))
    assert session.one("account")["shares"] == 0


@lean
def test_leans_log_holds_no_key(session: Session) -> None:
    """CI uploads the log after a failure."""
    assert "BacktestingTransactionHandler" in session.log  # LEAN lists its handlers at the start
    assert KEYS.key_id not in session.log
    assert KEYS.secret_key not in session.log


@pytest.fixture(scope="module")
def restart(tmp_path_factory: pytest.TempPathFactory) -> tuple[Start, dict[str, Any], list[dict[str, Any]]]:
    """Both containers' records, the account the first one left, and the index of the two."""
    wait_for_midnight("restart")
    work = tmp_path_factory.mktemp("paper-minutes-restart")
    copy_data(work)
    opens, closes = session_times(datetime.now(timezone.utc), RESTART_SESSION)
    write_market_hours(work / MARKET_HOURS, "America/New_York", opens, closes.strftime("%H:%M:%S"))
    saved: dict[str, Any] = {}
    for stage in ("before", "after"):
        folder, launch = start(work, "cash", again=stage == "after")
        make_it_the_proof(folder, launch.config, "lean_paper_restart.py")
        name = container_name("paper-minutes")
        records, log = run_lean(command_of(launch, name), name, stage=f"restart, {stage}", limit=RESTART_LIMIT,
                                work=work, results=folder.output)
        saved = saved or json.loads((folder.output / ACCOUNT_FILE).read_text())
    return (Start(records, log, opens, opens.replace(tzinfo=NEW_YORK).astimezone(timezone.utc)), saved,
            lines(folder.output / "sessions" / "index.json"))


@lean
def test_a_restart_continues_from_the_account_a_crash_left(restart) -> None:
    ran, saved, index = restart
    before, after = ran.one("account", at="before the crash"), ran.one("account", at="after the restart")
    settles = datetime.combine(ran.opens.date() + timedelta(days=1), datetime.min.time()) + timedelta(hours=6)
    assert (saved["cash"], saved["unsettled"]) == (6_987.0, [{"amount": 900.0, "settles_at": settles.isoformat()}])
    facts = ("cash", "unsettled", "holdings", "working", "lean_open_orders")
    assert {k: after[k] for k in facts} == {k: before[k] for k in facts}
    assert [after[k] for k in ("cash", "unsettled", "holdings", "lean_open_orders")] == [
        6_987.0, 900.0, {"SYNB": [100.0, 20.10]}, 2]
    day = ran.opens.date().isoformat()
    assert [order[:5] for order in after["working"]] == [
        ["SYNB", "protective_stop", -100, 15.00, day], ["SYNW", "limit_day", 10, None, day]]

    last = ran.one("account", at="after the fill")
    assert (last["cash"], last["unsettled"], last["holdings"]) == (
        6_796.0, 900.0, {"SYNB": [100.0, 20.10], "SYNW": [10.0, 19.00]})
    # A fill's line names its order, not its symbol: SYNB bought, SYNC bought and sold, SYNW bought.
    assert [(f["fill_quantity"], f["fill_price"]) for f in index if f["kind"] == "fill"] == [
        (100, 20.10), (100, 10.00), (-100, 9.00), (10, 19.00)]


# The parts that need no image.

@pytest.mark.parametrize("now, wait", [
    (datetime(2026, 12, 29, 4, 43, 59, tzinfo=timezone.utc), timedelta(0)),  # 23:43:59: ends at 23:59:59
    (datetime(2026, 12, 29, 4, 44, tzinfo=timezone.utc), timedelta(minutes=16)),
    (datetime(2026, 12, 29, 4, 59, 30, tzinfo=timezone.utc), timedelta(seconds=30)),
    (datetime(2026, 12, 29, 5, 0, tzinfo=timezone.utc), timedelta(0)),  # midnight
    (datetime(2026, 7, 2, 3, 50, tzinfo=timezone.utc), timedelta(minutes=10)),  # summer time: 23:50
])
def test_a_run_that_would_cross_midnight_waits_until_it_has_passed(now: datetime, wait: timedelta) -> None:
    assert wait_before_start(now) == wait
    opens, closes = session_times(now + wait)
    assert opens.date() == closes.date()



def test_the_session_is_four_minutes_in_new_york_and_never_crosses_midnight() -> None:
    # 15:00:20 UTC is 10:00:20 in New York; 75 s later is 10:01:35, so the next whole minute.
    assert session_times(datetime(2026, 12, 28, 15, 0, 20, tzinfo=timezone.utc)) == (
        datetime(2026, 12, 28, 10, 2), datetime(2026, 12, 28, 10, 6))
    with pytest.raises(RuntimeError, match="midnight"):
        session_times(datetime(2026, 12, 29, 4, 50, tzinfo=timezone.utc))  # 23:50


def test_the_restarts_minutes_reach_the_stop_first_and_the_limit_later() -> None:
    opens = datetime(2026, 12, 28, 15, 2, tzinfo=timezone.utc)
    url = "https://example.test/latest?symbols=SYNC%2CSYNW&feed=iex"
    lows = [{t: b["l"] for t, b in latest_bars(url, opens + n * MINUTE, opens, RESTART_BARS)["bars"].items()}
            for n in (2, 3, 6, 7, 20)]
    assert lows == [{"SYNC": 9.90, "SYNW": 20.00}, {"SYNC": 8.90, "SYNW": 20.00}, {"SYNC": 8.90, "SYNW": 20.00},
                    {"SYNC": 8.90, "SYNW": 18.90}, {"SYNC": 8.90, "SYNW": 18.90}]


def test_the_restart_is_the_runners_own_from_the_saved_account(tmp_path: Path) -> None:
    folder, _ = start(tmp_path, "cash")
    write_account(folder.output / ACCOUNT_FILE, {
        "deployment": "paper-minutes-cash", "run_package": folder.package()["hashes"]["package"],
        "saved_at": "2026-12-28T15:05:20+00:00", "last_session": "2026-12-28", "cash": 6_987.0,
        "unsettled": [{"amount": 900.0, "settles_at": "2026-12-29T06:00:00"}],
        "holdings": [{"ticker": "SYNB", "lean_id": "SYNB R735QTJ8XC9X", "quantity": 100, "average_price": 20.10,
                      "price": 20.30}],
        "prices": {}, "orders": [], "fills": [], "state": {}, "protection": None,
        "corporate_actions": {"through": "2026-12-28", "sessions": {}, "settled": {}, "stopped": [],
                              "far_session": None, "far": [], "opened": [], "unpriced": [], "unread": None,
                              "unreadable": {}, "unapplied": {}, "caught_up": [], "lines": []},
        "results_seq": 0, "close_priced": None})
    _, launch = start(tmp_path, "cash", again=True)
    config = json.loads(launch.config.read_text())
    assert json.loads(config["live-cash-balance"]) == [{"Amount": 6_987.0, "Currency": "USD"}]
    assert json.loads(config["live-holdings"]) == [
        {"symbol": {"value": "SYNB", "id": "SYNB R735QTJ8XC9X"}, "a": 20.10, "q": 100, "p": 20.30}]


def test_the_made_up_source_answers_with_the_latest_finished_minute() -> None:
    opens = datetime(2026, 12, 28, 15, 2, tzinfo=timezone.utc)
    url = "https://example.test/latest?symbols=SYNB%2CSYNN&feed=iex"
    assert latest_bars(url, opens + timedelta(seconds=59), opens) == {"bars": {}}
    assert latest_bars(url, opens + timedelta(seconds=130), opens) == {
        "bars": {"SYNB": {"t": "2026-12-28T15:03:00Z", "o": 20.30, "h": 20.35, "l": 18.90, "c": 19.60, "v": 1000}}}
    assert latest_bars(url, opens + timedelta(minutes=6), opens)["bars"]["SYNB"]["t"] == "2026-12-28T15:05:00Z"


@pytest.mark.parametrize("account_type", ["cash", "margin"])
def test_the_proof_runs_the_runners_own_project(tmp_path: Path, account_type: str) -> None:
    folder, launch = start(tmp_path, account_type)
    before = json.loads(launch.config.read_text())
    make_it_the_proof(folder, launch.config)
    config = json.loads(launch.config.read_text())
    package = load_run_package(folder.project / config["parameters"][LEAN_PARAMETER_PATH],
                               expected_package_hash=config["parameters"][LEAN_PARAMETER_SHA256])
    assert (package.run_spec.is_paper, package.run_spec.brokerage.account_type) == (True, account_type)
    assert json.loads(config["live-cash-balance"]) == [{"Amount": 10_000.0, "Currency": "USD"}]
    assert (folder.project / "sigmarail_lab" / "live" / "minute_prices.py").is_file()
    assert f"class {config['algorithm-type-name']}(" in (folder.project / "main.py").read_text()
    # Every setting but the one read from ClickHouse is the runner's.
    assert {k for k in before if before[k] != config.get(k)} == {"map-file-provider"} and set(config) == set(before)
    assert "ClickHouse" not in json.dumps({k: v for k, v in config.items() if not k.startswith("clickhouse-")})


def test_the_proofs_container_is_the_runners_without_a_network_or_the_live_label(tmp_path: Path) -> None:
    folder, launch = start(tmp_path, "cash")
    command = command_of(launch, "sigmarail-test-paper-minutes-1")
    engine_tmp = tmp_path / "engine" / "paper-minutes-cash"
    assert command[:command.index("-e")] == [
        "docker", "run", "--rm", "--name", "sigmarail-test-paper-minutes-1", "--network", "none",
        "--label", "org.sigmarail.purpose=test", "--label", "org.sigmarail.suite=paper-minutes"]
    assert {command[i + 1] for i, part in enumerate(command) if part == "-e"} == {
        "PYTHONPATH=/LeanCLI", "DOTNET_NOLOGO=true", "DOTNET_CLI_TELEMETRY_OPTOUT=true",
        "SIGMARAIL_PAPER_PRICE_SOURCE=alpaca_iex",
        "SIGMARAIL_ALPACA_CREDENTIALS_FILE=/Lean/Launcher/alpaca-data-key.json"}
    assert {command[i + 1] for i, part in enumerate(command) if part == "-v"} == {
        f"{folder.project}:/LeanCLI:rw", f"{folder.output}:/Results:rw", f"{folder.storage}:/Storage:rw",
        f"{tmp_path / 'data'}:/Lean/Data:rw", f"{tmp_path / 'monitor' / 'paper-minutes-cash'}:/Monitor:rw",
        f"{engine_tmp / 'engine-config.json'}:/Lean/Launcher/config.json:ro",
        f"{engine_tmp / 'alpaca-data-key.json'}:/Lean/Launcher/alpaca-data-key.json:ro"}
    assert command[command.index("--entrypoint"):] == [
        "--entrypoint", "timeout", launch.image, "--kill-after=10", "780",
        "dotnet", "QuantConnect.Lean.Launcher.dll", "--config", "/Lean/Launcher/config.json"]
