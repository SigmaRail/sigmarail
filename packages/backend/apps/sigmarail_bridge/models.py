import uuid

from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError

from common.models import TenantDependentModelMixin, TimestampedMixin

from .fields import DocumentJSONField


class WorkspaceOwnedModelMixin(TenantDependentModelMixin):
    """Require an explicit tenant for persisted workspace-owned records."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.tenant_id is None:
            raise ValidationError({"tenant": "A tenant must be selected before saving this workspace record."})
        return super().save(*args, **kwargs)


class WorkspaceScreen(WorkspaceOwnedModelMixin, TimestampedMixin):
    """A user-owned universe screen, authorized within its application workspace."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    # A version 3 query (ADR 0113 rule 1), stored as json so its fields keep their column order.
    spec = DocumentJSONField()
    source_template_id = models.CharField(max_length=160, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_screens",
    )
    owner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_sigmarail_screens",
    )
    is_shared = models.BooleanField(default=False)

    class Meta:
        ordering = ["name", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "owner_user", "name"],
                name="sigmarail_screen_unique_name_per_owner",
            ),
        ]

    def __str__(self):
        return self.name


class WorkspaceStrategyReference(TenantDependentModelMixin, TimestampedMixin):
    """Canonical AppTension record for one saved strategy version.

    ``ir_id`` remains the stable wire identifier consumed by the editor and
    LEAN adapters. The authored and compiled documents live here; ClickHouse
    is not the source of truth for strategy configuration.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ir_id = models.CharField(max_length=255, unique=True)
    title = models.CharField(max_length=255, blank=True, default="")
    spec = DocumentJSONField(null=True, blank=True)
    pipeline_document = models.JSONField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    category = models.CharField(max_length=80, blank=True, default="")
    tags = models.JSONField(default=list, blank=True)
    spec_schema_version = models.PositiveSmallIntegerField(null=True, blank=True)
    content_hash = models.CharField(max_length=64, blank=True, default="")
    # Applied in production from migration 0011 (2026-11-28). The columns are NOT NULL,
    # so the model must set them on every insert.
    authored_hash = models.CharField(max_length=64, blank=True, default="")
    compiled_hash = models.CharField(max_length=64, blank=True, default="")
    compiler_version = models.CharField(max_length=80, blank=True, default="")
    parent_ir_id = models.CharField(max_length=255, blank=True, default="")
    parent_content_hash = models.CharField(max_length=64, blank=True, default="")
    mutation_type = models.CharField(max_length=32, blank=True, default="init")
    changelog_notes = models.TextField(blank=True, default="")
    is_template = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_strategies",
    )
    owner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_sigmarail_strategies",
    )
    is_shared = models.BooleanField(default=False)
    synced = models.BooleanField(default=False)

    class Meta:
        ordering = ["ir_id"]

    def save(self, *args, **kwargs):
        if self.tenant_id is None and not self.is_template:
            raise ValidationError({"tenant": "A tenant is required for non-template strategy versions."})
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.ir_id


class StrategyRevision(models.Model):
    """One saved state of a strategy document: who saved it, how and when (ADR 0026 rule 6)."""

    SOURCES = (("studio", "Studio"), ("mcp", "SigmaRail MCP"), ("api", "API"), ("import", "Import"))

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    strategy = models.ForeignKey(
        WorkspaceStrategyReference, on_delete=models.CASCADE, related_name="revisions",
    )
    tenant = models.ForeignKey(
        "multitenancy.Tenant", on_delete=models.CASCADE, null=True, blank=True,
        related_name="sigmarail_strategy_revisions",
    )
    content_hash = models.CharField(max_length=64)
    title = models.CharField(max_length=255, blank=True, default="")
    document = DocumentJSONField()
    source = models.CharField(max_length=16, choices=SOURCES)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sigmarail_strategy_revisions",
    )
    operations = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["strategy", "created_at"], name="sigmarail_revision_by_time")]

    def __str__(self):
        return f"{self.strategy_id}@{self.content_hash[:12]}"


class WorkspaceStrategyFrameworkTemplate(WorkspaceOwnedModelMixin, TimestampedMixin):
    """A private, tenant-scoped framework template saved by one user."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="")
    category = models.CharField(max_length=64, default="Custom")
    framework = models.JSONField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_framework_templates",
    )
    owner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="owned_sigmarail_framework_templates",
    )

    class Meta:
        ordering = ["-updated_at", "name"]
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower("name"),
                models.F("tenant"),
                models.F("owner_user"),
                name="sigmarail_template_unique_name_per_owner",
            ),
        ]

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "is_system": False,
            "framework": self.framework,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __str__(self):
        return self.name


class AppendOnlyModel(models.Model):
    """A record that is written once: never edited, never deleted (ADR 0036 rule 2, 0037 rule 1).

    These guards stop the models' own save and delete; Postgres refuses every UPDATE and DELETE
    on the tables too (migration 0016), and the workspace and user a record names can't be
    deleted while it does (PROTECT), so a bulk query or a cascade can't change one either (#935)."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("This record is append-only; record a new one instead.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("This record is append-only and is never deleted.")


class RiskSignOff(AppendOnlyModel):
    """Risk's sign-off on one strategy version, or the withdrawal of one (ADR 0036 rules 1-2).

    A version is a strategy's ``ir_id`` and content hash. A withdrawal is a new row that names the
    sign-off it withdraws (``withdraws``) with its reason in ``rationale`` and no limits.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("multitenancy.Tenant", on_delete=models.PROTECT,
                               related_name="sigmarail_risk_sign_offs")
    ir_id = models.CharField(max_length=255)
    content_hash = models.CharField(max_length=64)
    #: The role the caller declares (rule 6): always ``risk``.
    role = models.CharField(max_length=16, default="risk")
    #: The declared agent or session label (rule 6).
    label = models.CharField(max_length=200)
    #: The limits approved, as named values, such as ``{"max_drawdown_pct": 20}``.
    limits = models.JSONField(default=dict, blank=True)
    rationale = models.TextField()
    withdraws = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="withdrawal")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                             related_name="sigmarail_risk_sign_offs")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "ir_id", "content_hash"], name="sigmarail_signoff_version")]

    def __str__(self):
        return f"{'withdrawal' if self.withdraws_id else 'sign-off'} {self.ir_id}@{self.content_hash[:12]}"


class ValidatorDecision(AppendOnlyModel):
    """The Validator's ``accept`` or ``reject`` on one strategy version (ADR 0037 rules 1-2).

    A rejection stands until an owner override names it; a later accept doesn't clear it (#936).
    Paper needs an accept or that override. A rejection lists one or more reasons.
    """

    DECISIONS = ("accept", "reject")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("multitenancy.Tenant", on_delete=models.PROTECT,
                               related_name="sigmarail_validator_decisions")
    ir_id = models.CharField(max_length=255)
    content_hash = models.CharField(max_length=64)
    #: The runs the Validator reproduced or examined.
    run_ids = models.JSONField(default=list)
    decision = models.CharField(max_length=8)
    reasons = models.JSONField(default=list, blank=True)
    rationale = models.TextField(blank=True, default="")
    role = models.CharField(max_length=16, default="validator")
    label = models.CharField(max_length=200)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                             related_name="sigmarail_validator_decisions")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "ir_id", "content_hash"], name="sigmarail_decision_version")]

    def __str__(self):
        return f"{self.decision} {self.ir_id}@{self.content_hash[:12]}"


class ValidatorOverride(AppendOnlyModel):
    """The owner's override of one Validator rejection, with a reason (ADR 0037 rule 4)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey("multitenancy.Tenant", on_delete=models.PROTECT,
                               related_name="sigmarail_validator_overrides")
    rejection = models.ForeignKey(ValidatorDecision, on_delete=models.PROTECT, related_name="overrides")
    reason = models.TextField()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                             related_name="sigmarail_validator_overrides")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"override of {self.rejection_id}"


class WorkspaceBacktestReference(WorkspaceOwnedModelMixin, TimestampedMixin):
    """Canonical PostgreSQL control record for a backtest job/run.

    ClickHouse result datasets remain keyed by ``run_id``; job ownership,
    pinned strategy content and workflow state are authoritative here.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job_id = models.CharField(max_length=255, unique=True)
    run_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    ir_id = models.CharField(max_length=255)
    strategy_content_hash = models.CharField(max_length=64, blank=True, default="")
    strategy_snapshot = DocumentJSONField(null=True, blank=True)
    configuration = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=24, default="pending")
    progress = models.JSONField(default=dict, blank=True)
    result_summary = models.JSONField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_backtests",
    )
    #: ADR 0036 rule 3: ``evidence`` with the Risk sign-off that stood on this version when the
    #: run was admitted, or ``exploratory``. Fixed at admission; never changed afterwards.
    evidence_status = models.CharField(max_length=16, default="exploratory")
    sign_off = models.ForeignKey(RiskSignOff, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="evidence_runs")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.job_id


class WorkspaceOptimizerReference(WorkspaceOwnedModelMixin, TimestampedMixin):
    """Canonical PostgreSQL control record for an optimizer session."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session_id = models.CharField(max_length=255, unique=True)
    base_ir_id = models.CharField(max_length=255)
    base_strategy_content_hash = models.CharField(max_length=64, blank=True, default="")
    strategy_snapshot = DocumentJSONField(null=True, blank=True)
    configuration = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=24, default="pending")
    result_summary = models.JSONField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_optimizer_sessions",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.session_id


class WorkspaceDeploymentReference(WorkspaceOwnedModelMixin, TimestampedMixin):
    """Canonical PostgreSQL control record for a paper/live deployment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deployment_id = models.CharField(max_length=255, unique=True)
    ir_id = models.CharField(max_length=255)
    strategy_content_hash = models.CharField(max_length=64, blank=True, default="")
    strategy_snapshot = DocumentJSONField(null=True, blank=True)
    approval_run_id = models.CharField(max_length=255, blank=True, default="")
    configuration = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=24, default="pending")
    stopped_at = models.DateTimeField(null=True, blank=True)
    # ADR 0100 rule 1: the backend records what is asked; the paper-runner service acts on it
    # and writes what it sees. Blank requested_action: nothing asked since registration.
    requested_action = models.CharField(max_length=24, blank=True, default="")
    requested_at = models.DateTimeField(null=True, blank=True)
    runner_status = models.CharField(max_length=24, blank=True, default="")
    container_name = models.CharField(max_length=128, blank=True, default="")
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_deployments",
    )

    class Meta:
        ordering = ["-created_at"]

    #: The actions a start/stop request may record (ADR 0100 rule 1).
    ACTIONS = ("start", "stop", "stop_and_liquidate")

    def __str__(self):
        return self.deployment_id


class PaperSessionClose(models.Model):
    """One session's close of a paper deployment: a copy of the line its engine wrote to
    ``sessions/closes.jsonl`` (ADR 0161). The file is the source. This table holds nothing the file
    doesn't, so it can be emptied and filled again, and a session's first row stands."""

    deployment = models.ForeignKey(WorkspaceDeploymentReference, on_delete=models.CASCADE, related_name="closes")
    session = models.DateField()
    #: The engine's line as written, ``session`` included.
    line = DocumentJSONField()

    class Meta:
        ordering = ["session"]
        constraints = [
            models.UniqueConstraint(fields=["deployment", "session"], name="one_paper_close_per_session"),
        ]

    def __str__(self):
        return f"{self.deployment} {self.session}"


class WorkspaceBrokerAccountReference(WorkspaceOwnedModelMixin, TimestampedMixin):
    """Workspace-owned, non-secret broker profile configuration."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    profile_id = models.CharField(max_length=255, unique=True)
    provider = models.CharField(max_length=32, blank=True, default="")
    data_provider = models.CharField(max_length=32, blank=True, default="")
    environment = models.CharField(max_length=16, default="paper")
    display_name = models.CharField(max_length=80, blank=True, default="")
    account_identifier = models.CharField(max_length=128, blank=True, default="")
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_sigmarail_broker_accounts",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.display_name or self.profile_id
