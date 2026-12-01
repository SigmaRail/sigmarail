import pytest
import factory
from django.db.models import signals
from django.test import override_settings

from apps.users.management.commands.init_customers_plans import Command

pytestmark = pytest.mark.django_db


class TestInitCustomerCommand:
    # NOTE: TenantFactory triggers UserFactory which generates default tenant for user. Mocks are called twice.
    @factory.django.mute_signals(signals.post_save)
    @override_settings(STRIPE_CHECKS_ENABLED=True, STRIPE_ENABLED=True)
    def test_command_run_for_users_without_customer(self, tenant_factory, mocker):
        mock = mocker.patch("apps.finances.services.subscriptions.initialize_tenant")
        tenant = tenant_factory.create()

        Command().handle()

        # The command gives no order, so look for this test's tenant among the calls.
        mock.assert_any_call(tenant=tenant)
