"""An owner for each row a load wrote (issue #1531, ADR 0142 rules 3 to 6 and rule 9 step 2).

After a full daily load has built ``ticker_identity``, ``judge_load`` gives each row the load wrote to the nine tables one
known security, or a placeholder with the reason. ``report_load`` writes that down and says whether the load counts
towards the five in a row that rule 9 asks for. The rules are the SQL of ``ticker_identity.py``, which the full report
runs too. Nothing is written to the database, and a failure here is only reported: the load goes on.

A row the vendor sent is the ticker's current holder's, whatever its date (rule 3). A row a rename moved in this load is
judged as the full report judges a stored one (rules 4 and 6). A placeholder's name is provisional: it is worked out from
this load's rows and the stored placeholders, and not from other stored rows no security owns yet.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import pandas as pd
from pandas.api.types import union_categoricals

from sigmarail import ticker_identity as identity
from sigmarail.price_reassign import PLACEHOLDER
from sigmarail.sharadar_client import read_vendor_csv
from sigmarail.ticker_identity import TABLES, Reading, VendorTable

#: The rows' files, by table.
Files = Mapping[str, Sequence[str]]
#: The renames a load finished, as (old name, new name, day), for ``prices`` and for ``fundamentals``.
Renames = Mapping[str, Sequence[Tuple[str, str, str]]]

#: A load that brought 2.58 million ``sf3`` rows took 189 seconds on staging, on two threads (issue #1531).
JUDGE_SECONDS = 900
QUERY_SECONDS = 240
#: One query is sent at most this many names, and stops taking more once it has this many rows.
NAMES_AT_ONCE, ROWS_AT_ONCE = 1_000, 200_000
OWNED = ("current_holder", *identity.OWNED)
#: A row with neither a security nor a placeholder that has its reason.
UNACCOUNTED = ("not_worked_out", "placeholder")
#: The code whose change starts the count again.
MATCHING_CODE = ("row_owners.py", "ticker_identity.py", "fundamentals_renames.py", "price_renames.py")
NEEDED_IN_A_ROW = 5
#: A quoted CSV field, or a whole field without quotes.
CSV_FIELD = re.compile(r'"(?:[^"]|"")*"|(?<![^,\r\n])[^,"\r\n][^,\r\n]*')
ROWS_READ_AT_ONCE = 500_000


def keys_in(table: VendorTable, files: Sequence[str]) -> pd.DataFrame:
    """The key of every row in the table's files, as the load stored it, by ticker. ``sent_sql`` drops the repeats."""
    columns = ["ticker", *table.key]
    frames = [frame for path in files if os.path.getsize(path) for frame in _read_keys(path, columns)]
    if not frames:
        return pd.DataFrame(columns=columns)
    keys = pd.DataFrame({c: union_categoricals([f[c] for f in frames], sort_categories=True) for c in columns})
    if keys["ticker"].isna().any():
        keys["ticker"] = keys["ticker"].cat.add_categories("").fillna("")
    return keys.sort_values("ticker", kind="stable")


def _read_keys(path: str, columns: Sequence[str]) -> List[pd.DataFrame]:
    """The file's key columns as text, in pieces. ClickHouse drops the spaces around a value only if it has no quotes."""
    frames = _pieces(path, columns)
    if any((c != c.str.strip(" \t")).any() for frame in frames for c in (frame[k].cat.categories for k in columns)):
        # pandas doesn't say which values were quoted, so the others lose their spaces before it reads them.
        with gzip.open(path, "rt", encoding="utf-8", newline="") if path.endswith(".gz") else open(
            path, encoding="utf-8", newline=""
        ) as file:
            text = CSV_FIELD.sub(lambda field: field[0] if field[0][0] == '"' else field[0].strip(" \t"), file.read())
        frames = _pieces(io.StringIO(text), columns)
    return frames


def _pieces(source: Any, columns: Sequence[str]) -> List[pd.DataFrame]:
    # Categories, because a quarter of ``sf3`` is millions of rows of a few thousand names. They are made from text:
    # pandas would guess a type for each file's, and those of a blank column would match no other file's.
    with read_vendor_csv(source, usecols=columns, dtype=object, chunksize=ROWS_READ_AT_ONCE) as pieces:
        return [_as_categories(piece) for piece in pieces if len(piece)]


def _as_categories(piece: pd.DataFrame) -> pd.DataFrame:
    piece = piece.astype("category")
    for column in piece:
        piece[column] = piece[column].cat.rename_categories(piece[column].cat.categories.astype(object))
    return piece


def distinct_keys(keys: pd.DataFrame, types: Mapping[str, str]) -> int:
    """How many different keys the files hold, counted here and not by the queries that judge them."""
    numbers = {c: keys[c].astype(object).astype(float).fillna(0) for c in keys if len(keys) and "Float" in types[c]}
    return int((~keys.assign(**numbers).duplicated()).sum())


def _parts(keys: pd.DataFrame) -> Iterator[pd.DataFrame]:
    """``keys`` in parts one query can take; a ticker's rows are all in one."""
    names = rows = start = 0
    for count in keys.groupby("ticker", sort=True, observed=True).size():
        if names and (names == NAMES_AT_ONCE or rows + count > ROWS_AT_ONCE):
            yield keys.iloc[start:start + rows]
            start, names, rows = start + rows, 0, 0
        names, rows = names + 1, rows + count
    if rows:
        yield keys.iloc[start:]


def _table_of(name: str, rows: pd.DataFrame, types: Mapping[str, str]) -> Any:
    """``rows`` as a table one query reads, in the stored table's own types."""
    from clickhouse_connect.driver.external import ExternalData

    return ExternalData(
        file_name=name, data=rows.to_csv(index=False).encode(), fmt="CSVWithNames",
        structure=[f"{column} {types[column]}" for column in rows.columns],
    )


def _key(table: VendorTable) -> str:
    return ", ".join(f"`{k}`" for k in table.key)


def sent_sql(table: VendorTable, moved: bool) -> str:
    """The keys judged at once: those in the files (``filed``), or those this load's renames moved and no file has.

    A moved row is picked by its rename (``moved_old``, ``moved_new``, ``moved_on``), never by when it was backed up.
    """
    if not moved:
        return "SELECT DISTINCT * FROM filed"
    source = f"source_table = '{table.name}' AND " if table.shared_backup else ""
    return f"""SELECT DISTINCT toString(new_ticker) AS ticker, {_key(table)} FROM {table.backup} AS b
    WHERE {source}reason = 'moved' AND (toString(b.ticker), toString(new_ticker), rename_date) IN (
        SELECT toString(old_ticker), toString(new_ticker), rename_date FROM {table.log} WHERE source_table = '{table.name}'
          AND (toString(old_ticker), toString(new_ticker), rename_date) IN (SELECT arrayJoin(
              arrayZip({{moved_old:Array(String)}}, {{moved_new:Array(String)}}, {{moved_on:Array(Date)}}))))
      AND (toString(new_ticker), {_key(table)}) NOT IN (SELECT toString(ticker), {_key(table)} FROM filed)"""


def stored_sql(table: VendorTable, moved: bool, backup: bool) -> str:
    """How many of the keys are stored. One that isn't is ``replaced`` if a rename backup has it under its ticker."""
    source = f"source_table = '{table.name}' AND " if table.shared_backup else ""
    key = f"(toString(ticker), {_key(table)})"

    def within(name: str, where: str = "") -> str:
        return f"{key} IN (SELECT toString(ticker), {_key(table)} FROM {name} WHERE {where}{identity.of_sent('ticker')})"

    return f"""WITH sent AS ({sent_sql(table, moved)})
SELECT count() AS keys, countIf(here) AS stored, countIf(NOT here AND backed_up) AS replaced,
       toString(maxIf(`date`, here)) AS last_day,
       groupArrayIf(5)((toString(ticker), toString(`date`)), NOT here AND NOT backed_up) AS missing
FROM (SELECT *, {within(table.name)} AS here, {within(table.backup, source) if backup else '0'} AS backed_up FROM sent)"""


def owners_sql(table: VendorTable, prices: Sequence[str], moved: bool, backup: bool) -> str:
    """The rows with those keys, by ticker, outcome and owner, with each day's count."""
    owned = identity._owned_sql(table, identity.of_sent, moved and backup, sent=True, new=not moved)
    return f"""WITH sent AS ({sent_sql(table, moved)}),
{identity._ctes(table, prices).removeprefix("WITH ")}
SELECT t AS ticker, outcome, owner, arraySort(groupArray((day, n))) AS days
FROM (
    SELECT t, outcome, owner, day, sum(c) AS n
    FROM (SELECT t, day, c, {identity.outcome_sql(table)} FROM ({owned}
    )) GROUP BY t, outcome, owner, day
) GROUP BY t, outcome, owner ORDER BY t, outcome, owner"""


def _holders(reading: Reading) -> Iterator[Dict[str, Any]]:
    """Each name's holders, as ``ticker_identity.HOLDER`` names what is known of them."""
    for piece in reading.by_name:
        columns = ["s", *identity.HOLDER]
        for row in zip(*(piece[f"holder_{column}"] for column in columns)):
            yield dict(zip(columns, row))


def _with_terms(reading: Reading, keys: Mapping[str, pd.DataFrame], moved: set) -> Reading:
    """``reading`` with ADR 0132's ownership terms read, for the names where a row could need them (rule 4, **Life**).

    Those are a name sent with a fundamentals row dated before its current holder's first price or quarter, and those of
    the securities whose fundamentals this load ``moved``.
    """
    first: Dict[str, str] = {}
    for table in TABLES:
        if not table.prices and len(keys[table.name]):
            for name, day in keys[table.name][["ticker", "date"]].drop_duplicates().astype(str).itertuples(index=False):
                first[name] = min(day, first.get(name, day))
    early = {h["s"] for h in _holders(reading) if h["current"] and h["s"] in first and first[h["s"]] < h["recorded"]}
    if not early and not moved:
        return reading
    narrow = identity.about(reading, early, moved)
    unexplained = identity.unexplained_names(narrow, identity.of_holders)
    return identity.with_terms(reading, identity.failing_terms(narrow, unexplained))


def _moved_by(reading: Reading, renames: Sequence[Tuple[str, str, str]]) -> set:
    """The securities that held both names of a rename."""
    names: Dict[str, set] = {}
    for piece in reading.by_security:
        for p, s in zip(piece["renamed_p"], piece["renamed_s"]):
            names.setdefault(p, set()).add(s)
    return {p for p, held in names.items() if any(old in held and new in held for old, new, _ in renames)}


def _refused(narrow: Reading, group: str, securities: set, spans: Optional[List[Dict[str, List[str]]]]) -> Dict[str, List[str]]:
    """The names of ``securities`` that rule 6 keeps apart, by the same tests as the full report's."""
    by_holder = None if group == "prices" else identity.unexplained_names(narrow, identity.of_holders)
    checked = identity.refused_renames(narrow, group, spans, {}, by_holder, securities)
    if not checked["ran"]:
        raise RuntimeError(f"the renames of this load could not be tested: {checked['why']}")
    apart = identity._refused_names(checked["refused"])
    return {"refused_p": [p for p, _ in apart], "refused_s": [s for _, s in apart]}


def _joined(before: date, after: date, table: VendorTable, ends: Sequence[date], owned: Sequence[date]) -> bool:
    """Whether an unmatched row on ``after`` continues a run whose last was on ``before`` (rule 5)."""
    gap = identity.GAP_DAYS if table.prices else identity.FUNDAMENTALS_GAP_DAYS
    return (after - before).days <= gap and not (
        any(before < day <= after for day in ends) or any(before < day < after for day in owned)
    )


def placeholders(
    table: VendorTable, ticker: str, unmatched: Sequence[date], stored: Sequence[Tuple[date, date, str]],
    ends: Sequence[date] = (), owned: Sequence[date] = (),
) -> Dict[date, str]:
    """The placeholder of each unmatched day of a ticker (rules 3 and 5).

    ``stored`` are the ticker's placeholders already stored, with their first and last day. A day that continues one
    gets it, before it or after; one that joins two gets the earlier. The others start a run named after its first day.
    """
    blocks = sorted([(day, day, "") for day in unmatched] + list(stored))
    found: Dict[date, str] = {}
    run: List[date] = []  # the days of a new run, until it is known to lead to a stored one
    name, last = "", None
    for first, until, held_by in blocks:
        joined = last is not None and _joined(last, first, table, ends, owned)
        if held_by:
            if joined:
                found.update((day, held_by) for day in run)
            name, run = held_by, []
        else:
            if not joined:
                name, run = f"{PLACEHOLDER}{table.name.upper()}:{ticker}:{first}", []
                run.append(first)
            elif run:
                run.append(first)
            found[first] = name
        last = until
    return found


def _place(
    table: VendorTable, groups: Sequence[Mapping[str, Any]], stored: Mapping[str, Sequence[Tuple[date, date, str]]],
    ends: Mapping[str, Sequence[date]],
) -> Dict[str, Any]:
    """One table's rows as the report counts them, and what each ticker's were given."""
    by_ticker: Dict[str, List[Mapping[str, Any]]] = {}
    for group in groups:
        by_ticker.setdefault(group["ticker"], []).append(group)
    secured, unknown, unaccounted, entries, review = Counter(), Counter(), Counter(), [], []
    new = set()
    for ticker, found in by_ticker.items():
        runs = stored.get(ticker, ())
        given: Dict[Tuple[str, str, str], Dict[date, int]] = {}
        waiting: List[Tuple[str, date, int]] = []
        for group in found:
            outcome, owner = group["outcome"], group["owner"]
            for day, rows in group["days"]:
                run = next((name for first, last, name in runs if first <= day <= last), "")
                if run:
                    what = ("placeholder", run, "stored_run")
                    if outcome in OWNED:
                        review.append({"ticker": ticker, "date": str(day), "placeholder": run, "permaticker": owner})
                elif outcome in OWNED:
                    what = ("permaticker", owner, outcome)
                elif outcome in UNACCOUNTED:
                    unaccounted[outcome] += rows
                    continue
                else:
                    waiting.append((outcome, day, rows))
                    continue
                days = given.setdefault(what, {})
                days[day] = days.get(day, 0) + rows
        open_days = {day for _, day, _ in waiting}
        owned = [day for (kind, _, _), days in given.items() if kind == "permaticker" for day in days if day not in open_days]
        names = placeholders(table, ticker, sorted(open_days), runs, ends.get(ticker, ()), owned) if waiting else {}
        new |= set(names.values()) - {name for _, _, name in runs}
        for outcome, day, rows in waiting:
            days = given.setdefault(("placeholder", names[day], outcome), {})
            days[day] = days.get(day, 0) + rows
        for (kind, name, reason), days in given.items():
            rows = sum(days.values())
            (secured if kind == "permaticker" else unknown)[reason] += rows
            entries.append({
                "ticker": ticker, kind: name, "reason": reason, "rows": rows,
                "first_date": str(min(days)), "last_date": str(max(days)),
            })
    return {
        "with_security": sum(secured.values()), "security_by": dict(secured), "unknown": dict(unknown),
        "new_placeholders": len(new), "unaccounted": dict(unaccounted), "review": review, "tickers": entries,
    }


def judge_load(
    client: Any, today: date, files: Files, renames: Renames, moved_rows: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Every row this load wrote, with a known security or a placeholder and its reason. It only reads.

    ``moved_rows`` is how many rows the renames say they moved, by table. A row in the files, or one of those, that no
    query judged is ``not_judged``.
    """
    client.set_client_setting("max_execution_time", str(QUERY_SECONDS))
    client.set_client_setting("timeout_overflow_mode", "throw")
    # The keys are sent as they are stored, spaces and all.
    client.set_client_setting("input_format_csv_trim_whitespaces", "0")
    client = identity.read_only(client)
    names = sorted({n for t in TABLES for n in (t.name, t.backup, t.log)})
    present = frozenset(identity._present(client, names))
    prices = [name for name in identity.PRICE_TABLES if name in present]
    reading = Reading(client, today, identity.PIECES, identity.MEMORY_LIMIT, prices, present, ())
    carried = reading.ask(identity.carried_on_sql(prices)) if prices else []
    reading = replace(reading, carried=[(str(r["permaticker"]), str(r["carried_to"])) for r in carried])
    reading = replace(reading, **dict(zip(("by_name", "by_security"), identity.told_names(reading))))

    keys = {t.name: keys_in(t, files.get(t.name, ())) for t in TABLES}
    moved = {group: _moved_by(reading, renames.get(group, ())) for group in ("prices", "fundamentals")}
    reading = _with_terms(reading, keys, moved["fundamentals"])
    narrow: Dict[str, Tuple[Reading, Dict[str, Any]]] = {}
    for group, securities in moved.items():
        if renames.get(group):
            about = identity.about(reading, {name for rename in renames[group] for name in rename[:2]}, securities)
            spans = identity.price_spans(about) if group == "fundamentals" else None
            lists = zip(*renames[group])
            told = {name: list(values) for name, values in zip(("moved_old", "moved_new", "moved_on"), lists)}
            narrow[group] = about, {**told, **_refused(about, group, securities, spans), **(spans[0] if spans else {})}

    stored: Dict[str, Dict[str, List[Tuple[date, date, str]]]] = {}
    for row in reading.ask(
        f"SELECT ticker, held_from, held_to FROM {identity.IDENTITY} WHERE evidence = '{identity.UNIDENTIFIED}'"
    ):
        table_name, rest = str(row["ticker"])[len(PLACEHOLDER):].split(":", 1)
        runs = stored.setdefault(table_name.lower(), {}).setdefault(rest.rsplit(":", 1)[0], [])
        runs.append((row["held_from"], row["held_to"], str(row["ticker"])))

    current: Dict[str, set] = {}
    for h in _holders(reading):
        if h["current"]:
            current.setdefault(h["s"], set()).add(h["p"] or "unidentified")
    report: Dict[str, Any] = {"tables": {}, "two_current_holders": {}, "last_session": ""}
    for table in TABLES:
        if table.name not in present:
            if len(keys[table.name]):
                raise RuntimeError(f"rows were sent for {table.name}, which doesn't exist")
            continue
        types = {str(r["name"]): str(r["type"]) for r in reading.ask(
            "SELECT name, type FROM system.columns WHERE database = currentDatabase() AND table = {of:String}", {"of": table.name}
        )}
        backup = reading.backup(table)
        counts, missing, groups = Counter(), [], []

        def judge(about: Reading, rows: pd.DataFrame, moved: bool, told: Mapping[str, Any]) -> None:
            sent = _table_of("filed", rows, types)
            facts = about.ask(stored_sql(table, moved, backup), told, sent)[0]
            for name in ("keys", "stored", "replaced"):
                counts[name] += int(facts[name])
            if moved:
                counts["moved"] += int(facts["keys"])
            missing.extend(facts["missing"])
            if facts["stored"]:
                if table.name in prices and not moved:
                    report["last_session"] = max(report["last_session"], facts["last_day"])
                groups.extend(about.ask(owners_sql(table, prices, moved, backup), {**about.by_name[0], **told}, sent))

        for part in _parts(keys[table.name]):
            judge(identity.about(reading, part["ticker"].unique()), part, False, {"refused_p": [], "refused_s": []})
        group = "prices" if table.name in identity.PRICE_TABLES else "fundamentals"
        if group in narrow and backup:
            about, told = narrow[group]
            judge(about, keys[table.name][keys[table.name]["ticker"].isin(told["moved_new"])], True, told)

        unmatched = sorted({g["ticker"] for g in groups if g["outcome"] not in (*OWNED, *UNACCOUNTED)})
        ends = {str(r["s"]): r["days"] for r in reading.ask(
            identity.run_ends_sql(identity.of_sent), sent=_table_of("sent", pd.DataFrame({"ticker": unmatched}), types)
        )} if unmatched else {}
        found = _place(table, groups, stored.get(table.name, {}), ends)
        lost = counts["keys"] - counts["stored"] - counts["replaced"]
        if lost:
            found["unaccounted"]["not_stored"] = lost
        filed = distinct_keys(keys[table.name], types)
        # More may be judged than a rename says it moved: a run that was stopped had moved some before.
        written = filed + max(counts["moved"], (moved_rows or {}).get(table.name, 0))
        if written > counts["keys"]:
            found["unaccounted"]["not_judged"] = written - counts["keys"]
        found.update({
            "rows": written - counts["replaced"], "replaced": counts["replaced"],
            "not_stored": [" ".join(m) for m in missing[:5]],
        })
        # A row judged twice is as wrong as one missed.
        found["adds_up"] = counts["keys"] <= written and found["rows"] == (
            found["with_security"] + sum(found["unknown"].values()) + sum(found["unaccounted"].values())
        )
        report["tables"][table.name] = found
        for g in groups:
            if g["outcome"] == "two_current_holders":
                report["two_current_holders"][g["ticker"]] = sorted(current[g["ticker"]])
    return report


def matching_code() -> str:
    """A hash of the code that matches rows (``MATCHING_CODE``)."""
    folder = Path(__file__).parent
    return hashlib.sha256(b"\0".join((folder / name).read_bytes() for name in MATCHING_CODE)).hexdigest()


def count_load(found: Mapping[str, Any], before: Mapping[str, Any], code: str, failed: str = "") -> Dict[str, Any]:
    """Whether a full daily load counts, and how many have in a row (rule 9 step 2). ``before`` is the last report's answer.

    A load in which a step ``failed``, or with no later price session than the last counted one, neither counts nor breaks
    the row. A row that is unaccounted for, a table that doesn't add up, and a change to the matching code each start it again.
    """
    same = before.get("code") == code
    row = {"code": code, "in_a_row": before["in_a_row"] if same else 0, "session": before.get("session", "")}
    if failed:
        return {**row, "counts": False, "why": failed}
    if found["last_session"] <= row["session"]:
        return {**row, "counts": False, "why": f"it brought no price session after {row['session'] or 'none'}"}
    wrong = [
        f"{name} has {sum(t['unaccounted'].values()):,} rows unaccounted for" if t["unaccounted"]
        else f"{name}'s rows don't add up" for name, t in found["tables"].items() if t["unaccounted"] or not t["adds_up"]
    ]
    if wrong:
        return {**row, "in_a_row": 0, "counts": False, "why": "; ".join(wrong)}
    why = "" if same or not before else "the first since the matching code changed"
    return {**row, "in_a_row": row["in_a_row"] + 1, "session": found["last_session"], "counts": True, "why": why}


def as_text(report: Mapping[str, Any]) -> str:
    """The report for a person: the count first, then each table."""
    count = report["count"]
    says = f"counts, {count['in_a_row']} of {NEEDED_IN_A_ROW} in a row" if count["counts"] else (
        f"does not count, because {count['why']}; {count['in_a_row']} of {NEEDED_IN_A_ROW} in a row")
    lines = [f"NEW ROWS' OWNERS: this load {says}"]
    if count["counts"] and count["why"]:
        lines[0] += f" ({count['why']})"
    for name, t in report["tables"].items():
        lines.append(
            f"  {name}: {t['rows']:,} rows, {t['with_security']:,} with a security, {sum(t['unknown'].values()):,} unknown, "
            f"{sum(t['unaccounted'].values()):,} unaccounted for; {t['new_placeholders']:,} new placeholders at most"
        )
        for kind in ("unknown", "unaccounted"):
            lines += [f"    {kind}, {reason}: {rows:,}" for reason, rows in sorted(t[kind].items())]
        if t["replaced"]:
            lines.append(f"    {t['replaced']:,} more were replaced by a rename's rows")
        if t["not_stored"]:
            lines.append(f"    not stored, for example {', '.join(t['not_stored'])}")
        lines += [
            f"    to review: {r['ticker']} on {r['date']} is in {r['placeholder']}, and {r['permaticker']} could own it"
            for r in t["review"][:20]
        ]
        if len(t["review"]) > 20:
            lines.append(f"    to review: {len(t['review']) - 20:,} more rows, listed in the JSON")
    for ticker, holders in sorted(report["two_current_holders"].items()):
        lines.append(f"  two current holders: {ticker} is {' and '.join(holders)}")
    return "\n".join(lines)


def _last_count(folder: Path) -> Dict[str, Any]:
    """The answer of the newest report, or nothing where there is none that can be read: the count then starts again."""
    for path in sorted(folder.glob("new-rows-*.json"), reverse=True)[:1]:
        try:
            count = json.loads(path.read_text(encoding="utf-8"))["count"]
            return {"code": count["code"], "in_a_row": int(count["in_a_row"]), "session": str(count["session"])}
        except (ValueError, KeyError, TypeError):
            return {}
    return {}


def report_load(
    folder: Path, mode: str, today: date, files: Files, renames: Renames, moved_rows: Mapping[str, int], failed: str = "",
) -> str:
    """Judge the load's rows in a process of its own, write the report to ``folder``, and return its text.

    Each ``mode`` has a folder of its own, so a test load is never part of production's count. ``failed`` is the step of
    the load that failed, if one did.
    The JSON is written last and in one step: a load with none did not finish its report and does not count.
    """
    started = datetime.now(timezone.utc)
    found = identity.in_own_process("the owner step", JUDGE_SECONDS, mode, judge_load, today, files, renames, moved_rows)
    seconds = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
    folder = folder / mode
    folder.mkdir(parents=True, exist_ok=True)
    report = {
        "started": started.isoformat(timespec="seconds"), "seconds": seconds, "today": today.isoformat(),
        "count": count_load(found, _last_count(folder), matching_code(), failed), **found,
    }
    path = folder / f"new-rows-{started:%Y%m%d_%H%M%S}.json"
    text = f"{as_text(report)}\n  {seconds:,} seconds; each ticker's owner by dates is in {path}"
    path.with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
    waiting = path.with_suffix(".tmp")
    waiting.write_text(json.dumps(report, sort_keys=True), encoding="utf-8")
    waiting.replace(path)
    return text
