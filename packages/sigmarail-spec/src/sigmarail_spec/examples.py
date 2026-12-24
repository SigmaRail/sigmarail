"""The worked version 3 strategy examples (ADR 0074).

``examples/v3/`` at the package root is the source: one document per file, and ``manifest.json``
with each example's id and description in display order. ``tools/build.py`` ships both as
``data/examples/v3/``. Consumers read the examples here, never from the files.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any


@lru_cache(maxsize=1)
def _load() -> str:
    folder = files("sigmarail_spec").joinpath("data/examples/v3")
    rows = []
    for entry in json.loads(folder.joinpath("manifest.json").read_text(encoding="utf-8"))["examples"]:
        document = json.loads(folder.joinpath(f"{entry['id']}.json").read_text(encoding="utf-8"))
        rows.append(
            {"id": entry["id"], "name": document["name"], "description": entry["description"], "document": document}
        )
    return json.dumps(rows)


def list_v3_examples() -> list[dict[str, Any]]:
    """Each example's id, name, description and document, in the manifest's order (a fresh copy)."""
    return json.loads(_load())


__all__ = ["list_v3_examples"]
