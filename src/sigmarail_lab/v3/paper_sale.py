"""Stop and sell inside a paper deployment's own account (ADR 0150 rule 4, #1582).

The runner asks with a file in the deployment's output folder; the engine, which is the only thing
that can trade in its simulated account, answers with another once the saved account shows the
sale. One writer per file: the runner writes and removes the request, the engine writes the result.

* Waiting orders and protective stops are cancelled, and no new decision is made.
* Each holding is sold once for a request, by a market order placed during a regular session with a
  whole minute still to come: it fills at that minute's open, as any paper market order does.
* A sale no price came for expires after the close with every other paper order, and its shares
  are reported unsold. So are the shares a fill limit left.
* Everything a restart needs is in the saved account: the sale's orders carry the request in their
  tag, so a ticker is never sold twice for one request.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sigmarail_lab.v3 import account_file
from sigmarail_lab.v3.durable_files import replace_file, sync_folder
from sigmarail_lab.v3.order_records import is_open

REQUEST_FILE = "sell-request.json"
RESULT_FILE = "sell-result.json"
#: The tag of a sale's orders, followed by ``#`` and the request.
SALE_TAG = "v3:stop_and_sell"
CANCEL_REASON = "stop and sell: cancelled before everything is sold"
WITHDRAWN_REASON = "stop and sell: the request was withdrawn by a start"
UNREADABLE_KIND = "stop_and_sell"
UNREADABLE = (
    "SigmaRail's engine found a request to stop and sell this strategy that it can't read, so it sold nothing and "
    "keeps running as before. The runner writes the request again within a minute. If this alert repeats, tell "
    "whoever runs the server.")


class SaleFileError(ValueError):
    """A request or result file that is there and can't be read."""


def _read(path: Path, keys: tuple[str, ...]) -> dict[str, Any] | None:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        document = json.loads(raw)
    except ValueError as exc:
        raise SaleFileError(f"{path.name} isn't JSON") from exc
    if not isinstance(document, dict) or any(key not in document for key in keys) or not (
            isinstance(document["request"], str) and document["request"]):
        raise SaleFileError(f"{path.name} doesn't have {', '.join(keys)}")
    return document


def _bytes(document: dict[str, Any]) -> bytes:
    return json.dumps(document, separators=(",", ":"), sort_keys=True).encode("utf-8")


def write_request(output: Path, request: str, asked_at: str) -> None:
    replace_file(output / REQUEST_FILE, _bytes({"request": request, "asked_at": asked_at}))


def read_request(output: Path) -> str | None:
    """The request waiting in ``output``, or None. Raises :class:`SaleFileError`."""
    document = _read(output / REQUEST_FILE, ("request",))
    return None if document is None else document["request"]


def read_result(output: Path) -> dict[str, Any] | None:
    """The engine's answer: ``request``, and ``sold`` and ``unsold`` as ticker -> shares."""
    document = _read(output / RESULT_FILE, ("request", "sold", "unsold"))
    if document is not None and not all(isinstance(document[key], dict) for key in ("sold", "unsold")):
        raise SaleFileError(f"{RESULT_FILE} doesn't say what was sold")
    return document


def clear(output: Path) -> bool:
    """Remove the request, then its result. True when there was either."""
    found = False
    for name in (REQUEST_FILE, RESULT_FILE):
        path = output / name
        if path.exists():
            path.unlink()
            found = True
    if found:
        sync_folder(output)
    return found


class Sale:
    """The engine's side. ``algorithm`` is the LEAN algorithm, ``account`` its paper account."""

    def __init__(self, algorithm: Any, account: Any) -> None:
        self.algorithm, self.account = algorithm, account
        self.request: str | None = None
        #: The request whose result is written.
        self.finished: str | None = None
        self.unreadable = False
        #: Tickers LEAN refused a sale of, with no order: not asked again for this request.
        self.refused: set[str] = set()

    @property
    def selling(self) -> bool:
        return self.request is not None

    def read(self) -> None:
        """Look for the request. One that can't be read changes nothing, and alerts once."""
        output = self.account.output
        try:
            request = read_request(output)
            if request is not None and request != self.request:
                result = read_result(output)  # a restart after the answer was written
                if result is not None and result["request"] == request:
                    self.finished = request
        except SaleFileError:
            if not self.unreadable:
                self.algorithm._alert(UNREADABLE_KIND, UNREADABLE)
            self.unreadable = True
            return
        self.unreadable = False
        if request != self.request:
            self.refused = set()
        self.request = request

    def step(self, protection: Any) -> None:
        """One minute of the sale, under the protection's lock."""
        algorithm, desk = self.algorithm, protection.desk
        open_orders = desk.open_orders()
        if self.request is None:
            for order in open_orders:  # a start withdrew the request: what hasn't filled doesn't
                if order.tag.startswith(SALE_TAG + "#") and not self._cancelling(order):
                    desk.cancel(order.order_id, WITHDRAWN_REASON)
            return
        if self.finished == self.request:
            return
        tag = f"{SALE_TAG}#{self.request}"
        busy = set()
        for order in open_orders:
            busy.add(order.ticker)
            if order.tag == tag or self._cancelling(order):
                continue
            if order.is_stop:
                protection.cancel_stop(order.order_id, CANCEL_REASON)  # False: asked again next minute
            else:
                desk.cancel(order.order_id, CANCEL_REASON)
        tried = {record["symbol"] for record in algorithm._orders.values() if record.get("tag") == tag} | self.refused
        unsold, waiting, placed = {}, bool(busy), False
        for ticker in desk.tickers():
            held = desk.held(ticker)
            if held == 0 or ticker in busy:
                continue
            if ticker in tried or held < 0:
                unsold[ticker] = held
            elif not algorithm._sale_can_be_placed():
                waiting = True
            elif desk.sell_all(ticker, held, tag) is None:
                self.refused.add(ticker)
                unsold[ticker] = held
            else:
                waiting = placed = True
        if placed:
            self.account.save()  # a restart places the saved order again; one never saved never filled
        if not waiting:
            self._finish(tag, unsold)

    def _cancelling(self, order: Any) -> bool:
        return bool((self.algorithm._orders.get(order.order_id) or {}).get("cancel_requested"))

    def _finish(self, tag: str, unsold: dict[str, int]) -> None:
        """Write the answer, only once the saved account shows it: what is unsold and nothing else
        held, and no order waiting. Until then the next minute tries again."""
        account = self.account
        account.save()
        try:
            saved = account_file.read_account(account.output, deployment=account.deployment,
                                              run_package=account.run_package)
        except account_file.AccountFileError:
            return
        if saved is None or {h["ticker"]: h["quantity"] for h in saved["holdings"]} != unsold or any(
                is_open(record) for record in saved["orders"]):
            return
        sold: dict[str, int] = {}
        for record in self.algorithm._orders.values():
            if record.get("tag") == tag and record.get("fill_quantity"):
                sold[record["symbol"]] = sold.get(record["symbol"], 0) + abs(int(record["fill_quantity"]))
        replace_file(account.output / RESULT_FILE, _bytes({
            "request": self.request, "finished_at": saved["saved_at"], "sold": sold, "unsold": unsold}))
        self.finished = self.request
