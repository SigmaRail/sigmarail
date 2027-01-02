"""The worker's answers to a backtest's requests (ADR 0159 rule 8).

``sigmarail_lab.v3.run_requests`` describes the files. An answer covers the date asked for and the
run's next sessions, :data:`BLOCK_SESSIONS` in all, so a stock held for long is asked for about once
a month. Its rows are the Universe query's fields for those tickers, ranked against each date's own
population (ADR 0041), its prices are LEAN's (``sigmarail.v3_run_prices``), and its files are
written the way the run's others are.

The same requests get the same answers in the same order, so a rerun on the same data ends with
the same index. An answer read after the data was loaded again stops the run (ADR 0159 rule 8).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from sigmarail_spec.document import load_document, param_values
from sigmarail_spec.lang.query import dump_query

from sigmarail.universe import universe_session_dates
from sigmarail.universe_v3 import run_held_rows_query, run_held_rows_range, why_not_by_range
from sigmarail.v3_capture import cost_rows, in_pieces
from sigmarail.v3_run_prices import next_session_splits, run_action_rows, run_bar_rows
from sigmarail.v3_session_capture import CAPTURE_DIR, canonical_bytes, run_marker
from sigmarail_lab.v3.durable_files import replace_file
from sigmarail_lab.v3.run_requests import FAILED, INDEX, file_hash, request_name

logger = logging.getLogger(__name__)

#: The sessions one answer covers: about a month.
BLOCK_SESSIONS = 21
POLL_SECONDS = 0.02
#: How long :meth:`RunAnswers.stop` waits for a statement under way.
STOP_SECONDS = 15.0


class DataLoadedDuringRun(RuntimeError):
    """The data was loaded again between the run's capture and an answer."""


class RunAnswers:
    """Answers one run's requests on a thread of its own, between :meth:`start` and :meth:`stop`.

    ``capture`` is the run package's (the fields and statement hash, without dates), ``connect``
    makes the ClickHouse client, at the first request, and ``index_hash`` is the staged index's.
    ``marker`` is ``run_marker`` read before the capture, and ``end`` the run's last date.
    """

    def __init__(self, project: Path, *, strategy: Mapping[str, Any], params: Mapping[str, Any],
                 capture: Mapping[str, Any], index_hash: str, connect: Callable[[], Any],
                 marker: str, end: str) -> None:
        self._folder = Path(project) / CAPTURE_DIR
        index = (self._folder / INDEX).read_bytes()
        if file_hash(index) != index_hash:
            raise ValueError("The index of the run's data files is not the one that was staged.")
        self._written = hashlib.sha256(index)
        self._dates = [json.loads(line)["date"] for line in index.splitlines()]
        doc = load_document(dict(strategy))
        self._query, self._values = dump_query(doc.universe.query), param_values(doc, dict(params))
        self._common = {name: value for name, value in capture.items()
                        if name in ("kind", "version", "fields", "cost_fields", "query_sql_hash")}
        self._connect, self._client = connect, None
        self._marker, self._end = marker, end
        self._read_marker = lambda client: run_marker(client, strategy, capture.get("cost_fields") or (), end)
        self._sessions: list[str] = []
        self._by_range = False
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, name="run-answers", daemon=True)

    @property
    def index_hash(self) -> str:
        """The hash of every index line the worker has written, staged and answered."""
        return "sha256:" + self._written.hexdigest()

    def start(self) -> RunAnswers:
        self._thread.start()
        return self

    def stop(self) -> None:
        """Answer nothing more. Returns once the thread has ended, or after :data:`STOP_SECONDS`."""
        self._stopping.set()
        if not self._thread.ident:
            return  # never started
        self._thread.join(STOP_SECONDS)
        if self._thread.is_alive():
            logger.warning("A run's request was still being read when the run ended")

    def check_data_unchanged(self) -> None:
        """Raise :class:`DataLoadedDuringRun` if the run's data was loaded again since its capture.
        Call it once the run has finished: LEAN read prices up to then, and may have asked nothing."""
        client = self._connect()
        try:
            if self._read_marker(client) != self._marker:
                raise DataLoadedDuringRun("The data was loaded again while the run was under way.")
        finally:
            client.close()

    def _run(self) -> None:
        number = 1
        try:
            while not self._stopping.is_set():
                path = self._folder / f"{request_name(number)}.json"
                if not path.exists():
                    self._stopping.wait(POLL_SECONDS)
                    continue
                self._answer(number, json.loads(path.read_bytes()))
                number += 1
        except Exception as exc:
            # The run stops with this reason. The type only: a message can name a host.
            logger.exception("Could not answer request %s of a run", number)
            reason = f"{type(exc).__module__}.{type(exc).__qualname__}"
            try:
                replace_file(self._folder / FAILED, canonical_bytes({"request": number, "reason": reason}))
            except OSError:
                logger.exception("Could not write why request %s failed", number)
        finally:
            if self._client is not None:
                self._client.close()

    def _answer(self, number: int, request: Mapping[str, Any]) -> None:
        if request["request"] != number:
            raise ValueError(f"{request_name(number)}.json holds request {request['request']}")
        place = self._dates.index(request["date"])
        sections = self._read(self._dates[place:place + BLOCK_SESSIONS], request["tickers"])
        # After the read, so a load during it is seen too.
        if self._read_marker(self._client) != self._marker:
            raise DataLoadedDuringRun("The data was loaded again while the run was under way.")
        if self._stopping.is_set():
            return
        (self._folder / request_name(number)).mkdir()
        lines = []
        for day in sections["others"]:
            data = canonical_bytes({**self._common, "members": {day: []}, "classification": {},
                                    **{name: {day: by_date[day]} for name, by_date in sections.items()}})
            with (self._folder / request_name(number) / f"{day}.json").open("xb") as handle:
                handle.write(data)
            lines.append(canonical_bytes({"date": day, "request": number, "sha256": file_hash(data)}) + b"\n")
        added = b"".join(lines)
        with (self._folder / INDEX).open("ab") as index:
            index.write(added)
        self._written.update(added)
        # Last: the engine reads the index and the files only once this is here.
        replace_file(self._folder / f"{request_name(number)}.answer.json",
                     canonical_bytes({"request": number, "sha256": self.index_hash}))

    def _read(self, dates: list[str], tickers: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Each capture section of ``dates`` for ``tickers``: ``{section: {date: {ticker: value}}}``."""
        if self._client is None:
            self._client = self._connect()
            self._sessions = sorted(universe_session_dates(through=self._dates[-1], client=self._client))
            self._by_range = why_not_by_range(self._query, self._values) is None
        client, tickers = self._client, sorted(tickers)

        def read_date(day: str) -> dict[str, Any]:
            rows = run_held_rows_query(self._query, day, tickers, self._values, client=client, in_order=True)
            return {str(row["ticker"]): row for row in rows}

        def read(days: list[str]) -> dict[str, dict[str, Any]]:
            return run_held_rows_range(self._query, days[0], days[-1], tickers, self._values, client=client)

        others: dict[str, Any] = {}
        if self._by_range:
            for days, found in in_pieces(dates, read, read_date):
                others.update((day, found.get(day, {})) for day in days)
        else:
            others = {day: read_date(day) for day in dates}
        asked = {day: tickers for day in dates}
        costs = self._common.get("cost_fields")
        priced = cost_rows(asked, list(costs), client=client) if costs else None
        return {"others": others, "bars": run_bar_rows(asked, client=client),
                "actions": run_action_rows(asked, self._sessions, client=client),
                "next_splits": next_session_splits(asked, [*self._sessions, self._end], client=client),
                **({} if priced is None else {"cost_rows": {day: priced.get(day, {}) for day in dates}})}


__all__ = ["BLOCK_SESSIONS", "DataLoadedDuringRun", "RunAnswers"]
