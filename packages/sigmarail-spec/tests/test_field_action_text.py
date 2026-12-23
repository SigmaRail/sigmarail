"""Every field a rule reads, every action, action field and namespace has plain text (ADR 0082).

The test fails when one of them has no ``title``, ``unit`` or ``meaning``, so a new field or
action can't be added without text a person can read.
"""

from __future__ import annotations

import json
import re
from importlib.resources import files

import pytest

from sigmarail_spec.authoring_v3 import authoring_fields, v3_authoring
from sigmarail_spec.document import GROUP_FIELD_TEXT, MARKET_FIELDS, REGIME_FIELDS, STATE_FIELDS
from sigmarail_spec.lang import FieldSpec
from sigmarail_spec.lang.schema import UNITS
from sigmarail_spec.lang.screener import screener_text
from sigmarail_spec.rules import ACTION_TYPES, NAMESPACE_TEXT, SLOT_RULES

#: Units each language type may carry (ADR 0082 rule 1).
_TYPE_UNITS = {"bool": {"bool"}, "string": {"text", "date"}, "number": UNITS - {"bool", "text", "date"}}
#: Record numbers and code-only words a person shouldn't meet in a meaning.
_DEVELOPER_TEXT = re.compile(r"\bADR\b|\bdesign section\b|\bNone\b")


def field_problems(spec: FieldSpec) -> list[str]:
    """What is missing or inconsistent in one field's text."""
    key = f"{spec.ns}.{spec.name}"
    problems = [f"{key}: no {attr}" for attr in ("title", "unit", "meaning") if not getattr(spec, attr)]
    if spec.unit and spec.unit not in _TYPE_UNITS[spec.type]:
        problems.append(f"{key}: unit {spec.unit} on a {spec.type}")
    if spec.basis != "none" and spec.unit not in ("price", "dollars"):
        problems.append(f"{key}: a {spec.basis} price reads in unit {spec.unit}")
    return problems


def action_problems(cls) -> list[str]:
    """What is missing in one action's text or its fields' text."""
    name = cls.model_fields["type"].default
    problems = [f"{name}: no {attr}" for attr in ("title", "meaning") if not getattr(cls, attr)]
    for field_name, info in cls.model_fields.items():
        if field_name == "type":
            continue
        extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
        if not info.title:
            problems.append(f"{name}.{field_name}: no title")
        if extra.get("unit") not in UNITS:
            problems.append(f"{name}.{field_name}: no unit")
        if not info.description:
            problems.append(f"{name}.{field_name}: no meaning")
    return problems


def test_the_checks_catch_a_field_without_text():
    assert field_problems(FieldSpec("pos", "made_up", "number", backends=frozenset({"python"}))) == [
        "pos.made_up: no title", "pos.made_up: no unit", "pos.made_up: no meaning"]
    assert field_problems(FieldSpec("pos", "flag", "bool", backends=frozenset({"python"}), title="Flag",
                                    unit="count", meaning="A flag.")) == ["pos.flag: unit count on a bool"]


def test_the_checks_catch_an_action_without_text():
    from typing import Literal

    from sigmarail_spec.lang import Expr
    from sigmarail_spec.rules.actions import Action

    class Bare(Action):
        type: Literal["bare"] = "bare"
        size: Expr

    assert action_problems(Bare) == ["bare: no title", "bare: no meaning", "bare.size: no title",
                                     "bare.size: no unit", "bare.size: no meaning"]


def test_every_readable_field_has_a_title_unit_and_meaning():
    fields = authoring_fields()
    assert {f.ns for f in fields} >= {"row", "pos", "sym", "order", "acct", "cand", "mkt", "regime"}
    problems = [p for spec in fields for p in field_problems(spec)]
    assert problems == []


@pytest.mark.parametrize("spec", [*STATE_FIELDS, *MARKET_FIELDS, *REGIME_FIELDS], ids=lambda s: f"{s.ns}.{s.name}")
def test_written_meanings_are_for_a_person(spec):
    assert not _DEVELOPER_TEXT.search(spec.meaning), spec.meaning


@pytest.mark.parametrize("cls", ACTION_TYPES, ids=lambda c: c.model_fields["type"].default)
def test_every_action_and_action_field_has_text(cls):
    assert action_problems(cls) == []
    texts = [cls.meaning] + [i.description for n, i in cls.model_fields.items() if n != "type"]
    assert not any(_DEVELOPER_TEXT.search(t) for t in texts)


def test_every_namespace_a_slot_lists_has_text():
    listed = {ns for rules in SLOT_RULES.values() for ns in rules.namespaces}
    assert listed <= set(NAMESPACE_TEXT)
    assert all(t.title and t.meaning for t in NAMESPACE_TEXT.values())


def test_group_suffixes_have_text():
    from sigmarail_spec.document import GROUP_FIELD_SUFFIXES

    assert set(GROUP_FIELD_TEXT) == set(GROUP_FIELD_SUFFIXES)
    assert all(title and unit in UNITS and "{by}" in meaning for title, unit, meaning in GROUP_FIELD_TEXT.values())


def test_authoring_serves_the_text():
    served = v3_authoring()
    for field in served["fields"]:
        assert field.get("title") and field.get("unit") and field.get("meaning"), field
    for action in served["actions"]:
        assert action["title"] and action["meaning"], action["type"]
        for field in action["fields"]:
            assert field.get("title") and field.get("unit") and field.get("meaning"), (action["type"], field)
    assert {t["ns"] for t in served["namespaces"]} == set(NAMESPACE_TEXT)
    assert {(f["ns"], f["name"]) for f in served["fields"]} >= {(f.ns, f.name) for f in (*MARKET_FIELDS, *REGIME_FIELDS)}


def test_counts_are_sessions_or_calendar_days_as_the_runtime_counts():
    """The runtime counts these in sessions (``state.py``), whatever their names say; a pause
    counts calendar days (ADR 0033)."""
    units = {(f.ns, f.name): f.unit for f in STATE_FIELDS}
    for key in [("pos", "days_held"), ("pos", "sessions_since_entry"), ("sym", "days_since_exit"),
                ("sym", "sessions_since_price"), ("order", "days_since_reject"), ("cand", "period_days")]:
        assert units[key] == "sessions", key
    by_type = {c.model_fields["type"].default: c for c in ACTION_TYPES}
    assert by_type["pause_entries"].model_fields["days"].json_schema_extra["unit"] == "calendar_days"
    assert by_type["cooldown"].model_fields["sessions"].json_schema_extra["unit"] == "sessions"
    assert by_type["insight"].model_fields["period_days"].json_schema_extra["unit"] == "sessions"


#: Table names, SQL files and record numbers: what a row meaning must not lean on (#715).
_SOURCE_TEXT = re.compile(
    r"\b(daily_metrics\w*|daily_prices|relative_strength\w*|industry_group_strength|screener_\w+|"
    r"minervini_trend_template|tickers\.\w+)\b|\.sql\b|\bADR \d{4}\b|\b0\d{3}\b|"
    r"\b[A-Z][A-Z0-9]*_\w+\b")  # an upper-case code name such as ATR_14


def test_row_meanings_are_the_entity_definitions_not_source_names():
    """A row field's meaning is its entity's plain definition, never a table, SQL file or record."""
    from sigmarail_spec.lang.screener import screener_catalog, screener_text

    text = screener_text()
    rows = list(screener_catalog())
    assert rows
    for spec in rows:
        definition = text.get(spec.name, ("", None, ""))[2]
        if definition:
            assert spec.meaning == definition, spec.name
    leaning = [f"row.{f['name']}: {f['meaning']}" for f in v3_authoring()["fields"]
               if f["ns"] == "row" and _SOURCE_TEXT.search(f.get("meaning") or "")]
    assert not leaning, leaning


def test_every_model_field_and_risk_mode_has_text():
    """ADR 0082 rule 3: allocation, group limit, schedule, parameter and rule fields, and each risk mode."""
    served = v3_authoring()
    missing = []
    for model in ("allocation", "schedule", "param", "rule"):
        for field in served[model]["fields"]:
            for item in [field, *field.get("item_fields", [])]:
                missing += [f"{model}.{item['name']}: no {k}" for k in ("title", "unit", "meaning") if not item.get(k)]
                if item.get("unit") and item["unit"] not in UNITS:
                    missing.append(f"{model}.{item['name']}: unit {item['unit']}")
                if _DEVELOPER_TEXT.search(item.get("meaning") or ""):
                    missing.append(f"{model}.{item['name']}: developer text")
    assert not missing, missing
    assert set(served["risk_mode_text"]) == set(served["risk_modes"])
    assert all(t["title"] and t["meaning"] for t in served["risk_mode_text"].values())


def test_served_text_names_no_issue_numbers():
    """Served copy is for a person: it never cites a tracker issue such as #722."""
    import json

    from sigmarail_spec.glossary import entries

    served = json.dumps(v3_authoring()) + json.dumps(entries())
    assert not re.findall(r"#\d+", served)


def test_a_dividend_per_share_field_is_in_dollars_and_is_not_converted():
    # The source gives dividends per share in US dollars, so dividing by the rate converts it twice (#1428).
    text = {column: screener_text()[column] for column in ("ary_dps", "mry_dps")}
    assert {column: unit for column, (_, unit, _) in text.items()} == {"ary_dps": "dollars", "mry_dps": "dollars"}
    for column, (title, _, meaning) in text.items():
        assert title.endswith("(US dollars per share)"), column
        assert "It is already in US dollars" in meaning, column
        assert "don't divide it by the exchange rate field" in meaning, column
        assert "or divide by" not in meaning, column


def test_an_exchange_rate_says_it_is_reporting_currency_per_dollar():
    # 157.56 for a company that reports in yen: units of its currency per US dollar, not the reverse (#1428).
    titles = {
        "art_fxusd": "Exchange rate, units of reporting currency per US dollar, trailing 12 months as reported (ratio)",
        "mrt_fxusd": "Exchange rate, units of reporting currency per US dollar, trailing 12 months, restated (ratio)",
    }
    for column, expected in titles.items():
        title, unit, meaning = screener_text()[column]
        assert (title, unit) == (expected, "ratio")
        assert meaning.endswith(
            "Divide an amount in the reporting currency by it to get US dollars. "
            "Don't divide an amount that is already in US dollars, such as dividends per share."), column
    doc = json.loads(files("sigmarail_spec").joinpath("data/fields.json").read_text(encoding="utf-8"))
    served = {f["table"]: (f["metadata"]["definition"], f["description"])
              for f in doc["fields"] if f["column"] == "fxusd" and f["table"] in ("art", "mrt")}
    # The SQL column comment is served as the description, so it states the direction too.
    art = ("kind=vendor_copy. Units of the reporting currency per US dollar (ART); "
           "1 for a company that reports in US dollars.")
    mrt = ("kind=vendor_copy. Units of the reporting currency per US dollar (MRT); "
           "1 for a company that reports in US dollars.")
    assert served == {"art": (art, art), "mrt": (mrt, mrt)}
