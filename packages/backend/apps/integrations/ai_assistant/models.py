from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from .app_access import UNIDENTIFIED_APP, first_permissions


class MCPUserIdentity(models.Model):
    """A verified remote OAuth identity linked to an existing AppTension user."""

    issuer = models.URLField(max_length=512)
    subject = models.CharField(max_length=512)
    email = models.EmailField(max_length=255)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mcp_identities",
    )
    linked_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("issuer", "subject"), name="unique_mcp_issuer_subject"),
        ]
        verbose_name = "MCP user identity"
        verbose_name_plural = "MCP user identities"

    def __str__(self):
        return f"{self.issuer} / {self.subject} → {self.user_id}"


class ConnectedApp(models.Model):
    """An app that uses SigmaRail as this person, and what the person lets it do (ADR 0146)."""

    LAST_USED_EVERY = timedelta(minutes=1)

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="connected_apps",
    )
    # Empty when the sign-in service named no client; those calls share one row per person.
    client_id = models.CharField(max_length=255, blank=True)
    # What the app calls itself. A label only: nothing is decided from it.
    name = models.CharField(max_length=100, blank=True)
    permissions = models.JSONField(default=first_permissions)
    disconnected_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "client_id"), name="unique_connected_app_per_user"),
        ]
        ordering = ("-last_used_at",)

    def __str__(self):
        return f"{self.label} → {self.user_id}"

    @property
    def label(self) -> str:
        return self.name or UNIDENTIFIED_APP

    @classmethod
    def seen(cls, user, client_id: str, name: str = "") -> "ConnectedApp":
        """The row for this person and app, created on its first request."""
        app, _created = cls.objects.get_or_create(user=user, client_id=client_id)
        changes = {}
        # Unidentified apps share a row, so no one app's name may stand for all of them.
        if client_id and name and name != app.name:
            changes["name"] = name
        if timezone.now() - app.last_used_at >= cls.LAST_USED_EVERY:
            changes["last_used_at"] = timezone.now()
        if changes:
            # An update of these columns only: a permission changed meanwhile must stand.
            cls.objects.filter(pk=app.pk).update(**changes)
            for field, value in changes.items():
                setattr(app, field, value)
        return app
