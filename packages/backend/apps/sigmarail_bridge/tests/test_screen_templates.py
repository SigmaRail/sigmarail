from unittest.mock import patch

import pytest
from rest_framework.test import APIClient


pytestmark = pytest.mark.django_db

# What the bridge lists today, not a specification. SigmaRail's template catalog has
# metadata for 12 more screener ids, but they have no body: the catalog reads their JSON
# from examples/universe_query_v1/templates, which is not in this repository, and skips
# an id whose body does not load. If those screens come back, this list grows.
_CATALOG_PRESET_IDS = frozenset(
    {
        "canslim",
        "capex_disciplined",
        "capex_mrt_art_disagree",
        "capex_reinvesting",
        "high_rs",
        "insider_cluster_buy",
        "insider_net_buy",
        "insider_selling",
        "inst_accumulating",
        "inst_accumulating_strong",
        "julian_komar",
        "leaders",
        "minervini_tt",
        "setup_quality_leaders",
        "vcp_tight",
        "vcp_triad_coiling",
    }
)
# Older ids the UI still uses for the Minervini and CANSLIM presets.
_ALIAS_IDS = frozenset({"minervini_trend_template", "canslim_template"})
PACKAGED_SCREEN_IDS = _CATALOG_PRESET_IDS | _ALIAS_IDS
# Listed with their status; the UI hides them unless "Show deprecated" is on.
DEPRECATED_SCREEN_IDS = frozenset({"capex_mrt_art_disagree", "insider_selling", "vcp_tight"})


def test_packaged_screen_templates_list_and_detail_require_membership(user, tenant, tenant_membership_factory):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)

    with (
        patch("apps.sigmarail_bridge.screen_templates._workspace_for_request", return_value=(tenant, None)),
        patch("apps.sigmarail_bridge.views.dispatch_api_request") as legacy_request,
    ):
        response = client.get("/api/screens/templates")

        assert response.status_code == 200
        templates = response.json()["templates"]
        ids = {template["id"] for template in templates}
        assert len(templates) == len(ids)
        assert ids == PACKAGED_SCREEN_IDS
        statuses = {template["id"]: template["status"] for template in templates}
        assert {template_id for template_id, value in statuses.items() if value == "deprecated"} == (
            DEPRECATED_SCREEN_IDS
        )
        assert {statuses[template_id] for template_id in ids - DEPRECATED_SCREEN_IDS} == {"active"}

        detail = client.get("/api/screens/templates/minervini_trend_template")
        assert detail.status_code == 200
        document = detail.json()
        assert document["screen_ir"] == "universe_query_v1"
        assert document["spec"]["version"] == 1
        assert document["spec"]["from"] == "daily_screener"

        missing = client.get("/api/screens/templates/not_a_template")
        assert missing.status_code == 404
        legacy_request.assert_not_called()


def test_packaged_screen_templates_reject_unauthenticated_requests():
    response = APIClient().get("/api/screens/templates")

    assert response.status_code in (401, 403)
