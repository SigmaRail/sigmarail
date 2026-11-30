"""Create the end-to-end test user and their default tenant (deploy/compose.e2e.yml only).

Run through `manage.py shell` against a freshly migrated, throwaway database.
"""

import os

from django.contrib.auth import get_user_model

from apps.multitenancy.models import Tenant

email = os.environ["SIGMARAIL_E2E_EMAIL"]
password = os.environ["SIGMARAIL_E2E_PASSWORD"]
User = get_user_model()
user = User.objects.filter(email=email).first() or User.objects.create_user(email, password)
user.is_confirmed = True
user.save(update_fields=["is_confirmed"])
tenant, _ = Tenant.objects.get_or_create_user_default_tenant(user)
print(f"e2e user ready: {user.email} (tenant {tenant.pk})")
