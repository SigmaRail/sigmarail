"""The algorithm tests/test_v3_lean_paper_broker.py runs inside the pinned LEAN image.

LEAN has no price feed here: every bar is made up below and handed to the security with
``set_market_price``. Each fact the test checks is one JSON line in ``/Results/records.jsonl``.

The ticker is subscribed daily with raw prices, as ``lean_algorithm.py`` does. LEAN's default
fill model stays: ``SigmaRailDailyFillModel`` isn't used.

``stage`` = ``trade``: a market-on-open buy sent before the open, then two sell stops, then a
buy that needs the unsettled cash.
``stage`` = ``restart``: only that last buy, from the account the second start was given.
"""

import json
from datetime import datetime, timedelta, timezone

from AlgorithmImports import *

MINUTE = timedelta(minutes=1)
TICK_SECONDS = 5


class PaperBrokerProof(QCAlgorithm):
    def initialize(self):
        self.set_time_zone(self.get_parameter("time_zone"))
        self.set_brokerage_model(BrokerageName.DEFAULT, AccountType.CASH)
        self.set_benchmark(lambda _: 0)
        # No set_cash: the cash must come from the broker's own setting.
        self.security = self.add_equity(self.get_parameter("ticker"), Resolution.DAILY)
        self.security.set_data_normalization_mode(DataNormalizationMode.RAW)
        self.symbol = self.security.symbol
        self.security.set_fee_model(ConstantFeeModel(1))
        self.stage = self.get_parameter("stage")
        self.step = "seed"
        self.done_at = None
        self.fills = 0
        self.ticks = 0
        # The session opens at a time the test wrote into the market hours file.
        self.open = self.security.exchange.hours.get_next_market_open(self.time, False)
        self.note("start", next_open=self.open.isoformat(), symbol_id=str(self.symbol.id))
        self.schedule.on(
            self.date_rules.every_day(),
            self.time_rules.every(timedelta(seconds=TICK_SECONDS)),
            self.tick,
        )

    def note(self, kind, **facts):
        wall = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        clock = self.utc_time.replace(tzinfo=None).isoformat()  # LEAN gives this one a time zone
        with open("/Results/records.jsonl", "a", encoding="utf-8") as out:
            out.write(json.dumps({"kind": kind, "wall": wall, "clock": clock, **facts}) + "\n")

    def account(self):
        return {
            "cash": float(self.portfolio.cash_book["USD"].amount),
            "unsettled": float(self.portfolio.unsettled_cash_book["USD"].amount),
            "shares": float(self.security.holdings.quantity),
            "average_price": float(self.security.holdings.average_price),
        }

    def bar(self, name, start, open_, high, low, close):
        self.note("bar", name=name, start=start.isoformat())
        self.security.set_market_price(
            TradeBar(start, self.symbol, open_, high, low, close, 1000, MINUTE))

    def buy_with_unsettled_cash(self):
        # The limit is below the last price, 19.45, so the order can only wait or be refused.
        ticket = self.limit_order(self.symbol, 440, 19.00)
        self.note("order", name="spend", id=ticket.order_id)

    def tick(self):
        now = self.security.local_time
        self.ticks += 1
        # subscription_manager.subscriptions leaves out the feeds LEAN adds for itself; this doesn't.
        configs = self.subscription_manager.subscription_data_config_service
        self.note(
            "tick", local=now.isoformat(), step=self.step, tradable=bool(self.security.is_tradable),
            subscriptions=sorted(
                [str(c.resolution), bool(c.is_internal_feed)]
                for c in configs.get_subscription_data_configs(self.symbol, True)),
        )
        if self.stage == "restart":
            if self.ticks == 1:
                self.buy_with_unsettled_cash()
            elif self.ticks == 3:
                self.finish()
            return
        self.trade(now)

    def trade(self, now):
        """One step a tick. A bar is handed over only after its minute has ended."""
        if self.step == "seed":
            # LEAN refuses an order for a security without a price.
            self.bar("seed", now.replace(second=0, microsecond=0) - MINUTE, 20.00, 20.00, 20.00, 20.00)
            self.step = "buy"
        elif self.step == "buy":
            ticket = self.market_on_open_order(self.symbol, 100)
            self.note("order", name="open", id=ticket.order_id)
            self.step = "first bar"
        elif self.step == "first bar" and now >= self.open + MINUTE:
            self.bar("first", self.open, 20.10, 20.40, 20.05, 20.30)
            self.step = "stop"
        elif self.step == "stop" and self.fills and now.second:
            # Placed inside a minute, so that minute's bar starts before the stops and ends after.
            self.placed = now.replace(second=0, microsecond=0)
            for name, quantity, price in (("higher stop", -10, 19.70), ("stop", -40, 19.50)):
                ticket = self.stop_market_order(self.symbol, quantity, price)
                self.note("order", name=name, id=ticket.order_id)
            self.step = "second bar"
        elif self.step == "second bar" and now >= self.placed + MINUTE:
            self.bar("second", self.placed, 20.30, 20.35, 19.60, 19.90)
            self.step = "third bar"
        elif self.step == "third bar" and now >= self.placed + 2 * MINUTE:
            self.bar("third", self.placed + MINUTE, 19.80, 19.90, 19.40, 19.45)
            self.step = "watch"
            # The bar stays the latest one, so an order that isn't closed would fill again.
            self.done_at = now + timedelta(seconds=20)
        elif self.step == "watch" and now >= self.done_at:
            self.buy_with_unsettled_cash()
            self.step = "end"
        elif self.step == "end":
            self.finish()

    def finish(self):
        self.step = "finished"
        self.stage = "finished"
        self.note("account", **self.account())
        self.quit("finished")

    def on_order_event(self, event):
        if event.fill_quantity != 0:
            self.fills += 1
        self.note(
            "order event", id=event.order_id, status=str(event.status), message=str(event.message),
            quantity=float(event.fill_quantity), price=float(event.fill_price),
            fee=float(event.order_fee.value.amount),
        )

    def on_securities_changed(self, changes):
        for security in changes.removed_securities:
            self.note("removed", symbol=str(security.symbol))
