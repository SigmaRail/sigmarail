"""What a connected app may do with a person's account (ADR 0146).

An app is any MCP client signed in as a person. Its requests reach GraphQL with a token that
names its ``ConnectedApp`` row; ``ConnectedAppMiddleware`` checks each field against that row.
A request without the claim is the person's own session and is not limited here.

Every query and mutation root field is in one permission, always allowed (``BASIC``) or closed
to apps. ``test_app_access.py`` fails when the schema has a field, or a type an app can reach,
that is not placed here. Anything unplaced is refused at runtime.
"""

from __future__ import annotations

from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied

from apps.sigmarail_bridge.paper_record import PAPER_RUN_PREFIX

APP_CLAIM = "connected_app"
BASIC = "basic"
UNIDENTIFIED_APP = "Unidentified app"


@dataclass(frozen=True)
class AppPermission:
    code: str
    kind: str
    title: str
    description: str
    on_at_first: bool = True


PERMISSIONS = (
    AppPermission(
        "market.read", "read", "Look up market data",
        "Read stocks, prices, market conditions and the data catalog, and run screens and queries.",
    ),
    AppPermission(
        "strategies.read", "read", "See strategies and backtests",
        "Read your organizations' strategies, backtest results and recorded decisions.",
    ),
    AppPermission(
        "deployments.read", "read", "See paper trading",
        "Read paper deployments and their results.",
    ),
    AppPermission(
        "organization.read", "read", "See organization settings",
        "Read members, roles, the activity log and the current plan.",
        on_at_first=False,
    ),
    AppPermission(
        "strategies.write", "write", "Save strategies and screens",
        "Create strategies and screens, and change saved ones. An app sees the rules of a strategy it saves.",
    ),
    AppPermission(
        "backtests.run", "write", "Run backtests",
        "Start and cancel backtests.",
    ),
    AppPermission(
        "decisions.record", "write", "Record decisions",
        "Record research decisions, Risk sign-offs and Validator reviews, and withdraw a Risk sign-off. "
        "An app can record the Validator review that paper trading needs, and accept a version in it.",
    ),
    AppPermission(
        "deployments.stop", "write", "Stop paper trading",
        "Ask a paper deployment to stop. Nothing is sold, and its cash, positions and open orders are saved. "
        "While it is stopped nothing fills, so its stops don't sell either.",
    ),
)
PERMISSION_BY_CODE = {permission.code: permission for permission in PERMISSIONS}


def first_permissions() -> list[str]:
    """What a newly connected app may do until the person changes it."""
    return [permission.code for permission in PERMISSIONS if permission.on_at_first]


def _place(**groups: str) -> dict[str, str]:
    codes = {permission.code.replace(".", "_"): permission.code for permission in PERMISSIONS} | {BASIC: BASIC}
    return {field: codes[group] for group, fields in groups.items() for field in fields.split()}


QUERY_FIELDS = _place(
    basic="""
        allTenants tenant currentUser currentUserPermissions currentUserOrganizationRoles sigmarailReadiness
    """,
    market_read="""
        sigmarailStockSummary sigmarailStockSnapshot
        sigmarailCoreDatasets sigmarailCoreDataset sigmarailCoreQuerySchema sigmarailCoreQuery
        sigmarailCatalogTables sigmarailCatalogColumns sigmarailCatalogJoinPaths sigmarailCatalogEntity
        sigmarailScreenSchema sigmarailScreenCompile sigmarailScreenPreview sigmarailScreenSectorRange
        sigmarailScreenPresets sigmarailScreenPresetPreview sigmarailScreenProbe sigmarailScreenToV3Query
        sigmarailQueryPreview sigmarailQueryConditionCounts
        sigmarailUniverseFacts sigmarailUniverseAfterRules
        sigmarailTemplates sigmarailTemplate sigmarailGlossary
        sigmarailMarketRegime sigmarailMarketRotation sigmarailRegimeAllocation sigmarailRegimeComparePeriods
        sigmarailRegimeEntryGate sigmarailRegimeTransitionWeight sigmarailRegimeRankCandidates
    """,
    strategies_read="""
        sigmarailStrategySavedSpecs sigmarailStrategySavedSpec sigmarailStrategyEvidence
        sigmarailStrategyAuthoring sigmarailStrategyExamples sigmarailStrategyMethods sigmarailStrategyFactors
        sigmarailStrategyValidate sigmarailStrategyTryEdit sigmarailStrategyDiff
        sigmarailExpressionParse sigmarailExpressionComplete sigmarailExpressionPrint
        sigmarailBacktestJobs sigmarailBacktestJob sigmarailBacktestRuns sigmarailBacktestReport
        sigmarailBacktestOrderEvents sigmarailBacktestCompare runFacts
    """,
    deployments_read="""
        sigmarailLiveDeployments sigmarailLiveDeployment sigmarailLivePerformance
    """,
    organization_read="""
        allPermissions allOrganizationRoles organizationRole allActionLogs activeSubscription
    """,
)

CLOSED_QUERY_FIELDS = frozenset("""
    myConnectedApps
    node
    sigmarailStrategyLint sigmarailStrategyValidatePipeline sigmarailStrategyCompilePipeline
    sigmarailStrategyDecompilePipeline sigmarailStrategyCompilePortfolio sigmarailStrategyDecompilePortfolio
    sigmarailStrategyCompilePreset sigmarailStrategyComposeDocument sigmarailStrategyPipelineSchema
    sigmarailStrategyPortfolioSchema sigmarailStrategyPresets sigmarailStrategySetupRecipes
    sigmarailStrategyPositionFields
    sigmarailAccounts
    backupConfig backupRecords availableBackupModules availableBackupModels restoreRecords backupEligibleRecipients
    availableLocales defaultLocale translationSyncStatus localeProgress
    ssoConnections ssoConnection scimTokens ssoAuditLogs ssoDiscover
    tenantPasskeys myPasskeys mySessions myDevices
    allSubscriptionPlans allPaymentMethods allCharges charge paymentIntent
    hasUnreadNotifications unreadNotificationsCount allNotifications
    crudDemoItem allCrudDemoItems allContentfulDemoItemFavorites allDocumentDemoItems
""".split())

MUTATION_FIELDS = _place(
    strategies_write="sigmarailSaveScreen sigmarailSaveStrategy sigmarailEditStrategy",
    backtests_run="sigmarailSubmitBacktest sigmarailCancelBacktest",
    decisions_record="""
        sigmarailRecordRiskSignOff sigmarailWithdrawRiskSignOff
        sigmarailRecordValidatorDecision sigmarailRecordExperimentDecision
    """,
    deployments_stop="sigmarailRequestDeployment",
)

CLOSED_MUTATION_FIELDS = frozenset("""
    updateConnectedApp
    sigmarailOverrideValidatorRejection
    updateBackupConfig deleteBackup triggerBackup downloadBackupDecrypted restoreBackup
    publishTranslations syncTranslationKeys rollbackTranslations
    createSsoConnection updateSsoConnection deleteSsoConnection activateSsoConnection deactivateSsoConnection
    testSsoConnection createScimToken revokeScimToken
    deleteTenantPasskey renamePasskey deletePasskey
    revokeSession revokeAllSessions trustDevice untrustDevice blockDevice
    createTenant updateTenant deleteTenant updateTenantActionLogging exportActionLogs
    createTenantInvitation resendTenantInvitation acceptTenantInvitation declineTenantInvitation
    updateTenantMembership deleteTenantMembership
    createOrganizationRole updateOrganizationRole deleteOrganizationRole assignRolesToMember removeRoleFromMember
    sendAiMessage generateSaasIdeas
    changeActiveSubscription cancelActiveSubscription updateDefaultPaymentMethod deletePaymentMethod
    createPaymentIntent updatePaymentIntent createSetupIntent
    changePassword updateCurrentUser generateOtp verifyOtp disableOtp validateOtp
    tokenAuth signUp confirm passwordReset passwordResetConfirm
    updateNotification markReadAllNotifications
    createCrudDemoItem updateCrudDemoItem deleteCrudDemoItem createDocumentDemoItem deleteDocumentDemoItem
    createFavoriteContentfulDemoItem deleteFavoriteContentfulDemoItem
""".split())


def _page(*types: str) -> dict[str, dict[str, str]]:
    """Paging wrappers hold no data of their own; the fields inside each node are still checked."""
    return {
        name: fields
        for type_name in types
        for name, fields in (
            (f"{type_name}Connection", _place(basic="pageInfo edges")),
            (f"{type_name}Edge", _place(basic="node cursor")),
        )
    }


# Account data nests under itself (a person's organizations, an organization's members), so a
# root check alone would let a basic field reach the rest. These types are checked field by field.
TYPE_FIELDS: dict[str, dict[str, str]] = {
    "PageInfo": _place(basic="hasNextPage hasPreviousPage startCursor endCursor"),
    **_page("Tenant", "Permission", "OrganizationRole", "ActionLog"),
    "ActionLogConnection": _place(basic="pageInfo edges totalCount"),
    "TenantType": _place(
        basic="id name slug type billingEmail membership",
        organization_read="actionLoggingEnabled userMemberships",
    ),
    "TenantMembershipType": _place(
        basic="id role organizationRoles",
        organization_read="""
            inviteeEmailAddress invitationAccepted userId firstName lastName userEmail avatar effectivePermissions
        """,
    ),
    "OrganizationRoleType": _place(
        basic="id name description systemRoleType isOwnerRole permissions",
        organization_read="createdAt updatedAt color isSystemRole memberCount",
    ),
    "PermissionType": _place(
        basic="code name description category",
        organization_read="id isSystem sortOrder categoryLabel categoryDescription",
    ),
    "CurrentUserType": _place(
        basic="id email firstName lastName language avatar otpEnabled otpVerified roles tenants",
    ),
    "ActionLogType": _place(
        organization_read="""
            id createdAt actionType entityType entityId entityName actorType actorEmail changes metadata
        """,
    ),
    "SubscriptionScheduleType": _place(
        organization_read="id status phases canActivateTrial canceledAt subscription",
    ),
    "SubscriptionSchedulePhaseType": _place(organization_read="startDate endDate trialEnd item"),
    "SubscriptionSchedulePhaseItemType": _place(organization_read="price quantity"),
    "StripePriceType": _place(organization_read="id nickname unitAmount currency recurring product"),
    "StripeProductType": _place(organization_read="id name description"),
    "StripeSubscriptionType": _place(
        organization_read="id status currentPeriodStart currentPeriodEnd startDate trialStart trialEnd",
    ),
}

# Market data types hold nothing about an account; their root field's permission covers them.
OPEN_TYPE_PREFIXES = ("SigmaRailStock",)

# What a successful write leaves in the activity log: the action and the kind of thing changed.
WRITE_LOG = {
    "sigmarailSaveScreen": ("CREATE", "screen"),
    "sigmarailSaveStrategy": ("UPDATE", "strategy"),
    "sigmarailEditStrategy": ("UPDATE", "strategy"),
    "sigmarailSubmitBacktest": ("CREATE", "backtest"),
    "sigmarailCancelBacktest": ("DEACTIVATE", "backtest"),
    "sigmarailRecordRiskSignOff": ("CREATE", "risk_sign_off"),
    "sigmarailWithdrawRiskSignOff": ("REVOKE", "risk_sign_off"),
    "sigmarailRecordValidatorDecision": ("CREATE", "validator_decision"),
    "sigmarailRecordExperimentDecision": ("CREATE", "research_decision"),
    "sigmarailRequestDeployment": ("DEACTIVATE", "paper_deployment"),
}

CLOSED_MESSAGE = (
    "SigmaRail refused this request because it asks for something no connected app may do. "
    "If SigmaRail Studio offers it, you can do it there yourself."
)
UNKNOWN_APP_MESSAGE = (
    "SigmaRail refused this request because it no longer has a record of this app. "
    "Sign in to SigmaRail from the app again."
)


def disconnected_message(name: str) -> str:
    return (
        f"SigmaRail refused this request because {name} is disconnected. "
        "You can allow it again in SigmaRail, in your profile under Connected apps."
    )


def switched_off_message(name: str, code: str) -> str:
    return (
        f"{name} isn't allowed to do this: {PERMISSION_BY_CODE[code].title} is off. "
        "You can turn it on in SigmaRail, in your profile under Connected apps."
    )


def required_permission(parent_type: str, field: str, args: dict, *, query_type: str, mutation_type: str) -> str | None:
    """The permission a field needs, ``BASIC``, or None when it is closed to apps."""
    if field.startswith("__") or parent_type.startswith("__"):
        return BASIC
    if parent_type == query_type:
        if field == "runFacts" and str(args.get("run")).strip().startswith(PAPER_RUN_PREFIX):
            return "deployments.read"  # the same field reads a paper deployment's sessions
        return QUERY_FIELDS.get(field)
    if parent_type == mutation_type:
        if field == "sigmarailRequestDeployment" and args.get("action") != "stop":
            return None
        return MUTATION_FIELDS.get(field)
    if parent_type.startswith(OPEN_TYPE_PREFIXES):
        return BASIC
    return TYPE_FIELDS.get(parent_type, {}).get(field)


_UNREAD = object()


class ConnectedAppMiddleware:
    """Refuse any field the person has not allowed this app, and log what the app changes."""

    def resolve(self, next, root, info, **args):
        app = self._app(info.context)
        if app is None:
            return next(root, info, **args)

        schema = info.schema
        needed = required_permission(
            info.parent_type.name,
            info.field_name,
            args,
            query_type=schema.query_type.name,
            mutation_type=schema.mutation_type.name if schema.mutation_type else "",
        )
        if needed is None:
            raise PermissionDenied(CLOSED_MESSAGE)
        if needed != BASIC and needed not in app.permissions:
            raise PermissionDenied(switched_off_message(app.label, needed))

        result = next(root, info, **args)
        if info.parent_type is schema.mutation_type:
            self._log_write(app, info, args, result)
            if info.field_name == "sigmarailRequestDeployment" and "deployments.read" not in app.permissions:
                result = _without_deployment_details(result)
        return result

    @staticmethod
    def _app(context):
        """The app this request comes from, or None for the person's own session."""
        app = getattr(context, "_connected_app", _UNREAD)
        if app is _UNREAD:
            app = None
            token = getattr(context, "auth", None)
            claim = token.get(APP_CLAIM) if hasattr(token, "get") else None
            if claim is not None:
                from .models import ConnectedApp

                app = ConnectedApp.objects.filter(pk=claim, user_id=context.user.pk).first()
                if app is None:
                    # The token says it is an app's, and no app of this person matches it.
                    raise PermissionDenied(UNKNOWN_APP_MESSAGE)
                context.is_ai_agent_request = True
            context._connected_app = app
        if app is not None and app.disconnected_at is not None:
            raise PermissionDenied(disconnected_message(app.label))
        return app

    @staticmethod
    def _log_write(app, info, args, result):
        from apps.sigmarail_bridge.graphql import tenant_key
        from common.action_logging.service import log_action

        if info.field_name not in WRITE_LOG or not isinstance(result, dict) or not result.get("ok"):
            return
        if result.get("replayed") or result.get("written") is False:
            return  # Nothing changed: the same request was sent twice.
        action, entity = WRITE_LOG[info.field_name]
        if result.get("created"):
            action = "CREATE"
        entity_id, entity_name = _written_entity(args, result)
        log_action(
            tenant_id=tenant_key(args["tenant_id"]),
            action_type=action,
            entity_type=entity,
            entity_id=entity_id,
            entity_name=entity_name,
            actor_user=info.context.user,
            actor_type="AI_AGENT",
            metadata={"app": app.label},
            force_log=True,
        )


def _without_deployment_details(result):
    """A stop's answer for an app that may not see paper trading: that it was asked, and nothing else."""
    if not isinstance(result, dict) or not isinstance(result.get("deployment"), dict):
        return result
    kept = {key: result["deployment"].get(key) for key in ("deployment_id", "requested_action")}
    return {**result, "deployment": kept}


def _written_entity(args: dict, result: dict) -> tuple[str, str]:
    """The ID and name of what a write changed. The new record's own ID comes before its strategy's."""
    inner = [value for value in result.values() if isinstance(value, dict)]
    places = [args, result, *inner]
    for key in ("job_id", "deployment_id", "sign_off_id", "decision_id", "ir_id", "irId", "screen_id", "id"):
        for place in places:
            if place.get(key):
                return str(place[key])[:100], str(args.get("title") or args.get("screen_name") or "")[:255]
    return "", str(args.get("title") or args.get("screen_name") or "")[:255]
