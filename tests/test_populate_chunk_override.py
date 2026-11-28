"""SIGMARAIL_POPULATE_CHUNK_SIZE overrides every transform's configured chunk size."""

from __future__ import annotations

import pytest

from sigmarail.populate import DataPopulator
from sigmarail.transform_sql import TransformSpec


def _spec(chunk_size: str) -> TransformSpec:
    return TransformSpec(
        shape="view", name="example", view_name="xform_example", target="example",
        columns=None, param_names=[], param_types={}, config={"chunk_size": chunk_size},
        create_ddl=None, body="SELECT 1",
    )


@pytest.fixture
def populator() -> DataPopulator:
    pop = DataPopulator.__new__(DataPopulator)  # no database connection needed
    pop.chunk_size_mappings = {"0m": None, "1w": 7, "1m": 30, "3m": 90, "6m": 180, "12m": 365}
    return pop


def test_configured_chunk_size_applies_without_override(monkeypatch, populator):
    monkeypatch.delenv("SIGMARAIL_POPULATE_CHUNK_SIZE", raising=False)
    assert populator._get_chunk_size_for_transform(_spec("1w")) == 7


def test_override_replaces_every_configured_size(monkeypatch, populator):
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", "0m")
    assert populator._get_chunk_size_for_transform(_spec("1w")) is None
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", "12M")
    assert populator._get_chunk_size_for_transform(_spec("1m")) == 365


def test_unknown_override_is_rejected(monkeypatch, populator):
    monkeypatch.setenv("SIGMARAIL_POPULATE_CHUNK_SIZE", "2w")
    with pytest.raises(ValueError, match="SIGMARAIL_POPULATE_CHUNK_SIZE"):
        populator._get_chunk_size_for_transform(_spec("1m"))
