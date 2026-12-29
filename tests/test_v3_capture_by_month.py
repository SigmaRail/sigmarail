"""A capture read by month is the one read per date, byte for byte (ADR 0158).

Whole captures on synthetic rows in ``clickhouse local``. The period crosses two month ends and
starts and ends inside a month; its history reaches back before the first month read. One ticker
is back from a long halt, one lists during the run and one misses every fourth session.
"""

from __future__ import annotations

import shutil

import pytest

from sigmarail import v3_capture
from sigmarail_lab.v3.run_package import canonical_json, content_hash
from tests.test_condition_counts import (
    FIXTURE,
    RISING,
    STOCK,
    UP_DAYS,
    LocalClient,
    _Result,
    lag,
    lit,
    ref,
    window,
)
from tests.test_v3_capture import liquidity_document

PITS = "ALTER TABLE screener_price_tech_daily ADD COLUMN classification_pit Bool DEFAULT cityHash64(ticker, date) % 3 > 0;"
RUN = {"start": "2024-03-14", "end": "2024-05-03"}
MONTHS = [("2024-03-13", "2024-03-29"), ("2024-04-01", "2024-04-30"), ("2024-05-01", "2024-05-02")]


class _Warehouse(LocalClient):
    def __init__(self):
        super().__init__(FIXTURE + PITS)
        self.parameters = []

    def query(self, sql, parameters=None, settings=None):
        self.parameters.append(dict(parameters or {}))
        if "%(through)s" in sql:  # the client fills these in; clickhouse local has only typed parameters
            sql = sql.replace("%(through)s", f"'{parameters['through']}'")
            for name in ("n", "limit"):
                if name in parameters:
                    sql = sql.replace(f"%({name})s", str(parameters[name]))
            result = super().query(sql)
            result.result_rows = [(v3_capture.date.fromisoformat(d), *rest) for d, *rest in result.result_rows]
            return result
        return super().query(sql, parameters, settings)

    def ranges(self) -> list[tuple[str, str]]:
        return [(p["range_start"], p["range_end"]) for p in self.parameters if "range_start" in p]


def _document(**query) -> dict:
    doc = liquidity_document()
    doc["universe"]["query"] = {"type": "query", "version": 3, "from": "screener", "limit": lit(3), **query}
    return doc


DOCUMENTS = {
    "history": _document(
        fields={"ticker": ref("ticker"), "close": ref("close"), "std": window("std", ref("close"), 6),
                "high": window("max", lag(ref("close"), 2), 4), "up_days": UP_DAYS["left"],
                "pct": {"type": "rank", "of": ref("closeunadj"), "direction": "desc"},
                "std_pct": {"type": "rank", "of": window("std", ref("close"), 6), "direction": "desc",
                            "within": ref("sector")}},
        where={"type": "all", "items": [RISING, STOCK]},
        order_by=[{"expr": window("std", ref("close"), 6), "direction": "desc"}]),
    "no_history": _document(
        fields={"ticker": ref("ticker"), "closeunadj": ref("closeunadj"), "sector": ref("sector"),
                "pct": {"type": "rank", "of": ref("closeunadj"), "direction": "desc", "within": ref("sector")}},
        where=STOCK, order_by=[{"expr": ref("highadj"), "direction": "desc"}]),
}


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
@pytest.mark.parametrize("name", sorted(DOCUMENTS))
def test_a_capture_read_by_month_is_the_per_date_capture_byte_for_byte(name, monkeypatch):
    by_month = _Warehouse()
    capture = v3_capture.build_capture(DOCUMENTS[name], {}, **RUN, client=by_month)
    monkeypatch.setattr(v3_capture, "why_not_by_range", lambda *_: "the test reads it per date")
    per_date = _Warehouse()
    expected = v3_capture.build_capture(DOCUMENTS[name], {}, **RUN, client=per_date)

    assert canonical_json(capture) == canonical_json(expected)
    assert content_hash(capture) == content_hash(expected)
    assert by_month.ranges() == MONTHS + MONTHS and per_date.ranges() == []
    # 13 March to 2 May is 37 sessions, one of them with no screener rows.
    assert len(capture["members"]) == 36
    assert {len(rows) for rows in capture["members"].values()} <= {0, 1, 2, 3}
    assert sum(len(rows) for rows in capture["others"].values()) > 100
