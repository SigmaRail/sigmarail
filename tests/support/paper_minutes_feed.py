"""The made-up minutes of tests/test_v3_lean_paper_minutes.py, answered as Alpaca answers.

Pure Python: the algorithm uses it inside the image, and the test checks it without one.
"""

from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

MINUTE = timedelta(minutes=1)
#: Open, high, low and close of each minute of the session. SYNN never trades.
BARS = {
    "SYNB": ((20.10, 20.40, 20.05, 20.30), (20.30, 20.35, 18.90, 19.60),
             (19.60, 19.70, 19.30, 19.40), (19.40, 19.45, 18.95, 19.10)),
    "SYNW": ((20.00, 20.00, 20.00, 20.00),) * 4,
}
SESSION = 4 * MINUTE
#: The restart's twelve minutes (#1580): SYNC falls through 9.00 from the third minute on, and SYNW
#: through 19.00 from the seventh, so neither depends on how long LEAN takes to start.
RESTART_BARS = {
    "SYNB": ((20.10, 20.40, 20.05, 20.30),) * 12,
    "SYNC": ((10.00, 10.10, 9.90, 10.00),) * 2 + ((10.00, 10.10, 8.90, 9.50),) * 10,
    "SYNW": ((20.00, 20.00, 20.00, 20.00),) * 6 + ((20.00, 20.00, 18.90, 19.50),) * 6,
}
RESTART_SESSION = 12 * MINUTE


def latest_bars(url: str, now: datetime, session_open: datetime, table: dict = BARS) -> dict:
    """The latest finished minute of each ticker ``url`` asks for, as of ``now``."""
    index = min((now - session_open) // MINUTE, len(table["SYNB"])) - 1
    if index < 0:
        return {"bars": {}}
    start = (session_open + index * MINUTE).strftime("%Y-%m-%dT%H:%M:%SZ")
    asked = parse_qs(urlsplit(url).query)["symbols"][0].split(",")
    return {"bars": {ticker: {"t": start, **dict(zip("ohlc", table[ticker][index])), "v": 1000}
                     for ticker in asked if ticker in table}}
