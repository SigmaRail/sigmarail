"""Which ClickHouse errors populate waits out and runs again (#1256)."""

from __future__ import annotations

import pytest

from sigmarail import populate_retry
from sigmarail.populate import DataPopulator

#: The 15 Dec failure of a key delete, as the server returned it.
MUTATION_341 = (
    "Code: 341. DB::Exception: Exception happened during execution of mutation 'mutation_110408.txt' "
    "with part '202411_107741_109162_2_110395' reason: 'Code: 241. DB::Exception: (total) memory limit "
    "exceeded: would use 8.73 GiB (attempt to allocate chunk of 4.00 MiB bytes), current RSS: 9.50 GiB, "
    "maximum: 9.50 GiB. OvercommitTracker decision: Query was selected to stop by OvercommitTracker: "
    "While executing AggregatingTransform. (MEMORY_LIMIT_EXCEEDED)'. This error maybe retryable or not. "
    "(UNFINISHED)"
)


@pytest.mark.parametrize("text", [
    MUTATION_341,
    "Code: 241. DB::Exception: (total) memory limit exceeded: would use 9.51 GiB. (MEMORY_LIMIT_EXCEEDED)",
    "Received ClickHouse exception, code: 241, server response: Code: 241. DB::Exception. (UNKNOWN)",
    "HTTPDriver for http://host:8123 received ClickHouse error code 241",
])
def test_memory_errors_are_recognised(text):
    assert populate_retry.is_memory_error(Exception(text)) is True
    assert DataPopulator._is_memory_limit_error(None, Exception(text)) is True


@pytest.mark.parametrize("text", [
    "Code: 62. DB::Exception: Syntax error: failed at position 1",
    "Code: 341. DB::Exception: mutation failed: Code: 53. Type mismatch. (UNFINISHED)",
    "Code: 2410. DB::Exception: something else",
])
def test_other_errors_are_not(text):
    assert populate_retry.is_memory_error(Exception(text)) is False
    assert DataPopulator._is_memory_limit_error(None, Exception(text)) is False


def test_the_statement_a_mutation_changes():
    assert populate_retry.mutation_table("DELETE FROM `daily_metrics_derived` WHERE x") == "daily_metrics_derived"
    assert populate_retry.mutation_table(" ALTER TABLE db.daily_metrics UPDATE build_id = 1 WHERE 1") == "daily_metrics"
    assert populate_retry.mutation_table("INSERT INTO build_state SELECT 1") is None
    assert populate_retry.mutation_table("SELECT count() FROM daily_metrics") is None


def test_the_cause_is_the_errors_first_line():
    assert populate_retry.first_line(Exception("\n  Code: 241. limit\nstack")) == "Code: 241. limit"


def test_a_transform_file_is_named_by_the_table_it_writes(tmp_path):
    """A transform file's lines name the target its config gives, as its retry lines do."""
    path = tmp_path / "90-xform_breadth.sql"
    path.write_text("-- @transform-config\n-- target: breadth_target\n\nINSERT INTO breadth_target SELECT 1\n")
    populator = DataPopulator.__new__(DataPopulator)
    populator._chunk_scope = None

    assert populator._table_name(path) == "breadth_target"
    assert populator._chunk_text(path, "2024-01-01", "2024-01-07") == (
        "breadth_target, 2024-01-01 to 2024-01-07 (7 days, all tickers)"
    )


def test_a_failed_insert_is_not_undone_when_another_transform_of_the_run_writes_its_table(tmp_path, capsys):
    """Both transforms' rows carry the run's build_id, so removing them would remove the other's
    too: the insert is not run again, and nothing is asked of ClickHouse."""
    first, second = tmp_path / "80-xform_first.sql", tmp_path / "81-xform_second.sql"
    for path in (first, second):
        path.write_text("-- @transform-config\n-- target: shared_target\n\nINSERT INTO shared_target SELECT 1\n")
    populator = DataPopulator.__new__(DataPopulator)
    populator.client = None  # any query would fail
    populator.run_specs = [first, second]

    assert populator._undo_partial_insert("shared_target", second) is False
    assert capsys.readouterr().out == (
        "    ❌ shared_target is also written by 80-xform_first.sql in this run, so this run's rows in it "
        "cannot be removed for one transform alone; the statement is not run again.\n"
    )
