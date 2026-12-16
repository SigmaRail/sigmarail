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
