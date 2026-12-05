"""Register every existing stored-screen mask (ADR 0051 rule 5, #339).

Registers each saved version 3 screen, the current revision of each version 3 strategy, and every
revision a version 3 run was admitted with. Registering a reference that is already registered
changes nothing, so the command can run again at any time, for example after a registration the
backend logged as failed. The next nightly refresh (or ``python -m sigmarail.screen_store refresh``)
backfills every newly registered mask.

    python manage.py register_stored_screens --dry-run   # count and hash, write nothing
    python manage.py register_stored_screens             # write screen_registry rows
"""

from __future__ import annotations

from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from apps.sigmarail_bridge import stored_screens
from apps.sigmarail_bridge.models import WorkspaceBacktestReference, WorkspaceScreen, WorkspaceStrategyReference
from apps.sigmarail_bridge.strategy_store import content_hash, current_hash, is_v3_document, is_v3_reference


def references():
    """Every (query parts, ref, run) to register, and a count of what was skipped and why."""
    found, skipped = [], Counter()
    for screen in WorkspaceScreen.objects.order_by("id").iterator():
        parts = stored_screens.screen_query(screen.spec)
        if parts is None:
            skipped["screen: not a version 3 query"] += 1
            continue
        found.append((parts, stored_screens.screen_ref(screen.id), False))
    for strategy in WorkspaceStrategyReference.objects.order_by("ir_id").iterator():
        if not is_v3_reference(strategy):
            skipped["strategy: not version 3"] += 1
            continue
        query = stored_screens.document_query(strategy.spec)
        if query is None:
            skipped["strategy: no Universe query"] += 1
            continue
        found.append(((query[0], None, query[1]),
                      stored_screens.revision_ref(strategy.ir_id, current_hash(strategy)), False))
    for run in WorkspaceBacktestReference.objects.order_by("job_id").iterator():
        if not is_v3_document(run.strategy_snapshot):
            skipped["run: not version 3"] += 1
            continue
        query = stored_screens.document_query(run.strategy_snapshot)
        if query is None:
            skipped["run: no Universe query"] += 1
            continue
        revision = run.strategy_content_hash or content_hash(run.strategy_snapshot)
        found.append(((query[0], None, query[1]), stored_screens.revision_ref(run.ir_id, revision), True))
    return found, skipped


class Command(BaseCommand):
    help = "Register every saved v3 screen, current v3 strategy revision and v3 run revision (ADR 0051 rule 5)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List what would be registered; write nothing.")

    def handle(self, *args, **options):
        found, skipped = references()
        hashes = Counter()
        for parts, ref, run in found:
            h = stored_screens.screen_hash_of(*parts)
            hashes[h] += 1
            self.stdout.write(f"{h[:12]}  {'run  ' if run else 'saved'}  {ref}")
        for reason, n in sorted(skipped.items()):
            self.stdout.write(f"skipped {n}: {reason}")
        summary = f"{len(found)} reference(s) over {len(hashes)} mask(s)"
        if options["dry_run"]:
            self.stdout.write(f"Dry run: would register {summary}.")
            return
        from sigmarail.screen_store import ScreenStore

        from apps.sigmarail_bridge.core_data import _clickhouse_client

        try:
            client = _clickhouse_client()
        except RuntimeError as exc:
            raise CommandError(str(exc)) from exc
        try:
            store = ScreenStore(client)
            for (query, defs, params), ref, run in found:
                store.register(query, ref=ref, run=run, defs=defs, params=params)
        finally:
            client.close()
        self.stdout.write(self.style.SUCCESS(f"Registered {summary}. The next refresh backfills new masks."))
