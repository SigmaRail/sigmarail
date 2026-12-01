"""Create the end-to-end test user, their default tenant and a legacy strategy.

Run through `manage.py shell` against a freshly migrated, throwaway database
(deploy/compose.e2e.yml only). The legacy strategy is a synthetic schema 2 record for
scenario 5 of the strategy-editing design (section 7.4): the API no longer saves schema 2
documents (ADR 0025), so it can only be created here.
"""

import os

from django.contrib.auth import get_user_model

from apps.multitenancy.models import Tenant
from apps.sigmarail_bridge.models import WorkspaceStrategyReference

email = os.environ["SIGMARAIL_E2E_EMAIL"]
password = os.environ["SIGMARAIL_E2E_PASSWORD"]
User = get_user_model()
user = User.objects.filter(email=email).first() or User.objects.create_user(email, password)
user.is_confirmed = True
user.save(update_fields=["is_confirmed"])
tenant, _ = Tenant.objects.get_or_create_user_default_tenant(user)
print(f"e2e user ready: {user.email} (tenant {tenant.pk})")

WorkspaceStrategyReference.objects.update_or_create(
    ir_id="e2e-legacy-pipeline",
    defaults={
        "tenant": tenant,
        "owner_user": user,
        "title": "E2E legacy pipeline",
        "spec": {"Kind": "VeraLabV1", "Framework": {"Alpha": {"Type": "VeraCompositeAlphaModel"}}},
        "spec_schema_version": 2,
        "pipeline_document": {"stages": [], "alpha": {"type": "VeraCompositeAlphaModel", "parameters": {}}},
    },
)
print("legacy strategy ready: e2e-legacy-pipeline")
