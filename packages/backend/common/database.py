"""Database connections in code that waits outside a request.

Django closes a connection at the end of a web request or a Celery task. A loop or thread that is
neither keeps its connection for as long as it lives, also while it only waits (#1254).
"""

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connections


def give_back_connections() -> None:
    """Close this thread's database connections; Django opens a new one at the next query.

    A connection inside a transaction is left alone: closing it would lose the transaction.
    """
    for held in connections.all(initialized_only=True):
        if not held.in_atomic_block:
            held.close()


@contextmanager
def short_database_use() -> Iterator[None]:
    """For a read or write between long waits: the connection is given back when the block ends."""
    try:
        yield
    finally:
        give_back_connections()
