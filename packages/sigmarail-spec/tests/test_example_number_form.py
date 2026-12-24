"""Each served example hashes like its saved copy (#828).

JSON clients (Studio, SigmaRail MCP) can't tell 4.0 from 4, so a saved document holds each whole
number as an int, and the backend stores that form whatever the client. An example written with
4.0 would never hash like a saved copy of itself, or like the runs of that copy.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

import pytest

from sigmarail_spec.document import document_hash

EXAMPLES = sorted(
    path for path in (Path(__file__).resolve().parents[1] / "examples" / "v3").glob("*.json") if path.stem != "manifest"
)


def _whole_floats(value: Any, path: str = "") -> Iterator[str]:
    if isinstance(value, float) and value.is_integer():
        yield path
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _whole_floats(item, f"{path}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _whole_floats(item, f"{path}/{index}")


def _as_saved(value: Any) -> Any:
    """What a save stores: each whole float as an int, keys in their order."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _as_saved(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_as_saved(item) for item in value]
    return value


def test_there_are_examples():
    assert EXAMPLES


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_an_example_writes_whole_numbers_as_ints(path: Path):
    found = list(_whole_floats(json.loads(path.read_text())))
    assert not found, f"{path.name}: write these whole numbers without .0, as a save stores them: {found}"


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_an_example_hashes_like_its_saved_copy(path: Path):
    document = json.loads(path.read_text())
    assert document_hash(document) == document_hash(_as_saved(document))


def test_a_whole_float_changes_the_hash():
    """Why the examples need one form: document_hash keeps the number's JSON text."""
    assert document_hash({"value": 4.0}) != document_hash({"value": 4})
