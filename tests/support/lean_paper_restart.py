"""The algorithm of the restart proof in tests/test_v3_lean_paper_minutes.py (#1580).

The same algorithm runs in two containers, one after the other, on one output folder. The first
buys, sells through a stop, and ends the process at once, as a crash does. The second places
nothing: it notes what our code and LEAN put back from the saved account, and waits for the order
that was still open to fill.
"""

import os

from AlgorithmImports import *  # noqa: F403

from lean_paper_minutes import OrderIntent
from lean_paper_minutes import SigmaRailV3Algorithm as _Proof
from paper_minutes_feed import RESTART_BARS

WORKING = ("pending", "partially_filled")


class SigmaRailV3Algorithm(_Proof):  # the name the runner gives LEAN
    SEEDS = {"SYNB": 20.00, "SYNC": 10.00, "SYNW": 20.00}
    BARS = RESTART_BARS

    def Initialize(self):
        super().Initialize()
        if self._account.saved is not None:
            self.proof_step = "restart"

    def status_of(self, symbol, order_type):
        return [r["status"] for r in list(self._orders.values())
                if (r["symbol"], r["order_type"]) == (symbol, order_type)]

    def note_account(self, at):
        held = {t: self.Portfolio[s] for t, s in self._symbols.items() if self.Portfolio[s].Invested}
        self.note("account", at=at, **self.money(),
                  holdings={t: [float(h.Quantity), float(h.AveragePrice)] for t, h in sorted(held.items())},
                  working=sorted([r["symbol"], r["order_type"], r["quantity"], r["stop"] if "stop" in r else None,
                                  r["submitted_for"], r["placed_at"]]
                                 for r in list(self._orders.values()) if r["status"] in WORKING),
                  lean_open_orders=len(list(self.Transactions.GetOpenOrders())))

    def proof_tick(self):
        self.note("tick", step=self.proof_step)
        if self.proof_step == "seed":
            self.seed_prices()
            self.proof_step = "orders"
        elif self.proof_step == "orders":
            self.place(OrderIntent("SYNB", 100, "moo", tag="proof held", attach_stop=15.00),
                       OrderIntent("SYNC", 100, "moo", tag="proof sold", attach_stop=9.00),
                       OrderIntent("SYNW", 10, "limit_day", tag="proof waiting", limit=19.00))
            self.proof_step = "crash"
        elif (self.proof_step == "crash" and self.status_of("SYNC", "protective_stop") == ["filled"]
              and self.status_of("SYNB", "protective_stop") == ["pending"]):
            self.proof_step = "crash now"  # the next step, so the fill's own save is over
        elif self.proof_step == "crash now":
            self.note_account("before the crash")
            os._exit(1)  # no OnEndOfAlgorithm, no last save
        elif self.proof_step == "restart" and self._account.resumed and not self._account.putting_back:
            self.note_account("after the restart")
            self.proof_step = "fill"
        elif self.proof_step == "fill" and self.status_of("SYNW", "limit_day") == ["filled"]:
            self.note_account("after the fill")
            self.proof_step = "finished"
            self.Quit("finished")
