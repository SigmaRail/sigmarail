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


# The one served id without a body: its definition was never written, and its description reads
# SF1 growth fields that ADR 0071 rule 5 holds out. It stays listed as it was served until the
# owner removes it or its definition is written after #983 (#991).
NO_BODY = {"julian_komar_growth_leaders"}
NO_BODY_ALIASES = {"komar_growth"}


def test_every_catalog_id_and_alias_has_a_non_empty_body():
    """#991: no listed id, catalog entry or alias resolves to an empty body ("the screen has no query").

    ``list_templates`` skips an id whose body fails to load, so the listing without bodies must
    name the same ids as the one with them; ``get_template`` must find a body for each id and alias.
    """
    from sigmarail.features import template_catalog as tc

    listed = {r["id"] for r in tc.list_templates(kind="screener")}
    with_body = {r["id"] for r in tc.list_templates(kind="screener", include_body=True)}
    assert listed - with_body == NO_BODY, f"listed without a body: {sorted(listed - with_body)}"
    for tid in sorted((listed | set(tc._ALIASES) | set(tc._SCREENER_META)) - NO_BODY - NO_BODY_ALIASES):
        assert tc.get_template(tid)["body"], f"{tid} has an empty body"


def test_the_one_template_without_a_definition_stays_listed_as_it_was_served():
    from sigmarail.features import template_catalog as tc

    rows = {r["id"]: r for r in tc.list_templates(kind="screener")}
    assert rows["julian_komar_growth_leaders"]["status"] == "active"
    for name in ("julian_komar_growth_leaders", "komar_growth"):
        record = tc.get_template(name)
        assert record["id"] == "julian_komar_growth_leaders" and record["body"] == {}


def test_julian_komar_is_its_own_preset_and_its_older_names_serve_the_same_screen():
    from sigmarail.features import template_catalog as tc

    komar = tc.get_template("julian_komar")
    assert komar["id"] == "julian_komar" and komar["body"]["where"]
    assert tc.get_template("komar")["id"] == "julian_komar"
    # Served as its own list row before #991 and still is; it carries the same filters.
    best = tc.get_template("julian_komar_best_winners")
    assert best["id"] == "julian_komar_best_winners" and best["body"] == komar["body"]
    listed = {r["id"] for r in tc.list_templates(kind="screener")}
    assert {"julian_komar", "julian_komar_best_winners", "julian_komar_growth_leaders"} <= listed
    assert len(listed) == 43, "the rows served before #991"
