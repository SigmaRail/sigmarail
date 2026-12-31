"""Stop and sell inside a paper deployment's own account (ADR 0150 rule 4, #1582).

The runner asks with a file in the deployment's output folder; the engine, which is the only thing
that can trade in its simulated account, answers with another once the saved account shows the
sale. One writer per file: the runner writes the request, the engine writes the result and the
session it is selling in, and the runner removes all three when the sale has ended or is taken back.
An answer is its request's only: it carries the request's id, and no other answer is ever read.

* Waiting orders and protective stops are cancelled, and no new decision is made.
* Each holding is sold once for a request, by a market order placed during a regular session with a
  whole minute still to come: it fills at that minute's open, as any paper market order does.
* A sale no price came for expires after the close with every other paper order, and its shares
  are reported unsold. So are the shares a fill limit left.
* A protective stop that can't be cancelled (its ticker gets no stop action that day, ADR 0012)
  holds the answer only until the session the sale ran in has closed: its shares are then reported
  unsold, with the stop still in place.
* A restart sells no ticker twice for one request: the sale's orders are in the saved account and
  carry the request in their tag. The session the sale ran in, and the stops that couldn't be
  cancelled in it, are in a file of their own, so an engine restarted after that session's close
  still answers then.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sigmarail_lab.v3 import account_file
from sigmarail_lab.v3.durable_files import replace_file, sync_folder
from sigmarail_lab.v3.order_records import is_open

REQUEST_FILE = "sell-request.json"
RESULT_FILE = "sell-result.json"
SESSION_FILE = "sell-session.json"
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


def read_progress(output: Path) -> tuple[int, bool]:
    """What the runner noted in the request waiting in ``output``: how many times it started the
    engine for the sale, and whether it said the sale waits for the extra engine. ``(0, False)``
    when there is no request, or one that can't be read."""
    try:
        document = _read(output / REQUEST_FILE, ("request", "asked_at")) or {}
    except SaleFileError:
        document = {}
    starts = document.get("starts")
    return (starts if type(starts) is int and starts > 0 else 0), document.get("waits_said") is True


def note_progress(output: Path, *, starts: int | None = None, waits_said: bool | None = None) -> None:
    """Keep the runner's own count in the request, so a runner that restarts goes on from it. The
    request and when it was asked stay as they are. Raises :class:`SaleFileError`."""
    document = _read(output / REQUEST_FILE, ("request", "asked_at"))
    if document is None:
        raise SaleFileError(f"{REQUEST_FILE} is missing")
    if starts is not None:
        document["starts"] = starts
    if waits_said is not None:
        document["waits_said"] = waits_said
    replace_file(output / REQUEST_FILE, _bytes(document))


def read_asked(output: Path) -> tuple[str, datetime] | None:
    """The request waiting in ``output`` and when it was asked, or None. Raises :class:`SaleFileError`."""
    document = _read(output / REQUEST_FILE, ("request", "asked_at"))
    if document is None:
        return None
    try:
        asked_at = datetime.fromisoformat(document["asked_at"])
    except (TypeError, ValueError) as exc:
        raise SaleFileError(f"{REQUEST_FILE} doesn't say when it was asked") from exc
    if asked_at.tzinfo is None:
        raise SaleFileError(f"{REQUEST_FILE} doesn't say when it was asked")
    return document["request"], asked_at


def read_request(output: Path) -> str | None:
    """The request waiting in ``output``, or None. Raises :class:`SaleFileError`."""
    asked = read_asked(output)
    return None if asked is None else asked[0]


def read_result(output: Path) -> dict[str, Any] | None:
    """The engine's answer: ``request``, ``sold`` and ``unsold`` as ticker -> shares, and ``stops``,
    the unsold tickers whose protective stop is still in place."""
    document = _read(output / RESULT_FILE, ("request", "sold", "unsold", "stops"))
    if document is not None and not (all(isinstance(document[key], dict) for key in ("sold", "unsold"))
                                     and isinstance(document["stops"], list)):
        raise SaleFileError(f"{RESULT_FILE} doesn't say what was sold")
    return document


def read_answer(output: Path, request: str | None) -> dict[str, Any] | None:
    """The engine's answer to ``request`` and to no other: None when there is no request, no
    answer, an answer to another request (one left by a sale that was withdrawn), or one that
    can't be read. The engine writes its answer again while the request stands."""
    if request is None:
        return None
    try:
        result = read_result(output)
    except SaleFileError:
        return None
    return result if result is not None and result["request"] == request else None


def _read_session(output: Path, request: str | None) -> tuple[date | None, set[str]]:
    """The session the engine noted for ``request``, and the tickers whose stop couldn't be cancelled
    in it. ``(None, set())`` when there is none, it is another request's, or it can't be read: the
    sale then waits for its next session, as it does before its first."""
    try:
        document = _read(output / SESSION_FILE, ("request", "session", "blocked")) if request is not None else None
        if document is None or document["request"] != request:
            return None, set()
        session, blocked = date.fromisoformat(document["session"]), document["blocked"]
    except (SaleFileError, TypeError, ValueError):
        return None, set()
    if not isinstance(blocked, list) or not all(isinstance(ticker, str) for ticker in blocked):
        return None, set()
    return session, set(blocked)


def clear(output: Path) -> bool:
    """Remove the request, then its result and its session. True when there was any."""
    found = False
    for name in (REQUEST_FILE, RESULT_FILE, SESSION_FILE):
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
        #: When the request was asked: a session whose decision time came after it had no decision
        #: because of the sale.
        self.asked_at: datetime | None = None
        #: The request whose result is written.
        self.finished: str | None = None
        self.unreadable = False
        #: Tickers LEAN refused a sale of, with no order: not asked again for this request.
        self.refused: set[str] = set()
        #: The day of the last regular session the request's sales could be placed in.
        self.session: date | None = None
        #: The tickers whose protective stop couldn't be cancelled in that session.
        self.blocked: set[str] = set()

    @property
    def selling(self) -> bool:
        return self.request is not None

    def read(self) -> None:
        """Look for the request, and for its answer. A request that can't be read changes nothing,
        and alerts once. An answer that can't be read, or is another request's, is no answer: it is
        written again."""
        output = self.account.output
        try:
            asked = read_asked(output)
        except SaleFileError:
            if not self.unreadable:
                self.algorithm._alert(UNREADABLE_KIND, UNREADABLE)
            self.unreadable = True
            return
        self.unreadable = False
        request, self.asked_at = asked or (None, None)
        if request != self.request:
            self.refused = set()
            self.session, self.blocked = _read_session(output, request)
        self.request = request
        self.finished = request if read_answer(output, request) is not None else None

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
        placeable, today = algorithm._sale_can_be_placed(), algorithm._now().date()
        noted = (self.session, set(self.blocked))
        if placeable and self.session != today:
            self.session, self.blocked = today, set()
        busy, stops = set(), {}
        for order in open_orders:
            if order.tag == tag or self._cancelling(order):
                busy.add(order.ticker)
            elif not order.is_stop:
                desk.cancel(order.order_id, CANCEL_REASON)
                busy.add(order.ticker)
            elif protection.cancel_stop(order.order_id, CANCEL_REASON):
                busy.add(order.ticker)
            else:  # asked again next minute
                stops[order.order_id] = order.ticker
                self.blocked.add(order.ticker)
        if self.session is not None and (self.session, self.blocked) != noted:
            replace_file(self.account.output / SESSION_FILE, _bytes({
                "request": self.request, "session": self.session.isoformat(), "blocked": sorted(self.blocked)}))
        # A stop that can't be cancelled holds the answer only until the sale's session has closed.
        over = self.session is not None and not placeable and algorithm._session_closed(self.session)
        kept = {order_id: ticker for order_id, ticker in stops.items() if over and ticker not in busy}
        busy |= set(stops.values()) - set(kept.values())
        tried = {record["symbol"] for record in algorithm._orders.values() if record.get("tag") == tag} | self.refused
        unsold, waiting, placed = {}, bool(busy), False
        for ticker in desk.tickers():
            held = desk.held(ticker)
            if held == 0 or ticker in busy:
                continue
            if ticker in tried or held < 0 or (over and ticker in self.blocked):
                unsold[ticker] = held
            elif not placeable:
                waiting = True
            elif desk.sell_all(ticker, held, tag) is None:
                self.refused.add(ticker)
                unsold[ticker] = held
            else:
                waiting = placed = True
        if placed:
            self.account.save()  # a restart places the saved order again; one never saved never filled
        if not waiting:
            self._finish(tag, unsold, kept)

    def _cancelling(self, order: Any) -> bool:
        return bool((self.algorithm._orders.get(order.order_id) or {}).get("cancel_requested"))

    def _finish(self, tag: str, unsold: dict[str, int], kept: dict[int, str]) -> None:
        """Write the answer, only once the saved account shows it: what is unsold and nothing else
        held, and no order waiting but the stops in ``kept``. Until then the next minute tries again."""
        account = self.account
        account.save()
        try:
            saved = account_file.read_account(account.output, deployment=account.deployment,
                                              run_package=account.run_package)
        except account_file.AccountFileError:
            return
        if saved is None or {h["ticker"]: h["quantity"] for h in saved["holdings"]} != unsold or any(
                is_open(record) and record["order_id"] not in kept for record in saved["orders"]):
            return
        sold: dict[str, int] = {}
        for record in self.algorithm._orders.values():
            if record.get("tag") == tag and record.get("fill_quantity"):
                sold[record["symbol"]] = sold.get(record["symbol"], 0) + abs(int(record["fill_quantity"]))
        replace_file(account.output / RESULT_FILE, _bytes({
            "request": self.request, "finished_at": saved["saved_at"], "sold": sold, "unsold": unsold,
            "stops": sorted(set(kept.values()))}))
        self.finished = self.request
