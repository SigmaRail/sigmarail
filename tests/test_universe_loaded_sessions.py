"""#579: the as-of scrubber offers only loaded sessions, so a today with a few stray rows is not
the default date."""

from __future__ import annotations

from datetime import date

from sigmarail.universe import universe_session_dates


class _Client:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def query(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        limit = int(sql.split("LIMIT")[1].split()[0])
        return type("Result", (), {"result_rows": self.rows[:limit]})()


def test_a_today_with_a_few_stray_rows_is_not_offered() -> None:
    client = _Client([
        (date(2026, 12, 7), 5),
        (date(2026, 12, 4), 25546),
        (date(2026, 12, 3), 25326),
        (date(2026, 12, 2), 25274),
    ])
    dates = universe_session_dates(through="2026-12-07", limit=2, client=client, loaded_only=True)
    assert dates == ["2026-12-04", "2026-12-03"]
    sql, parameters = client.calls[0]
    assert "count() AS rows" in sql and "GROUP BY date" in sql
    assert parameters == {"through": "2026-12-07"}


def test_a_full_newest_session_and_a_smaller_early_history_stay_listed() -> None:
    client = _Client([
        (date(2026, 12, 4), 25546),
        (date(2026, 12, 3), 25326),
        (date(1998, 1, 5), 4000),
        (date(1998, 1, 2), 3900),
    ])
    dates = universe_session_dates(through="2026-12-07", limit=10, client=client, loaded_only=True)
    assert dates == ["2026-12-04", "2026-12-03", "1998-01-05", "1998-01-02"]


def test_without_loaded_only_every_date_is_listed() -> None:
    client = _Client([(date(2026, 12, 7),), (date(2026, 12, 4),)])
    assert universe_session_dates(through="2026-12-07", limit=10, client=client) == ["2026-12-07", "2026-12-04"]
