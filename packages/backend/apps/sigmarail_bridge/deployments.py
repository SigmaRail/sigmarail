"""Start and stop requests for version 3 paper deployments (ADR 0100 rule 1, #883).

The backend never launches a container. A request is recorded on the deployment's
``WorkspaceDeploymentReference``, the canonical record, and the ``paper-runner`` service acts
on it and writes back ``runner_status``, ``container_name`` and ``heartbeat_at``. A start
passes only through the version 3 promotion gate, on the deployment's approval run (rule 6).
Version 3 never writes ClickHouse ``live_deployments``.

A paper deployment trades a simulated account, not one at a broker: the person who starts it
states its cash and account type, nothing fills either in, and its record of how it started is
written once (ADR 0150 rules 2 and 10).
"""

from __future__ import annotations

import logging
import math
import os
import re
import uuid
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from sigmarail_lab.live.project import first_session
from sigmarail_lab.live.statuses import ENDED, SALE_DONE, SALE_NOT_DONE
from sigmarail_lab.v3.run_package import ACCOUNT_TYPES

from . import promotion_records, strategy_store
from .models import (
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceStrategyReference,
)
from .promotion_gate import check_v3_promotion_gate, gate_message

logger = logging.getLogger(__name__)

#: At most this many deployments hold a slot at once on this host (ADR 0100 rule 2).
MAX_RUNNING = 2

# The runner's statuses and their sets are the runtime's (ADR 0103 rule 1): ``ENDED`` (no engine,
# no slot), ``SALE_DONE`` (a full sale, which alone frees the account) and ``SALE_NOT_DONE`` (a
# partial or given-up sale; a person may ask for another, and the account stays held).

#: Every start takes this transaction-scoped advisory lock before it counts slots, so two
#: starts can't both see a free slot (a row lock doesn't stop a concurrent insert).
START_LOCK = 8830100

#: Requests that reopen an ended deployment. The runner lists a stop-and-sell whatever its
#: status (until it reports ``liquidated``), so only a start needs its status cleared; a new
#: stop-and-sell clears a partial or given-up sale's, so it shows as pending again.
REOPENS = frozenset({"start"})


#: What a deployment's configuration records at its first start and never rewrites (ADR 0150 rule
#: 10); the strategy's content hash is the row's own. A value nobody recorded is null.
ACCOUNT_KEYS = ("starting_cash", "account_type")
START_KEYS = (*ACCOUNT_KEYS, "start_session", "benchmark", "costs", "code_revision", "lean_image")

#: An amount as a person or an app writes it: digits, a point, an exponent. ``float`` alone also
#: reads "NaN", "Infinity" and "1_000".
AMOUNT = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", re.ASCII)

#: The step that clears each failing Validator review (#999), said the same way in the refusal, on the
#: gate's checklist and in a version's ``reviews``.
_VALIDATOR_MISSING_NEXT = (
    "Have someone try to prove this version's backtest wrong, then record an accept or a reject. If you work alone, "
    "that can be you. It is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.")
# A rejection stands until the owner overrides it; a later accept doesn't clear it (#936). The editor
# shows only the strategy's current saved version, so the override is there only while it is this one.
_VALIDATOR_REJECTED_NEXT = (
    "Change the strategy, run a new backtest and have the new version reviewed. Or, while this is still the "
    "strategy's saved version, the workspace's owner can override the rejection in the editor, under Sign-offs and "
    "decisions.")

#: Each refusal in plain words, the sentence Studio shows and the MCP returns (#883 item 12):
#: never a code, field name or record number. ``detail`` keeps the technical reason.
REFUSAL_WORDS = {
    "unknown_action": "Only start, stop, or stop and sell can be asked for.",
    "deployment_limit": (f"At most {MAX_RUNNING} paper deployments run at once. A stop and sell that is waiting for another stop "
                         f"and sell to finish counts as one of the {MAX_RUNNING}. Stop a deployment, or wait for the stop "
                         "and sell to end, then start this one."),
    "strategy_already_deployed": ("This strategy already has a paper deployment running or starting. Stop that one "
                                  "before you start another."),
    "cash_missing": ("The deployment wasn't started because it has no starting cash. Enter an amount in US dollars, "
                     "then start it again."),
    "cash_not_positive": ("The deployment wasn't started because its starting cash isn't a number above zero. Enter "
                          "an amount above zero in US dollars, then start it again."),
    "account_type_missing": ("The deployment wasn't started because it has no account type. Choose Cash or Margin, "
                             "then start it again."),
    "account_type_not_supported": ("The deployment wasn't started because paper trading can't run that account type. "
                                   "Choose Cash or Margin, then start it again."),
    "account_mismatch": ("This deployment already has its starting cash and account type, and they can't be changed. "
                         "To use others, deploy the strategy again."),
    "missing_fields": "Choose a finished backtest first.",
    "not_allowed": "Only someone who may run this strategy can sell its deployment's positions.",
    "not_found": "The strategy, run or deployment wasn't found in this workspace.",
    "gate_unavailable": "The deployment check couldn't be read just now. Try again in a minute.",
    "job_not_done": ("Only a finished backtest can go to paper, and this run isn't one. Choose a finished run of this "
                     "strategy, or run a new backtest."),
    "ir_mismatch": "This run belongs to a different strategy. Choose a finished run of this strategy.",
    "approval_run_without_snapshot": ("This run has no saved copy of its strategy. Run a new backtest and deploy "
                                      "that run."),
    "run_strategy_hash_missing": ("This run didn't record which version of the strategy it ran. Run a new "
                                  "backtest and deploy that run."),
    "run_snapshot_mismatch": ("The strategy this run ran differs from the copy saved with it. Run a new backtest "
                              "and deploy that run."),
    "live_schedule_not_built": "This strategy trades at the close. Paper trading at the close isn't available yet.",
    "not_promoted": "Not approved for paper: this run's approval records couldn't be read. Try again in a minute.",
    # A run's evidence is fixed when it starts (ADR 0036 rule 3): a later sign-off needs a new run.
    "risk_sign_off_missing": ("Not approved for real money: this run wasn't made under a Risk sign-off on its "
                              "version. Once Risk signs off, run a new backtest of it."),
    "risk_sign_off_withdrawn": ("Not approved for real money: Risk withdrew its sign-off on this run's limits. Ask "
                                "Risk to sign off on this version again, then run a new backtest of it."),
    "validator_rejected": ("Not approved for paper: the Validator review rejected this version. "
                           + _VALIDATOR_REJECTED_NEXT),
    "validator_accept_missing": ("Not approved for paper yet: this version has no Validator review. "
                                 + _VALIDATOR_MISSING_NEXT),
    "costs_not_stated": ("Not approved for paper yet: this run's trading costs haven't been stated. Run a new "
                         "backtest of this version; every new run states its trading costs."),
    "already_sold": "This deployment's positions were already sold. Nothing was changed.",
    "sale_pending": ("This deployment is still selling its positions. Starting it again cancels the sale; "
                     "confirm that to go ahead."),
}
REFUSAL_FALLBACK = "The server refused this request. Nothing was changed."

#: The step that clears each promotion refusal, served beside its sentence (ADR 0103 rules 3, 5).
NEXT_WORDS = {
    "not_promoted": "Try again in a minute.",
    "risk_sign_off_missing": "Ask Risk to sign off on this version, then run a new backtest of it.",
    "risk_sign_off_withdrawn": "Ask Risk to sign off on this version again, then run a new backtest of it.",
    "validator_rejected": _VALIDATOR_REJECTED_NEXT,
    "validator_accept_missing": _VALIDATOR_MISSING_NEXT,
    "costs_not_stated": "Run a new backtest of this version; every new run states its trading costs.",
}

#: Each failing approval check's line in the gate's checklist (#963 review): the fact alone. The
#: line sits under the verdict and beside its next step (``NEXT_WORDS``), so it repeats neither;
#: ``REFUSAL_WORDS`` stays the sentence of a refusal on its own.
MISSING_WORDS = {
    "not_promoted": "This run's approval records couldn't be read.",
    "risk_sign_off_missing": "This run wasn't made under a Risk sign-off on its version.",
    "risk_sign_off_withdrawn": "Risk withdrew its sign-off on this run's limits.",
    "validator_rejected": "The Validator review rejected this version.",
    "validator_accept_missing": "This version has no Validator review yet.",
    "costs_not_stated": "This run's trading costs haven't been stated.",
}

#: Every area's line but the first when the approval records can't be read: the first says why, so
#: it isn't repeated.
NOT_CHECKED = "Not checked, because this run's approval records couldn't be read."

#: Each approval area's sentence when it passes (ADR 0103 rule 3).
PASSED_WORDS = {
    "risk": "Risk signed off on this version, and this run was made under that sign-off.",
    "validator": "The Validator review accepted this version.",
    "costs": "This run's trading costs are stated.",
}

#: The validator area's passed line when the owner's override, not an accept, let the version through.
OVERRIDE_PASSED = "The workspace's owner overrode the Validator review's rejection of this version."

#: Each approval area's name to show (ADR 0103 rule 7). Never "Risk" alone, which is also a slot's name.
TITLES = {"risk": "Risk review", "validator": "Validator review", "costs": "Trading costs"}

#: The ``by`` of an owner's override, which carries no declared label (ADR 0103 rule 7).
OVERRIDE_BY = "workspace owner"

#: A version's Risk review in its ``reviews``, where no run is chosen (ADR 0103 rule 7, #999): its
#: line when a sign-off stands, its line for each failing code, and the next step of both codes.
REVIEW_RISK_PASSED = "Signed off."
REVIEW_RISK_MISSING = {
    "risk_sign_off_missing": "None recorded.",
    "risk_sign_off_withdrawn": "The sign-off was withdrawn.",
}
REVIEW_RISK_NEXT = ("Paper trading doesn't need one. A sign-off is recorded outside Studio, through an AI assistant "
                    "connected to SigmaRail MCP.")

#: Starts a missing Validator review's next step in ``reviews``: a version there can have no backtest
#: yet, and a review names at least one run.
REVIEW_NEEDS_RUN = "Run a backtest of this version if it has none."

#: The words for a run made before its version's standing sign-off: its refusal sentence, its
#: checklist line and its next step. Its code stays ``risk_sign_off_missing`` (ADR 0103 rule 4,
#: ADR 0036 rule 3): a run's evidence is fixed when it starts.
RUN_BEFORE_SIGN_OFF = {
    "refusal": ("Not approved for real money: this run started before Risk signed off on this version. Run a new "
                "backtest of it."),
    "missing": "This run started before Risk signed off on this version.",
    "next": "Run a new backtest of this version, so that it is made under Risk's sign-off.",
}


def _refused(code: str, detail: str, **extra: Any) -> dict[str, Any]:
    """A refusal: ``message`` is the plain sentence for ``code``, ``detail`` the technical reason."""
    return {"ok": False, "code": code, "message": refusal_message(code), "detail": detail, **extra}


def deployment_fields(row: WorkspaceDeploymentReference, user, reads: Reads | None = None) -> dict[str, Any]:
    """What the record says about a deployment, request and runner included, and its states
    (ADR 0103 rule 2): each from the function the request checks use, for ``user``. Pass one
    :class:`Reads` for a list of deployments, so each lookup is read once (#958 point 3)."""
    config = _config(row)
    reads = reads or Reads(row.tenant, user)

    def when(value):
        return value.isoformat() if value else None

    return {
        "deployment_id": row.deployment_id,
        "ir_id": row.ir_id,
        "strategy_title": reads.strategy_title(row.ir_id),
        "strategy_content_hash": row.strategy_content_hash,
        "strategy_content_saved_at": reads.saved_at(row),
        "approval_run_id": row.approval_run_id or None,
        **{key: config.get(key) for key in ACCOUNT_KEYS},
        "status": row.status,
        "requested_action": row.requested_action or None,
        "requested_at": when(row.requested_at),
        "runner_status": row.runner_status or None,
        "container_name": row.container_name or None,
        "heartbeat_at": when(row.heartbeat_at),
        "created_at": when(row.created_at),
        "updated_at": when(row.updated_at),
        "stopped_at": when(row.stopped_at),
        **deployment_states(row, user, reads),
    }


#: Why a deployment offers no stop and sell, beside its Stop: by :func:`sell_refusal`'s code (#1665).
SELL_REFUSED_WORDS = {
    "already_sold": "This deployment's positions were already sold. Stop sells nothing.",
    "not_allowed": ("Stop sells nothing. Only someone who may run this strategy can stop and sell its "
                    "deployment."),
}


def deployment_states(row: WorkspaceDeploymentReference, user, reads: Reads | None = None) -> dict[str, Any]:
    """``ended``, ``holds_slot``, ``holds_account``, ``sale_pending``, ``can_start``, ``can_sell``
    and ``sell_refused`` (ADR 0103 rule 2, amended). ``ended``: the runner reported a status in the
    runtime's ``ENDED`` set, so no engine runs for the deployment. ``can_start`` and ``can_sell``
    say whether that request would pass the checks that read no warehouse, for ``user``; the
    promotion gate's verdict is served apart. ``sell_refused`` is None while ``can_sell``, and
    otherwise the refusal's code and the sentence that says why."""
    reads = reads or Reads(row.tenant, user)
    refused = sell_refusal(row, reads)
    return {
        "ended": row.runner_status in ENDED,
        "holds_slot": holds_slot(row),
        "holds_account": holds_account(row),
        "sale_pending": sale_pending(row),
        "can_start": start_refusal(row, reads) is None,
        "can_sell": refused is None,
        "sell_refused": None if refused is None else {"code": refused[0], "message": SELL_REFUSED_WORDS[refused[0]]},
    }


def holds_slot(row: WorkspaceDeploymentReference) -> bool:
    """A deployment holds a slot while a start is its request and the runner hasn't ended it.

    A stop request frees the slot at once; so does the runner reporting ``stopped`` or
    ``failed``. A deployment whose runner died without reporting keeps its slot until someone
    asks it to stop, which is always allowed.

    A stop and sell holds none either, though its engine runs until the sale ends in SigmaRail's
    own account (ADR 0150 rule 4): a person's exit never waits for a slot. The host runs one such
    engine above its limit; each one more takes a start's place, which ``Reads.slots_held`` counts.
    """
    return row.requested_action == "start" and row.runner_status not in ENDED


def _accessible_strategy(tenant, user, ir_id: str) -> WorkspaceStrategyReference | None:
    """The workspace's version 3 strategy, if this user may run it (owner, shared or template)."""
    strategy = WorkspaceStrategyReference.objects.filter(tenant=tenant, ir_id=ir_id).first()
    if strategy is None or not strategy_store.is_v3_reference(strategy):
        return None
    if strategy.owner_user_id != user.id and not strategy.is_shared and not strategy.is_template:
        return None
    return strategy


def _approval_run(tenant, ir_id: str, run_id: str) -> WorkspaceBacktestReference | None:
    return WorkspaceBacktestReference.objects.filter(tenant=tenant, ir_id=ir_id).filter(
        Q(run_id=run_id) | Q(job_id=run_id)
    ).first()


#: The start gate's checks that can change after a start: a version's records (#942 point 2).
#: Paper doesn't need Risk's sign-off, so its withdrawal isn't one of them (ADR 0149).
VERSION_CODES = frozenset({"validator_rejected", "validator_accept_missing"})


def version_check(row: WorkspaceDeploymentReference, reads: Reads | None = None) -> dict[str, str] | None:
    """What a new start of this running deployment would now be refused for, from its version's
    records, or ``None`` (the Architect on #942, ADR 0100 rule 6).

    The gate runs only at a start, so a running deployment keeps running after the Validator
    rejects its version. This reads the gate's own version checks
    (``promotion_records``, Postgres only, nothing written) on the approval run, so an owner
    override clears it and a later accept doesn't (ADR 0037 rule 2). The stored-copy and cost
    checks can't change after a start and aren't read. Only a deployment holding a slot is checked,
    so the records are read for at most ``MAX_RUNNING`` rows of a list (#958 point 3).
    """
    if not holds_slot(row):
        return None
    run = (reads or Reads(row.tenant, None)).approval_run(row.ir_id, row.approval_run_id)
    if run is None:
        return None
    refused = promotion_records.refusal(promotion_records.load(run), promotion_records.PAPER)
    if refused is None or refused[0] not in VERSION_CODES:
        return None
    return {"code": refused[0], "message": REFUSAL_WORDS[refused[0]]}


def _gate(client_factory: Callable[[], Any], strategy, run) -> dict[str, Any]:
    """The promotion gate on ``run``; a warehouse that can't be read is a refusal of its own."""
    try:
        client = client_factory()
        try:
            return check_v3_promotion_gate(client, strategy=strategy, run=run, mode=promotion_records.PAPER)
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001 - an unreadable warehouse is not the gate's answer
        logger.exception("Promotion gate could not be read for a deployment start")
        return {"ok": False, "code": "gate_unavailable", "error": f"The promotion gate could not be read: {exc}"}


def _record(row: WorkspaceDeploymentReference, action: str) -> None:
    """Record the request. A start of an ended deployment reopens it: its runner status is
    cleared, as a new deployment's is, so the runner lists it, starts it as a person's new start
    and it holds a slot again (#896 review, point 1). The runner carries out a stop-and-sell of
    an ended deployment as it is."""
    row.requested_action, row.requested_at = action, timezone.now()
    fields = ["requested_action", "requested_at", "updated_at"]
    if (action in REOPENS and row.runner_status in ENDED) or (
            action == "stop_and_liquidate" and row.runner_status in SALE_NOT_DONE):
        row.runner_status, row.heartbeat_at = "", None
        fields += ["runner_status", "heartbeat_at"]
    row.save(update_fields=fields)


def sale_pending(row: WorkspaceDeploymentReference) -> bool:
    """A stop-and-sell the runner hasn't reported on; a new request replaces it. A partial or
    given-up sale was reported: a start after it cancels nothing (#917 review 1, #942)."""
    return (row.requested_action == "stop_and_liquidate"
            and row.runner_status not in SALE_DONE | SALE_NOT_DONE)


def _config(row: WorkspaceDeploymentReference | None) -> dict[str, Any]:
    return row.configuration if row is not None and isinstance(row.configuration, dict) else {}


def holds_account(row: WorkspaceDeploymentReference) -> bool:
    """The deployment holds a broker's paper account until the runner reports a full sale (ADR 0103
    rule 2, ADR 0028 rule 6). A deployment started with its own cash and account type has no
    account at a broker, so it holds none (ADR 0150)."""
    return bool(_config(row).get("account_profile_id")) and row.runner_status not in SALE_DONE


def _slot_holders():
    """Every deployment on this host that holds a slot: ``holds_slot`` as a query."""
    return WorkspaceDeploymentReference.objects.filter(requested_action="start").exclude(runner_status__in=ENDED)


def _own_sales_pending() -> list[Any]:
    """Every stop and sell on this host that waits: its engine runs until the sale ends. The runner
    sells every deployment in SigmaRail's own account, one started with an account at a broker too."""
    return list(WorkspaceDeploymentReference.objects.filter(requested_action="stop_and_liquidate").exclude(
        runner_status__in=SALE_DONE | SALE_NOT_DONE).values_list("pk", flat=True))


class Reads:
    """One answer's reads for the request checks, each made once and kept (#958 point 3).

    A list of deployments shares one, so its queries don't grow with its rows: strategies and
    approval runs once per distinct name, and the host's slot holders once. A request builds a
    fresh one where it checks, and inside the start lock for what the lock guards, so it reads
    what it admits on.
    """

    def __init__(self, tenant, user):
        self.tenant, self.user = tenant, user
        self._strategies: dict[str, WorkspaceStrategyReference | None] = {}
        self._runs: dict[tuple[str, str], WorkspaceBacktestReference | None] = {}
        self._slots: list[Any] | None = None
        self._sales: list[Any] = []
        self._strategy_slots: list[tuple[Any, str]] | None = None
        self._saved: dict[tuple[Any, str], str] = {}
        self._saved_read: set[tuple[str, str]] = set()

    def strategy(self, ir_id: str) -> WorkspaceStrategyReference | None:
        if ir_id not in self._strategies:
            self._strategies[ir_id] = _accessible_strategy(self.tenant, self.user, ir_id)
        return self._strategies[ir_id]

    def strategy_title(self, ir_id: str) -> str | None:
        """The saved strategy's title, or ``None`` when this user can't use the strategy or it
        has no title: a client says so; the identifier is never served in its place."""
        strategy = self.strategy(ir_id)
        return (strategy.title or None) if strategy is not None else None

    def approval_run(self, ir_id: str, run_id: str) -> WorkspaceBacktestReference | None:
        if (ir_id, run_id) not in self._runs:
            self._runs[(ir_id, run_id)] = _approval_run(self.tenant, ir_id, run_id)
        return self._runs[(ir_id, run_id)]

    def prime_saved(self, rows):
        """Read the first save time of every row's version in one grouped lookup (ADR 0026
        rule 7), through the strategies this user may use; returns ``rows``."""
        rows = list(rows)
        wanted = {(row.ir_id, row.strategy_content_hash) for row in rows} - self._saved_read
        self._saved.update(strategy_store.first_saved(
            (self.strategy(ir_id), content_hash) for ir_id, content_hash in wanted))
        self._saved_read |= wanted
        return rows

    def saved_at(self, row: WorkspaceDeploymentReference) -> str | None:
        """When the deployment's version was first saved, or ``None`` with no history entry."""
        strategy = self.strategy(row.ir_id)
        if strategy is None:
            return None
        if (row.ir_id, row.strategy_content_hash) not in self._saved_read:
            self.prime_saved([row])
        return self._saved.get((strategy.pk, row.strategy_content_hash))

    def slots_held(self, exclude_pk=None) -> int:
        """The slots other deployments take from a start: one for each that holds a slot, and one
        for each stop and sell waiting in SigmaRail's own account beyond the first, whose engine
        runs above the limit (#1582)."""
        if self._slots is None:
            self._slots = list(_slot_holders().values_list("pk", flat=True))
            self._sales = _own_sales_pending()
        sales = sum(1 for pk in self._sales if pk != exclude_pk)
        return sum(1 for pk in self._slots if pk != exclude_pk) + max(0, sales - 1)

    def strategy_holds_slot(self, ir_id: str, exclude_pk=None) -> bool:
        """Whether a deployment of this workspace's strategy ``ir_id``, other than ``exclude_pk``,
        holds a slot."""
        if self._strategy_slots is None:
            self._strategy_slots = list(_slot_holders().filter(tenant=self.tenant).values_list("pk", "ir_id"))
        return any(held == ir_id and pk != exclude_pk for pk, held in self._strategy_slots)


Refusal = tuple[str, str]


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def starting_account(starting_cash: Any, account_type: Any) -> tuple[dict[str, Any], Refusal | None]:
    """The simulated account a start states, as it is recorded, or the first reason it can't be
    used (ADR 0150 rule 2). There is no default: what isn't stated is refused, never filled in."""
    cash, kind = _text(starting_cash), _text(account_type).lower()
    if not cash:
        return {}, ("cash_missing", "startingCash is required; nothing fills it in.")
    amount = float(cash) if AMOUNT.fullmatch(cash) else math.nan
    if not (math.isfinite(amount) and amount > 0):
        return {}, ("cash_not_positive", "startingCash must be a number above zero, in digits without commas.")
    if not kind:
        return {}, ("account_type_missing", "accountType is required; nothing fills it in.")
    if kind not in ACCOUNT_TYPES:
        return {}, ("account_type_not_supported", f"accountType must be one of {sorted(ACCOUNT_TYPES)}.")
    return {"starting_cash": amount, "account_type": kind}, None


def _account_for(row: WorkspaceDeploymentReference | None, starting_cash: Any = None,
                 account_type: Any = None) -> tuple[dict[str, Any], Refusal | None]:
    """The account a start of ``row`` runs with: the recorded one, which a start can't change, or
    the one the start states when none is on record yet."""
    recorded = {key: _config(row).get(key) for key in ACCOUNT_KEYS}
    if any(value is None for value in recorded.values()):
        return starting_account(starting_cash, account_type)
    asked, refused = starting_account(_text(starting_cash) or recorded["starting_cash"],
                                      _text(account_type) or recorded["account_type"])
    if refused is not None or asked != recorded:
        return {}, ("account_mismatch", "The deployment's recorded startingCash and accountType can't be changed.")
    return recorded, None


def _start_record(account: Mapping[str, Any], run: WorkspaceBacktestReference) -> dict[str, Any]:
    """What a deployment started with (ADR 0150 rule 10): the stated account, its first session,
    the approval run's benchmark and costs, and the code and LEAN image this server runs. The
    session is the next weekday in New York; LEAN itself passes over a market holiday."""
    spec = (run.configuration or {}).get("v3_run_spec") or {}
    revision = os.environ.get("SIGMARAIL_BUILD_REVISION", "")
    return {
        **account,
        "start_session": first_session(timezone.now().astimezone(ZoneInfo("America/New_York")).date()).isoformat(),
        "benchmark": spec.get("benchmark"),
        "costs": spec.get("costs"),
        "code_revision": revision if revision not in ("", "unknown") else None,
        "lean_image": os.environ.get("LEAN_IMAGE") or None,
    }


def _start_access_refusal(reads: Reads, ir_id: str, approval_run_id: str) -> Refusal | None:
    """A start's checks of what it names: a strategy this user may run and its approval run."""
    if reads.strategy(ir_id) is None:
        return ("not_found", "No version 3 strategy with that irId that you may run in this workspace.")
    if reads.approval_run(ir_id, approval_run_id) is None:
        return ("not_found", "No backtest run with that approvalRunId for this strategy.")
    return None


def _start_slot_refusal(reads: Reads, row: WorkspaceDeploymentReference | None, ir_id: str) -> Refusal | None:
    """A start's check of the host's slots (ADR 0100 rule 2). A start, new (no ``row``) or of an
    existing deployment, is refused while another deployment of its strategy holds one: a strategy
    has one container (ADR 0150 rule 9), and a retried start whose answer was lost would otherwise
    fill both slots."""
    pk = row.pk if row is not None else None
    if reads.strategy_holds_slot(ir_id, pk):
        return ("strategy_already_deployed", "Another deployment of this irId holds a slot in this workspace.")
    if not (row is not None and holds_slot(row)) and reads.slots_held(pk) >= MAX_RUNNING:
        return ("deployment_limit", f"{MAX_RUNNING} deployments already hold this host's slots.")
    return None


def start_refusal(row: WorkspaceDeploymentReference, reads: Reads) -> Refusal | None:
    """What a start of ``row`` by ``reads.user``, as it is recorded, would be refused for before
    the promotion gate, or ``None``; the request runs the same checks (ADR 0103 rule 2). A pending
    sale isn't a refusal here: a start cancels it when the person confirms (``sale_pending``)."""
    return (_account_for(row)[1]
            or _start_access_refusal(reads, row.ir_id, row.approval_run_id)
            or _start_slot_refusal(reads, row, row.ir_id))


def sell_refusal(row: WorkspaceDeploymentReference, reads: Reads) -> Refusal | None:
    """What a stop-and-sell of ``row`` by ``user`` would be refused for, or ``None``; the request
    runs the same checks (ADR 0103 rule 2). Selling places orders, so it needs the same access as
    a start (#896 review, point 2), and a done sale can't be asked for again (#917 review 1).

    The sale itself is the engine's, inside its own simulated account: the runner asks it and
    reports what it answers (ADR 0150 rule 4, #1582)."""
    if reads.strategy(row.ir_id) is None:
        return ("not_allowed", "Only a user who may run the strategy can stop and sell its deployment.")
    if row.requested_action == "stop_and_liquidate" and row.runner_status in SALE_DONE:
        return ("already_sold", "This deployment's positions were already sold.")
    return None


def refusal_message(code: str) -> str:
    """The plain sentence for a refusal ``code``, for every path that refuses (#883 item 12)."""
    return REFUSAL_WORDS.get(code, REFUSAL_FALLBACK)


def request_deployment_action(
    tenant,
    user,
    *,
    action: str,
    client_factory: Callable[[], Any],
    deployment_id: str | None = None,
    ir_id: str | None = None,
    approval_run_id: str | None = None,
    starting_cash: Any = None,
    account_type: Any = None,
    cancel_pending_sale: bool = False,
) -> dict[str, Any]:
    """Record ``start``, ``stop`` or ``stop_and_liquidate`` for a deployment in ``tenant``.

    A start of a new deployment names the strategy (``ir_id``) and the approval run, and states the
    simulated account's ``starting_cash`` in US dollars and its ``account_type``; neither has a
    default. It registers the deployment with the approval run's stored document and records what
    it started with. Any start is refused while another deployment of that strategy in ``tenant``
    holds a slot. A start of an existing deployment re-checks the gate on that deployment's
    approval run, every time, and keeps the recorded account: stating another is refused. The user
    must be allowed to run the strategy (its owner, or it is shared or a template); so must a
    stop-and-sell (``sell_refusal``). A plain stop needs only membership
    and always succeeds, which is how a slot is freed, and never replaces a pending stop-and-sell.
    A start never silently replaces a pending stop-and-sell: it is refused unless
    ``cancel_pending_sale`` says the person chose to cancel the sale (#909 finding 3). A start of
    an ended deployment reopens it. Refusals return ``{"ok": False, "code", "message", "detail"}``
    and change nothing: ``message`` is the plain sentence Studio shows.
    """
    action = str(action or "").strip().lower()
    if action not in WorkspaceDeploymentReference.ACTIONS:
        return _refused("unknown_action", "action must be start, stop or stop_and_liquidate.")
    deployment_id = str(deployment_id or "").strip()
    existing = (WorkspaceDeploymentReference.objects.filter(tenant=tenant, deployment_id=deployment_id).first()
                if deployment_id else None)
    if deployment_id and existing is None:
        return _refused("not_found", "Deployment not found in this workspace.")

    if action != "start":
        if existing is None:
            return _refused("not_found", "Stopping needs the deploymentId.")
        # Any member may stop: stopping is always safe. A stop-and-sell runs ``sell_refusal``,
        # under the start lock so the two can't interleave.
        with transaction.atomic():
            if action == "stop_and_liquidate":
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s)", [START_LOCK])
            row = WorkspaceDeploymentReference.objects.select_for_update().get(pk=existing.pk)
            if action == "stop_and_liquidate" and (refused := sell_refusal(row, Reads(tenant, user))) is not None:
                return _refused(*refused)
            # A plain stop never downgrades a pending stop-and-sell (#896 review, point 3).
            if not (action == "stop" and row.requested_action == "stop_and_liquidate"):
                _record(row, action)
            return {"ok": True, "deployment": deployment_fields(row, user)}

    # Read and check everything first; the gate reads ClickHouse, so no lock is held across it.
    if existing is None:
        ir_id = str(ir_id or "").strip()
        approval_run_id = str(approval_run_id or "").strip()
        if not (ir_id and approval_run_id):
            return _refused("missing_fields", "Starting a new deployment needs irId and approvalRunId.")
    else:
        ir_id, approval_run_id = existing.ir_id, existing.approval_run_id
    reads = Reads(tenant, user)
    refused = (_account_for(existing, starting_cash, account_type)[1]
               or _start_access_refusal(reads, ir_id, approval_run_id))
    if refused is not None:
        return _refused(*refused)

    strategy = reads.strategy(ir_id)
    run = reads.approval_run(ir_id, approval_run_id)
    gate = _gate(client_factory, strategy, run)
    if not gate.get("ok"):
        return {**_refused(str(gate.get("code")), str(gate.get("error")), promotion_gate=gate),
                "message": gate_message(gate)}

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [START_LOCK])
        row = None
        if existing is not None:
            row = WorkspaceDeploymentReference.objects.select_for_update().filter(pk=existing.pk).first()
            if row is None:
                return _refused("not_found", "Deployment not found in this workspace.")
        cancels_sale = row is not None and sale_pending(row)
        if cancels_sale and not cancel_pending_sale:
            return _refused("sale_pending",
                            "A stop-and-sell is pending; pass cancelPendingSale to start and cancel it.")
        # A fresh read under the lock: what it guards may have changed since the checks above.
        account, refused = _account_for(row, starting_cash, account_type)
        refused = refused or _start_slot_refusal(Reads(tenant, user), row, ir_id)
        if refused is not None:
            return _refused(*refused)
        if row is None:
            row = WorkspaceDeploymentReference.objects.create(
                tenant=tenant, created_by=user, ir_id=ir_id, deployment_id=str(uuid.uuid4()),
                strategy_content_hash=run.strategy_content_hash, strategy_snapshot=run.strategy_snapshot,
                approval_run_id=gate["run_id"], configuration=_start_record(account, run),
                status="registered", requested_action="start", requested_at=timezone.now(),
            )
        else:
            if "start_session" not in _config(row):  # its first start; the record is never rewritten
                row.configuration = {**_config(row), **_start_record(account, run)}
                row.save(update_fields=["configuration", "updated_at"])
            _record(row, "start")
    return {"ok": True, "deployment": deployment_fields(row, user), "promotion_gate": gate,
            "cancelled_sale": cancels_sale}


__all__ = [
    "MAX_RUNNING", "START_KEYS", "VERSION_CODES", "Reads", "deployment_fields", "deployment_states",
    "holds_account", "holds_slot", "request_deployment_action", "sale_pending", "sell_refusal", "start_refusal",
    "starting_account", "version_check",
]
