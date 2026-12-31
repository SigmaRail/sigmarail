"""Run the same screener queries on the present table and on its component tables (#1682).

Three queries: a screen, an alpha query with a look-back, and a look-back that needs all three
component tables. Each runs both ways in the same database, once to warm up and then three times.
A line gives the rows, whether the two results are equal, and each way's median seconds and peak
memory. It only reads, and the switch the deployed queries use is not touched.

Runs in the data container. The first date is the last session, the others are first sessions, so
this compares one day and the year so far:

    docker exec -i sigmarail-data-dev-1 python - 2026-12-29 2026-12-29 2026-01-02 < scripts/compare-screener-components.py

A period needs its earlier sessions filled too, for the look-backs. It exits 1 when a result differs.
"""

import sys
from datetime import date
from statistics import median

RUNS = 3
SETTINGS = {"max_memory_usage": 4 * 10**9}


def ref(field):
    return {"type": "ref", "ns": "row", "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def above(left, right):
    return {"type": "gt", "left": left, "right": right}


def window(fn, field, sessions):
    return {"type": "window", "fn": fn, "of": ref(field), "sessions": lit(sessions)}


def query(where, value):
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker"), "value": value},
            "where": {"type": "all", "items": where}, "order_by": [{"expr": value, "direction": "desc"}]}


STRONG = above(ref("rs_rating"), lit(80))
QUERIES = {
    "screen": query([STRONG, above(ref("close"), ref("sma50d"))], ref("adv20_dollar")),
    "look-back": query([STRONG, above(ref("close"), window("mean", "close", 20))], window("max", "high", 20)),
    "all three": query([STRONG, above(ref("close"), window("mean", "sma50d", 10))], window("max", "closeadj", 20)),
}


def digest(sql):
    """``sql``'s number of rows and a sum of their hashes, which doesn't depend on their order."""
    return f"SELECT count(), sum(cityHash64(toString(tuple(*)))) FROM ({sql})"


def statements(name, start, end):
    """The query's ranked members and its values, for each session from ``start`` to ``end``."""
    from sigmarail.lang.query_range_sql import query_range_columns_sql, query_range_to_sql
    from sigmarail_spec.lang import parse_query

    parsed = parse_query(QUERIES[name])
    return [query_range_to_sql(parsed, start=start, end=end),
            query_range_columns_sql(parsed, dict(parsed.fields), start=start, end=end)]


def measure(client, sql, values):
    """``(result, median seconds, peak bytes)`` over RUNS runs, after one that isn't counted."""
    results = [client.query(digest(sql), parameters=values, settings=SETTINGS) for _ in range(RUNS + 1)]
    counted = [r.summary for r in results[1:]]
    return (tuple(results[-1].result_rows[0]), median(int(s["elapsed_ns"]) / 1e9 for s in counted),
            max(int(s["memory_usage"]) for s in counted))


def compare(client, start, end):
    """A report line for each statement, and whether every result was equal."""
    from sigmarail_spec.lang.screener import use_screener_components

    lines, equal = [], True
    for name in QUERIES:
        measured = []
        for components in (False, True):
            with use_screener_components(components):
                measured.append([measure(client, *s) for s in statements(name, start, end)])
        for kind, present, divided in zip(("members", "values"), *measured):
            same = present[0] == divided[0]
            equal = equal and same
            lines.append(
                f"{start} to {end}  {name}, {kind}: {present[0][0]} rows, {'equal' if same else 'DIFFERENT'}"
                f" ({divided[0][0]} from components);"
                f" present {present[1]:.3f} s {present[2] / 1e6:.0f} MB,"
                f" components {divided[1]:.3f} s {divided[2] / 1e6:.0f} MB")
    return lines, equal


def main():
    from sigmarail.database import get_client
    from sigmarail_spec.lang.screener import SCREENER_COMPONENTS

    if len(sys.argv) < 3:
        sys.exit("usage: LAST_SESSION FIRST_SESSION [FIRST_SESSION ...]")
    end, *starts = [date.fromisoformat(a) for a in sys.argv[1:]]
    client = get_client()
    found = {r[0] for r in client.query("SELECT name FROM system.tables WHERE database = currentDatabase()").result_rows}
    if missing := sorted(set(SCREENER_COMPONENTS) - found):
        sys.exit(f"not in this database yet: {', '.join(missing)}")
    every = True
    for start in starts:
        lines, equal = compare(client, start, end)
        print(*lines, sep="\n", flush=True)
        every = every and equal
    sys.exit(0 if every else 1)


if __name__ == "__main__":
    main()
