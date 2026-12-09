"""Every slot serves a profile: does, inputs, capabilities, outputs, how rules run (ADR 0090).

The tests fail when a capability or output has no accepted record (rule 3), when an example
names a rule id the example strategy doesn't have (rule 4), when an input names a namespace
the slot can't read, or when served text carries an issue number or a record number.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.rules import SLOT_RULES, SLOTS
from sigmarail_spec.rules.slot_profiles import RULES_RUN, profile_json

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT.parents[1] / "docs" / "adr"
EXAMPLE = ROOT / "examples" / "v3" / "trend-template-breakout.json"

_NOT_FOR_A_PERSON = re.compile(r"#\d+|\bADR\b|\b0\d{3}\b")


def _texts(slot):
    p = SLOT_RULES[slot].profile
    yield RULES_RUN
    yield p.does
    yield p.rules_run
    for i in p.inputs:
        yield i.text
    for i in (*p.capabilities, *p.outputs):
        yield i.title
        yield i.summary
        yield i.text


def _example_rule_ids():
    doc = json.loads(EXAMPLE.read_text())
    return {r["id"] for slot in SLOTS for r in doc[slot].get("rules", [])}


@pytest.mark.parametrize("slot", SLOTS)
def test_every_slot_has_a_profile(slot):
    p = SLOT_RULES[slot].profile
    assert p is not None, f"{slot}: no profile"
    assert p.does.strip() and p.rules_run.strip() and p.inputs
    ids = [i.id for i in p.inputs]
    assert len(ids) == len(set(ids)), f"{slot}: duplicate input ids"
    ids = [i.id for i in (*p.capabilities, *p.outputs)]
    assert len(ids) == len(set(ids)), f"{slot}: duplicate topic ids"


@pytest.mark.parametrize("slot", SLOTS)
def test_inputs_name_only_what_the_slot_reads(slot):
    for item in SLOT_RULES[slot].profile.inputs:
        assert set(item.namespaces) <= SLOT_RULES[slot].namespaces, f"{slot}.{item.id}: {item.namespaces}"


@pytest.mark.parametrize("slot", SLOTS)
def test_every_capability_and_output_has_a_record_and_text(slot):
    p = SLOT_RULES[slot].profile
    for item in (*p.capabilities, *p.outputs):
        assert item.title.strip() and item.text.strip(), f"{slot}.{item.id}: no text"
        assert item.records, f"{slot}.{item.id}: no record"
        assert all(re.fullmatch(r"\d{4}", r) for r in item.records), f"{slot}.{item.id}: {item.records}"


@pytest.mark.parametrize("slot", SLOTS)
def test_examples_name_rules_of_the_example(slot):
    known = _example_rule_ids()
    for item in (*SLOT_RULES[slot].profile.capabilities, *SLOT_RULES[slot].profile.outputs):
        assert set(item.rules) <= known, f"{slot}.{item.id}: {set(item.rules) - known} not in the example"


@pytest.mark.parametrize("slot", SLOTS)
def test_profile_text_is_for_a_person(slot):
    for text in _texts(slot):
        assert not _NOT_FOR_A_PERSON.search(text or ""), f"{slot}: {text!r}"


def test_every_profile_record_is_accepted():
    if not ADR_DIR.is_dir():
        pytest.skip("design records are not in this checkout")
    cited = {
        r for slot in SLOTS
        for item in (*SLOT_RULES[slot].profile.capabilities, *SLOT_RULES[slot].profile.outputs)
        for r in item.records
    }
    for record in sorted(cited):
        files = list(ADR_DIR.glob(f"{record}-*.md"))
        assert len(files) == 1, f"ADR {record}: {len(files)} files"
        status = next(line for line in files[0].read_text().splitlines() if "**Status:**" in line)
        assert status.split("**Status:**", 1)[1].strip().startswith("Accepted"), f"ADR {record}: {status}"


def test_authoring_serves_the_profile():
    served = {s["slot"]: s for s in v3_authoring()["slots"]}
    for slot in SLOTS:
        assert served[slot]["profile"] == profile_json(SLOT_RULES[slot].profile, slot)


# What Studio's sidecar renders: paragraphs, "- " lists, **bold**, *italic* and `code`.
_NOT_RENDERED = re.compile(r"^[ \t]*(#|>|\d+[.)] |\* |\+ )|^[ \t]+- |\]\(|\||<[a-z/]|^```", re.M)


@pytest.mark.parametrize("slot", SLOTS)
def test_text_keeps_to_what_studio_renders(slot):
    for text in _texts(slot):
        assert not _NOT_RENDERED.search(text or ""), f"{slot}: {text!r}"


def test_shared_headings_are_served():
    served = {s["slot"]: s for s in v3_authoring()["slots"]}
    assert served["risk"]["profile"]["titles"] == {
        "does": "What Risk does", "inputs": "What your rules can use", "rules_run": "How rules run"}
