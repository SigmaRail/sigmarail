"""Every slot states the question it answers (ADR 0054 rule 1).

What the runtime does in a slot on its own is stated in the slot's profile, each with its
records (ADR 0090 rule 2; tested in ``test_slot_profiles.py``).
"""

from __future__ import annotations

import pytest

from sigmarail_spec.authoring_v3 import v3_authoring
from sigmarail_spec.rules import SLOT_RULES, SLOTS


@pytest.mark.parametrize("slot", SLOTS)
def test_every_slot_has_a_question(slot):
    assert SLOT_RULES[slot].question.strip().endswith("?"), f"{slot}: no question"


def test_authoring_serves_the_question_and_no_fixed_list():
    served = {s["slot"]: s for s in v3_authoring()["slots"]}
    for slot in SLOTS:
        assert served[slot]["question"] == SLOT_RULES[slot].question
        assert "fixed" not in served[slot]  # ADR 0090 rule 2: the profile replaces it
