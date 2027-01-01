"""Tenant-authorized GraphQL reads for the SigmaRail MCP tools."""

from __future__ import annotations

from datetime import date, datetime, timezone as datetime_timezone
import json
import logging
import re
from importlib.resources import files

import graphene
from graphene.types.generic import GenericScalar
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from graphql import GraphQLError
from graphql_relay import from_global_id, to_global_id
from rest_framework.exceptions import ValidationError
from sigmarail.features.backtest_runs import unknown_alpha_beta
from sigmarail_lab.run_failure import failure_reason

from apps.multitenancy.middleware import get_current_tenant_with_membership_check
from .accounts import OWNER_ONLY, READ_FAILED, accounts_client, may_read_accounts, stored_accounts
from .accounts_graphql import ACCOUNTS_FIELD
from .backtest_runs import job_fields, run_schedule
from .core_data import _clickhouse_client, _preview_json_value
from .evidence import run_evidence
from .paper_record import PAPER_RUN_PREFIX, monitor_folder, read_paper_record
from .stock_summary import StockSummaryUnavailable, checked_as_of_date, checked_ticker, stock_summary
from .stock_summary_graphql import STOCK_SUMMARY_FIELD, requested_parts

logger = logging.getLogger(__name__)


#: The evidence of a run with no control record: exploratory (ADR 0036 rule 3).
RUN_EVIDENCE_NOT_RECORDED = {"status": "exploratory", "sign_off_id": None}


def _runner_fields(row, user, reads=None) -> dict:
    """The request and the paper runner's report on a deployment (ADR 0100 rule 1), and its
    states for ``user`` (ADR 0103 rule 2)."""
    from .deployments import deployment_fields

    fields = deployment_fields(row, user, reads)
    return {key: fields[key] for key in
            ("strategy_title", "strategy_content_saved_at", "requested_action", "requested_at", "runner_status", "container_name",
             "heartbeat_at", "starting_cash", "account_type", "ended", "holds_slot", "holds_account", "sale_pending",
             "can_start", "can_sell", "sell_refused")}


def _first_saved_by_run(tenant, rows) -> dict:
    """Each backtest record's version's first save time, by its primary key (ADR 0026 rule 7):
    one strategy read and one grouped history lookup, through the workspace's own strategy records."""
    from .models import WorkspaceStrategyReference
    from .strategy_store import first_saved

    strategies = {s.ir_id: s for s in WorkspaceStrategyReference.objects.filter(
        tenant=tenant, ir_id__in={row.ir_id for row in rows})}
    versions = {row.pk: (strategies.get(row.ir_id), row.strategy_content_hash) for row in rows}
    saved = first_saved(versions.values())
    return {pk: saved.get((s.pk, h)) if s is not None else None for pk, (s, h) in versions.items()}


def tenant_key(tenant_id):
    """The tenant's own ID, from its global ID or the bare ID; both are accepted as ``tenantId``."""
    try:
        type_name, decoded_id = from_global_id(tenant_id)
    except (TypeError, ValueError):
        return tenant_id
    return decoded_id if type_name == "TenantType" else tenant_id


def _authorize_tenant(info, tenant_id):
    """Require an authenticated user with accepted membership in tenant_id."""
    user = getattr(info.context, "user", None)
    if user is None or not user.is_authenticated:
        raise ValidationError("Authentication is required.")

    tenant = get_current_tenant_with_membership_check(
        tenant_key(tenant_id), user, getattr(info.context, "_request", info.context)
    )
    if tenant is None:
        raise ValidationError("You are not a member of this tenant.")
    return tenant


def _json_object(value, name):
    if not isinstance(value, dict):
        raise ValidationError(f"{name} must be a JSON object.")
    return value


STRATEGY_TEMPLATE_UNUSABLE = {
    "usable": False, "code": "legacy_strategy_preset",
    "reason": "It is a strategy preset in the older format, which today's strategies can't use.",
    "field": None, "place": None,
}


NO_DEFINITION_UNUSABLE = {
    "usable": False, "code": "no_query",
    "reason": "The screen is empty: it has no conditions, sort or limit to use.",
    "field": None, "place": None,
}


def _usable_in_strategy(row):
    """A template row's "usable in a strategy" answer. Every built-in screen's body is its version 3
    query (ADR 0113 rule 4), so it is that query; the one listed id with no definition has none."""
    if row.get("kind") != "screener":
        return STRATEGY_TEMPLATE_UNUSABLE
    from sigmarail.features.template_catalog import get_template

    # The listing has no bodies; get_template loads one.
    body = get_template(row["id"]).get("body")
    return {"usable": True, "query": body} if body else NO_DEFINITION_UNUSABLE


class SigmaRailStockSnapshot(graphene.ObjectType):
    ticker = graphene.String(required=True)
    as_of_date = graphene.String()
    requested_as_of_date = graphene.String()
    availability_status = graphene.String(required=True)
    latest_available_date = graphene.String()
    company_name = graphene.String()
    sector = graphene.String()
    industry = graphene.String()
    close = graphene.Float()
    rs_rating = graphene.Float()
    atr_14_pct = graphene.Float()
    stage_code = graphene.String()
    sma50d = graphene.Float()
    sma200d = graphene.Float()


class Query(graphene.ObjectType):
    sigmarail_readiness = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description=(
            "Check authenticated tenant access, effective permission codes, and read-only ClickHouse "
            "coverage for the latest price and market-context sessions. Returns actionable status codes; "
            "an unavailable dataset is never represented as a zero-valued market result."
        ),
    )
    sigmarail_core_datasets = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="List schema-registered SigmaRail datasets, grains, time semantics, and lineage roots.",
    )
    sigmarail_core_dataset = GenericScalar(
        dataset_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Describe one registered dataset and its stable selectable field IDs.",
    )
    sigmarail_core_query_schema = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="Return the canonical DataQueryV1 JSON schema for authoring bounded queries.",
    )
    sigmarail_core_query = GenericScalar(
        query=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Execute a bounded read-only DataQueryV1 AST. The query's select list determines "
            "the returned row fields; field IDs, joins, expressions, date bounds, and limits "
            "are validated against SigmaRail's canonical schema."
        ),
    )
    sigmarail_strategy_pipeline_schema = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="Return the canonical SigmaRail PipelineDocument JSON schema for strategy authoring.",
    )
    sigmarail_strategy_validate_pipeline = GenericScalar(
        pipeline=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Validate a versioned SigmaRail PipelineDocument AST using the canonical strategy package.",
    )
    sigmarail_strategy_compile_pipeline = GenericScalar(
        pipeline=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Compile a validated SigmaRail PipelineDocument into the LEAN-compatible runtime spec.",
    )
    sigmarail_screen_schema = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="Return the canonical UniverseQueryV1 schema used to author screener ASTs.",
    )
    sigmarail_screen_compile = GenericScalar(
        spec=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Compile a canonical UniverseQueryV1 AST into parameterized SigmaRail SQL without executing it.",
    )
    sigmarail_screen_preview = GenericScalar(
        spec=GenericScalar(),
        document=GenericScalar(),
        as_of=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Pass exactly one of spec or document. With spec: run a bounded point-in-time UniverseQueryV1 screen; "
            "returned row fields follow the AST select list. With document (a version 3 strategy document): the "
            "funnel of its Universe where on asOf from one live screener scan (ADR 0054 rule 3). For each line of "
            "a top-level all, in order: the rows left after it, the rows it alone removes, whether it is redundant, "
            "and its true, false and unknown counts; plus rows scanned, rows matched and members after the limit."
        ),
    )
    sigmarail_query_preview = GenericScalar(
        query=GenericScalar(required=True),
        as_of=graphene.String(required=True),
        params=GenericScalar(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Run a version 3 Universe query (type query, version 3) for the session asOf, as a run does. "
            "Returns rows (exactly the query's fields, members after its limit), count (the rows returned), total "
            "(the rows that pass where, before the limit, so counts compare across sessions without paging) and "
            "sql_hash. params gives the query's param values. An invalid query returns code invalid_universe_query "
            "with diagnostics, each a code, path and message. Read-only. The schema 1 and 2 forms stay on "
            "sigmarailScreenPreview's spec, read-only (ADR 0025)."
        ),
    )
    sigmarail_query_condition_counts = GenericScalar(
        query=GenericScalar(required=True),
        start=graphene.String(required=True),
        end=graphene.String(required=True),
        params=GenericScalar(),
        bucket=graphene.String(),
        base=GenericScalar(),
        group_by=graphene.String(),
        defs=GenericScalar(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Count a version 3 query's conditions on every session from start to end. For each condition: left, "
            "the rows that pass it and every condition before it; alone, the rows only it removes; unknown, the "
            "rows where it can't be judged. For the query: scanned, matched, members (matched, capped by its "
            "limit) and cut (the rows the limit removes). The answer opens with a summary over the range, then a "
            "series in bucket (session to year; by default the finest with at most 260 points), each point with "
            "its mean, least and most and its sessions. Give params and defs, a strategy's parameter values and "
            "definitions, when the query reads them. Give base, another query, to count it on the same "
            "sessions. With groupBy sector, matched and members are also counted per sector on each session. A "
            "range that can't be counted within the time or memory limit is refused, and nothing partial is "
            "returned: choose a shorter range."
        ),
    )
    sigmarail_screen_sector_range = GenericScalar(
        spec=GenericScalar(required=True),
        start_date=graphene.String(required=True),
        end_date=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Summarize point-in-time universe membership by sector over a bounded date range.",
    )
    sigmarail_universe_facts = GenericScalar(
        document=GenericScalar(required=True),
        start_date=graphene.String(required=True),
        end_date=graphene.String(required=True),
        bucket=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Stored facts of a version 3 document's Universe query (ADR 0051-0053): members, entries, exits, "
            "the equal-weight return, sector shares and rs_rating quantiles per calendar bucket "
            "(session, week, month, quarter or year; default: the finest with at most 260 points). "
            "stored is false until the query's mask is registered and backfilled."
        ),
    )
    sigmarail_universe_after_rules = GenericScalar(
        document=GenericScalar(required=True),
        start_date=graphene.String(required=True),
        end_date=graphene.String(required=True),
        as_of=graphene.String(),
        bucket=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Members after the Universe rules for a version 3 document as edited (ADR 0097): the run's own "
            "Universe step on the query's rows, every screener session of the window, served in calendar "
            "buckets with members_after_rules mean, min and max beside the query's members (labelled mean "
            "over sessions). members gives each query row on asOf (a data date, default the last session): "
            "included, the matched rules with their effects, and every rule's status. Refused, with a "
            "reason, when the Universe has Check problems, a Universe rule has once, or the window is over "
            "260 sessions. A preview, not a run."
        ),
    )
    sigmarail_screen_presets = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description=(
            "List the built-in screens. Each has its id, title, description, status (active or deprecated) and "
            "query: its version 3 query, the same object as a strategy's Universe query."
        ),
    )
    sigmarail_screen_preset_preview = GenericScalar(
        as_of=graphene.String(required=True),
        limit=graphene.Int(),
        preset=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Run one built-in screen's version 3 query on asOf, the data date, as a strategy's Universe runs it. "
            "preset is a built-in screen's id (default leaders). Returns the screen's id and query, and its "
            "members on that date: at most limit rows (1 to 100, default 50), with count, the members the "
            "query keeps, and total, the stocks that pass its conditions before its limit. A date with no "
            "screener rows returns no rows."
        ),
    )
    sigmarail_screen_probe = GenericScalar(
        input=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Inspect canonical screener AST stage prefixes using the bounded layers, asof, range, or diff probe."
        ),
    )
    sigmarail_catalog_tables = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="List schema-registered SigmaRail datasets and declared join relationships.",
    )
    sigmarail_catalog_columns = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="List registered SigmaRail fields with stable IDs, owners, physical columns, and types.",
    )
    sigmarail_catalog_join_paths = GenericScalar(
        from_entity=graphene.String(),
        to_entity=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description="List declared SigmaRail join relationships, optionally filtered by source and destination.",
    )
    sigmarail_catalog_entity = GenericScalar(
        entity=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Describe one SigmaRail dataset by stable ID or physical table name.",
    )
    sigmarail_strategy_factors = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description=(
            "Legacy schema 2, not for version 3 strategies: the schema 2 semantic factors and their field "
            "mappings. Version 3 fields are in sigmarailStrategyAuthoring."
        ),
    )
    sigmarail_strategy_presets = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="List canonical built-in SigmaRail strategy presets.",
    )
    sigmarail_templates = GenericScalar(
        kind=graphene.String(),
        status=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "List installed screener and strategy templates from the canonical SigmaRail catalog. Strategy "
            "templates are legacy schema 2 presets that cannot be saved or run. Each row's usable_in_strategy is "
            "{usable: true, query} with a screener template's version 3 query, or {usable: false, code, reason, "
            "field, place} for a strategy template, which is never usable, and for a screener template with no "
            "definition yet."
        ),
    )
    sigmarail_screen_to_v3_query = GenericScalar(
        spec=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "A Screens screen or built-in template (universe_query_v1, version 1 or 2) as a version 3 "
            "Universe query, the answer Use in strategy "
            "reads (ADR 0071 rule 7): {usable: true, query}, or {usable: false, code, reason, field, place} "
            "naming the field and its place (filter 2, second sort key, the limit). Read-only."
        ),
    )
    sigmarail_template = GenericScalar(
        template_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Load one installed screener or strategy template, including its canonical AST body. Strategy "
            "templates are legacy schema 2 presets that cannot be saved or run."
        ),
    )
    sigmarail_strategy_compile_preset = GenericScalar(
        preset_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Compile a named canonical strategy preset to its LEAN-compatible spec.",
    )
    sigmarail_strategy_decompile_pipeline = GenericScalar(
        spec=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Decompile a LEAN-compatible strategy spec into its editable canonical PipelineDocument AST.",
    )
    sigmarail_strategy_portfolio_schema = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="Return the canonical PortfolioDocument schema for portfolio strategy authoring.",
    )
    sigmarail_strategy_compile_portfolio = GenericScalar(
        portfolio=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Compile a canonical PortfolioDocument AST into a LEAN-compatible strategy spec.",
    )
    sigmarail_strategy_decompile_portfolio = GenericScalar(
        spec=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Decompile a LEAN-compatible portfolio spec into an editable PortfolioDocument AST.",
    )
    sigmarail_strategy_setup_recipes = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="List canonical setup recipe packs used to compose strategy PipelineDocuments.",
    )
    sigmarail_strategy_compose_document = GenericScalar(
        preset_id=graphene.String(),
        setup_recipe_ids=graphene.List(graphene.String),
        tenant_id=graphene.ID(required=True),
        description="Compose a canonical PipelineDocument from a strategy preset and setup recipe IDs.",
    )
    sigmarail_strategy_position_fields = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description="List canonical position-field bindings available to strategy expressions.",
    )
    sigmarail_strategy_authoring = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description=(
            "Start here to write a version 3 strategy. Everything a version 3 document can contain: the five "
            "slots and the actions each allows, expression nodes, and fields with their types and descriptions. "
            "Each slot also gives the question it answers, its profile (what it does, what its rules can use, "
            "its capabilities and outputs with their records, and how its rules run), which also says what "
            "SigmaRail does in it on its own. decision_timeline gives, for each schedule.decide value, one "
            "decision session step by step: the data read and when it is cut, the decision, when orders are sent, "
            "when each order type fills and where stops are checked, for backtest, paper and live, with every way "
            "paper differs from the backtest and the record that allows it. "
            "requirements lists each requirement's id, slot, text and records: what a strategy may leave out or "
            "leave unused, and what happens then. Validate, save and edit say which ones a strategy meets. They are "
            "notes, not errors, and never block. Then validate, save or edit, submit a backtest, read its job, "
            "report and run facts, and compare runs."
        ),
    )
    sigmarail_glossary = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description=(
            "The glossary of strategy concepts (ADR 0083): {entries: [{id, term, definition, records, fields, see_also, example?}]}. "
            "Each entry defines one concept, such as insight, target, R, data date or a run-result word, in plain sentences, "
            "with the accepted records that decide it, the fields and actions that express it, and related entry ids."
        ),
    )
    sigmarail_strategy_examples = GenericScalar(
        tenant_id=graphene.ID(required=True),
        description=(
            "The worked version 3 strategy examples, in display order. "
            "Each has its id, name, a one-sentence description and its complete document, to copy into a new strategy. Read-only."
        ),
    )
    sigmarail_strategy_methods = GenericScalar(
        tenant_id=graphene.ID(required=True),
        slot=graphene.String(),
        ids=graphene.List(graphene.NonNull(graphene.String)),
        description=(
            "The method catalog: ready-made rules for the five slots. Each method says what it does, which slots it "
            "fills, its settings with their starting values, the methods it needs first, and the Universe fields it "
            "reads. Filter by slot or by id. Naming ids also returns the operations each method would apply. "
            "A method marked unverified has no checked source. Read-only."
        ),
    )
    sigmarail_strategy_evidence = GenericScalar(
        ir_id=graphene.String(required=True),
        content_hash=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "A strategy's Risk sign-offs, Validator review decisions and owner overrides (ADR 0036, 0037), newest "
            "first. versions lists, per content hash, the sign-off that stands (none withdrawn), the Validator "
            "review decision that stands (a rejection no owner override names, else the latest decision) and whether "
            "an owner override covers a rejection. Each record, withdrawal and override gives recorded_at and "
            "recorded_by (the member's name, else their email) beside its declared label. "
            "contentHash narrows it to one version. A run counts as evidence only if a sign-off stood on its "
            "version when it was admitted; backtest job, run and report reads give each run's evidence. "
            "versions[].saved_at and current_saved_at are when that version was first saved, in UTC (ISO 8601), "
            "or null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7). "
            "reviews is the Risk review and the Validator review of the version contentHash names, or of the current "
            "saved version without it: {area, title, passed, code, message, next, actor, recorded}, area being risk "
            "or validator. code, next and actor are null when it passes. actor is who takes the next step: "
            "risk_review, validator_review or you. recorded is {at, by} for the sign-off, decision or owner override "
            "that stands on the version, or null. title, message and next are words to show, never to match. reviews "
            "is empty when contentHash is not a saved version of the strategy (ADR 0103)."
        ),
    )
    sigmarail_strategy_try_edit = GenericScalar(
        operations=GenericScalar(required=True),
        ir_id=graphene.String(),
        expected_hash=graphene.String(),
        document=GenericScalar(),
        include_document=graphene.Boolean(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Try edit operations on a version 3 strategy without saving anything. Give either irId with "
            "expectedHash, to try them on a saved strategy, or document, to try them on a document you hold. "
            "The operations and the checks are the ones sigmarailEditStrategy uses. saved is always false.\n\n"
            "changes has one entry for each part of the strategy that differs between before and after: item names "
            "the part, and title is its name as Studio shows it, or null when it has none; change is added, removed, "
            "changed or moved; before and after are the part's value on each side, always as stored; unit says how to "
            "read them, and display how to show them to a person (percent_of_equity: 0.08 is shown as 8% of equity), "
            "each null when the part has none; and described gives the same in plain words. moved is used only when a "
            "slot's rules are in a different order. A null description means that side has no such part, or the part "
            "could not be described; the values are still given, and it never means the part is unchanged. An empty "
            "changes list means the operations change nothing.\n\n"
            "operation_indexes lists, for each entry, the positions in operations, counted from 0, of the operations "
            "that changed that part. An operation that adds, removes or moves a rule is listed on that rule's entry, "
            "if the rule has one, and on the slot's rule order entry, if there is one and the rule is in the slot both "
            "before and after. If neither lists it, it is listed on every rule added to that slot. For a rule added "
            "to a slot that then holds other rules, described has a second line, with the path of the slot's rule "
            "order: the slot's rules in order after the change. name is the strategy's name before the change.\n\n"
            "checks_before and checks_after each hold the diagnostics, runnable and requirements that Validate "
            "returns, for the strategy as it is and as it would be. Each requirement also has text. It is written for a "
            "requirement that isn't met, and says what the strategy leaves out and what then happens. Where met is "
            "true it does not describe the strategy. An empty requirements list means the strategy was not checked "
            "for them, never that it meets them all. base_hash "
            "is the content hash of the saved version the operations were applied to, or null for a document; "
            "after_hash is the content hash the result would have if saved. Set includeDocument to also get the "
            "resulting document. Read-only."
        ),
    )
    sigmarail_strategy_validate = GenericScalar(
        document=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Validate a version 3 strategy document without saving it. Returns the diagnostics Save would "
            "return, runnable (no diagnostics), and each rule's and expression's description. Needs no irId "
            "or hash. A broken outline comes back as invalid_outline diagnostics; schema 2 as unsupported_version. "
            "Also returns requirements: [{id, met, paths}], notes on what the strategy leaves out or leaves unused, "
            "with the rules or actions each is about. A requirement that isn't met never changes runnable and never "
            "blocks a save or a run. Read each one's text by its id in GetSigmaRailStrategyAuthoring, and tell the "
            "user what it says before changing the strategy for it: it may be what they want. "
            "An empty requirements list means the strategy was not checked for them, never that it meets them all."
        ),
    )
    sigmarail_expression_parse = GenericScalar(
        text=graphene.String(required=True),
        site=graphene.String(required=True),
        document=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Read one version 3 expression written as text and check it at its place in a strategy document, "
            "without saving. site is the place: universe.query.where, universe.query.limit, "
            "universe.query.fields.<name>, universe.query.order_by[<i>].expr or <slot>.rules[<i>].when. "
            "Returns {tree, result_type, diagnostics, sentence}: tree is the expression as the document stores it, "
            "or null when the text does not read; result_type is bool, number or string, or null when it can't be "
            "typed; each diagnostic has code, path, message and span, the [start, end) characters of the text it is "
            "about; sentence is the expression in words, as the strategy's own rows describe it, or null unless "
            "there are no diagnostics. The check is the one a save runs at that place; no diagnostics means the "
            "expression passes it."
        ),
    )
    sigmarail_expression_complete = GenericScalar(
        text=graphene.String(required=True),
        caret=graphene.Int(required=True),
        site=graphene.String(required=True),
        document=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "The names the word at character caret of a version 3 expression's text could be, at its place in a "
            "strategy document, without saving. site is as sigmarailExpressionParse takes it. Returns {word, "
            "suggestions}: word is the [start, end) characters a suggestion replaces, or null when the caret is not "
            "on a name, such as inside a quoted value or on a number; each suggestion has text, its exact spelling "
            "to put in place of the word, and ns, name, title and meaning. At most 8, names whose spelling starts "
            "with the word first."
        ),
    )
    sigmarail_expression_print = GenericScalar(
        expression=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Write one stored version 3 expression as text, without changing it. Returns {writable, text, reason}: "
            "when writable is true, text reads back as exactly the same expression; when it is false, the "
            "expression has no text form and reason says why. Show such an expression read-only and don't rewrite it."
        ),
    )
    sigmarail_strategy_diff = GenericScalar(
        spec_a=GenericScalar(required=True),
        spec_b=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Legacy schema 2, not for version 3 strategies: a slot-level diff between two schema 2 pipeline "
            "or compiled strategy specs."
        ),
    )
    sigmarail_strategy_lint = GenericScalar(
        pipeline=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description="Validate a PipelineDocument and report runtime-contract errors and warnings.",
    )
    sigmarail_strategy_saved_specs = GenericScalar(
        limit=graphene.Int(),
        search=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description="List strategies saved in the active tenant, limited to records visible to the signed-in user.",
    )
    sigmarail_strategy_saved_spec = GenericScalar(
        ir_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Load one tenant-owned or shared strategy record with its canonical AST and lineage.",
    )
    sigmarail_backtest_jobs = GenericScalar(
        limit=graphene.Int(),
        status=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description="List AppTension-owned backtest jobs for the active tenant, each with its document's schedule and title.",
    )
    sigmarail_backtest_job = GenericScalar(
        job_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Read one tenant-owned backtest job, its progress snapshot and its document's schedule (Trade at the "
            "open or Trade at the close). strategy_content_saved_at is when the job's version "
            "(strategy_content_hash) was first saved, in UTC (ISO 8601), or null when no save of it is on record; "
            "match versions by the hash, never by the time (ADR 0026 rule 7)."
        ),
    )
    sigmarail_backtest_runs = GenericScalar(
        ir_id=graphene.String(),
        limit=graphene.Int(),
        tenant_id=graphene.ID(required=True),
        description=(
            "List tenant-owned backtest runs, their stored result summaries and each document's schedule. "
            "strategy_content_saved_at is when each run's version (strategy_content_hash) was first saved, in UTC "
            "(ISO 8601), or null when no save of it is on record; match versions by the hash, never by the time "
            "(ADR 0026 rule 7)."
        ),
    )
    sigmarail_backtest_report = GenericScalar(
        run_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Read the analytical report for a backtest run owned by the active tenant.",
    )
    run_facts = GenericScalar(
        tenant_id=graphene.ID(required=True),
        run=graphene.String(required=True),
        view=graphene.String(required=True),
        from_=graphene.String(name="from"),
        to=graphene.String(),
        tickers=graphene.List(graphene.NonNull(graphene.String)),
        cursor=graphene.String(),
        entry_session=graphene.String(),
        description=(
            "Read one view of a version 3 backtest (ADR 0061 rule 4): view is overview, universe, alpha, "
            "portfolio, risk, execution, series or trade. Every view except series and trade returns at most 260 "
            "sessions per read from the session from or the cursor through to, optionally only for tickers. "
            "The series view covers the whole run in one read, without pages. For each session returned it "
            "gives the strategy's equity in dollars; the total return of the strategy and of the benchmark, "
            "each as a line starting at 100; the drawdown of each; the share of equity invested; and whether "
            "the strategy's risk switch (its market regime) was on, as the run recorded it for that session. "
            "Drawdowns and the share invested are fractions (0.12 = 12%). A run of up to 1,000 sessions "
            "returns every session. A longer run is shortened to at most 1,000 sessions, which always include "
            "the first and last sessions and every line's highs, lows and deepest drawdown. The answer says "
            "how many sessions the run has, how many are drawn, and whether it was shortened. In a shortened "
            "run, don't count sessions or risk switch changes from the rows, because some sessions are left "
            "out. A risk switch the run didn't record is unknown, not off, and the answer says so. "
            "The trade view explains one trade of a backtest: pass one ticker, and the session of the "
            "trade's first fill as entrySession. It returns what the run recorded, in order: the screen, "
            "the Alpha rule, the Portfolio target and any limit that cut it, the orders and fills, each "
            "stop change, and what closed the trade. Weights are fractions of equity (0.12 = 12%); "
            "slippage is in dollars and in basis points. \"Not recorded\" means the run didn't keep the "
            "value, \"No value\" means the run recorded it as missing, and \"Not checked\" means the rule was "
            "skipped, with why. "
            "Studio and SigmaRail MCP both read runs through it. "
            "A paper deployment's sessions read the same way with run \"paper:<deploymentId>\" (ADR 0099 rule 6), "
            "as each session's record in sigmarailLiveDeployment gives it."
        ),
    )
    sigmarail_backtest_order_events = GenericScalar(
        run_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        limit=graphene.Int(),
        description="Read the LEAN order events of a tenant-owned backtest run: submissions, fills and fees.",
    )
    sigmarail_backtest_compare = GenericScalar(
        run_id_a=graphene.String(required=True),
        run_id_b=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Compare two finished backtests of one workspace. Read differences first: it says in sentences "
            "which sessions the runs share, and how their strategy, version, period, costs, benchmark and "
            "starting cash differ. shared_sessions covers only the sessions both runs have: how many, the "
            "first and last, and for each run its total return, its max drawdown and its line, which starts "
            "at 100 from the run's equity just before the first shared session. Returns and drawdowns there "
            "are fractions (0.12 = 12%), and max drawdown is measured from each session's close. run_a, run_b "
            "and diff cover each whole run: diff gives run A's value, run B's value and B minus A, so when "
            "the periods differ its figures aren't like for like. When the runs can't be compared, or one "
            "isn't finished, reason says why and shared_sessions has no figures; go by reason, not by error."
        ),
    )
    sigmarail_live_deployments = GenericScalar(
        limit=graphene.Int(),
        status=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "List live and paper deployments owned by the active tenant, with strategy version, "
            "approval run, environment, lifecycle state, and timestamps. "
            "ended, holds_slot, holds_account, sale_pending, can_start and can_sell are the backend's own answers, "
            "from the functions that admit requests (ADR 0103): the runner reported the deployment ended (no "
            "engine runs; a start opens it again); holds a slot; holds a paper account at a broker (false for a "
            "deployment with its own simulated account); a stop_and_liquidate the runner hasn't reported on; and "
            "whether a start or a stop_and_liquidate by the asking user would pass the checks that read no "
            "warehouse (the promotion gate's verdict is apart). sell_refused is null while can_sell is true, and "
            "otherwise {code, message}: already_sold or not_allowed, and why in a sentence. Read "
            "them; never rebuild them from runner_status. "
            "starting_cash (US dollars) and account_type (cash or margin) are what the person who started the "
            "deployment stated for its simulated account, not what it holds today; each is null when not on record. "
            "version_check is null, or {code, message} for a deployment holding a slot whose version a new start "
            "would now be refused for: validator_rejected or validator_accept_missing "
            "(the start gate's version checks, read only; an owner override clears a rejection, a later accept "
            "doesn't). It keeps running until stopped. "
            "strategy_content_saved_at is when the deployment's version was first saved, in UTC (ISO 8601), or "
            "null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7)."
        ),
    )
    sigmarail_live_deployment = GenericScalar(
        deployment_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Read one tenant-owned deployment and its latest analytical account snapshot. "
            "configuration holds what the deployment started with, written once: starting_cash, account_type, "
            "start_session (the first weekday it can trade on; LEAN passes over a market holiday), benchmark and "
            "costs (the approval run's), code_revision and lean_image; one nobody recorded is left out. "
            "The snapshot may lag the broker/runtime mark; its timestamp is returned separately. "
            "A paper deployment also returns its newest 50 alerts ({at, source, kind, message, "
            "ticker, session}, from the engine and the paper runner) and skipped sessions "
            "({session, reason}), newest first, read from its monitor folder; paper_record says "
            "whether that folder was available, not_started or unavailable. It also returns sessions "
            "({session, skipped, reason, record}; record holds the runFacts run, from and to that open the "
            "session's record), open_positions, "
            "next_session, null when not yet reported, and clock_skew_seconds: how many seconds this server's "
            "clock is ahead of a public time server's (negative when behind), at the runner's last check. It is null "
            "when there was no check yet or the time server gave no usable answer. "
            "ended, holds_slot, holds_account, sale_pending, can_start and can_sell are the backend's own answers, "
            "from the functions that admit requests (ADR 0103): the runner reported the deployment ended (no "
            "engine runs; a start opens it again); holds a slot; holds a paper account at a broker (false for a "
            "deployment with its own simulated account); a stop_and_liquidate the runner hasn't reported on; and "
            "whether a start or a stop_and_liquidate by the asking user would pass the checks that read no "
            "warehouse (the promotion gate's verdict is apart). sell_refused is null while can_sell is true, and "
            "otherwise {code, message}: already_sold or not_allowed, and why in a sentence. Read "
            "them; never rebuild them from runner_status. "
            "starting_cash (US dollars) and account_type (cash or margin) are what the person who started the "
            "deployment stated for its simulated account, not what it holds today; each is null when not on record. "
            "version_check is null, or {code, message} for a deployment holding a slot whose version a new start "
            "would now be refused for: validator_rejected or validator_accept_missing "
            "(the start gate's version checks, read only; an owner override clears a rejection, a later accept "
            "doesn't). It keeps running until stopped. "
            "strategy_content_saved_at is when the deployment's version was first saved, in UTC (ISO 8601), or "
            "null when no save of it is on record; match versions by the hash, never by the time (ADR 0026 rule 7)."
        ),
    )
    sigmarail_live_performance = GenericScalar(
        deployment_id=graphene.String(required=True),
        days=graphene.Int(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Read a bounded historical series of daily live account snapshots for one tenant-owned deployment. "
            "This is analytical reporting, not a broker control surface."
        ),
    )
    sigmarail_market_regime = GenericScalar(
        as_of_date=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Read the market-regime and allocation context for one session date.",
    )
    sigmarail_market_rotation = GenericScalar(
        as_of_date=graphene.String(required=True),
        level=graphene.String(required=True),
        weeks=graphene.Int(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Read how the market's sectors, industries or stocks have done against the whole market, week by week. "
            "level is sector, industry or stock. weeks is how many weekly points to return, from 1 to 28; 28 when "
            "left out. sessions lists the trading days, oldest first, one every 5 trading days back from as_of, the "
            "latest stored day on or before asOfDate. Each row has one strength and one change for each of them. "
            "strength is the 5-day average of the row's running return against the market, as a percentage above or "
            "below its own 50-day average, and change is its change over 10 trading days, in percentage points. An unknown figure is null. Groups with fewer than 5 stocks on "
            "as_of are left out."
        ),
    )
    sigmarail_regime_allocation = GenericScalar(
        as_of_date=graphene.String(required=True),
        policy_name=graphene.String(),
        ticker=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description="Explain the regime allocation for a ticker and session date, optionally for a named policy.",
    )
    sigmarail_regime_compare_periods = GenericScalar(
        focus_start=graphene.String(required=True),
        focus_end=graphene.String(required=True),
        reference_start=graphene.String(required=True),
        reference_end=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Compare market breadth and regime allocation aggregates across two date windows.",
    )
    sigmarail_regime_entry_gate = GenericScalar(
        as_of_date=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description="Evaluate the daily market entry gate from the canonical SigmaRail rule set.",
    )
    sigmarail_regime_transition_weight = GenericScalar(
        as_of_date=graphene.String(required=True),
        base_weight=graphene.Float(),
        tenant_id=graphene.ID(required=True),
        description="Compute the market-regime transition weight for a session date and base weight.",
    )
    sigmarail_regime_rank_candidates = GenericScalar(
        as_of_date=graphene.String(required=True),
        passing_tickers=graphene.List(graphene.String, required=True),
        tenant_id=graphene.ID(required=True),
        description="Rank a supplied list of already-passing tickers using SigmaRail regime and alpha context.",
    )

    sigmarail_stock_summary = STOCK_SUMMARY_FIELD
    sigmarail_accounts = ACCOUNTS_FIELD
    sigmarail_stock_snapshot = graphene.Field(
        SigmaRailStockSnapshot,
        ticker=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        as_of_date=graphene.String(),
        description=(
            "Read the latest or point-in-time price, trend, and relative-strength snapshot "
            "for one stock from SigmaRail's read-only daily dataset. The result reports its "
            "actual asOfDate, requestedAsOfDate, availabilityStatus, and latestAvailableDate; "
            "historical requests may resolve to the latest prior available session."
        ),
    )

    @staticmethod
    def resolve_sigmarail_readiness(root, info, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        user = info.context.user
        from apps.multitenancy.models import get_user_permissions_for_tenant

        checked_at = datetime.now(datetime_timezone.utc).isoformat()
        try:
            permission_codes = sorted(get_user_permissions_for_tenant(user, tenant))
        except Exception:
            logger.exception("SigmaRail readiness permission lookup failed")
            permission_codes = []
            permission_status = {
                "status": "unavailable",
                "code": "PERMISSIONS_UNAVAILABLE",
                "action": "Retry this check; do not infer access to protected actions.",
            }
        else:
            permission_status = {"status": "available", "code": None}

        readiness = {
            "checked_at": checked_at,
            "tenant_id": str(tenant.pk),
            "overall_status": "ready",
            "authentication": {"status": "authenticated", "code": None},
            "permissions": {**permission_status, "codes": permission_codes},
            "data": [],
        }
        if not settings.SIGMARAIL_CLICKHOUSE_ENABLED:
            readiness["overall_status"] = "degraded"
            readiness["data"] = [
                {
                    "dataset_id": dataset_id,
                    "status": "unavailable",
                    "code": "DATA_BACKEND_DISABLED",
                    "action": "Enable SigmaRail's native read-only ClickHouse path before using data tools.",
                }
                for dataset_id in (
                    "sigmarail.core.screener_price_tech_daily",
                    "sigmarail.core.market_context_daily",
                )
            ]
            return readiness

        client = None
        try:
            from .core_data import _clickhouse_client

            client = _clickhouse_client()
            datasets = (
                ("sigmarail.core.screener_price_tech_daily", "screener_price_tech_daily", True),
                ("sigmarail.core.market_context_daily", "market_context_daily", False),
            )
            for dataset_id, table_name, has_ticker in datasets:
                latest_result = client.query(f"SELECT max(date) FROM {table_name}")
                latest_date = latest_result.result_rows[0][0] if latest_result.result_rows else None
                if latest_date is None or str(latest_date) in {"1970-01-01", "0000-00-00"}:
                    readiness["data"].append(
                        {
                            "dataset_id": dataset_id,
                            "status": "unavailable",
                            "latest_available_date": None,
                            "row_count": 0,
                            "symbol_count": 0 if has_ticker else None,
                            "code": "DATA_NOT_AVAILABLE",
                            "action": (
                                "Check the loader/populate run and source coverage; "
                                "do not treat missing data as zero."
                            ),
                        }
                    )
                    readiness["overall_status"] = "degraded"
                    continue

                if has_ticker:
                    coverage_result = client.query(
                        "SELECT count(), uniqExact(ticker) "
                        "FROM screener_price_tech_daily FINAL WHERE date = {latest:Date}",
                        parameters={"latest": latest_date},
                    )
                else:
                    coverage_result = client.query(
                        "SELECT count() FROM market_context_daily FINAL WHERE date = {latest:Date}",
                        parameters={"latest": latest_date},
                    )
                counts = coverage_result.result_rows[0] if coverage_result.result_rows else (
                    (0, 0) if has_ticker else (0,)
                )
                row_count = int(counts[0] or 0)
                symbol_count = int(counts[1] or 0) if has_ticker else None
                readiness["data"].append(
                    {
                        "dataset_id": dataset_id,
                        "status": "available" if row_count else "unavailable",
                        "latest_available_date": str(latest_date),
                        "calendar_days_old": max((timezone.localdate() - date.fromisoformat(str(latest_date))).days, 0),
                        "row_count": row_count,
                        "symbol_count": symbol_count,
                        "code": None if row_count else "DATA_NOT_AVAILABLE",
                        "action": None if row_count else (
                            "Check population for the reported date; "
                            "do not infer a zero-valued result."
                        ),
                    }
                )
                if not row_count:
                    readiness["overall_status"] = "degraded"
        except Exception:
            logger.exception("SigmaRail readiness data probe failed")
            readiness["overall_status"] = "degraded"
            readiness["data_error"] = {
                "status": "unavailable",
                "code": "DATA_SOURCE_UNAVAILABLE",
                "action": (
                    "Retry later or inspect backend and ClickHouse health; "
                    "do not interpret missing results as zero."
                ),
            }
        finally:
            if client is not None:
                client.close()
        if permission_status["status"] != "available":
            readiness["overall_status"] = "degraded"
        return readiness

    @staticmethod
    def resolve_sigmarail_core_datasets(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail.query import list_datasets

        return list_datasets()

    @staticmethod
    def resolve_sigmarail_core_dataset(root, info, dataset_id, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail.query import describe_dataset

        try:
            return describe_dataset(dataset_id)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    @staticmethod
    def resolve_sigmarail_core_query_schema(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.data_query import DataQueryV1

        return DataQueryV1.model_json_schema()

    @staticmethod
    def resolve_sigmarail_core_query(root, info, query, tenant_id):
        _authorize_tenant(info, tenant_id)
        query_data = _json_object(query, "query")

        from pydantic import ValidationError as PydanticValidationError
        from sigmarail.query import compile_query, query_dataset
        from sigmarail_spec.data_query import DataQueryV1

        try:
            parsed_query = DataQueryV1.model_validate(query_data)
            # Validate dataset IDs, field IDs, joins, AST bounds, and SQL compilation
            # before opening a ClickHouse connection.
            compile_query(parsed_query)
        except (PydanticValidationError, ValueError) as exc:
            return {
                "error": str(exc),
                "code": "invalid_query",
                "error_code": "INVALID_SPEC",
                "action": "Correct the DataQueryV1 fields using sigmarail_core_query_schema, then retry.",
            }
        try:
            client = _clickhouse_client()
        except Exception:
            logger.exception("SigmaRail ClickHouse client initialization failed")
            return {
                "error": "The SigmaRail data service is unavailable.",
                "code": "query_failed",
                "error_code": "DATA_SOURCE_UNAVAILABLE",
                "action": "Call sigmarail_readiness and retry only after the data service is available.",
            }
        try:
            return query_dataset(parsed_query, client=client)
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_strategy_pipeline_schema(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy import PipelineDocument

        return PipelineDocument.model_json_schema()

    @staticmethod
    def resolve_sigmarail_strategy_validate_pipeline(root, info, pipeline, tenant_id):
        _authorize_tenant(info, tenant_id)
        pipeline_data = _json_object(pipeline, "pipeline")

        from sigmarail_spec.strategy import PipelineDocument, compile_pipeline

        try:
            document = PipelineDocument.model_validate(pipeline_data)
            compile_pipeline(document)
            return {"valid": True}
        except Exception as exc:  # Pydantic/spec compiler can raise validation or semantic errors.
            return {"valid": False, "code": "validation_failed", "error": str(exc)}

    @staticmethod
    def resolve_sigmarail_strategy_compile_pipeline(root, info, pipeline, tenant_id):
        _authorize_tenant(info, tenant_id)
        pipeline_data = _json_object(pipeline, "pipeline")

        from sigmarail_spec.strategy import PipelineDocument, compile_pipeline

        try:
            document = PipelineDocument.model_validate(pipeline_data)
            compiled = compile_pipeline(document)
            from screens.risk_rules import materialize_swing_risk_rules

            materialize_swing_risk_rules(compiled)
            return compiled
        except Exception as exc:  # Match the AppTension strategy compile endpoint contract.
            return {"error": str(exc), "code": "compile_failed"}

    @staticmethod
    def resolve_sigmarail_screen_schema(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        try:
            return json.loads(
                files("sigmarail_spec").joinpath("data", "strategy", "universe-query.json").read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise ValidationError("SigmaRail UniverseQueryV1 schema is unavailable.") from exc

    @staticmethod
    def resolve_sigmarail_screen_compile(root, info, spec, tenant_id):
        _authorize_tenant(info, tenant_id)
        spec_data = _json_object(spec, "spec")
        from sigmarail.universe import compile_universe_spec

        try:
            sql, params = compile_universe_spec(spec_data)
            return {"sql": sql.strip(), "params": {key: params[key] for key in sorted(params)}}
        except Exception as exc:
            return {"error": str(exc), "code": "invalid_universe_query"}

    @staticmethod
    def resolve_sigmarail_screen_preview(root, info, as_of, tenant_id, spec=None, document=None):
        _authorize_tenant(info, tenant_id)
        if (spec is None) == (document is None):
            raise ValidationError("Pass exactly one of spec (a UniverseQueryV1 screen) or document (a version 3 strategy).")
        try:
            as_of_date = date.fromisoformat(str(as_of))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOf must be an ISO date (YYYY-MM-DD).") from exc
        if document is not None:
            from .universe_funnel import document_funnel

            return document_funnel(_json_object(document, "document"), as_of_date)
        spec_data = _json_object(spec, "spec")

        from sigmarail.universe import compile_universe_spec

        try:
            sql, params = compile_universe_spec(
                spec_data,
                start_date=as_of_date.isoformat(),
                end_date=as_of_date.isoformat(),
            )
        except Exception as exc:
            return {"error": str(exc), "code": "invalid_universe_query"}

        client = _clickhouse_client()
        try:
            result = client.query(sql, parameters=params)
            rows = [
                {name: _preview_json_value(value) for name, value in zip(result.column_names, values, strict=True)}
                for values in result.result_rows
            ]
            return {
                "as_of": as_of_date.isoformat(),
                "count": len(rows),
                "rows": rows,
                "screen_ir": "universe_query_v1",
                "spec": spec_data,
            }
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_query_preview(root, info, query, as_of, tenant_id, params=None):
        _authorize_tenant(info, tenant_id)
        try:
            as_of_date = date.fromisoformat(str(as_of))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOf must be an ISO date (YYYY-MM-DD).") from exc
        from .query_preview import query_preview

        return query_preview(
            _json_object(query, "query"), as_of_date, _json_object(params, "params") if params is not None else None,
        )

    @staticmethod
    def resolve_sigmarail_query_condition_counts(root, info, query, start, end, tenant_id, params=None, bucket=None,
                                                 base=None, group_by=None, defs=None):
        _authorize_tenant(info, tenant_id)
        try:
            start_date, end_date = date.fromisoformat(str(start)), date.fromisoformat(str(end))
        except (TypeError, ValueError) as exc:
            raise ValidationError("start and end must be ISO dates (YYYY-MM-DD).") from exc
        from .condition_counts import query_condition_counts

        return query_condition_counts(
            _json_object(query, "query"), start_date, end_date,
            params=_json_object(params, "params") if params is not None else None, bucket=bucket,
            base=_json_object(base, "base") if base is not None else None, group_by=group_by,
            defs=_json_object(defs, "defs") if defs is not None else None,
        )

    @staticmethod
    def resolve_sigmarail_screen_sector_range(root, info, spec, start_date, end_date, tenant_id):
        _authorize_tenant(info, tenant_id)
        spec_data = _json_object(spec, "spec")
        try:
            start = date.fromisoformat(str(start_date))
            end = date.fromisoformat(str(end_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("startDate and endDate must be ISO dates (YYYY-MM-DD).") from exc
        if start > end:
            raise ValidationError("startDate must be on or before endDate.")

        from sigmarail.universe import universe_membership_sector_counts

        client = _clickhouse_client()
        try:
            sector_counts = universe_membership_sector_counts(
                spec_data,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                client=client,
            )
        finally:
            client.close()
        totals: dict[str, int] = {}
        for row in sector_counts:
            day = str(row["date"])
            totals[day] = totals.get(day, 0) + int(row["count"])
        counts = list(totals.values())
        return {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "dates": sorted(totals),
            "member_counts": [totals[day] for day in sorted(totals)],
            "sector_counts": sector_counts,
            "summary": {
                "trading_days": len(counts),
                "avg_members_per_day": round(sum(counts) / len(counts), 2) if counts else 0.0,
                "min_members_per_day": min(counts) if counts else 0,
                "max_members_per_day": max(counts) if counts else 0,
            },
        }

    @staticmethod
    def resolve_sigmarail_universe_facts(root, info, document, start_date, end_date, tenant_id, bucket=None):
        _authorize_tenant(info, tenant_id)
        document_data = _json_object(document, "document")
        try:
            start = date.fromisoformat(str(start_date))
            end = date.fromisoformat(str(end_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("startDate and endDate must be ISO dates (YYYY-MM-DD).") from exc
        if start > end:
            raise ValidationError("startDate must be on or before endDate.")
        from sigmarail.screen_store import BUCKETS, screen_facts

        if bucket is not None and bucket not in BUCKETS:
            raise ValidationError(f"bucket must be one of {', '.join(BUCKETS)}.")
        client = _clickhouse_client()
        try:
            return screen_facts(document_data, start, end, bucket=bucket, client=client)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_universe_after_rules(root, info, document, start_date, end_date, tenant_id,
                                               as_of=None, bucket=None):
        _authorize_tenant(info, tenant_id)
        document_data = _json_object(document, "document")
        try:
            start = date.fromisoformat(str(start_date)).isoformat()
            end = date.fromisoformat(str(end_date)).isoformat()
            day = date.fromisoformat(str(as_of)).isoformat() if as_of else None
        except (TypeError, ValueError) as exc:
            raise ValidationError("startDate, endDate and asOf must be ISO dates (YYYY-MM-DD).") from exc
        if start > end:
            raise ValidationError("startDate must be on or before endDate.")
        from sigmarail.universe_v3 import UniverseQueryError

        from .universe_preview import universe_after_rules

        try:
            return universe_after_rules(document_data, start, end, as_of=day, bucket=bucket,
                                        client_factory=_clickhouse_client)
        except UniverseQueryError as exc:
            return {"refused": {"code": "check_problems",
                                "reason": "Fix the Universe's problems to see its members after the rules.",
                                "problems": list(exc.diagnostics)}}
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    @staticmethod
    def resolve_sigmarail_screen_presets(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from .screen_templates import screen_presets

        return {"presets": screen_presets()}

    @staticmethod
    def resolve_sigmarail_screen_preset_preview(root, info, as_of, tenant_id, limit=50, preset="leaders"):
        _authorize_tenant(info, tenant_id)
        try:
            as_of_date = date.fromisoformat(str(as_of))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOf must be an ISO date (YYYY-MM-DD).") from exc
        from .query_preview import query_preview
        from .screen_templates import screen_preset

        found = screen_preset(preset or "leaders")
        if found is None:
            from sigmarail.features.template_catalog import is_retired_screen

            if is_retired_screen(preset):
                return {"error": f"The built-in screen '{preset}' was retired because it can't be written as a "
                                 "strategy's Universe query. GetSigmaRailScreenPresets lists the screens you can use.",
                        "code": "invalid_screen_preset"}
            return {"error": f"There is no built-in screen named '{preset}'. GetSigmaRailScreenPresets lists the "
                             "built-in screens and their ids.",
                    "code": "invalid_screen_preset"}
        answer = query_preview(found["query"], as_of_date)
        if "error" in answer:
            return answer
        shown = min(max(int(limit or 50), 1), 100)
        return {"preset": found["id"], "query": found["query"], **answer, "rows": answer["rows"][:shown]}

    @staticmethod
    def resolve_sigmarail_screen_probe(root, info, input, tenant_id):
        _authorize_tenant(info, tenant_id)
        body = _json_object(input, "input")
        view = str(body.get("view") or "layers").strip().lower()
        from screens.probe import run_probe

        if view == "layers":
            try:
                return run_probe(body)
            except ValueError as exc:
                return {"error": str(exc), "code": "invalid_screen_probe"}
        client = _clickhouse_client()
        try:
            return run_probe(body, client=client)
        except ValueError as exc:
            return {"error": str(exc), "code": "invalid_screen_probe"}
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_catalog_tables(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail.query import _module_manifest

        manifest = _module_manifest()
        return {
            "spine": "screener_price_tech_daily",
            "join_type": "declared_relationships",
            "tables": manifest["datasets"],
            "joins": manifest["joins"],
        }

    @staticmethod
    def resolve_sigmarail_catalog_columns(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail.query import _column_index, _datasets

        datasets = _datasets()
        columns = {}
        candidates = {}
        for field_id, (dataset_id, physical, meta) in sorted(_column_index().items()):
            candidates.setdefault(str(meta["name"]), []).append((field_id, dataset_id, physical, meta))
        for name, choices in candidates.items():
            field_id, dataset_id, physical, meta = next(
                (row for row in choices if row[1] == "sigmarail.core.screener_price_tech_daily"),
                choices[0],
            )
            columns[name] = {
                "id": field_id,
                "dataset_id": dataset_id,
                "physical": physical,
                "table": datasets[dataset_id]["table"],
                "type": meta.get("type"),
                "description": meta.get("comment", ""),
            }
        return {"count": len(columns), "columns": columns}

    @staticmethod
    def resolve_sigmarail_catalog_join_paths(root, info, tenant_id, from_entity=None, to_entity=None):
        _authorize_tenant(info, tenant_id)
        from sigmarail.query import _module_manifest

        joins = list(_module_manifest()["joins"])
        if from_entity:
            joins = [row for row in joins if row["from_dataset"] == from_entity.strip()]
        if to_entity:
            joins = [row for row in joins if row["to_dataset"] == to_entity.strip()]
        return {"relationships": joins}

    @staticmethod
    def resolve_sigmarail_catalog_entity(root, info, entity, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail.query import _core_tables, _datasets

        name = (entity or "").strip()
        datasets = _datasets()
        dataset = datasets.get(name)
        if dataset is None:
            dataset = next((row for row in datasets.values() if row["table"] == name), None)
        if dataset is None:
            return {"error": f"unknown SigmaRail core dataset {entity!r}", "code": "unknown_dataset"}
        tables = _core_tables()
        return {"entity": dataset["dataset_id"], "meta": {**dataset, "schema": tables[dataset["table"]]}}

    @staticmethod
    def resolve_sigmarail_strategy_factors(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy import list_factors

        return {"factors": list_factors()}

    @staticmethod
    def resolve_sigmarail_strategy_presets(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy.presets import list_presets

        return {"presets": list_presets()}

    @staticmethod
    def resolve_sigmarail_templates(root, info, tenant_id, kind=None, status=None):
        _authorize_tenant(info, tenant_id)
        from sigmarail.features.template_catalog import list_templates, summary_row

        if kind not in (None, "screener", "strategy"):
            raise ValidationError("kind must be screener or strategy.")
        if status not in (None, "active", "deprecated", "draft"):
            raise ValidationError("status must be active, deprecated, or draft.")
        return {"templates": [
            {**summary_row(row), "usable_in_strategy": _usable_in_strategy(row)}
            for row in list_templates(kind=kind, status=status)
        ]}

    @staticmethod
    def resolve_sigmarail_screen_to_v3_query(root, info, spec, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.screen_to_v3 import screen_to_v3_query

        return screen_to_v3_query(_json_object(spec, "spec"))

    @staticmethod
    def resolve_sigmarail_template(root, info, template_id, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail.features.template_catalog import get_template

        try:
            return get_template(template_id)
        except ValueError as exc:
            return {"error": str(exc), "code": "unknown_template"}

    @staticmethod
    def resolve_sigmarail_strategy_compile_preset(root, info, preset_id, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy import compile_pipeline
        from sigmarail_spec.strategy.presets import get_preset

        try:
            compiled = compile_pipeline(get_preset(preset_id))
            from screens.risk_rules import materialize_swing_risk_rules

            materialize_swing_risk_rules(compiled)
            return compiled
        except Exception as exc:
            return {"error": str(exc), "code": "compile_failed"}

    @staticmethod
    def resolve_sigmarail_strategy_decompile_pipeline(root, info, spec, tenant_id):
        _authorize_tenant(info, tenant_id)
        spec_data = _json_object(spec, "spec")
        from sigmarail_spec.strategy import decompile_pipeline

        try:
            return {"pipeline": decompile_pipeline(spec_data).model_dump(mode="json")}
        except Exception as exc:
            return {"error": str(exc), "code": "decompile_failed"}

    @staticmethod
    def resolve_sigmarail_strategy_portfolio_schema(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy import PortfolioDocument

        return PortfolioDocument.model_json_schema()

    @staticmethod
    def resolve_sigmarail_strategy_compile_portfolio(root, info, portfolio, tenant_id):
        _authorize_tenant(info, tenant_id)
        portfolio_data = _json_object(portfolio, "portfolio")
        from sigmarail_spec.strategy import PortfolioDocument, compile_portfolio

        try:
            return {"spec": compile_portfolio(PortfolioDocument.model_validate(portfolio_data))}
        except Exception as exc:
            return {"error": str(exc), "code": "compile_failed"}

    @staticmethod
    def resolve_sigmarail_strategy_decompile_portfolio(root, info, spec, tenant_id):
        _authorize_tenant(info, tenant_id)
        spec_data = _json_object(spec, "spec")
        from sigmarail_spec.strategy import decompile_portfolio

        try:
            return {"portfolio": decompile_portfolio(spec_data).model_dump(mode="json")}
        except Exception as exc:
            return {"error": str(exc), "code": "decompile_failed"}

    @staticmethod
    def resolve_sigmarail_strategy_setup_recipes(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy.setup_recipes import list_setup_recipes

        return {"setup_recipes": list_setup_recipes()}

    @staticmethod
    def resolve_sigmarail_strategy_compose_document(root, info, tenant_id, preset_id=None, setup_recipe_ids=None):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy.presets import get_preset
        from sigmarail_spec.strategy.setup_recipes import apply_setup_recipe, list_setup_recipes

        preset_id = preset_id or "minervini_sepa"
        try:
            document = get_preset(preset_id)
        except ValueError as exc:
            return {"error": str(exc), "code": "unknown_preset"}
        recipes = setup_recipe_ids or ["champion_setup_or"]
        known = {row["id"] for row in list_setup_recipes()}
        for index, recipe_id in enumerate(recipes):
            if recipe_id not in known:
                return {"error": f"Unknown setup recipe {recipe_id!r}.", "code": "unknown_recipe"}
            document = apply_setup_recipe(document, recipe_id, replace=index == 0)
        return {"pipeline": document.model_dump(mode="json")}

    @staticmethod
    def resolve_sigmarail_strategy_authoring(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from .authoring_guide import strategy_authoring

        return strategy_authoring()

    @staticmethod
    def resolve_sigmarail_glossary(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.glossary import entries

        return {"entries": entries()}

    @staticmethod
    def resolve_sigmarail_strategy_examples(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.examples import list_v3_examples

        return {"examples": list_v3_examples()}

    @staticmethod
    def resolve_sigmarail_strategy_methods(root, info, tenant_id, slot=None, ids=None):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.methods import CatalogError, list_methods

        try:
            return {"methods": list_methods(slot=slot, ids=ids)}
        except CatalogError as exc:
            raise ValidationError(exc.message) from exc

    @staticmethod
    def resolve_sigmarail_strategy_try_edit(root, info, tenant_id, operations, ir_id=None, expected_hash=None,
                                            document=None, include_document=False):
        tenant = _authorize_tenant(info, tenant_id)
        from . import strategy_store

        try:
            return strategy_store.try_edit(tenant, info.context.user, operations, ir_id=ir_id,
                                           expected_hash=expected_hash, document=document,
                                           include_document=bool(include_document))
        except strategy_store.StoreError as exc:
            return _store_failure(exc)

    @staticmethod
    def resolve_sigmarail_strategy_validate(root, info, tenant_id, document):
        _authorize_tenant(info, tenant_id)
        from . import strategy_store

        return strategy_store.validate_document(document)

    @staticmethod
    def resolve_sigmarail_expression_parse(root, info, tenant_id, text, site, document):
        _authorize_tenant(info, tenant_id)
        from .expression_text import parse_expression

        return parse_expression(text, site, _json_object(document, "document"))

    @staticmethod
    def resolve_sigmarail_expression_complete(root, info, tenant_id, text, caret, site, document):
        _authorize_tenant(info, tenant_id)
        from .expression_text import complete_expression

        return complete_expression(text, caret, site, _json_object(document, "document"))

    @staticmethod
    def resolve_sigmarail_expression_print(root, info, tenant_id, expression):
        _authorize_tenant(info, tenant_id)
        from .expression_text import print_expression

        return print_expression(expression)

    @staticmethod
    def resolve_sigmarail_strategy_position_fields(root, info, tenant_id):
        _authorize_tenant(info, tenant_id)
        from sigmarail_spec.strategy.position_bindings import POSITION_BINDINGS

        fields = [dict(binding) for binding in POSITION_BINDINGS]
        return {"fields": fields, "count": len(fields)}

    @staticmethod
    def resolve_sigmarail_strategy_diff(root, info, spec_a, spec_b, tenant_id):
        _authorize_tenant(info, tenant_id)
        a_data = _json_object(spec_a, "specA")
        b_data = _json_object(spec_b, "specB")
        from sigmarail_spec.strategy import PipelineDocument, decompile_pipeline

        def to_document(data, label):
            if "Framework" in data:
                return decompile_pipeline(data).model_dump(mode="json")
            return PipelineDocument.model_validate(data).model_dump(mode="json")

        try:
            a = to_document(a_data, "specA")
            b = to_document(b_data, "specB")
        except Exception as exc:
            return {"error": str(exc), "code": "invalid_strategy_spec"}
        slots = ("stages", "bindings", "universe", "sizing", "risk", "execution")
        diffs = [
            {"slot": key, "from": a.get(key), "to": b.get(key)}
            for key in slots if a.get(key) != b.get(key)
        ]
        return {"has_diff": bool(diffs), "diffs": diffs}

    @staticmethod
    def resolve_sigmarail_strategy_lint(root, info, pipeline, tenant_id):
        _authorize_tenant(info, tenant_id)
        pipeline_data = _json_object(pipeline, "pipeline")
        from sigmarail_spec.strategy import PipelineDocument

        try:
            document = PipelineDocument.model_validate(pipeline_data)
        except Exception as exc:
            return {"valid": False, "code": "validation_failed", "diagnostics": [{"message": str(exc), "severity": "error"}]}
        diagnostics = []
        bindings = document.model_dump().get("bindings") or {}
        if bindings.get("pcm_scale") and bindings.get("alpha_confidence"):
            diagnostics.append({
                "message": "bindings.pcm_scale conflicts with bindings.alpha_confidence (runtime XOR: scale expression takes precedence; confidence is ignored)",
                "severity": "error",
                "slot": "portfolio_construction",
            })
        allow = bindings.get("risk_allow_pyramid_add") or {}
        if allow and any(token in json.dumps(allow).lower() for token in ("insight", "confidence")):
            diagnostics.append({
                "message": "bindings.risk_allow_pyramid_add references insight/confidence tags, but SwingProgressiveRiskManagementModel ignores them at runtime",
                "severity": "warning",
                "slot": "risk_management",
            })
        return {"valid": not any(row["severity"] == "error" for row in diagnostics), "diagnostics": diagnostics}

    @staticmethod
    def resolve_sigmarail_strategy_saved_specs(root, info, tenant_id, limit=50, search=None):
        tenant = _authorize_tenant(info, tenant_id)
        from django.db.models import Q
        from .models import WorkspaceStrategyReference

        rows = WorkspaceStrategyReference.objects.filter(tenant=tenant).filter(
            Q(owner_user=info.context.user) | Q(is_shared=True) | Q(is_template=True)
        ).exclude(spec__isnull=True).order_by("-updated_at", "ir_id")
        if search:
            term = str(search).strip()[:120]
            rows = rows.filter(Q(ir_id__icontains=term) | Q(title__icontains=term) | Q(notes__icontains=term))
        bounded_limit = min(max(int(limit or 50), 1), 200)
        specs = [
            {
                "ir_id": row.ir_id,
                "title": row.title or row.ir_id,
                "spec_schema_version": row.spec_schema_version or 1,
                "notes": row.notes,
                "category": row.category,
                "is_template": row.is_template,
                "has_pipeline": bool(row.pipeline_document),
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "ir_content_hash": row.content_hash,
                "compiler_version": row.compiler_version,
                "lineage": {
                    "parent_ir_id": row.parent_ir_id or None,
                    "parent_content_hash": row.parent_content_hash or None,
                    "mutation_type": row.mutation_type,
                },
                "is_shared": row.is_shared,
            }
            for row in rows[:bounded_limit]
        ]
        return {"specs": specs, "count": len(specs)}

    @staticmethod
    def resolve_sigmarail_strategy_saved_spec(root, info, ir_id, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        from .views import _accessible_strategy, _strategy_json

        from .strategy_store import last_saved

        reference = _accessible_strategy(tenant, info.context.user, str(ir_id).strip())
        if reference is None:
            return {"error": "Strategy spec not found.", "code": "not_found"}
        return _strategy_json(reference) | {"last_saved": last_saved(reference)}

    @staticmethod
    def resolve_sigmarail_backtest_jobs(root, info, tenant_id, limit=50, status=None):
        tenant = _authorize_tenant(info, tenant_id)
        from .models import WorkspaceBacktestReference

        rows = WorkspaceBacktestReference.objects.filter(tenant=tenant).order_by("-created_at")
        if status:
            rows = rows.filter(status=str(status).strip().lower()[:24])
        bounded_limit = min(max(int(limit or 50), 1), 200)
        from .deployments import Reads

        reads = Reads(tenant, info.context.user)
        jobs = [{
            **job_fields(row, reads),
            "result_summary": unknown_alpha_beta(row.result_summary),
            "evidence": run_evidence(row),
        } for row in rows[:bounded_limit]]
        return {"jobs": jobs, "count": len(jobs)}

    @staticmethod
    def resolve_sigmarail_backtest_job(root, info, job_id, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        from django.db.models import Q
        from .models import WorkspaceBacktestReference

        row = WorkspaceBacktestReference.objects.filter(tenant=tenant).filter(
            Q(job_id=str(job_id).strip()) | Q(run_id=str(job_id).strip())
        ).first()
        if row is None:
            return {"error": "Backtest job not found.", "code": "not_found"}
        saved_at = _first_saved_by_run(tenant, [row])
        return {
            "job_id": row.job_id,
            "run_id": row.run_id or row.job_id,
            "ir_id": row.ir_id,
            "status": row.status,
            "configuration": row.configuration if isinstance(row.configuration, dict) else {},
            "progress": row.progress if isinstance(row.progress, dict) else {},
            "error_message": row.error_message,
            "failure": failure_reason(row.status, row.error_message),
            "strategy_content_hash": row.strategy_content_hash,
            "strategy_content_saved_at": saved_at.get(row.pk),
            "schedule": run_schedule(row.strategy_snapshot),
            "result_summary": unknown_alpha_beta(row.result_summary),
            "evidence": run_evidence(row),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @staticmethod
    def resolve_sigmarail_backtest_runs(root, info, tenant_id, limit=50, ir_id=None):
        tenant = _authorize_tenant(info, tenant_id)
        from .models import WorkspaceBacktestReference
        from .views import _accessible_strategy

        rows = WorkspaceBacktestReference.objects.filter(tenant=tenant)
        if ir_id:
            if _accessible_strategy(tenant, info.context.user, str(ir_id).strip()) is None:
                return {"error": "Strategy spec not found.", "code": "not_found"}
            rows = rows.filter(ir_id=str(ir_id).strip())
        rows = rows.order_by("-created_at")
        bounded_limit = min(max(int(limit or 50), 1), 200)
        rows = list(rows[:bounded_limit])
        saved_at = _first_saved_by_run(tenant, rows)
        runs = []
        for row in rows:
            runs.append({
                "run_id": row.run_id or row.job_id,
                "job_id": row.job_id,
                "ir_id": row.ir_id,
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "configuration": row.configuration if isinstance(row.configuration, dict) else {},
                "result_summary": unknown_alpha_beta(row.result_summary),
                "strategy_content_hash": row.strategy_content_hash,
                "strategy_content_saved_at": saved_at.get(row.pk),
                "schedule": run_schedule(row.strategy_snapshot),
                "failure": failure_reason(row.status, row.error_message),
                "evidence": run_evidence(row),
            })
        return {"runs": runs, "count": len(runs)}

    @staticmethod
    def resolve_sigmarail_backtest_report(root, info, run_id, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        from django.db.models import Q
        from .models import WorkspaceBacktestReference
        from sigmarail.features.backtest_report import get_backtest_report

        run_id = str(run_id).strip()
        row = WorkspaceBacktestReference.objects.filter(tenant=tenant).filter(
            Q(run_id=run_id) | Q(job_id=run_id)
        ).first() if run_id else None
        if row is None:
            return {"error": "Backtest run not found.", "code": "not_found"}
        client = _clickhouse_client()
        try:
            report = get_backtest_report(client, run_id)
        finally:
            client.close()
        if isinstance(report, dict):
            report = {**report, "evidence": run_evidence(row)}  # ADR 0036 rule 5
        return report

    @staticmethod
    def resolve_sigmarail_strategy_evidence(root, info, tenant_id, ir_id, content_hash=None):
        tenant = _authorize_tenant(info, tenant_id)
        from . import evidence

        return evidence.version_records(tenant, info.context.user, ir_id=ir_id, content_hash=content_hash)

    @staticmethod
    def _owned_run(info, tenant_id, run_id):
        """The tenant's control record of a run, or ``None``."""
        tenant = _authorize_tenant(info, tenant_id)
        from django.db.models import Q
        from .models import WorkspaceBacktestReference

        run_id = str(run_id).strip()
        return WorkspaceBacktestReference.objects.filter(tenant=tenant).filter(
            Q(run_id=run_id) | Q(job_id=run_id)
        ).first() if run_id else None

    @staticmethod
    def _owned_run_client(info, tenant_id, run_id):
        """A ClickHouse client for a run the tenant owns, or ``None`` if it does not own it."""
        tenant = _authorize_tenant(info, tenant_id)
        from django.db.models import Q
        from .models import WorkspaceBacktestReference

        run_id = str(run_id).strip()
        if not run_id or not WorkspaceBacktestReference.objects.filter(tenant=tenant).filter(
            Q(run_id=run_id) | Q(job_id=run_id)
        ).exists():
            return None
        return _clickhouse_client()

    @staticmethod
    def resolve_run_facts(root, info, tenant_id, run, view, from_=None, to=None, tickers=None, cursor=None,
                          entry_session=None):
        from sigmarail.features.run_facts import get_run_facts

        if str(run).strip().startswith(PAPER_RUN_PREFIX):
            return Query._paper_run_facts(info, tenant_id, str(run).strip(), view, from_, to, tickers, cursor,
                                          entry_session)
        row = Query._owned_run(info, tenant_id, run)
        if row is None:
            return {"error": "Backtest run not found.", "code": "not_found"}
        client = _clickhouse_client()
        try:
            return get_run_facts(client, str(run).strip(), view, from_, to, tickers, cursor,
                                 evidence=run_evidence(row), entry_session=entry_session,
                                 strategy=row.strategy_snapshot)
        finally:
            client.close()

    @staticmethod
    def _paper_run_facts(info, tenant_id, run, view, from_, to, tickers, cursor, entry_session=None):
        """A paper deployment's sessions, read from its monitor folder (ADR 0099 rule 6, 0061 rule 3):
        the tenant's access is the deployment's ownership, and no warehouse is read."""
        tenant = _authorize_tenant(info, tenant_id)
        from sigmarail.features.run_facts import get_paper_run_facts
        from .models import WorkspaceDeploymentReference

        from .models import WorkspaceBacktestReference

        deployment_id = run[len(PAPER_RUN_PREFIX):]
        deployment = WorkspaceDeploymentReference.objects.filter(tenant=tenant, deployment_id=deployment_id).first()
        if deployment is None:
            return {"error": "Paper deployment not found.", "code": "not_found"}
        folder, state = monitor_folder(deployment_id)
        # The series and trade views give their reason without the record, so a deployment with no folder yet
        # has it too.
        if folder is None and str(view).strip() not in ("series", "trade"):
            return {"error": "The deployment's record can't be read.", "code": state}
        # A paper session's evidence is its approval run's, which the promotion gate passed.
        approval = WorkspaceBacktestReference.objects.filter(
            tenant=tenant, run_id=deployment.approval_run_id).first() if deployment.approval_run_id else None
        return get_paper_run_facts(folder, view, from_, to, tickers, cursor,
                                   evidence=run_evidence(approval) if approval else RUN_EVIDENCE_NOT_RECORDED,
                                   run_id=run, entry_session=entry_session)

    @staticmethod
    def resolve_sigmarail_backtest_order_events(root, info, run_id, tenant_id, limit=None):
        from sigmarail.features.backtest_report import get_backtest_order_events

        client = Query._owned_run_client(info, tenant_id, run_id)
        if client is None:
            return {"error": "Backtest run not found.", "code": "not_found"}
        try:
            return get_backtest_order_events(client, str(run_id).strip(), limit)
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_backtest_compare(root, info, run_id_a, run_id_b, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        from django.db.models import Q
        from .models import WorkspaceBacktestReference
        from sigmarail.features.backtest_report import get_backtest_report
        from sigmarail.features.run_compare import NOT_FOUND, compare_runs, unfinished

        run_ids = [str(run_id_a).strip(), str(run_id_b).strip()]
        rows = [
            WorkspaceBacktestReference.objects.filter(tenant=tenant).filter(Q(run_id=run_id) | Q(job_id=run_id)).first()
            if run_id else None
            for run_id in run_ids
        ]
        if None in rows:  # Neither run's state is told, not even one the workspace owns.
            return {"error": "One or more backtest runs were not found.", "code": "not_found", "reason": NOT_FOUND}
        client = _clickhouse_client()
        try:
            reports = [get_backtest_report(client, run_id) for run_id in run_ids]
            if any("error" in report or report.get("status") == "failed" for report in reports):
                shared = unfinished(
                    [{"status": row.status, "error_message": row.error_message} for row in rows], reports)
            else:
                shared = compare_runs(client, [
                    {"run_id": run_id, "strategy_id": row.ir_id, "strategy_hash": row.strategy_content_hash,
                     "strategy": row.strategy_snapshot, "configuration": row.configuration}
                    for run_id, row in zip(run_ids, rows, strict=True)
                ])
        finally:
            client.close()
        shared["run_states"] = {
            key: "failed" if report.get("status") == "failed" else row.status
            for key, row, report in zip(("run_a", "run_b"), rows, reports, strict=True)
        }
        for index, report in enumerate(reports):
            if "error" in report:
                return {"error": f"run_{'a' if index == 0 else 'b'}: {report['error']}", "code": report.get("code"), **shared}
            if report.get("status") == "failed":
                return {"error": f"run_{'a' if index == 0 else 'b'}: the run failed and has no metrics", "code": "run_failed",
                        **shared}
        metrics_a = reports[0].get("metrics", {})
        metrics_b = reports[1].get("metrics", {})
        comparable = (
            "total_return", "annual_return", "sharpe_ratio", "sortino_ratio", "max_drawdown",
            "win_rate", "profit_factor", "total_orders", "total_fees",
        )
        diff = {
            key: {
                "a": metrics_a.get(key),
                "b": metrics_b.get(key),
                "delta": round(metrics_b[key] - metrics_a[key], 6)
                if isinstance(metrics_a.get(key), (int, float)) and isinstance(metrics_b.get(key), (int, float))
                else None,
            }
            for key in comparable
        }
        return {
            "run_a": {"run_id": reports[0].get("run_id"), "ir_id": reports[0].get("ir_id"), "period": reports[0].get("period")},
            "run_b": {"run_id": reports[1].get("run_id"), "ir_id": reports[1].get("ir_id"), "period": reports[1].get("period")},
            "diff": diff,
            **shared,
        }

    @staticmethod
    def resolve_sigmarail_live_deployments(root, info, tenant_id, limit=50, status=None):
        tenant = _authorize_tenant(info, tenant_id)
        from .models import WorkspaceDeploymentReference
        from .deployments import Reads, version_check

        rows = WorkspaceDeploymentReference.objects.filter(tenant=tenant).order_by("-created_at")
        reads = Reads(tenant, info.context.user)  # one read per lookup for the whole list (#958 point 3)
        if status:
            rows = rows.filter(status=str(status).strip().lower()[:24])
        bounded_limit = min(max(int(limit or 50), 1), 200)
        deployments = []
        for row in reads.prime_saved(rows[:bounded_limit]):
            config = row.configuration if isinstance(row.configuration, dict) else {}
            deployments.append({
                "deployment_id": row.deployment_id,
                "ir_id": row.ir_id,
                "strategy_content_hash": row.strategy_content_hash,
                "approval_run_id": row.approval_run_id or None,
                "status": row.status,
                "environment": config.get("lean_environment") or config.get("environment"),
                "brokerage": config.get("brokerage"),
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "stopped_at": row.stopped_at.isoformat() if row.stopped_at else None,
                **_runner_fields(row, info.context.user, reads),
                "version_check": version_check(row, reads),
            })
        return {"deployments": deployments, "count": len(deployments)}

    @staticmethod
    def resolve_sigmarail_live_deployment(root, info, deployment_id, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        from .models import WorkspaceDeploymentReference
        from .deployments import START_KEYS, version_check

        deployment_id = str(deployment_id or "").strip()
        if not deployment_id:
            raise ValidationError("deploymentId is required.")
        row = WorkspaceDeploymentReference.objects.filter(
            tenant=tenant, deployment_id=deployment_id
        ).first()
        if row is None:
            return {"error": "Deployment not found.", "code": "not_found"}
        config = row.configuration if isinstance(row.configuration, dict) else {}
        result = {
            "deployment_id": row.deployment_id,
            "ir_id": row.ir_id,
            "strategy_content_hash": row.strategy_content_hash,
            "approval_run_id": row.approval_run_id or None,
            "status": row.status,
            "configuration": {
                key: config.get(key)
                for key in ("lean_environment", "environment", "brokerage", "data_provider", *START_KEYS)
                if config.get(key) is not None
            },
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "stopped_at": row.stopped_at.isoformat() if row.stopped_at else None,
            **_runner_fields(row, info.context.user),
            "version_check": version_check(row),
            **read_paper_record(row.deployment_id),
            "latest_snapshot": None,
            "snapshot_status": "unavailable",
        }
        try:
            from sigmarail.features.live_report import get_live_status

            client = _clickhouse_client()
            try:
                snapshot = get_live_status(client, deployment_id)
            finally:
                client.close()
            if isinstance(snapshot, dict) and not snapshot.get("error"):
                result["latest_snapshot"] = snapshot.get("latest_snapshot")
                result["snapshot_status"] = "available"
        except Exception:
            # The tenant-owned control record remains useful when the optional
            # ClickHouse account snapshot is stale or unavailable.
            pass
        return result

    @staticmethod
    def resolve_sigmarail_live_performance(root, info, deployment_id, tenant_id, days=30):
        tenant = _authorize_tenant(info, tenant_id)
        from .models import WorkspaceDeploymentReference

        deployment_id = str(deployment_id or "").strip()
        if not deployment_id:
            raise ValidationError("deploymentId is required.")
        if not WorkspaceDeploymentReference.objects.filter(
            tenant=tenant, deployment_id=deployment_id
        ).exists():
            return {"error": "Deployment not found.", "code": "not_found"}

        client = _clickhouse_client()
        try:
            from sigmarail.features.live_report import get_live_performance

            return get_live_performance(client, deployment_id, days=days or 30)
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_market_regime(root, info, as_of_date, tenant_id):
        _authorize_tenant(info, tenant_id)
        try:
            parsed = date.fromisoformat(str(as_of_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOfDate must be an ISO date (YYYY-MM-DD).") from exc
        from sigmarail.features.platform_tools import get_market_regime

        client = _clickhouse_client()
        try:
            return get_market_regime(client, date=parsed.isoformat())
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_market_rotation(root, info, as_of_date, level, tenant_id, weeks=None):
        _authorize_tenant(info, tenant_id)
        from sigmarail.market_rotation import LEVELS, MAX_WEEKS, market_rotation

        try:
            parsed = date.fromisoformat(str(as_of_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"The rotation wasn't read: {as_of_date} is not a date. Write asOfDate as YYYY-MM-DD.") from exc
        if level not in LEVELS:
            raise ValidationError(f"The rotation wasn't read: {level} is not a level. Use sector, industry or stock.")
        weeks = MAX_WEEKS if weeks is None else weeks
        if not 1 <= weeks <= MAX_WEEKS:
            raise ValidationError(f"The rotation wasn't read: {weeks} weeks is out of range. Use 1 to {MAX_WEEKS}.")
        client = _clickhouse_client()
        try:
            return market_rotation(client, as_of_date=parsed, level=level, weeks=weeks)
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_regime_allocation(root, info, as_of_date, tenant_id, policy_name=None, ticker="SPY"):
        _authorize_tenant(info, tenant_id)
        try:
            parsed = date.fromisoformat(str(as_of_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOfDate must be an ISO date (YYYY-MM-DD).") from exc
        from sigmarail.features.platform_tools import explain_regime_allocation

        client = _clickhouse_client()
        try:
            return explain_regime_allocation(
                client, date=parsed.isoformat(), policy_name=policy_name, ticker=ticker or "SPY"
            )
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_regime_compare_periods(
        root, info, focus_start, focus_end, reference_start, reference_end, tenant_id
    ):
        _authorize_tenant(info, tenant_id)
        try:
            windows = [date.fromisoformat(str(value)) for value in (focus_start, focus_end, reference_start, reference_end)]
        except (TypeError, ValueError) as exc:
            raise ValidationError("All period bounds must be ISO dates (YYYY-MM-DD).") from exc
        if windows[0] > windows[1] or windows[2] > windows[3]:
            raise ValidationError("Each start date must be on or before its end date.")
        from sigmarail.features.platform_tools import compare_regime_periods

        client = _clickhouse_client()
        try:
            return compare_regime_periods(
                client,
                focus_start=windows[0].isoformat(),
                focus_end=windows[1].isoformat(),
                reference_start=windows[2].isoformat(),
                reference_end=windows[3].isoformat(),
            )
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_regime_entry_gate(root, info, as_of_date, tenant_id):
        _authorize_tenant(info, tenant_id)
        try:
            parsed = date.fromisoformat(str(as_of_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOfDate must be an ISO date (YYYY-MM-DD).") from exc
        from sigmarail.features.gate_tools import evaluate_entry_gate

        client = _clickhouse_client()
        try:
            return evaluate_entry_gate(client, as_of_date=parsed.isoformat())
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_regime_transition_weight(root, info, as_of_date, tenant_id, base_weight=1.0):
        _authorize_tenant(info, tenant_id)
        try:
            parsed = date.fromisoformat(str(as_of_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOfDate must be an ISO date (YYYY-MM-DD).") from exc
        from sigmarail.features.narrative_tools import regime_transition_weight

        client = _clickhouse_client()
        try:
            return regime_transition_weight(client, as_of_date=parsed.isoformat(), base_weight=float(base_weight or 1.0))
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_regime_rank_candidates(root, info, as_of_date, passing_tickers, tenant_id):
        _authorize_tenant(info, tenant_id)
        try:
            parsed = date.fromisoformat(str(as_of_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("asOfDate must be an ISO date (YYYY-MM-DD).") from exc
        if not isinstance(passing_tickers, list) or len(passing_tickers) > 500:
            raise ValidationError("passingTickers must contain at most 500 ticker symbols.")
        from sigmarail.features.narrative_tools import rank_candidates_for_selection

        client = _clickhouse_client()
        try:
            return rank_candidates_for_selection(
                client, passing_tickers=passing_tickers, as_of_date=parsed.isoformat()
            )
        finally:
            client.close()

    @staticmethod
    def resolve_sigmarail_accounts(root, info, tenant_id):
        tenant = _authorize_tenant(info, tenant_id)
        if not may_read_accounts(tenant, info.context.user):
            return {"refusal": OWNER_ONLY}
        try:
            client = accounts_client()
            try:
                return stored_accounts(client)
            finally:
                client.close()
        except Exception as exc:
            logger.exception("The stored accounts couldn't be read")
            raise GraphQLError(READ_FAILED) from exc

    @staticmethod
    def resolve_sigmarail_stock_summary(root, info, ticker, tenant_id, as_of_date=None):
        _authorize_tenant(info, tenant_id)

        parts, sessions = requested_parts(info)
        try:
            return stock_summary(ticker, as_of_date, parts=parts, sessions=sessions)
        except StockSummaryUnavailable as exc:
            raise GraphQLError(str(exc)) from exc

    @staticmethod
    def resolve_sigmarail_stock_snapshot(root, info, ticker, tenant_id, as_of_date=None):
        _authorize_tenant(info, tenant_id)

        normalized_ticker = checked_ticker(ticker)
        parsed_as_of = checked_as_of_date(as_of_date)
        where_date = "AND date <= {as_of:Date}" if parsed_as_of else ""
        params = {"ticker": normalized_ticker}
        if parsed_as_of:
            params["as_of"] = parsed_as_of.isoformat()
        client = _clickhouse_client()
        try:
            result = client.query(
                f"""
                WITH latest AS (
                    SELECT max(date) AS latest_available_date
                    FROM screener_price_tech_daily
                    WHERE ticker = {{ticker:String}}
                ), candidate AS (
                    SELECT ticker, date, company_name, sector, industry, close, rs_rating,
                           atr_14_pct, stage_code, sma50d, sma200d
                    FROM screener_price_tech_daily
                    WHERE ticker = {{ticker:String}} {where_date}
                    ORDER BY date DESC, lastupdated DESC
                    LIMIT 1
                )
                SELECT candidate.ticker, candidate.date, candidate.company_name, candidate.sector,
                       candidate.industry, candidate.close, candidate.rs_rating, candidate.atr_14_pct,
                       candidate.stage_code, candidate.sma50d, candidate.sma200d,
                       latest.latest_available_date
                FROM latest LEFT JOIN candidate ON 1
                SETTINGS join_use_nulls = 1
                """,
                parameters=params,
            )
        finally:
            client.close()
        if not result.result_rows:
            return SigmaRailStockSnapshot(
                ticker=normalized_ticker,
                requested_as_of_date=parsed_as_of.isoformat() if parsed_as_of else None,
                availability_status="no_data_on_or_before_as_of" if parsed_as_of else "no_data",
            )
        row = dict(zip(result.column_names, result.result_rows[0]))
        actual_date = row.get("date")
        latest_date = row.get("latest_available_date")
        if actual_date is None:
            availability_status = "no_data_on_or_before_as_of" if parsed_as_of else "no_data"
        elif parsed_as_of is None:
            availability_status = "latest_available"
        elif actual_date == parsed_as_of:
            availability_status = "exact"
        else:
            availability_status = "prior_available"
        return SigmaRailStockSnapshot(
            ticker=normalized_ticker,
            as_of_date=actual_date.isoformat() if actual_date else None,
            requested_as_of_date=parsed_as_of.isoformat() if parsed_as_of else None,
            availability_status=availability_status,
            latest_available_date=latest_date.isoformat() if latest_date else None,
            company_name=row.get("company_name"), sector=row.get("sector"),
            industry=row.get("industry"), close=row.get("close"),
            rs_rating=row.get("rs_rating"), atr_14_pct=row.get("atr_14_pct"),
            stage_code=row.get("stage_code"), sma50d=row.get("sma50d"), sma200d=row.get("sma200d"),
        )


def _workspace_api_call(info, tenant, method, path, payload, *, job_id=None):
    """Call an existing tenant-authorized AppTension write API in-process.

    ``job_id`` names a new backtest; the jobs API takes no ID from a request body.
    """
    from rest_framework.test import APIRequestFactory, force_authenticate

    from .views import INTERNAL_JOB_ID_ATTRIBUTE, DomainAPIRouteView, WorkspaceSavedScreensView

    request = getattr(info.context, "_request", info.context)
    user = getattr(info.context, "user", None)
    views = {
        ("POST", "/api/screens/saved"): WorkspaceSavedScreensView.as_view(),
        ("POST", "/api/backtests/jobs"): DomainAPIRouteView.as_view(),
    }
    view = views.get((method.upper(), path))
    if (
        method.upper() == "POST"
        and re.fullmatch(r"/api/backtests/jobs/[A-Za-z0-9][A-Za-z0-9._:-]{0,254}/cancel", path)
    ):
        view = DomainAPIRouteView.as_view()
    if view is None:
        return {"ok": False, "code": "MUTATION_NOT_ALLOWLISTED", "message": "This mutation route is not allowlisted."}
    try:
        django_request = APIRequestFactory().post(
            path,
            data=payload,
            format="json",
            HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.pk),
        )
        force_authenticate(django_request, user=user)
        if hasattr(request, "session"):
            django_request.session = request.session
        if job_id is not None:
            setattr(django_request, INTERNAL_JOB_ID_ATTRIBUTE, job_id)
        response = view(django_request)
    except Exception:
        logger.exception("SigmaRail MCP mutation could not reach %s", path)
        return {
            "ok": False,
            "code": "API_HANDLER_UNAVAILABLE",
            "message": "The AppTension mutation handler could not process this request.",
        }
    body = getattr(response, "data", None)
    if body is None:
        try:
            body = json.loads(response.content) if response.content else {}
        except (TypeError, ValueError):
            return {"ok": False, "code": "INVALID_API_RESPONSE", "status": response.status_code}
    if not isinstance(body, dict):
        return {"ok": False, "code": "INVALID_API_RESPONSE", "status": response.status_code}
    if response.status_code >= 400:
        return {
            "ok": False,
            "code": body.get("code") or f"HTTP_{response.status_code}",
            "message": body.get("detail") or "The requested mutation was rejected.",
            "status": response.status_code,
            "details": body,
        }
    return {"ok": True, "status": response.status_code, "result": body}


def _store_success(result) -> dict:
    out = result.as_dict()
    payload = {
        "ok": True,
        "irId": out["ir_id"],
        "irContentHash": out["ir_content_hash"],
        "created": result.created,
        "written": result.written,
        "diagnostics": out["diagnostics"],
        "runnable": out["runnable"],
        "rules": out["rules"],
        "requirements": out["requirements"],
        "lastSaved": out["last_saved"],
    }
    if "touched" in out:
        payload["touched"] = out["touched"]
    return payload


def _store_failure(exc) -> dict:
    extra = dict(exc.extra)
    out = {"ok": False, "code": exc.code, "message": exc.message}
    if "current_hash" in extra:
        out["currentHash"] = extra.pop("current_hash")
    return out | extra


class Mutation(graphene.ObjectType):
    sigmarail_save_screen = GenericScalar(
        screen_name=graphene.String(required=True),
        spec=GenericScalar(required=True),
        screen_description=graphene.String(),
        source_template_id=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Save a private screen in the workspace. spec is a version 3 query with no parameters or "
            "definitions, the same object as a strategy's Universe query, and its fields' order is the "
            "screen's column order. A spec that doesn't check is refused with code invalid_universe_query "
            "and the checker's diagnostics, and nothing is saved."
        ),
    )
    sigmarail_save_strategy = GenericScalar(
        ir_id=graphene.String(required=True),
        title=graphene.String(required=True),
        pipeline_document=GenericScalar(required=True),
        notes=graphene.String(),
        category=graphene.String(),
        tags=graphene.List(graphene.String),
        expected_hash=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Save a whole version 3 strategy document ({kind: sigmarail.strategy, version: 3}), passed as "
            "pipelineDocument, in the active tenant. Saving an existing strategy requires expectedHash, the "
            "irContentHash you read; a new irId needs none. An incomplete document is saved and returned with "
            "its diagnostics and runnable: false; only a broken outline is refused. Writes AppTension "
            "PostgreSQL; never launches a backtest or trades. Prefer sigmarailEditStrategy for changes. irId is "
            "your choice: 1 to 255 characters after trimming, no slash, naming one strategy across all tenants; "
            "keep it for every revision. "
            "The result also lists requirements: [{id, met, paths}], as ValidateSigmaRailStrategy does. They never "
            "block a save or a run; their texts are in GetSigmaRailStrategyAuthoring. "
            "An empty requirements list means the strategy was not checked for them, never that it meets them all."
        ),
    )
    sigmarail_edit_strategy = GenericScalar(
        ir_id=graphene.String(required=True),
        expected_hash=graphene.String(required=True),
        operations=GenericScalar(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Apply edit operations, addressed by rule ID, to a saved version 3 strategy in one step. "
            "expectedHash is the irContentHash you read; on code conflict, re-read the strategy and retry. "
            "Returns the new irContentHash, the touched items, diagnostics, runnable, requirements and rule "
            "descriptions. Requirements are [{id, met, paths}], as in ValidateSigmaRailStrategy: they never block "
            "an edit or a run, and their texts are in GetSigmaRailStrategyAuthoring. "
            "An empty requirements list means the strategy was not checked for them, never that it meets them all."
        ),
    )
    sigmarail_submit_backtest = GenericScalar(
        ir_id=graphene.String(required=True),
        start_date=graphene.String(required=True),
        end_date=graphene.String(required=True),
        idempotency_key=graphene.String(required=True),
        cost_assumptions=GenericScalar(required=True),
        out_of_sample_period=GenericScalar(),
        initial_cash=graphene.Float(),
        benchmark=graphene.String(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Submit an asynchronous historical backtest for a saved, tenant-owned strategy. "
            "Requires a stable idempotencyKey, explicit date bounds and explicit costAssumptions: either "
            "{commission_per_share, commission_minimum, slippage_bps} (all numbers >= 0; there are no "
            "defaults; unknown keys are rejected), or, for a version 3 strategy, {schema_version: 2, "
            "max_fill_quantity, slippage_bps, commission, fees}, four expressions evaluated per fill over "
            "fill.* (side, opens, order_type, session, ordered_quantity; then quantity, price, notional; "
            "then fill_price), row.* screener fields and literals (ADR 0046). Each must give a known "
            "number >= 0 and slippage at most 1000 bps, or the run fails. A capped fill's rest expires "
            "(order.last_status partial). Costs are reported as the run's effective cost model, with "
            "per-term totals. outOfSamplePeriod is recorded as experiment "
            "metadata only and does not create a second run. A version 3 strategy also requires initialCash "
            "and benchmark (ADR 0007: no defaults). Inspect the resulting run before conclusions."
        ),
    )
    sigmarail_cancel_backtest = GenericScalar(
        job_id=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Cancel a pending or running backtest owned by the active tenant. This stops that backtest job; "
            "it does not affect live deployments or broker orders."
        ),
    )
    sigmarail_request_deployment = GenericScalar(
        action=graphene.String(required=True),
        deployment_id=graphene.String(),
        ir_id=graphene.String(),
        approval_run_id=graphene.String(),
        starting_cash=graphene.String(),
        account_type=graphene.String(),
        cancel_pending_sale=graphene.Boolean(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Ask for a version 3 paper deployment to start, stop, or stop and liquidate (ADR 0100). action is "
            "start, stop or stop_and_liquidate. This records the request on the deployment; the paper runner "
            "starts or stops its LEAN container, and the deployment's runnerStatus says what it did. To start a "
            "new deployment pass irId, approvalRunId (a finished backtest of that strategy), startingCash (US "
            "dollars, a number above zero in digits, without commas) and accountType (cash or margin): the simulated "
            "account it trades (ADR 0150). Neither has a default; a start without one is refused (cash_missing, "
            "account_type_missing), and so is one that can't be used (cash_not_positive, "
            "account_type_not_supported). It needs no account at a broker. The deployment runs the approval run's "
            "stored document. "
            "To start or stop an existing one pass deploymentId; its starting cash and account type can't be "
            "changed, so stating others is refused (account_mismatch). A start passes the promotion gate on "
            "the approval run first; you must be allowed to run the strategy; any "
            "member may stop. At most 2 deployments hold a slot at once: one holds a slot from its start request "
            "until a stop request, or until the runner reports it ended; stopping one frees its slot, and starting "
            "an ended one takes a slot again. A deployment registered without its starting cash or account type "
            "takes both on its first start. stop sells nothing, and the cash, positions and open orders are saved. While "
            "it is stopped nothing fills, so its stops don't sell either; started again, it goes on from the saved "
            "account, and an open order whose time passed expires. stop_and_liquidate cancels the waiting orders and protective stops, sells every position at the next minute's price of a regular session, and then stops; runner_status says when it is done, and whether everything was sold. "
            "A start of a deployment with a pending stop_and_liquidate cancels that sale, "
            "so it is refused (sale_pending) unless cancelPendingSale is true; the result's cancelled_sale says "
            "whether it did. Paper only: no real money. A refusal returns ok false, a code, "
            "message (the plain sentence to show a person, as Studio does) and detail (the technical reason). "
            "A start's promotion_gate answer carries checks: once the run's own checks pass, for a paper start, one "
            "entry per approval area in the order validator, costs, each {area, title, passed, code, message, next, "
            "actor, recorded} (code, next and actor null when it passes; title, message and next are words to show, "
            "never to match). actor is who takes the next step: validator_review or you. recorded is {at, by} for "
            "the Validator review decision or owner override that stands on the version, or null. code is the "
            "first failing check's; checks is empty when a check on the run itself refused first (ADR 0103)."
        ),
    )
    sigmarail_record_risk_sign_off = GenericScalar(
        ir_id=graphene.String(required=True),
        content_hash=graphene.String(required=True),
        limits=GenericScalar(required=True),
        rationale=graphene.String(required=True),
        label=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Record Risk's sign-off on one strategy version (ADR 0036): irId and contentHash, a saved revision "
            "of the strategy with no diagnostics. limits are the approved limits as named numbers, such as "
            "{max_drawdown_pct: 20, max_position_weight: 0.1}; label is the declared agent or session. Sign "
            "off before running: a run counts as evidence only if a sign-off stood on its version when it was "
            "admitted, and a later sign-off never upgrades a run. Records only; it never promotes or trades."
        ),
    )
    sigmarail_withdraw_risk_sign_off = GenericScalar(
        sign_off_id=graphene.String(required=True),
        reason=graphene.String(required=True),
        label=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Withdraw a Risk sign-off with a reason (ADR 0036 rule 2): a new record naming it; nothing is "
            "edited. Runs admitted under it stay evidence. Paper trading doesn't need a sign-off, so a withdrawal "
            "neither blocks a paper start nor warns on a running paper deployment."
        ),
    )
    sigmarail_record_validator_decision = GenericScalar(
        ir_id=graphene.String(required=True),
        content_hash=graphene.String(required=True),
        decision=graphene.String(required=True),
        run_ids=graphene.List(graphene.NonNull(graphene.String), required=True),
        reasons=graphene.List(graphene.NonNull(graphene.String)),
        rationale=graphene.String(),
        label=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "Record a Validator review's decision on one strategy version (ADR 0037): accept or reject, the runs "
            "of that version the reviewer reproduced or examined (runIds), and, for a rejection, one or more "
            "reasons. A paper start needs a Validator review that accepted the version or, if any review rejected "
            "it, the workspace owner's override of each rejection; a later accept doesn't clear a rejection. "
            "Records only; it never promotes or trades."
        ),
    )
    sigmarail_override_validator_rejection = GenericScalar(
        rejection_id=graphene.String(required=True),
        reason=graphene.String(required=True),
        tenant_id=graphene.ID(required=True),
        description=(
            "The workspace's owner overrides one rejection from a Validator review, with a reason (ADR 0037 rule 4). "
            "A Studio action only: no MCP tool calls it."
        ),
    )
    sigmarail_record_experiment_decision = GenericScalar(
        job_id=graphene.String(required=True),
        decision=graphene.String(required=True),
        rationale=graphene.String(required=True),
        evidence=GenericScalar(),
        tenant_id=graphene.ID(required=True),
        description=(
            "Record a tenant-owned research verdict for a successfully completed backtest. "
            "Allowed decisions are retain, revise, discard, and defer. This records a review "
            "decision only; it does not change strategies, launch jobs, or place trades."
        ),
    )

    @staticmethod
    def resolve_sigmarail_save_screen(
        root, info, tenant_id, screen_name, spec, screen_description="", source_template_id=""
    ):
        tenant = _authorize_tenant(info, tenant_id)
        screen_spec = _json_object(spec, "spec")
        # The save checks the spec as a version 3 query and refuses it with the checker's diagnostics.
        result = _workspace_api_call(
            info,
            tenant,
            "POST",
            "/api/screens/saved",
            {
                "name": str(screen_name).strip(),
                "description": str(screen_description or "").strip(),
                "spec": screen_spec,
                "source_template_id": str(source_template_id or "").strip(),
            },
        )
        return result

    @staticmethod
    def resolve_sigmarail_save_strategy(
        root, info, tenant_id, ir_id, title, pipeline_document,
        notes=None, category=None, tags=None, expected_hash="",
    ):
        tenant = _authorize_tenant(info, tenant_id)
        from . import strategy_store

        try:
            result = strategy_store.save_document(
                tenant, info.context.user, ir_id, title, pipeline_document, expected_hash, "mcp",
                metadata={"notes": notes, "category": category, "tags": tags},
            )
        except strategy_store.StoreError as exc:
            return _store_failure(exc)
        return _store_success(result)

    @staticmethod
    def resolve_sigmarail_edit_strategy(root, info, tenant_id, ir_id, expected_hash, operations):
        tenant = _authorize_tenant(info, tenant_id)
        from . import strategy_store

        try:
            result = strategy_store.edit_document(tenant, info.context.user, ir_id, expected_hash, operations, "mcp")
        except strategy_store.StoreError as exc:
            return _store_failure(exc)
        return _store_success(result)

    @staticmethod
    def resolve_sigmarail_submit_backtest(
        root, info, tenant_id, ir_id, start_date, end_date, idempotency_key,
        cost_assumptions=None, out_of_sample_period=None, initial_cash=None, benchmark=None,
    ):
        tenant = _authorize_tenant(info, tenant_id)
        try:
            start = date.fromisoformat(str(start_date))
            end = date.fromisoformat(str(end_date))
        except (TypeError, ValueError) as exc:
            raise ValidationError("startDate and endDate must use YYYY-MM-DD.") from exc
        if end <= start:
            raise ValidationError("endDate must be after startDate.")
        key = str(idempotency_key or "").strip()
        if len(key) < 8 or len(key) > 200:
            raise ValidationError("idempotencyKey must contain 8 to 200 characters.")
        from sigmarail_spec.run_costs import RunCostsError, parse_run_costs

        try:
            cost_assumptions = parse_run_costs(cost_assumptions).to_dict()
        except RunCostsError as exc:
            raise ValidationError(f"costAssumptions: {exc}") from exc
        if out_of_sample_period is not None and not isinstance(out_of_sample_period, dict):
            raise ValidationError("outOfSamplePeriod must be a JSON object.")
        # Run settings travel as the jobs API's extra_env; the API validates them and,
        # for a version 3 strategy, requires both (ADR 0007).
        settings = {}
        if initial_cash is not None:
            settings["initial-cash"] = initial_cash
        if benchmark is not None:
            settings["benchmark"] = str(benchmark).strip().upper()

        from .models import WorkspaceBacktestReference
        from .views import _accessible_strategy
        from django.db.models import Q
        import hashlib
        import uuid

        strategy_id = str(ir_id or "").strip()
        strategy = _accessible_strategy(tenant, info.context.user, strategy_id)
        if strategy is None:
            return {"ok": False, "code": "STRATEGY_NOT_FOUND", "message": "Saved strategy not found in this tenant."}
        request_data = {
            "ir_id": strategy_id,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "strategy_content_hash": strategy.content_hash,
            "cost_assumptions": cost_assumptions or {},
            "out_of_sample_period": out_of_sample_period or {},
        }
        if settings:
            request_data["settings"] = settings
        request_hash = hashlib.sha256(
            json.dumps(request_data, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).hexdigest()
        job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"sigmarail:{tenant.pk}:{key}"))
        existing = WorkspaceBacktestReference.objects.filter(tenant=tenant).filter(
            Q(job_id=job_id) | Q(run_id=job_id)
        ).first()
        if existing is not None:
            config = existing.configuration if isinstance(existing.configuration, dict) else {}
            if config.get("request_hash") != request_hash:
                return {
                    "ok": False,
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "This idempotencyKey was already used for a different backtest request.",
                    "job_id": existing.job_id,
                }
            return {
                "ok": True,
                "replayed": True,
                "result": {
                    "job_id": existing.job_id,
                    "run_id": existing.run_id or existing.job_id,
                    "ir_id": existing.ir_id,
                    "status": existing.status,
                    "strategy_content_hash": existing.strategy_content_hash,
                    "request_hash": request_hash,
                    "configuration": config,
                },
            }
        result = _workspace_api_call(
            info,
            tenant,
            "POST",
            "/api/backtests/jobs",
            {
                "ir_id": strategy_id,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "idempotency_key": key,
                "request_hash": request_hash,
                "cost_assumptions": cost_assumptions or {},
                "out_of_sample_period": out_of_sample_period or {},
                **({"extra_env": settings} if settings else {}),
            },
            job_id=job_id,
        )
        if result.get("ok"):
            result["idempotency_key"] = key
            result["request_hash"] = request_hash
            result["strategy_content_hash"] = strategy.content_hash
        elif result.get("status") == 409:
            # A concurrent identical request may win the unique job_id insert.
            # Resolve that race to the same idempotent response contract.
            raced = WorkspaceBacktestReference.objects.filter(tenant=tenant, job_id=job_id).first()
            config = raced.configuration if raced and isinstance(raced.configuration, dict) else {}
            if raced and config.get("request_hash") == request_hash:
                return {
                    "ok": True,
                    "replayed": True,
                    "result": {
                        "job_id": raced.job_id,
                        "run_id": raced.run_id or raced.job_id,
                        "ir_id": raced.ir_id,
                        "status": raced.status,
                        "strategy_content_hash": raced.strategy_content_hash,
                        "request_hash": request_hash,
                        "configuration": config,
                    },
                }
        return result

    @staticmethod
    def resolve_sigmarail_cancel_backtest(root, info, tenant_id, job_id):
        tenant = _authorize_tenant(info, tenant_id)
        job_id = str(job_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,254}", job_id):
            raise ValidationError("jobId must be a valid backtest identifier.")

        from django.db import transaction
        from .models import WorkspaceBacktestReference

        with transaction.atomic():
            reference = WorkspaceBacktestReference.objects.select_for_update().filter(
                tenant=tenant, job_id=job_id
            ).first()
            if reference is None:
                return {"ok": False, "code": "BACKTEST_NOT_FOUND", "message": "Backtest job not found in this tenant."}
            if reference.status not in {"pending", "running"}:
                return {
                    "ok": False,
                    "code": "BACKTEST_NOT_ACTIVE",
                    "message": "Only pending or running backtests can be cancelled.",
                    "status": reference.status,
                }

            result = _workspace_api_call(
                info, tenant, "POST", f"/api/backtests/jobs/{job_id}/cancel", {}
            )
            if result.get("ok"):
                reference.status = "cancelled"
                reference.save(update_fields=["status", "updated_at"])
                result["job_id"] = job_id
                result["status"] = reference.status
            return result

    @staticmethod
    def resolve_sigmarail_request_deployment(root, info, tenant_id, action, deployment_id=None, ir_id=None,
                                             approval_run_id=None, starting_cash=None,
                                             account_type=None, cancel_pending_sale=False):
        tenant = _authorize_tenant(info, tenant_id)
        from . import promotion_gate
        from .deployments import request_deployment_action

        result = request_deployment_action(
            tenant, info.context.user, action=action, deployment_id=deployment_id, ir_id=ir_id,
            approval_run_id=approval_run_id, starting_cash=starting_cash, account_type=account_type,
            cancel_pending_sale=bool(cancel_pending_sale),
            client_factory=promotion_gate._clickhouse_client,
        )
        # The gate's run summary holds dates, which GraphQL can't write as they are.
        return json.loads(json.dumps(result, cls=DjangoJSONEncoder))

    @staticmethod
    def resolve_sigmarail_record_risk_sign_off(root, info, tenant_id, ir_id, content_hash, limits, rationale, label):
        tenant = _authorize_tenant(info, tenant_id)
        from . import evidence

        return evidence.record_sign_off(tenant, info.context.user, ir_id=ir_id, content_hash=content_hash,
                                        limits=limits, rationale=rationale, label=label)

    @staticmethod
    def resolve_sigmarail_withdraw_risk_sign_off(root, info, tenant_id, sign_off_id, reason, label):
        tenant = _authorize_tenant(info, tenant_id)
        from . import evidence

        return evidence.withdraw_sign_off(tenant, info.context.user, sign_off_id=sign_off_id, reason=reason,
                                          label=label)

    @staticmethod
    def resolve_sigmarail_record_validator_decision(root, info, tenant_id, ir_id, content_hash, decision, run_ids,
                                                    label, reasons=None, rationale=None):
        tenant = _authorize_tenant(info, tenant_id)
        from . import evidence

        return evidence.record_validator_decision(
            tenant, info.context.user, ir_id=ir_id, content_hash=content_hash, decision=decision,
            run_ids=run_ids, reasons=reasons, rationale=rationale or "", label=label)

    @staticmethod
    def resolve_sigmarail_override_validator_rejection(root, info, tenant_id, rejection_id, reason):
        tenant = _authorize_tenant(info, tenant_id)
        from . import evidence

        return evidence.override_rejection(tenant, info.context.user, rejection_id=rejection_id, reason=reason)

    @staticmethod
    def resolve_sigmarail_record_experiment_decision(
        root, info, tenant_id, job_id, decision, rationale, evidence=None,
    ):
        tenant = _authorize_tenant(info, tenant_id)
        allowed = {"retain", "revise", "discard", "defer"}
        normalized_decision = str(decision or "").strip().lower()
        if normalized_decision not in allowed:
            raise ValidationError(f"decision must be one of: {', '.join(sorted(allowed))}.")
        rationale = str(rationale or "").strip()
        if not rationale or len(rationale) > 5000:
            raise ValidationError("rationale must contain 1 to 5000 characters.")
        if evidence is not None and not isinstance(evidence, dict):
            raise ValidationError("evidence must be a JSON object.")
        evidence = evidence or {}
        if len(json.dumps(evidence, separators=(",", ":"), default=str)) > 64000:
            raise ValidationError("evidence must be 64 KB or smaller.")

        from django.db import transaction
        from django.db.models import Q
        from .models import WorkspaceBacktestReference

        with transaction.atomic():
            reference = WorkspaceBacktestReference.objects.select_for_update().filter(tenant=tenant).filter(
                Q(job_id=str(job_id).strip()) | Q(run_id=str(job_id).strip())
            ).first()
            if reference is None:
                return {"ok": False, "code": "BACKTEST_NOT_FOUND", "message": "Backtest job not found in this tenant."}
            if reference.status != "done":
                return {
                    "ok": False,
                    "code": "BACKTEST_NOT_COMPLETE",
                    "message": "A decision can be recorded after the backtest status is done.",
                    "status": reference.status,
                }
            configuration = reference.configuration if isinstance(reference.configuration, dict) else {}
            history = configuration.get("decision_history")
            if not isinstance(history, list):
                history = []
            event = {
                "decision": normalized_decision,
                "rationale": rationale,
                "evidence": evidence,
                "recorded_at": timezone.now().isoformat(),
                "recorded_by": str(getattr(info.context.user, "pk", "")) or None,
                "strategy_content_hash": reference.strategy_content_hash,
                "request_hash": configuration.get("request_hash"),
            }
            history.append(event)
            configuration["decision_history"] = history[-50:]
            configuration["research_decision"] = event
            reference.configuration = configuration
            reference.save(update_fields=["configuration", "updated_at"])
        return {"ok": True, "job_id": reference.job_id, "decision": event}
