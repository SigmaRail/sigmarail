"""Models and migrations stay in step.

Production applied migration 0011 (authored_hash, compiled_hash; NOT NULL) from a
branch whose model change never reached main, so every new strategy insert failed
from 2026-11-28 until the model carried the fields again.
"""

from io import StringIO

import pytest
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def test_sigmarail_bridge_models_need_no_new_migration():
    out = StringIO()
    try:
        call_command("makemigrations", "sigmarail_bridge", "--check", "--dry-run", stdout=out)
    except SystemExit as exc:  # --check exits non-zero when a migration is missing
        pytest.fail(f"models and migrations differ:\n{out.getvalue()}") if exc.code else None
