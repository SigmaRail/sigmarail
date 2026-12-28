"""Risk sign-offs, Validator decisions and owner overrides, and the gate that reads them (#904).

ADR 0036, ADR 0037 rule 3 and ADR 0065 rule 8, against the real tables: no ``promotion_records``
patch. Synthetic data only; ClickHouse is a fake and nothing is launched.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.multitenancy.constants import TenantUserRole
from apps.sigmarail_bridge import evidence, promotion_records
from apps.sigmarail_bridge.deployments import REFUSAL_WORDS, request_deployment_action
from apps.sigmarail_bridge.graphql import Mutation, Query
from apps.sigmarail_bridge.models import (
    RiskSignOff,
    StrategyRevision,
    ValidatorDecision,
    ValidatorOverride,
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)

from .test_promotion_gate import FakeClickHouse, _run_row
from .v3_examples import at_the_open, example

pytestmark = pytest.mark.django_db

STATED_COSTS = {"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0}
LIMITS = {"max_drawdown_pct": 20, "max_position_weight": 0.1}
MCP = Path(__file__).resolve().parents[4] / "mcp-server"


@pytest.fixture
def setup(user, tenant, tenant_membership_factory):
    """A saved version 3 strategy (its owner is the workspace owner)."""
    tenant_membership_factory(user=user, tenant=tenant, role=TenantUserRole.OWNER)
    api = APIClient()
    api.force_authenticate(user=user)
    api.defaults["HTTP_X_TENANT_ID"] = to_global_id("TenantType", tenant.id)
    document = at_the_open(example("liquid-rs-leaders"))
    created = api.post("/api/backtests/specs", {"ir_id": "leaders", "title": "Leaders", "spec": document},
                       format="json")
    assert created.status_code == 201, created.json()
    return SimpleNamespace(user=user, tenant=tenant, api=api, document=document,
                           hash=created.json()["ir_content_hash"])


def _sign_off(setup, **overrides):
    return evidence.record_sign_off(setup.tenant, setup.user, **{
        "ir_id": "leaders", "content_hash": setup.hash, "limits": LIMITS,
        "rationale": "Limits set before any result was seen.", "label": "risk", **overrides})


def _admit(setup, run_id, costs=STATED_COSTS):
    """A finished run admitted now, as the jobs endpoint admits one (ADR 0036 rule 3)."""
    return WorkspaceBacktestReference.objects.create(
        tenant=setup.tenant, created_by=setup.user, ir_id="leaders", job_id=run_id, run_id=run_id,
        strategy_content_hash=setup.hash, strategy_snapshot=setup.document, status="done",
        configuration={"cost_assumptions": costs} if costs else {},
        **evidence.admission_evidence(setup.tenant, "leaders", setup.hash))


def _decide(setup, decision, run_ids, reasons=()):
    return evidence.record_validator_decision(
        setup.tenant, setup.user, ir_id="leaders", content_hash=setup.hash, decision=decision,
        run_ids=list(run_ids), reasons=list(reasons), label="validator")


def _start(setup, run_id):
    fake = FakeClickHouse({run_id: _run_row(run_id, setup.hash)})
    with patch("apps.sigmarail_bridge.promotion_gate._backtest_report", return_value={"metrics": {}}):
        return request_deployment_action(setup.tenant, setup.user, action="start", ir_id="leaders",
                                         approval_run_id=run_id, starting_cash="100000", account_type="cash",
                                         client_factory=lambda: fake)


# --- ADR 0036: sign-offs and a run's evidence status ------------------------------------------

def test_a_run_is_evidence_only_with_a_sign_off_standing_at_admission(setup):
    before = _admit(setup, "before")
    signed = _sign_off(setup)
    assert signed["ok"], signed
    after = _admit(setup, "after")

    assert evidence.run_evidence(before) == {"status": "exploratory", "sign_off_id": None}
    assert evidence.run_evidence(after) == {"status": "evidence", "sign_off_id": signed["sign_off"]["sign_off_id"]}
    before.refresh_from_db()
    assert before.evidence_status == "exploratory"  # a later sign-off never upgrades a run (rule 3)


def test_the_jobs_endpoint_admits_a_run_with_its_evidence(setup):
    sign_off_id = _sign_off(setup)["sign_off"]["sign_off_id"]
    response = setup.api.post("/api/backtests/jobs", {
        "ir_id": "leaders", "start_date": "2024-12-02", "end_date": "2024-12-05",
        "cost_assumptions": STATED_COSTS, "extra_env": {"initial-cash": "100000", "benchmark": "SPY"},
    }, format="json")
    assert response.status_code == 202, response.json()
    run = WorkspaceBacktestReference.objects.get(job_id=response.json()["job_id"])
    assert (run.evidence_status, str(run.sign_off_id)) == ("evidence", sign_off_id)
    job = setup.api.get(f"/api/backtests/jobs/{run.job_id}").json()
    assert job["evidence"] == {"status": "evidence", "sign_off_id": sign_off_id}


def test_a_sign_off_names_a_saved_version_without_diagnostics_and_real_limits(setup):
    assert _sign_off(setup, content_hash="f" * 64)["code"] == "version_not_found"
    assert _sign_off(setup, ir_id="nobody")["code"] == "not_found"
    for limits in ({}, {"max_drawdown_pct": "twenty"}, {"max_drawdown_pct": True}, [20]):
        assert _sign_off(setup, limits=limits)["code"] == "invalid_input", limits
    assert _sign_off(setup, label=" ")["code"] == "invalid_input"
    with patch("apps.sigmarail_bridge.strategy_store.document_diagnostics", return_value=[{"code": "x"}]):
        assert _sign_off(setup)["code"] == "version_has_diagnostics"
    assert not RiskSignOff.objects.exists()


def test_a_withdrawal_is_a_new_record_and_is_made_once(setup):
    sign_off_id = _sign_off(setup)["sign_off"]["sign_off_id"]
    run = _admit(setup, "approval")

    withdrawn = evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id=sign_off_id,
                                           reason="Limits too loose.", label="risk")

    assert withdrawn["ok"] and withdrawn["sign_off"]["withdrawn"] is True
    assert RiskSignOff.objects.count() == 2
    assert evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id=sign_off_id, reason="again",
                                      label="risk")["code"] == "already_withdrawn"
    assert evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id="not-a-uuid", reason="x",
                                      label="risk")["code"] == "not_found"
    run.refresh_from_db()
    assert run.evidence_status == "evidence"  # fixed at admission
    assert evidence.admission_evidence(setup.tenant, "leaders", setup.hash)["evidence_status"] == "exploratory"


def test_records_are_append_only(setup):
    row = RiskSignOff.objects.get(id=_sign_off(setup)["sign_off"]["sign_off_id"])
    row.rationale = "edited"
    with pytest.raises(ValidationError):
        row.save()
    with pytest.raises(ValidationError):
        row.delete()


def _all_three(setup):
    """One row in each evidence table: a sign-off, a rejection and the owner's override of it."""
    _sign_off(setup)
    _admit(setup, "approval")
    rejection = _decide(setup, "reject", ["approval"], ["Not reproduced."])["decision"]["decision_id"]
    assert evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejection,
                                       reason="Checked by hand.")["ok"]
    return (RiskSignOff, ValidatorDecision, ValidatorOverride)


@pytest.mark.parametrize("change", ["update", "delete"])
def test_the_database_refuses_to_edit_or_delete_evidence(setup, change):
    """#935, ADR 0036 rule 2: a bulk update or delete skips the model's guards; Postgres refuses it."""
    for model in _all_three(setup):
        rows = model.objects.filter(tenant=setup.tenant)
        assert rows.exists()
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
            if change == "update":
                rows.update(created_at=timezone.now())
            else:  # straight SQL, as anything outside the models would
                with connection.cursor() as cursor:
                    cursor.execute(f"DELETE FROM {model._meta.db_table}")  # noqa: S608 - a model's table
        assert rows.exists()


def test_deleting_the_user_or_workspace_behind_evidence_is_refused(setup):
    """#935: deleting a user blanked recorded_by (SET_NULL) and deleting a workspace removed its
    evidence (CASCADE). Both are refused while evidence names them."""
    models = _all_three(setup)
    for owner in (setup.user, setup.tenant):
        with pytest.raises(ProtectedError) as refused, transaction.atomic():
            owner.delete()
        protected = {type(row) for row in refused.value.protected_objects}
        assert set(models) <= protected, protected  # evidence itself stops the delete
    assert ValidatorOverride.objects.filter(tenant=setup.tenant, user=setup.user).exists()


def test_each_record_says_who_recorded_it_and_when(setup):
    """#934: Studio lists a version's records with dates and who recorded each: the member's
    name, or their email when they have none. A withdrawal names its own recorder."""
    from apps.users.models import UserProfile

    UserProfile.objects.update_or_create(user=setup.user, defaults={"first_name": "Ada", "last_name": "Risk"})
    signed = _sign_off(setup)["sign_off"]["sign_off_id"]
    assert evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id=signed, reason="Limits too loose.",
                                      label="risk")["ok"]
    _all_three(setup)

    records = evidence.version_records(setup.tenant, setup.user, ir_id="leaders")

    withdrawn = next(s for s in records["sign_offs"] if s["sign_off_id"] == signed)
    assert withdrawn["recorded_by"] == "Ada Risk" and withdrawn["recorded_at"]
    assert withdrawn["withdrawal"]["recorded_by"] == "Ada Risk"
    assert withdrawn["withdrawal"]["user_id"] == str(setup.user.id)
    decision = records["decisions"][0]
    assert decision["recorded_by"] == "Ada Risk" and decision["recorded_at"]
    assert decision["overrides"][0]["recorded_by"] == "Ada Risk" and decision["overrides"][0]["recorded_at"]

    UserProfile.objects.filter(user=setup.user).update(first_name="", last_name="")
    again = evidence.version_records(setup.tenant, setup.user, ir_id="leaders")
    assert again["decisions"][0]["recorded_by"] == setup.user.email


# --- ADR 0037: Validator decisions and overrides ----------------------------------------------

def test_a_decision_names_runs_of_the_version_and_a_rejection_its_reasons(setup):
    _admit(setup, "approval")
    assert _decide(setup, "maybe", ["approval"])["code"] == "invalid_input"
    assert _decide(setup, "reject", ["approval"])["code"] == "invalid_input"  # no reasons
    assert _decide(setup, "accept", [])["code"] == "invalid_input"
    assert _decide(setup, "accept", ["approval", "elsewhere"])["code"] == "run_not_found"
    decided = _decide(setup, "reject", ["approval"], ["Not reproduced."])
    assert decided["ok"] and decided["decision"]["reasons"] == ["Not reproduced."]
    assert decided["decision"]["role"] == "validator"


def test_only_the_owner_overrides_a_rejection(setup, user_factory, tenant_membership_factory):
    _admit(setup, "approval")
    accepted = _decide(setup, "accept", ["approval"])["decision"]["decision_id"]
    rejected = _decide(setup, "reject", ["approval"], ["Overfit."])["decision"]["decision_id"]
    member = user_factory()
    tenant_membership_factory(user=member, tenant=setup.tenant, role=TenantUserRole.MEMBER)

    assert evidence.override_rejection(setup.tenant, member, rejection_id=rejected,
                                       reason="x")["code"] == "owner_only"
    assert evidence.override_rejection(setup.tenant, setup.user, rejection_id=accepted,
                                       reason="x")["code"] == "not_a_rejection"
    overridden = evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejected,
                                             reason="Owner accepts the overfit risk on paper.")
    assert overridden["ok"] and overridden["override"]["rejection_id"] == rejected


# --- ADR 0037 rule 3: the gate reads the stores -----------------------------------------------

def test_paper_starts_from_an_exploratory_run_with_an_accept(setup):
    """ADR 0149 rule 1: no Risk sign-off is on record at all."""
    run = _admit(setup, "approval")
    assert (run.evidence_status, run.sign_off_id) == ("exploratory", None)
    _decide(setup, "accept", ["approval"])

    started = _start(setup, "approval")

    assert started["ok"], started
    assert [check["area"] for check in started["promotion_gate"]["checks"]] == ["validator", "costs"]
    assert WorkspaceDeploymentReference.objects.get().approval_run_id == "approval"
    # Real money keeps the whole gate (rule 2).
    assert _gate(run) is None and _gate(run, "live") == "risk_sign_off_missing"


def test_a_withdrawn_sign_off_doesnt_stop_a_paper_start(setup):
    sign_off_id = _sign_off(setup)["sign_off"]["sign_off_id"]
    run = _admit(setup, "approval")
    _decide(setup, "accept", ["approval"])
    evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id=sign_off_id, reason="r", label="risk")

    assert _start(setup, "approval")["ok"] is True
    assert _gate(run, "live") == "risk_sign_off_withdrawn"


def test_an_owner_override_starts_paper_from_an_exploratory_run(setup):
    _admit(setup, "approval")
    rejected = _decide(setup, "reject", ["approval"], ["Overfit."])["decision"]["decision_id"]
    assert _start(setup, "approval")["code"] == "validator_rejected"
    evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejected, reason="Owner's call.")
    assert _start(setup, "approval")["ok"] is True


def test_a_signed_off_accepted_run_with_stated_costs_starts(setup):
    _sign_off(setup)
    _admit(setup, "approval")
    _decide(setup, "accept", ["approval"])

    started = _start(setup, "approval")

    assert started["ok"], started
    assert WorkspaceDeploymentReference.objects.get().approval_run_id == "approval"


@pytest.mark.parametrize("case, code", [
    ("rejected", "validator_rejected"),
    ("no_accept", "validator_accept_missing"),
    ("no_costs", "costs_not_stated"),
    ("bad_costs", "costs_not_stated"),
])
def test_anything_else_is_refused_with_its_plain_reason(setup, case, code):
    costs = {"no_costs": None, "bad_costs": {"slippage_bps": "lots"}}.get(case, STATED_COSTS)
    _admit(setup, "approval", costs=costs)
    if case == "rejected":
        _decide(setup, "reject", ["approval"], ["Not reproduced."])
    elif case != "no_accept":
        _decide(setup, "accept", ["approval"])

    refused = _start(setup, "approval")

    assert (refused["ok"], refused["code"]) == (False, code)
    assert refused["message"] == REFUSAL_WORDS[code]
    assert not WorkspaceDeploymentReference.objects.exists()


def _gate(run, mode="paper"):
    refused = promotion_records.refusal(promotion_records.load(run), mode)
    return refused[0] if refused else None


def test_paper_needs_an_accept_and_a_rejection_stands_until_an_override_names_it(setup):
    """ADR 0037 rule 2 as amended (#936), and the owner's decision of 2026-12-11: paper needs the
    Validator's accept on the run's version; a rejection stands until the owner overrides it, and
    a later accept is recorded but doesn't clear it."""
    _sign_off(setup)
    run = _admit(setup, "approval")
    assert _gate(run) == "validator_accept_missing"

    rejected = _decide(setup, "reject", ["approval"], ["Overfit."])["decision"]["decision_id"]
    assert _gate(run) == "validator_rejected"

    accepted = _decide(setup, "accept", ["approval"])
    assert accepted["ok"]  # recorded
    assert _gate(run) == "validator_rejected"  # but it doesn't clear the rejection
    stands = evidence.version_records(setup.tenant, setup.user, ir_id="leaders")["versions"][0]
    assert (stands["standing_decision"], stands["standing_decision_id"]) == ("reject", rejected)

    evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejected, reason="Owner's call.")
    assert _gate(run) is None

    again = _decide(setup, "reject", ["approval"], ["Overfit after all."])["decision"]["decision_id"]
    assert _gate(run) == "validator_rejected"  # a new rejection needs its own override
    evidence.override_rejection(setup.tenant, setup.user, rejection_id=again, reason="Owner's call again.")
    assert _gate(run) is None


def test_a_rejection_after_an_accept_is_refused(setup):
    _sign_off(setup)
    run = _admit(setup, "approval")
    _decide(setup, "accept", ["approval"])
    assert _gate(run) is None
    _decide(setup, "reject", ["approval"], ["Found a look-ahead."])
    assert _gate(run) == "validator_rejected"


def test_an_owner_override_counts_without_an_accept(setup):
    _sign_off(setup)
    run = _admit(setup, "approval")
    rejected = _decide(setup, "reject", ["approval"], ["Overfit."])["decision"]["decision_id"]
    evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejected, reason="Owner's call.")
    assert _gate(run) is None


def test_an_accept_on_another_version_doesnt_count(setup):
    _sign_off(setup)
    run = _admit(setup, "approval")
    ValidatorDecision.objects.create(  # an accept that names another version
        tenant=setup.tenant, user=setup.user, ir_id="leaders", content_hash="f" * 64, run_ids=["approval"],
        decision="accept", label="validator")
    assert _gate(run) == "validator_accept_missing"


# --- GraphQL and the MCP: record, never promote ----------------------------------------------

def _info(user):
    return SimpleNamespace(context=SimpleNamespace(user=user))


def test_the_mutations_record_and_the_read_shows_what_stands(setup):
    _admit(setup, "approval")
    info = _info(setup.user)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        signed = Mutation.resolve_sigmarail_record_risk_sign_off(
            None, info, "t", "leaders", setup.hash, LIMITS, "Before results.", "risk")
        decided = Mutation.resolve_sigmarail_record_validator_decision(
            None, info, "t", "leaders", setup.hash, "reject", ["approval"], "validator", reasons=["Overfit."])
        read = Query.resolve_sigmarail_strategy_evidence(None, info, "t", "leaders")

    assert signed["ok"] and decided["ok"]
    saved = StrategyRevision.objects.get(strategy__ir_id="leaders").created_at.isoformat()  # ADR 0026 rule 7
    assert read["versions"] == [{
        "content_hash": setup.hash, "saved_at": saved, "standing_sign_off_id": signed["sign_off"]["sign_off_id"],
        "standing_decision": "reject", "standing_decision_id": decided["decision"]["decision_id"],
        "rejection_overridden": False,
    }]
    assert [s["sign_off_id"] for s in read["sign_offs"]] == [signed["sign_off"]["sign_off_id"]]


def _reviews(setup, content_hash=None):
    return evidence.version_records(setup.tenant, setup.user, ir_id="leaders", content_hash=content_hash)["reviews"]


RISK_NEXT = ("Paper trading doesn't need one. A sign-off is recorded outside Studio, through an AI assistant connected "
             "to SigmaRail MCP.")


def test_a_version_with_no_records_serves_both_reviews_as_missing(setup):
    """ADR 0103 rule 7, with #999's agreed words. No run is chosen, so none has to exist."""
    assert _reviews(setup) == [
        {"area": "risk", "title": "Risk review", "passed": False, "code": "risk_sign_off_missing",
         "message": "None recorded.", "next": RISK_NEXT, "actor": "risk_review", "recorded": None},
        {"area": "validator", "title": "Validator review", "passed": False, "code": "validator_accept_missing",
         "message": "This version has no Validator review yet.",
         "next": "Run a backtest of this version if it has none. Have someone try to prove this version's backtest "
                 "wrong, then record an accept or a reject. If you work alone, that can be you. It is recorded outside "
                 "Studio, through an AI assistant connected to SigmaRail MCP.",
         "actor": "validator_review", "recorded": None},
    ]


def test_the_risk_review_follows_the_sign_off_that_stands(setup):
    first = _sign_off(setup, label="desk risk")["sign_off"]
    assert _reviews(setup)[0] == {
        "area": "risk", "title": "Risk review", "passed": True, "code": None, "message": "Signed off.", "next": None,
        "actor": None, "recorded": {"at": first["recorded_at"], "by": "desk risk"}}

    evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id=first["sign_off_id"], reason="r", label="risk")
    assert _reviews(setup)[0] == {
        "area": "risk", "title": "Risk review", "passed": False, "code": "risk_sign_off_withdrawn",
        "message": "The sign-off was withdrawn.", "next": RISK_NEXT, "actor": "risk_review", "recorded": None}

    second = _sign_off(setup)["sign_off"]  # one withdrawn, a newer one stands
    assert _reviews(setup)[0]["recorded"] == {"at": second["recorded_at"], "by": "risk"}


def test_the_validator_review_follows_the_decision_or_override_that_stands(setup):
    run = _admit(setup, "approval")

    def served():
        """The review's entry; the gate serves the same record for a run of the version."""
        review = _reviews(setup)[1]
        gate = promotion_records.checks(promotion_records.load(run), "paper")[0]
        assert gate == review
        return review["code"], review["message"], review["actor"], review["recorded"]

    accepted = _decide(setup, "accept", ["approval"])["decision"]
    assert served() == (None, "The Validator review accepted this version.", None,
                        {"at": accepted["recorded_at"], "by": "validator"})

    rejected = _decide(setup, "reject", ["approval"], ["Overfit."])["decision"]
    _decide(setup, "accept", ["approval"])  # a later accept doesn't clear the rejection (#936)
    assert served() == ("validator_rejected", "The Validator review rejected this version.", "you",
                        {"at": rejected["recorded_at"], "by": "validator"})


def test_an_override_is_on_record_as_the_workspace_owners(setup):
    run = _admit(setup, "approval")
    rejected = _decide(setup, "reject", ["approval"], ["Overfit."])["decision"]["decision_id"]
    override = evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejected, reason="r")["override"]
    review = _reviews(setup)[1]
    assert review == {
        "area": "validator", "title": "Validator review", "passed": True, "code": None,
        "message": "The workspace's owner overrode the Validator review's rejection of this version.", "next": None,
        "actor": None, "recorded": {"at": override["recorded_at"], "by": "workspace owner"}}
    assert promotion_records.checks(promotion_records.load(run), "paper")[0] == review


def test_reviews_are_of_the_named_version_and_empty_for_one_never_saved(setup):
    _sign_off(setup)
    changed = {**setup.document, "name": "Another version"}
    saved = setup.api.post("/api/backtests/specs", {"ir_id": "leaders", "title": "Leaders", "spec": changed,
                                                    "expected_hash": setup.hash}, format="json")
    assert saved.status_code in (200, 201), saved.json()
    assert saved.json()["ir_content_hash"] != setup.hash

    assert _reviews(setup)[0]["code"] == "risk_sign_off_missing"  # the current version, not signed off
    assert _reviews(setup, setup.hash)[0]["code"] is None  # the earlier one, by its hash
    assert _reviews(setup, f" {setup.hash} ")[0]["code"] is None  # stray spaces are not another version
    assert _reviews(setup, "f" * 64) == []


def test_the_mcp_records_sign_offs_and_decisions_but_cant_override_or_promote():
    if not MCP.is_dir():
        pytest.skip("the MCP server package is not in this checkout")
    allowlist = set((MCP / "mutation-allowlist.txt").read_text().split())
    assert {"RecordSigmaRailRiskSignOff", "WithdrawSigmaRailRiskSignOff",
            "RecordSigmaRailValidatorDecision"} <= allowlist
    operations = " ".join(p.read_text() for p in (MCP / "operations").glob("*.graphql"))
    assert "sigmarailOverrideValidatorRejection" not in operations  # ADR 0037 rule 4: Studio only
    assert "GetSigmaRailStrategyEvidence" in operations
    deployment_calls = [p.read_text() for p in (MCP / "operations").glob("*.graphql")
                        if "sigmarailRequestDeployment(" in p.read_text()]
    assert deployment_calls and all('action: "stop"' in text for text in deployment_calls)  # no start


# --- #917 review, minors 3 and 5 --------------------------------------------------------------

def test_withdrawing_a_sign_off_needs_access_to_its_strategy(setup, user_factory, tenant_membership_factory):
    """Review minor 3: withdrawing is checked as recording is."""
    sign_off_id = _sign_off(setup)["sign_off"]["sign_off_id"]
    WorkspaceStrategyReference.objects.filter(ir_id="leaders").update(is_shared=False, is_template=False)
    other = user_factory()
    tenant_membership_factory(user=other, tenant=setup.tenant, role=TenantUserRole.MEMBER)

    refused = evidence.withdraw_sign_off(setup.tenant, other, sign_off_id=sign_off_id, reason="r", label="risk")

    assert refused["code"] == "not_found"
    assert not RiskSignOff.objects.filter(withdraws_id=sign_off_id).exists()


@pytest.mark.parametrize("field, value", [("ir_id", "another"), ("content_hash", "f" * 64)])
def test_a_sign_off_on_another_version_never_approves_a_run(setup, field, value):
    """Review minor 5: the run's sign-off must name the run's own ir_id and content hash."""
    _sign_off(setup)
    run = _admit(setup, "approval")
    # A corrupt or crossed link: the run names a sign-off of another version. Evidence can't be
    # edited (#935), so the crossed sign-off is its own row.
    crossed = RiskSignOff.objects.create(**{
        "tenant": setup.tenant, "user": setup.user, "ir_id": "leaders", "content_hash": setup.hash,
        "limits": LIMITS, "rationale": "Another version.", "label": "risk", field: value})
    WorkspaceBacktestReference.objects.filter(pk=run.pk).update(sign_off=crossed)
    run.refresh_from_db()

    refused = promotion_records.refusal(promotion_records.load(run), promotion_records.LIVE)

    assert refused and refused[0] == "risk_sign_off_missing"


# --- #942 point 2: what changed on a running deployment's version -----------------------------

def _version_check(setup, deployment_id):
    """The deployment's version_check, as the list and the single deployment read it."""
    info = _info(setup.user)
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=setup.tenant):
        listed = Query.resolve_sigmarail_live_deployments(None, info, "t")["deployments"]
        single = Query.resolve_sigmarail_live_deployment(None, info, deployment_id, "t")
    row = next(d for d in listed if d["deployment_id"] == deployment_id)
    assert row["version_check"] == single["version_check"]
    return single["version_check"]


def _running(setup):
    _sign_off(setup)
    _admit(setup, "approval")
    _decide(setup, "accept", ["approval"])
    started = _start(setup, "approval")
    assert started["ok"], started
    return started["deployment"]["deployment_id"]


def test_a_withdrawn_sign_off_raises_no_warning_and_a_lapsed_approval_still_does(setup):
    """ADR 0149: paper doesn't need Risk's sign-off, so its withdrawal changes nothing for a running
    paper deployment. The Validator's rejection still shows, with its code."""
    deployment_id = _running(setup)
    signed = RiskSignOff.objects.get(withdraws__isnull=True).id
    assert evidence.withdraw_sign_off(setup.tenant, setup.user, sign_off_id=str(signed),
                                      reason="Limits too loose.", label="risk")["ok"]
    assert _version_check(setup, deployment_id) is None

    _decide(setup, "reject", ["approval"], ["Not reproduced."])
    assert _version_check(setup, deployment_id) == {
        "code": "validator_rejected", "message": REFUSAL_WORDS["validator_rejected"]}


def test_a_rejection_shows_until_the_owner_overrides_it_and_a_later_accept_doesnt_clear_it(setup):
    deployment_id = _running(setup)
    rejection = _decide(setup, "reject", ["approval"], ["Not reproduced."])["decision"]["decision_id"]
    assert _version_check(setup, deployment_id)["code"] == "validator_rejected"
    _decide(setup, "accept", ["approval"])
    assert _version_check(setup, deployment_id)["code"] == "validator_rejected"  # ADR 0037 rule 2

    assert evidence.override_rejection(setup.tenant, setup.user, rejection_id=rejection,
                                       reason="Checked by hand.")["ok"]
    assert _version_check(setup, deployment_id) is None


def test_only_a_deployment_holding_a_slot_is_checked(setup):
    deployment_id = _running(setup)
    _decide(setup, "reject", ["approval"], ["Overfit."])
    assert request_deployment_action(setup.tenant, setup.user, action="stop", deployment_id=deployment_id,
                                     client_factory=lambda: None)["ok"]
    assert _version_check(setup, deployment_id) is None
