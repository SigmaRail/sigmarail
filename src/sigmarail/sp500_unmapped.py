"""The S&P 500 list and event tickers that map to no company (ADR 0130 rule 3; #1299).

The membership periods use no list or event row of such a ticker, so its company can be missing from
the S&P 500 counts, or, for a removal, stay in them. The mapping is the membership view's own: this reads the view's ``WITH`` tables from its
source file and replaces only the final ``SELECT``, so there is no second copy to keep in step.
"""
from __future__ import annotations

import logging
from datetime import date

logger = logging.getLogger(__name__)

TARGET = "sp500_membership_periods"
VIEW = f"xform_{TARGET}"

_FINAL_SELECT = "\nSELECT\n"  # at the line start; the SELECTs inside the WITH tables are indented
_UNMAPPED = """
SELECT n.ticker AS ticker, n.on_date AS on_date
FROM named AS n
LEFT ANTI JOIN company AS c ON c.ticker = n.ticker AND c.on_date = n.on_date
ORDER BY ticker, on_date"""


def unmapped_sql(view_body: str) -> str:
    """The query for every (ticker, date) the membership view maps to no company."""
    if view_body.count(_FINAL_SELECT) != 1:
        raise ValueError(f"{VIEW} does not have exactly one final SELECT")
    return view_body.split(_FINAL_SELECT)[0] + _UNMAPPED


def report(client, view_body: str, settings: dict | None = None) -> None:
    """Log and print each unmapped ticker with its dates. A failure to read them never stops a populate."""
    try:
        rows = client.query(unmapped_sql(view_body), settings=settings).result_rows
    except Exception as error:
        line = f"Could not check for S&P 500 tickers that map to no company: {error}"
        logger.warning(line)
        print(f"⚠️ {line}", flush=True)
        return
    dates: dict[str, list[date]] = {}
    for ticker, on_date in rows:
        dates.setdefault(ticker, []).append(on_date)
    if not dates:
        logger.info("Every S&P 500 list and event ticker maps to a company")
    for ticker, days in dates.items():
        line = (f"S&P 500 ticker {ticker} maps to no company, so its list and event rows are not used on: "
                + ", ".join(str(day) for day in days))
        logger.warning(line)
        print(f"⚠️ {line}", flush=True)
