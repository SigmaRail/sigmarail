"""The populate run's ``build_id`` (ADR 0068 rule 10, populate-lineage.md §6).

Every transform target has a ``build_id UInt64 DEFAULT 0`` column. The populate writes its run's
id into each row it inserts, and ``build_state.build_id`` records the same id, as decimal text,
for each piece it builds. A row whose ``build_id`` differs from its piece's state row was written
by something else: a manual INSERT, the healer, or a run that stopped part way. The weekly audit
(:mod:`sigmarail.lineage_audit`) finds those pieces.
"""

from __future__ import annotations

import secrets
import time

#: The column on every transform target.
BUILD_ID_COLUMN = "build_id"
#: The deletion marker of a table whose rows are replaced by inserts (:mod:`sigmarail.replace_rows`).
MARKER_COLUMN = "is_deleted"

#: The value of a row that no populate run wrote (the column's default).
NO_BUILD = 0


def new_build_id(now: float | None = None) -> int:
    """A new run id: milliseconds since the epoch in the high bits, 20 random bits below.

    Ids sort by start time, and two runs started in the same millisecond still differ. The result
    fits a ClickHouse ``UInt64`` and is never :data:`NO_BUILD`.
    """
    millis = int((time.time() if now is None else now) * 1000)
    return (millis << 20) | secrets.randbits(20) or 1


def build_id_text(build_id: int) -> str:
    """``build_state.build_id`` for a run: the id as decimal text."""
    if not 0 < build_id < 2**64:
        raise ValueError(f"build_id {build_id} is not a populate run's id")
    return str(build_id)
