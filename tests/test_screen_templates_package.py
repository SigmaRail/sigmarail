"""The built-in screen templates ship as SigmaRail package data and all load (#991, ADR 0029)."""

from __future__ import annotations

import tomllib
from pathlib import Path

from sigmarail.features import screen_templates
from sigmarail.features.template_catalog import list_templates

ROOT = Path(__file__).resolve().parents[1]


def test_all_25_templates_ship_inside_the_sigmarail_package():
    ids = screen_templates.list_template_ids()
    assert len(ids) == 25
    assert screen_templates.templates_dir() == ROOT / "src" / "sigmarail" / "templates" / "screens"
    assert not (ROOT / "studio" / "screens" / "templates").exists(), "the retired Studio copy is gone"
    package_data = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]
    assert "templates/screens/*.json" in package_data["sigmarail"], "installed images carry the JSON"


def test_every_template_body_loads():
    for tid in screen_templates.list_template_ids():
        body = screen_templates.load_template_json(tid)
        assert isinstance(body, dict) and body, tid


def test_the_catalog_serves_a_body_for_every_template():
    """What the backend's template list and GetSigmaRailTemplate read (#624)."""
    bodies = {r["id"]: r["body"] for r in list_templates(kind="screener", include_body=True)}
    for tid in screen_templates.list_template_ids():
        assert bodies.get(tid), f"{tid} has no body in the catalog"
    assert bodies["minervini_trend_template"], "the MVP Universe's screen (#267)"
