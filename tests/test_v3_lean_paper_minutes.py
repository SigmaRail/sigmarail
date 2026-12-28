"""Our paper algorithm on one-minute prices, in the pinned LEAN image (ADR 0150, ADR 0156; #1579).

``test_v3_lean_paper_broker.py`` shows what LEAN's paper broker does with LEAN's own fills. This
runs ours: the real ``Initialize``, schedule, fill model, protective stop, close step and records
(``tests/support/lean_paper_minutes.py``), with made-up prices and no network. A session of four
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

Run with ``SIGMARAIL_LEAN_SMOKE=1 SIGMARAIL_LEAN_IMAGE=<image> pytest tests/test_v3_lean_paper_minutes.py``.
It takes about 20 minutes, and can't start in the last quarter of an hour before midnight in New York.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from sigmarail_lab.v3.project_source import stage_v3_source
from sigmarail_lab.v3.run_package import (
    LEAN_PARAMETER_PATH, LEAN_PARAMETER_SHA256, build_run_package, load_run_package, write_run_package)
from tests.support.lean_v3 import trade_at_the_open
from tests.support.paper_minutes_feed import SESSION, latest_bars
from tests.test_v3_lean_paper_broker import (
    MARKET_HOURS, Start, copy_data, launch, lean, next_open, when, write_market_hours)

ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ROOT / "tests" / "support"
NEW_YORK = ZoneInfo("America/New_York")
MINUTE = timedelta(minutes=1)
#: From the start to the last step, with room: the open, the session, and the wait after the close.
RUN = timedelta(minutes=15)


def session_times(now: datetime) -> tuple[datetime, datetime]:
    """The session's open and close in New York time (no zone attached), for a start at ``now`` (UTC)."""
    local = now.astimezone(NEW_YORK).replace(tzinfo=None)
    if (local + RUN).date() != local.date():
        raise RuntimeError("this run would cross midnight in New York: start it after midnight there")
    opens = next_open(local)
    return opens, opens + SESSION


def stage(work: Path, account_type: str) -> dict[str, str]:
    """Write the project the container mounts; LEAN's parameters for it."""
    project = work / "project"
    stage_v3_source(ROOT, project)
    for name in ("__init__.py", "alpaca.py", "minute_prices.py"):
        target = project / "sigmarail_lab" / "live" / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "src" / "sigmarail_lab" / "live" / name, target)
    shutil.copyfile(SUPPORT / "lean_paper_minutes.py", project / "main.py")
    shutil.copyfile(SUPPORT / "paper_minutes_feed.py", project / "paper_minutes_feed.py")
    (project / "keys.json").write_text(json.dumps({"api_key": "synthetic", "api_secret": "synthetic"}))
    document = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
    package = build_run_package(
        trade_at_the_open(document), {},
        {"mode": "paper", "start": "2026-12-14", "cash": 10_000.0, "benchmark": "SPY",
         "costs": {"commission_per_share": 0, "commission_minimum": 1, "slippage_bps": 0},
         "brokerage": {"model": "default", "account_type": account_type}},
        {"kind": "sigmarail.universe_capture", "version": 2, "fields": ["ticker"], "members": {}})
    write_run_package(project / "run-package.json", package)
    return {LEAN_PARAMETER_PATH: "run-package.json", LEAN_PARAMETER_SHA256: package["hashes"]["package"],
            "deployment-id": f"paper-minutes-{account_type}"}


@dataclass(frozen=True)
class Session(Start):
    index: list[dict[str, Any]]  # sessions/index.json
    alerts: list[dict[str, Any]]  # alerts.jsonl
    account_type: str

    def order(self, symbol: str, order_type: str) -> dict[str, Any]:
        return self.one("order", symbol=symbol, order_type=order_type)


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture(scope="module", params=["cash", "margin"])
def session(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Session:
    work = tmp_path_factory.mktemp(f"paper-minutes-{request.param}")
    parameters = stage(work, request.param)
    copy_data(work)
    (work / "monitor").mkdir()
    opens, closes = session_times(datetime.now(timezone.utc))
    write_market_hours(work / MARKET_HOURS, "America/New_York", opens, closes.strftime("%H:%M:%S"))
    records, log = launch(
        work, suite="paper-minutes", stage=request.param, type_name="PaperMinutesProof", parameters=parameters,
        cash=10_000.0, holdings=[], limit=780,
        docker=["-v", f"{work / 'monitor'}:/Monitor", "-e", "SIGMARAIL_PAPER_PRICE_SOURCE=alpaca_iex",
                "-e", "SIGMARAIL_ALPACA_CREDENTIALS_FILE=/LeanCLI/keys.json"])
    return Session(records, log, opens, opens.replace(tzinfo=NEW_YORK).astimezone(timezone.utc),
                   lines(work / "results" / "sessions" / "index.json"), lines(work / "monitor" / "alerts.jsonl"),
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
    closes = session.opens + timedelta(minutes=4)
    fills = [line for line in session.index if line["kind"] == "fill"]
    assert [(f["order_id"], f["time"], f["fill_price"], f["fill_quantity"], f["fee"], f["status"], f["session"])
            for f in fills] == [
        (buy["order_id"], (session.opens + MINUTE).isoformat(), 20.10, 100, 1.0, "filled", session.opens.date().isoformat()),
        (stop["order_id"], closes.isoformat(), 19.00, -100, 1.0, "filled", session.opens.date().isoformat()),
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


# The parts that need no image.

def test_the_session_is_four_minutes_in_new_york_and_never_crosses_midnight() -> None:
    # 15:00:20 UTC is 10:00:20 in New York; 75 s later is 10:01:35, so the next whole minute.
    assert session_times(datetime(2026, 12, 28, 15, 0, 20, tzinfo=timezone.utc)) == (
        datetime(2026, 12, 28, 10, 2), datetime(2026, 12, 28, 10, 6))
    with pytest.raises(RuntimeError, match="midnight"):
        session_times(datetime(2026, 12, 29, 4, 50, tzinfo=timezone.utc))  # 23:50


def test_the_made_up_source_answers_with_the_latest_finished_minute() -> None:
    opens = datetime(2026, 12, 28, 15, 2, tzinfo=timezone.utc)
    url = "https://example.test/latest?symbols=SYNB%2CSYNN&feed=iex"
    assert latest_bars(url, opens + timedelta(seconds=59), opens) == {"bars": {}}
    assert latest_bars(url, opens + timedelta(seconds=130), opens) == {
        "bars": {"SYNB": {"t": "2026-12-28T15:03:00Z", "o": 20.30, "h": 20.35, "l": 18.90, "c": 19.60, "v": 1000}}}
    assert latest_bars(url, opens + timedelta(minutes=6), opens)["bars"]["SYNB"]["t"] == "2026-12-28T15:05:00Z"


@pytest.mark.parametrize("account_type", ["cash", "margin"])
def test_the_staged_project_holds_a_paper_package_and_the_price_source(tmp_path: Path, account_type: str) -> None:
    parameters = stage(tmp_path, account_type)
    project = tmp_path / "project"
    package = load_run_package(project / parameters[LEAN_PARAMETER_PATH],
                               expected_package_hash=parameters[LEAN_PARAMETER_SHA256])
    assert (package.run_spec.is_paper, package.run_spec.brokerage.account_type) == (True, account_type)
    assert (project / "sigmarail_lab" / "live" / "minute_prices.py").is_file()
    assert "class PaperMinutesProof(" in (project / "main.py").read_text()
