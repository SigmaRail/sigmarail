"""SIGMARAIL_POPULATE_CHUNK_SIZE overrides the chunk size of every chunked transform."""

from __future__ import annotations

import pytest

from sigmarail.populate import DataPopulator
from sigmarail.transform_sql import TransformSpec


def _spec(config: dict) -> TransformSpec:
    return TransformSpec(
        shape="view", name="example", view_name="xform_example", target="example",
        columns=None, param_names=[], param_types={}, config=config,
        create_ddl=None, body="SELECT 1",
    )


@pytest.fixture
def populator() -> DataPopulator:
    pop = DataPopulator.__new__(DataPopulator)  # no database connection needed
    pop.chunk_size_mappings = {"0m": None, "1w": 7, "1m": 30, "3m": 90, "6m": 180, "12m": 365}
    return pop


def test_configured_chunk_size_applies_without_override(monkeypatch, populator):
    monkeypatch.delenv("SIGMARAIL_POPULATE_CHUNK_SIZE", raising=False)
    assert populator._get_chunk_size_for_transform(_spec({"chunk_size": "1w"})) == 7


def test_override_replaces_chunked_sizes(monkeypatch, populator):
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", "12M")
    assert populator._get_chunk_size_for_transform(_spec({"chunk_size": "1w"})) == 365
    assert populator._get_chunk_size_for_transform(_spec({"chunk_size": "1m"})) == 365


def test_override_leaves_unchunked_transforms_alone(monkeypatch, populator):
    # These take no date parameters; chunking them would pass empty dates.
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", "12m")
    assert populator._get_chunk_size_for_transform(_spec({"chunk_size": "0m"})) is None
    assert populator._get_chunk_size_for_transform(_spec({})) is None


@pytest.mark.parametrize("value", ["0m", "2w"])
def test_invalid_override_is_rejected(monkeypatch, populator, value):
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", value)
    with pytest.raises(ValueError, match="SIGMARAIL_POPULATE_CHUNK_SIZE"):
        populator._get_chunk_size_for_transform(_spec({"chunk_size": "1m"}))
