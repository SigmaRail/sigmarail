"""List the sep/sfp tickers whose close differs from closeunadj with no action to explain it (#1682).

Only a split moves close away from closeunadj, so from a ticker's last recorded split or spinoff on
the two must agree to the vendor's rounding. A ticker listed here was rescaled by an old heal, or
its split is missing from ``actions``. Rows before that last action are not checked. It only reads.

Runs in the data container, on one in SAMPLE tickers (1 is every ticker):

    docker exec -i sigmarail-data-dev-1 python - 100 < scripts/list-scaled-closes.py

``restamped`` counts the listed rows whose ``lastupdated`` is not a vendor midnight stamp. A
re-fetched row replaces such a row only if the vendor stamped it later.
"""

import sys

#: close and closeunadj are each rounded to a tenth of a cent, so they can differ by this much.
ROUNDING = 0.001001
BUCKETS = 100
#: FINAL over every monthly partition at once passes 1 GB, so the dates are read a few years at a time.
WINDOWS = [(f"{year}-01-01", f"{year + 3}-01-01") for year in range(1996, 2032, 3)]
SETTINGS = {"max_threads": 2, "max_memory_usage": 10**9, "do_not_merge_across_partitions_select_final": 1}
COLUMNS = ("ticker", "rows", "first", "last", "min_ratio", "max_ratio", "max_diff", "restamped")


def tickers_sql(table: str, buckets: int, bucket: int) -> str:
    return f"SELECT DISTINCT toString(ticker) FROM {table} WHERE cityHash64(toString(ticker)) % {buckets} = {bucket}"


def listing_sql(table: str, buckets: int, bucket: int, window: tuple) -> str:
    return f"""
SELECT p.ticker AS ticker, count() AS rows, min(p.date) AS first, max(p.date) AS last,
       min(p.close / p.closeunadj) AS min_ratio, max(p.close / p.closeunadj) AS max_ratio,
       max(abs(p.close - p.closeunadj)) AS max_diff,
       countIf(p.lastupdated != toStartOfDay(p.lastupdated)) AS restamped
FROM (
    SELECT toString(ticker) AS ticker, date, close, closeunadj, lastupdated
    FROM {table} FINAL
    WHERE date >= '{window[0]}' AND date < '{window[1]}'
      AND ticker IN ({tickers_sql(table, buckets, bucket)} AND date >= '{window[0]}' AND date < '{window[1]}')
) AS p
LEFT JOIN (
    SELECT upper(toString(ticker)) AS ticker, max(date) AS last_action
    FROM actions
    WHERE action IN ('split', 'adrratiosplit', 'spinoff', 'spinoffdividend')
    GROUP BY ticker
) AS a ON a.ticker = p.ticker
WHERE p.date >= a.last_action AND p.closeunadj > 0 AND abs(p.close - p.closeunadj) > {ROUNDING}
GROUP BY p.ticker
ORDER BY p.ticker
"""


def merged(rows) -> list:
    """One row per ticker from its rows in each window, in COLUMNS order."""
    by_ticker = {}
    for row in rows:
        old = by_ticker.get(row[0])
        by_ticker[row[0]] = tuple(row) if old is None else (
            row[0], old[1] + row[1], min(old[2], row[2]), max(old[3], row[3]), min(old[4], row[4]),
            max(old[5], row[5]), max(old[6], row[6]), old[7] + row[7],
        )
    return [by_ticker[ticker] for ticker in sorted(by_ticker)]


def main() -> None:
    from sigmarail.database import get_client

    sample = int(sys.argv[1]) if len(sys.argv) > 1 else BUCKETS
    client = get_client()
    # Every ticker is read in BUCKETS parts, to stay within the memory limit.
    buckets, wanted = (sample, [0]) if sample > 1 else (BUCKETS, range(BUCKETS))
    for table in ("sep", "sfp"):
        checked, rows = 0, []
        for bucket in wanted:
            checked += len(client.query(tickers_sql(table, buckets, bucket), settings=SETTINGS).result_rows)
            for window in WINDOWS:
                rows += client.query(listing_sql(table, buckets, bucket, window), settings=SETTINGS).result_rows
        found = merged(rows)
        print(f"{table}: {len(found)} of {checked} ticker(s) checked", *COLUMNS)
        for row in found:
            print(table, *row)


if __name__ == "__main__":
    main()
