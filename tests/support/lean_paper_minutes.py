"""The algorithm tests/test_v3_lean_paper_minutes.py runs inside the pinned LEAN image.

It is our own paper algorithm: its ``Initialize``, its schedule, its fill model, its protective
stop and its records. Only three things differ. The price source's answers are made up
(``paper_minutes_feed``), the tickers are subscribed here, and the orders are placed here rather
than by a decision. Each fact the test checks is one JSON line in ``/Results/records.jsonl``.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_project_root = str(Path(__file__).resolve().parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from AlgorithmImports import *  # noqa: E402,F403

from paper_minutes_feed import BARS, latest_bars  # noqa: E402
from sigmarail_lab.live.alpaca import Keys  # noqa: E402
from sigmarail_lab.live.minute_prices import MinutePriceSource  # noqa: E402
from sigmarail_lab.v3.decision import OrderIntent  # noqa: E402
from sigmarail_lab.v3.lean_algorithm import SigmaRailV3Algorithm as _SigmaRailV3Algorithm  # noqa: E402

NEW_YORK = "America/New_York"


class SigmaRailV3Algorithm(_SigmaRailV3Algorithm):  # the name the runner gives LEAN
    SEEDS = {"SYNB": 20.00, "SYNN": 30.00, "SYNW": 20.00, "SYNR": 20.00}
    BARS = BARS

    def Initialize(self):
        super().Initialize()  # reads the real price source's settings; the made-up one replaces it
        for ticker in self.SEEDS:
            if ticker not in self._symbols:  # a restart has subscribed what the saved account needs
                self._symbols[ticker] = self._subscribe(ticker)
        self._price_source = MinutePriceSource("alpaca_iex", Keys("synthetic", "synthetic"), fetch=self.answer)
        self.proof_step = "seed"
        self.Schedule.On(self.DateRules.EveryDay(self._anchor), self.TimeRules.Every(timedelta(seconds=5)),
                         self.proof_tick)

    def answer(self, request, timeout):
        return latest_bars(request.full_url, datetime.now(timezone.utc), self._todays_session()[1], self.BARS)

    def note(self, kind, **facts):
        wall = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        clock = self.UtcTime.replace(tzinfo=None).isoformat()
        with open("/Results/records.jsonl", "a", encoding="utf-8") as out:
            out.write(json.dumps({"kind": kind, "wall": wall, "clock": clock, **facts}) + "\n")

    def money(self):
        return {"cash": float(self.Portfolio.CashBook["USD"].Amount),
                "unsettled": float(self.Portfolio.UnsettledCashBook["USD"].Amount)}

    def place(self, *intents):
        """As a decision places its orders: under the protection's lock."""
        session = self.Time.date()
        self._live_protection().run(lambda: [self._submit(intent, session) for intent in intents])

    def proof_tick(self):
        self.note("tick", step=self.proof_step)
        orders = {(r["symbol"], r["order_type"]): r for r in list(self._orders.values())}
        if self.proof_step == "seed":
            now, opens, closes = self._todays_session()
            self.note("time", utc_offset=None if self.UtcTime.tzinfo is None else self.UtcTime.utcoffset().total_seconds(),
                      local_has_zone=self.Time.tzinfo is not None, local=self.Time.isoformat(),
                      new_york=datetime.now(ZoneInfo(NEW_YORK)).replace(tzinfo=None).isoformat(),
                      opens=opens.isoformat(), closes=closes.isoformat())
            self.seed_prices()
            self.proof_step = "orders"
        elif self.proof_step == "orders":
            self.place(OrderIntent("SYNB", 100, "moo", tag="proof buy", attach_stop=19.00),
                       OrderIntent("SYNN", 10, "moo", tag="proof no price"),
                       OrderIntent("SYNW", 450, "limit_day", tag="proof waiting", limit=19.00))
            self.proof_step = "refused"
        elif self.proof_step == "refused" and ("SYNB", "protective_stop") in orders:
            self.place(OrderIntent("SYNR", 450, "limit_day", tag="proof refused", limit=19.00))
            self.proof_step = "close"
        elif (self.proof_step == "close" and self._price_clock.settled
              and all(r["status"] not in ("pending", "partially_filled") for r in orders.values())):
            self.proof_step = "finished"
            self.finish(orders)

    def seed_prices(self):
        """LEAN refuses an order for a security without a price."""
        for ticker, price in self.SEEDS.items():
            self._set_lean_price(self._symbols[ticker], price)

    def finish(self, orders):
        for record in orders.values():
            self.note("order", **record)
        security = self.Securities[self._symbols["SYNB"]]
        model = security.SettlementModel
        self.note("money", at="after the close", model=type(model).__name__, **self.money())
        # LEAN's own loop makes this call every hour, but this run ends today: see the test's limits.
        tomorrow = self.Time.date() + timedelta(days=1)
        for hour, minute in ((5, 59), (6, 0)):
            local = datetime(tomorrow.year, tomorrow.month, tomorrow.day, hour, minute, tzinfo=ZoneInfo(NEW_YORK))
            utc = local.astimezone(timezone.utc).replace(tzinfo=None)
            model.Scan(ScanSettlementModelParameters(self.Portfolio, security, utc))
            self.note("money", at=f"{hour:02d}:{minute:02d}", **self.money())
        self.note("account", shares=float(security.Holdings.Quantity), **self.money())
        self.Quit("finished")
