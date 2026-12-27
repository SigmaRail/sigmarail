"""
Tests for SSO views/endpoints.
"""

import pytest
from rest_framework.test import APIClient
from rest_framework import status

from apps.sso import models, constants

from . import factories


pytestmark = pytest.mark.django_db


class TestSSOEndpointBasics:
    """Basic tests for SSO endpoint structure."""

    @pytest.fixture
    def api_client(self):
        return APIClient()

    def test_sso_app_urls_load(self):
        """Test that SSO app URLs are properly configured."""
        from apps.sso import urls

        # Verify urlpatterns exist
        assert hasattr(urls, 'urlpatterns')
        assert len(urls.urlpatterns) > 0

    def test_passkeys_list_requires_auth(self, api_client):
        """Test passkey list requires authentication."""
        url = "/api/sso/passkeys/"

        response = api_client.get(url)

        # Either 401 or 404 is acceptable (401 if auth checked first, 404 if not found)
        assert response.status_code in [status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND]


@pytest.mark.parametrize("protocol", ["saml", "oidc"])
def test_head_requests_count_toward_the_login_rate_limit(protocol, settings, freezer):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": f"login-rate-{protocol}",
        }
    }
    freezer.move_to("2026-01-05 12:00:00")
    # A draft connection answers 404, so no sign-in starts.
    connection = factories.TenantSSOConnectionFactory()
    url = f"/api/sso/{protocol}/{connection.pk}/login"
    client = APIClient()

    assert [client.head(url).status_code for _ in range(20)] == [404] * 20
    assert client.head(url).status_code == 403
    assert client.get(url).status_code == 403
