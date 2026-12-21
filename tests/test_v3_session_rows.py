"""A capture's rows kept on disk, read one date at a time (issue #1331)."""

from sigmarail_lab.v3.session_rows import SessionRows


def test_a_date_read_many_times_in_a_row_is_decoded_once(monkeypatch):
    """The runtime reads one date for each held symbol and each fill; a wide date is slow to decode."""
    [rows] = SessionRows.spool(1)
    rows.add("2031-01-02", {"AAA": {"close": 1.5}, "BBB": {"close": 2.5}})
    rows.add("2031-01-03", {"AAA": {"close": 1.75}})
    read, text = [], SessionRows._text
    monkeypatch.setattr(SessionRows, "_text", lambda self, as_of: read.append(as_of) or text(self, as_of))

    assert [rows["2031-01-02"][t]["close"] for t in ("AAA", "BBB", "AAA")] == [1.5, 2.5, 1.5]
    assert read == ["2031-01-02"]

    assert rows["2031-01-03"] == {"AAA": {"close": 1.75}}
    assert rows["2031-01-02"]["BBB"] == {"close": 2.5}
    assert read == ["2031-01-02", "2031-01-03", "2031-01-02"]  # only the last date is held
    rows.close()
