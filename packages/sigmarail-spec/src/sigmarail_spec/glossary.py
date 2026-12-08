"""The glossary of strategy concepts (ADR 0083).

``glossary.json`` at the package root is the source; ``tools/build.py`` ships it as
``data/glossary.json``. Each entry is ``{id, term, definition, records, fields, see_also}``:
two or three plain sentences for a person, the accepted records that decide the concept,
the ``ns.name`` fields and action types that express it, and related entry ids. An entry
may also carry ``example``, one or two sentences with illustrative numbers (0083 rule 6).
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any


@lru_cache(maxsize=1)
def _load() -> tuple[dict[str, Any], ...]:
    data = json.loads(files("sigmarail_spec").joinpath("data/glossary.json").read_text(encoding="utf-8"))
    return tuple(data["entries"])


def entries() -> list[dict[str, Any]]:
    """Every glossary entry, in the file's order, as plain data (a fresh copy)."""
    return json.loads(json.dumps(_load()))


__all__ = ["entries"]
