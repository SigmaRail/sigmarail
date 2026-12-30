"""Compare a component fill with ``screener_price_tech_daily``, field by field (#1682). It writes nothing.

    python -m sigmarail.component_compare --run 1871234567890123456

For the stocks and dates of each batch the run built, it reads both tables with ``FINAL`` and reports
rows missing from the component table, rows only it holds, keys it holds twice, and for each field the
number of different values and the largest difference. Values must be equal, not close.

The present table can be behind its own sources. So in a batch with differences the present table's
transform is run again: where the component has the value that gives, the present table is behind, and
the difference is listed and passes. One correction is expected: ``classification_pit`` is false where
a stock's label is the 1970 seed's (ADR 0047 rule 4), and the present table has it true. Those rows are
counted and pass. Every other difference fails. The exit code is 0 when all pass.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .build_id import build_id_text
from .component_fill import (
    MAX_MEMORY_GB,
    PRESENT,
    Batch,
    FillError,
    batches,
    memory_settings,
    output_columns,
    specs_of,
    stored_targets,
)
from .config import create_shared_parser, process_shared_args
from .database import get_client
from .fingerprints import quote_string
from .transform_sql import TransformSpec, view_call

MISSING, EXTRA, TWICE = "missing row", "extra row", "row held twice"
#: How many tickers a line names.
NAMED = 5
#: The field whose value the component corrects, and where: the present transform calls a label from the
#: 1970 seed point-in-time, because the seed's date and its read date can both be 1970-01-01.
CORRECTED = "classification_pit"
SEED_DATE = "toDate('1970-01-01')"


@dataclass
class Difference:
    """One field's differences, or one kind of row difference, over the whole table."""

    values: int = 0
    behind: int = 0  # of these, how many are the present table's: it is behind its sources
    expected: int = 0  # and how many are the correction of CORRECTED
    largest: Optional[float] = None
    where: Optional[Tuple[str, Any]] = None  # the largest one's ticker and date, or any one's
    tickers: Set[str] = field(default_factory=set)

    @property
    def explained(self) -> bool:
        return self.values == self.behind + self.expected

    def add(self, values: int, behind: int, expected: int, largest: Optional[float], where: Tuple[str, Any],
            tickers: Sequence[str]) -> None:
        self.values += values
        self.behind += behind
        self.expected += expected
        self.tickers.update(tickers)
        if self.where is None or (largest is not None and (self.largest is None or largest > self.largest)):
            self.largest, self.where = largest, where


@dataclass
class Report:
    target: str
    rows: int = 0
    present_rows: int = 0
    found: Dict[str, Difference] = field(default_factory=dict)
    unfinished: int = 0

    @property
    def passed(self) -> bool:
        return self.rows > 0 and not self.unfinished and all(d.explained for d in self.found.values())

    def lines(self) -> List[str]:
        lines = [f"{self.target}: {self.rows:,} rows, {self.present_rows:,} in {PRESENT}"]
        for name, d in sorted(self.found.items()):
            named = ", ".join(sorted(d.tickers)[:NAMED]) + (", ..." if len(d.tickers) > NAMED else "")
            size = "" if d.largest is None else f", largest difference {d.largest:g}"
            expected = f", {d.expected:,} expected (the label is the 1970 seed's)" if d.expected else ""
            lines.append(f"  {name}: {d.values:,} different, {d.behind:,} because the present table is behind"
                         f"{expected}{size} ({d.where[0]} {d.where[1]}); {len(d.tickers):,} stocks: {named}")
        if self.unfinished:
            lines.append(f"  {self.unfinished} batches of the run are not built and were not compared")
        if not self.rows:
            lines.append("  no rows to compare")
        lines.append(f"{self.target}: {'PASS' if self.passed else 'FAIL'}")
        return lines


def compare_sql(spec: TransformSpec, batch: Batch, present: Optional[TransformSpec] = None) -> str:
    """One batch's differences by kind, with a first row of kind '' that counts the rows.

    ``present`` adds the present table's rows as its transform gives them now; without it no
    difference counts as the present table being behind."""
    fields = [c for c in output_columns(spec) if c not in ("ticker", "date")]
    # Text makes unknown equal to unknown and NaN equal to NaN, and shows every other difference.
    # A flag is false or true in a stored table and 0 or 1 from the view, so it goes by number.
    values = "[" + ", ".join(
        f"transform(ifNull(toString({c}), '\\\\N'), ['false', 'true'], ['0', '1'])" for c in fields) + "]"
    names = "[" + ", ".join(quote_string(c) for c in fields) + "]"
    sides = [f"{spec.target} FINAL WHERE {batch.scope()}", f"{PRESENT} FINAL WHERE {batch.scope()}"]
    if present:
        # The view returns some columns under a source's name, so its columns go by position: the
        # empty first part names them.
        columns = ", ".join(present.columns)
        sides.append(f"(SELECT {columns} FROM {PRESENT} WHERE 0 "
                     f"UNION ALL SELECT * FROM {view_call(present, batch.params())})")
    rows = " UNION ALL ".join(
        f"SELECT {side} AS side, ticker, date, {values} AS held FROM {source}" for side, source in enumerate(sides))
    corrects = CORRECTED in fields
    # The stocks with a seed, and the date of each one's first label after it (1970-01-01 for none).
    seeds = f"""
                LEFT JOIN (
                    SELECT ticker, minIf(date, date > {SEED_DATE}) AS first_label
                    FROM ticker_classification_daily WHERE ticker IN ({batch.work.tickers()})
                    GROUP BY ticker HAVING min(date) = {SEED_DATE}
                ) AS s ON s.ticker = k.ticker""" if corrects else ""
    seed_only = f"s.ticker != '' AND (s.first_label = {SEED_DATE} OR s.first_label > k.date)" if corrects else "0"
    return f"""
        SELECT kind, count(), countIf(behind), countIf(expected), max(gap), argMax((ticker, date), ifNull(gap, -1)),
               groupUniqArray(ticker), sum(n_component), sum(n_present)
        FROM (
            SELECT k.ticker AS ticker, k.date AS date, n_component, n_present,
                   arrayJoin(arrayConcat([''], kinds)) AS kind,
                   indexOf({names}, kind) AS i,
                   if(i = 0, NULL, abs(toFloat64OrNull(component[i]) - toFloat64OrNull(present[i]))) AS gap,
                   kind = {quote_string(CORRECTED)} AND ({seed_only}) AS from_seed,
                   from_seed AND component[i] = '0' AND present[i] = '1' AS expected,
                   multiIf(kind = '', 0, kind = {quote_string(TWICE)}, 0, from_seed, 0,
                           i = 0, {int(bool(present))} AND (n_component > 0) = (n_fresh > 0),
                           n_fresh > 0 AND component[i] = fresh[i]) AS behind
            FROM (
                SELECT ticker, date,
                       countIf(side = 0) AS n_component, countIf(side = 1) AS n_present, countIf(side = 2) AS n_fresh,
                       anyIf(held, side = 0) AS component, anyIf(held, side = 1) AS present,
                       anyIf(held, side = 2) AS fresh,
                       arrayConcat(
                           if(n_component > 1, [{quote_string(TWICE)}], []),
                           multiIf(n_component = 0 AND n_present > 0, [{quote_string(MISSING)}],
                                   n_component > 0 AND n_present = 0, [{quote_string(EXTRA)}],
                                   arrayFilter((name, a, b) -> a != b, {names}, component, present))) AS kinds
                FROM ({rows})
                GROUP BY ticker, date
                HAVING n_component + n_present > 0
            ) AS k{seeds}
        )
        GROUP BY kind ORDER BY kind"""


def compare(client: Any, build_id: int, settings: Dict[str, Any]) -> List[Report]:
    """Compare every batch the run built, table by table."""
    build = build_id_text(build_id)
    targets = stored_targets(client, build)
    specs = specs_of([*targets, PRESENT])
    reports = []
    for target in targets:
        report = Report(target, unfinished=len(batches(client, build, target, done=False)))
        for batch in batches(client, build, target, done=True):
            found = client.query(compare_sql(specs[target], batch), settings=settings).result_rows
            if len(found) > 1:
                found = client.query(compare_sql(specs[target], batch, specs[PRESENT]), settings=settings).result_rows
            for kind, values, behind, expected, largest, where, tickers, rows, present_rows in found:
                if kind:
                    report.found.setdefault(kind, Difference()).add(
                        values, behind, expected, largest, where, tickers)
                else:
                    report.rows += rows
                    report.present_rows += present_rows
        reports.append(report)
    return reports


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(parents=[create_shared_parser()], description=__doc__.split("\n", 1)[0])
    parser.add_argument("--run", type=int, required=True, help="The number the fill printed.")
    parser.add_argument("--max-memory-gb", type=float, default=MAX_MEMORY_GB,
                        help=f"The most memory a query may use (default {MAX_MEMORY_GB:g}).")
    args = parser.parse_args(argv)
    process_shared_args(args)
    try:
        reports = compare(get_client(), args.run, memory_settings(args.max_memory_gb))
    except FillError as error:
        print(error, file=sys.stderr)
        return 2
    for report in reports:
        print("\n".join(report.lines()), flush=True)
    return 0 if all(report.passed for report in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
