"""The gate serves every approval check, in a fixed order, with words and next steps (ADR 0103 rules 3-5).

``promotion_records.checks`` returns one entry per approval area the start's mode needs: validator and
costs for paper, with risk first for live (ADR 0149). Each is
``{area, title, passed, code, message, next, actor, recorded}`` (rule 7); ``refusal`` is its first failure, so the gate's code is
unchanged. Synthetic records only.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from apps.sigmarail_bridge import promotion_records
from apps.sigmarail_bridge.deployments import (
    MISSING_WORDS, NEXT_WORDS, NOT_CHECKED, OVERRIDE_PASSED, PASSED_WORDS, REFUSAL_WORDS, RUN_BEFORE_SIGN_OFF,
    TITLES,
)
from apps.sigmarail_bridge.promotion_gate import PROMOTION_CODES
from apps.sigmarail_bridge.promotion_records import AREAS, LIVE, PAPER, PromotionRecord

# The finances app's autouse fixture reads the database for every test.
pytestmark = pytest.mark.django_db

PROMOTED = PromotionRecord(evidence_status="evidence", sign_off_id="sign-off-1", sign_off_withdrawn=False,
                           rejection_stands=False, validator_accepted=True, costs_stated=True)


def _codes(record):
    return [check["code"] for check in promotion_records.checks(record, LIVE)]


def test_a_promoted_live_run_passes_every_area_in_order():
    checks = promotion_records.checks(PROMOTED, LIVE)
    assert [check["area"] for check in checks] == ["risk", "validator", "costs"] == list(AREAS[LIVE])
    for check in checks:
        assert check == {"area": check["area"], "title": TITLES[check["area"]], "passed": True, "code": None,
                         "message": PASSED_WORDS[check["area"]], "next": None, "actor": None, "recorded": None}
    assert promotion_records.refusal(PROMOTED, LIVE) is None


@pytest.mark.parametrize("change", [
    {"evidence_status": "exploratory", "sign_off_id": None},
    {"evidence_status": "exploratory", "sign_off_id": None, "version_signed_off": True},
    {"sign_off_withdrawn": True},
])
def test_paper_serves_no_risk_check_and_live_still_fails_it(change):
    """ADR 0149 rules 1 and 2: the same run passes for paper and is refused for live."""
    record = replace(PROMOTED, **change)
    assert promotion_records.checks(record, PAPER) == [
        {"area": "validator", "title": "Validator review", "passed": True, "code": None,
         "message": "The Validator review accepted this version.", "next": None, "actor": None, "recorded": None},
        {"area": "costs", "title": "Trading costs", "passed": True, "code": None,
         "message": "This run's trading costs are stated.", "next": None, "actor": None, "recorded": None},
    ]
    assert promotion_records.refusal(record, PAPER) is None
    code = "risk_sign_off_withdrawn" if record.sign_off_withdrawn else "risk_sign_off_missing"
    assert promotion_records.refusal(record, LIVE)[0] == code
    live = promotion_records.checks(record, LIVE)
    assert [(check["area"], check["code"]) for check in live] == [("risk", code), ("validator", None), ("costs", None)]


def test_a_mode_that_isnt_named_is_never_read_as_paper():
    with pytest.raises(KeyError):
        promotion_records.refusal(PROMOTED, "real")


@pytest.mark.parametrize(("change", "codes"), [
    ({"sign_off_id": None}, ["risk_sign_off_missing", None, None]),
    ({"sign_off_withdrawn": True}, ["risk_sign_off_withdrawn", None, None]),
    ({"rejection_stands": True, "validator_accepted": False}, [None, "validator_rejected", None]),
    ({"validator_accepted": False}, [None, "validator_accept_missing", None]),
    ({"costs_stated": False}, [None, None, "costs_not_stated"]),
    ({"evidence_status": "exploratory", "sign_off_id": None, "validator_accepted": False, "costs_stated": False},
     ["risk_sign_off_missing", "validator_accept_missing", "costs_not_stated"]),
])
def test_every_failing_area_is_listed_and_the_first_is_the_refusal(change, codes):
    record = replace(PROMOTED, **change)
    assert _codes(record) == codes
    first = next(code for code in codes if code)
    assert promotion_records.refusal(record, LIVE)[0] == first
    for check in promotion_records.checks(record, LIVE):
        assert check["passed"] is (check["code"] is None)
        if check["code"]:
            assert check["message"] == MISSING_WORDS[check["code"]] and check["next"] == NEXT_WORDS[check["code"]]


def test_a_record_that_cant_be_read_fails_every_area_closed():
    checks = promotion_records.checks(None, LIVE)
    assert [check["code"] for check in checks] == ["not_promoted"] * 3
    assert all(check["passed"] is False and check["next"] for check in checks)
    # The refusal's sentence is said once, on the first area; the others say they weren't checked.
    assert [check["message"] for check in checks] == [MISSING_WORDS["not_promoted"], NOT_CHECKED, NOT_CHECKED]
    assert promotion_records.refusal(None, LIVE)[0] == "not_promoted"

    paper = promotion_records.checks(None, PAPER)
    assert [(check["area"], check["code"], check["message"]) for check in paper] == [
        ("validator", "not_promoted", MISSING_WORDS["not_promoted"]), ("costs", "not_promoted", NOT_CHECKED)]
    assert promotion_records.refusal(None, PAPER)[0] == "not_promoted"


def test_a_run_made_before_the_versions_sign_off_keeps_its_code_and_says_which_case():
    """ADR 0103 rule 4: no new code; the risk entry's words name the case."""
    before = replace(PROMOTED, evidence_status="exploratory", sign_off_id=None, version_signed_off=True)
    risk = promotion_records.checks(before, LIVE)[0]
    assert risk["code"] == "risk_sign_off_missing"
    assert (risk["message"], risk["next"]) == (RUN_BEFORE_SIGN_OFF["missing"], RUN_BEFORE_SIGN_OFF["next"])
    assert risk["message"] != MISSING_WORDS["risk_sign_off_missing"]
    assert promotion_records.refusal(before, LIVE)[0] == "risk_sign_off_missing"
    assert promotion_records.refusal_sentence(before, LIVE) == RUN_BEFORE_SIGN_OFF["refusal"]

    never = replace(before, version_signed_off=False)
    assert promotion_records.checks(never, LIVE)[0]["message"] == MISSING_WORDS["risk_sign_off_missing"]
    assert promotion_records.refusal_sentence(never, LIVE) == REFUSAL_WORDS["risk_sign_off_missing"]

    # A withdrawn sign-off with a newer one standing: the withdrawal's sentence, a new backtest next.
    resigned = replace(PROMOTED, sign_off_withdrawn=True, version_signed_off=True)
    risk = promotion_records.checks(resigned, LIVE)[0]
    assert (risk["code"], risk["message"]) == ("risk_sign_off_withdrawn", MISSING_WORDS["risk_sign_off_withdrawn"])
    assert risk["next"] == RUN_BEFORE_SIGN_OFF["next"]
    assert promotion_records.refusal_sentence(resigned, LIVE) == REFUSAL_WORDS["risk_sign_off_withdrawn"]


def test_a_check_line_states_the_fact_alone_and_doesnt_repeat_its_next_step():
    """#963 review: a failing line sits under the verdict, so it never restates it, and its next
    step is served beside it, so the line doesn't say it too."""
    lines = [*MISSING_WORDS.values(), RUN_BEFORE_SIGN_OFF["missing"], NOT_CHECKED]
    for line in lines:
        assert not line.lower().startswith("not approved"), line
    for code, line in MISSING_WORDS.items():
        assert NEXT_WORDS[code] not in line and "run a new backtest" not in line.lower(), line
        assert "override" not in line.lower() or code != "validator_rejected", line
    assert "sign-off records" not in " ".join([*REFUSAL_WORDS.values(), *lines])  # one name: approval records


def test_the_validators_passed_line_says_which_happened():
    accepted = promotion_records.checks(PROMOTED, LIVE)[1]
    overridden = promotion_records.checks(replace(PROMOTED, validator_overrode=True), LIVE)[1]
    assert accepted["message"] == "The Validator review accepted this version."
    assert overridden["passed"] is True and overridden["message"] == (
        "The workspace's owner overrode the Validator review's rejection of this version.")


VALIDATOR_MISSING_NEXT = (
    "Have someone try to prove this version's backtest wrong, then record an accept or a reject. If you work alone, "
    "that can be you. It is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.")
VALIDATOR_REJECTED_NEXT = (
    "Change the strategy, run a new backtest and have the new version reviewed. Or, while this is still the "
    "strategy's saved version, the workspace's owner can override the rejection in the editor, under Sign-offs and "
    "decisions.")


@pytest.mark.parametrize(("change", "code", "message", "next_step", "actor", "recorded"), [
    ({"validator_accepted": False}, "validator_accept_missing",
     "This version has no Validator review yet.", VALIDATOR_MISSING_NEXT, "validator_review", None),
    ({"validator_accepted": False, "rejection_stands": True,
      "validator_recorded": {"at": "2026-12-20T10:00:00+00:00", "by": "validator"}}, "validator_rejected",
     "The Validator review rejected this version.", VALIDATOR_REJECTED_NEXT, "you",
     {"at": "2026-12-20T10:00:00+00:00", "by": "validator"}),
])
def test_a_failing_validator_review_says_who_acts_and_what_is_on_record(
        change, code, message, next_step, actor, recorded):
    """#999's agreed words, and ADR 0103 rule 7's keys."""
    assert promotion_records.checks(replace(PROMOTED, **change), PAPER)[0] == {
        "area": "validator", "title": "Validator review", "passed": False, "code": code, "message": message,
        "next": next_step, "actor": actor, "recorded": recorded}


@pytest.mark.parametrize(("change", "actor"), [
    ({"sign_off_id": None}, "risk_review"),
    ({"sign_off_withdrawn": True}, "risk_review"),
    ({"sign_off_id": None, "version_signed_off": True}, "you"),  # a new backtest clears it
    ({"sign_off_withdrawn": True, "version_signed_off": True}, "you"),
])
def test_a_failing_risk_review_names_risk_until_a_sign_off_stands(change, actor):
    risk = promotion_records.checks(replace(PROMOTED, **change), LIVE)[0]
    assert (risk["title"], risk["actor"]) == ("Risk review", actor)


def test_you_clear_the_costs_and_records_that_cant_be_read():
    costs = promotion_records.checks(replace(PROMOTED, costs_stated=False), PAPER)[1]
    assert (costs["title"], costs["actor"], costs["recorded"]) == ("Trading costs", "you", None)
    assert [(check["actor"], check["recorded"]) for check in promotion_records.checks(None, LIVE)] == [("you", None)] * 3


def test_what_is_on_record_is_served_whether_or_not_the_run_passes():
    """ADR 0103 rule 7: ``recorded`` is the version's, so a run made before the sign-off shows it too."""
    signed = {"at": "2026-12-18T09:00:00+00:00", "by": "risk"}
    accepted = {"at": "2026-12-19T09:00:00+00:00", "by": "validator"}
    record = replace(PROMOTED, sign_off_id=None, version_signed_off=True, sign_off_recorded=signed,
                     validator_recorded=accepted)
    assert [(check["passed"], check["recorded"]) for check in promotion_records.checks(record, LIVE)] == [
        (False, signed), (True, accepted), (True, None)]


def test_every_promotion_code_has_words_and_a_next_step():
    """ADR 0103 rule 5: a code without a sentence or a next step fails here."""
    assert PROMOTION_CODES <= set(REFUSAL_WORDS), sorted(PROMOTION_CODES - set(REFUSAL_WORDS))
    assert PROMOTION_CODES <= set(NEXT_WORDS), sorted(PROMOTION_CODES - set(NEXT_WORDS))
    assert PROMOTION_CODES <= set(MISSING_WORDS), sorted(PROMOTION_CODES - set(MISSING_WORDS))
    assert set(PASSED_WORDS) == set(AREAS[LIVE])
    for words in [*NEXT_WORDS.values(), *PASSED_WORDS.values(), *MISSING_WORDS.values(),
                  *RUN_BEFORE_SIGN_OFF.values(), NOT_CHECKED, OVERRIDE_PASSED]:
        assert words and "_" not in words and "Id" not in words, words


def test_every_code_a_check_can_return_is_a_promotion_code():
    records = [None, PROMOTED, *(replace(PROMOTED, **change) for change in (
        {"sign_off_id": None}, {"sign_off_withdrawn": True}, {"rejection_stands": True},
        {"validator_accepted": False}, {"costs_stated": False}))]
    codes = {check["code"] for record in records for check in promotion_records.checks(record, LIVE)} - {None}
    assert codes == PROMOTION_CODES
