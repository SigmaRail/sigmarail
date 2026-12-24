from django.contrib import admin

from .models import ConnectedApp, MCPUserIdentity


@admin.register(MCPUserIdentity)
class MCPUserIdentityAdmin(admin.ModelAdmin):
    list_display = ("user", "issuer", "subject", "email", "last_seen_at")
    search_fields = ("user__email", "issuer", "subject", "email")
    readonly_fields = ("linked_at", "last_seen_at")


@admin.register(ConnectedApp)
class ConnectedAppAdmin(admin.ModelAdmin):
    list_display = ("user", "label", "client_id", "last_used_at", "disconnected_at")
    search_fields = ("user__email", "name", "client_id")
    readonly_fields = ("created_at", "last_used_at")
