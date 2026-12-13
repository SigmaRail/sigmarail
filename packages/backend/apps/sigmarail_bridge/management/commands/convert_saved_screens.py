"""Convert every stored screen to its version 3 query, once (ADR 0113 rule 5, #1142).

The Lead runs it after exporting the saved screens to the backup folder. Each workspace screen
saved in version 1 or 2 that ``screen_to_v3_query`` converts is rewritten as its query, and its
mask is registered (ADR 0051 rule 5). A query held as ``{"query": ...}`` with no parameters or
definitions is unwrapped. A screen that doesn't convert keeps its row unchanged; it is no longer
listed or opened, and is printed with its reason so it can be named on the build issue.

Shared screens of the retiring service are part of the migration: each non-system one that
converts is written as a shared screen of the workspace ``--tenant`` names, because the old rows
have none. Running it again changes nothing that is already converted.

    python manage.py convert_saved_screens --tenant <id>           # dry run: print, write nothing
    python manage.py convert_saved_screens --tenant <id> --apply   # write
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.sigmarail_bridge import stored_screens
from apps.sigmarail_bridge.models import WorkspaceScreen

HOLDS_PARAMETERS = "It holds parameters or definitions, which a screen can't."


def convert(spec: Any) -> tuple[str, Any]:
    """``("already", spec)``, ``("converted", query)`` or ``("unlisted", reason)`` for one stored spec."""
    if stored_screens.screen_query(spec) is not None:
        return "already", spec
    if isinstance(spec, dict) and "query" in spec:
        inner = spec.get("query")
        if stored_screens.screen_query(inner) is not None and not spec.get("defs") and not spec.get("params") \
                and set(spec) <= {"query", "defs", "params"}:
            return "converted", inner
        return "unlisted", HOLDS_PARAMETERS
    from sigmarail_spec.screen_to_v3 import screen_to_v3_query

    answer = screen_to_v3_query(spec)
    if answer.get("usable"):
        return "converted", answer["query"]
    return "unlisted", answer.get("reason") or answer.get("code")


class Command(BaseCommand):
    help = "Rewrite each stored version 1 or 2 screen as its version 3 query (ADR 0113 rule 5); dry run by default."

    def add_arguments(self, parser):
        parser.add_argument("--tenant", required=True,
                            help="The workspace (tenant id) the retiring service's shared screens move to.")
        parser.add_argument("--apply", action="store_true", help="Write the conversions; without it, write nothing.")

    def handle(self, *args, **options):
        from apps.multitenancy.models import Tenant

        apply = options["apply"]
        try:
            tenant = Tenant.objects.get(pk=options["tenant"])
        except (Tenant.DoesNotExist, ValueError) as exc:
            raise CommandError(f"No workspace with id {options['tenant']!r}.") from exc
        counts = {"converted": 0, "already": 0, "unlisted": 0}

        for screen in WorkspaceScreen.objects.order_by("tenant_id", "name", "id"):
            outcome, value = convert(screen.spec)
            counts[outcome] += 1
            if outcome == "converted":
                self.stdout.write(f"converted  {screen.id}  {screen.name}")
                if apply:
                    previous = screen.spec
                    screen.spec = value
                    screen.save(update_fields=["spec", "updated_at"])
                    stored_screens.screen_saved(screen.id, screen.spec, previous)
            elif outcome == "unlisted":
                self.stdout.write(f"unlisted   {screen.id}  {screen.name}: {value}")

        self._shared(tenant, apply, counts)
        verb = "Converted" if apply else "Dry run: would convert"
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {counts['converted']}; already version 3: {counts['already']}; "
            f"unlisted: {counts['unlisted']}."))

    def _shared(self, tenant, apply: bool, counts: dict[str, int]) -> None:
        from apps.sigmarail_bridge.in_process_api import InProcessDispatchError
        from apps.sigmarail_bridge.views import _legacy_shared_screens

        try:
            records = [r for r in _legacy_shared_screens(None) if not r.get("is_system")]
        except (InProcessDispatchError, ValueError, OSError) as exc:
            raise CommandError(f"The retiring service's shared screens could not be read: {exc}") from exc
        for record in records:
            name = record["name"]
            if WorkspaceScreen.objects.filter(tenant=tenant, is_shared=True, owner_user=None, name=name).exists():
                continue  # moved on an earlier run; counted with the workspace's screens
            outcome, value = convert(record["spec"])
            counts[outcome] += 1
            if outcome == "unlisted":
                self.stdout.write(f"unlisted   {record['id']}  {name} (shared): {value}")
                continue
            self.stdout.write(f"converted  {record['id']}  {name} (shared)")
            if apply:
                screen = WorkspaceScreen.objects.create(
                    tenant=tenant, created_by=None, owner_user=None, is_shared=True, name=name,
                    description=str(record.get("description") or "").strip(), spec=value,
                    source_template_id=str(record.get("source_template_id") or "").strip(),
                )
                stored_screens.screen_saved(screen.id, screen.spec)
