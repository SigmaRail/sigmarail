"""Every slot states its question and what runs in it on its own, each item with a record (ADR 0081).

The test fails when a slot has no question, or a fixed behaviour has no record, so a behaviour
the runtime adds without a record can't be taught as settled (ADR 0081 rule 1).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.rules import SLOT_RULES, SLOTS

ADR_DIR = Path(__file__).resolve().parents[3] / "docs" / "adr"


@pytest.mark.parametrize("slot", SLOTS)
def test_every_slot_has_a_question_and_fixed_behaviours(slot):
    rules = SLOT_RULES[slot]
    assert rules.question.strip().endswith("?"), f"{slot}: no question"
    assert rules.fixed, f"{slot}: no fixed behaviour"
    ids = [f.id for f in rules.fixed]
    assert len(ids) == len(set(ids)), f"{slot}: duplicate fixed ids"
    for item in rules.fixed:
        assert item.text.strip(), f"{slot}.{item.id}: no text"
        assert item.records, f"{slot}.{item.id}: no record"
        assert all(re.fullmatch(r"\d{4}", r) for r in item.records), f"{slot}.{item.id}: {item.records}"


def test_every_cited_record_is_accepted():
    if not ADR_DIR.is_dir():
        pytest.skip("design records are not in this checkout")
    cited = {r for slot in SLOTS for f in SLOT_RULES[slot].fixed for r in f.records}
    for record in sorted(cited):
        files = list(ADR_DIR.glob(f"{record}-*.md"))
        assert len(files) == 1, f"ADR {record}: {len(files)} files"
        status = next(line for line in files[0].read_text().splitlines() if "**Status:**" in line)
        assert status.split("**Status:**", 1)[1].strip().startswith("Accepted"), f"ADR {record}: {status}"


def test_authoring_serves_question_and_fixed():
    served = {s["slot"]: s for s in v3_authoring()["slots"]}
    for slot in SLOTS:
        assert served[slot]["question"] == SLOT_RULES[slot].question
        assert served[slot]["fixed"] == [
            {"id": f.id, "text": f.text, "records": list(f.records)} for f in SLOT_RULES[slot].fixed
        ]
