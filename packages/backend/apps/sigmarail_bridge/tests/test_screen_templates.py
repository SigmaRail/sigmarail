import json
from pathlib import Path
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient


pytestmark = pytest.mark.django_db

# The built-in screens whose version 1 or 2 body converted, each served as its version 3 query
# (ADR 0113 rule 4, #1142). The golden file holds the converter's answer for each old body.
GOLDEN = json.loads(
    (Path(__file__).resolve().parents[5] / "tests" / "fixtures" / "builtin_screens_v3.json").read_text(encoding="utf-8")
)
ACTIVE_SCREEN_IDS = frozenset(
    {
        "canslim_template",
        "high_rs",
        "insider_net_buy",
        "inst_accumulating",
        "inst_accumulating_strong",
        "julian_komar",
        "julian_komar_best_winners",
        "leaders",
        "minervini_trend_template",
        "minervini_tt",
        "pocket_pivot_high_rs",
        "setup_quality_leaders",
        "vcp_triad_coiling",
        "weinstein_stage_2_breakout",
    }
)
# Listed with their status; the UI hides them unless "Show deprecated" is on.
DEPRECATED_SCREEN_IDS = frozenset(
    {
        "breakout_quality_setups",
        "bull_flag_breakouts",
        "composite_alpha_breakout",
        "high_trend_intensity_volume",
        "insider_selling",
        "kullamagi_breakout_momentum",
        "minervini_high_tight_flag",
        "minervini_momentum_leaders",
        "minervini_trend_template_1m",
        "minervini_trend_template_5m",
        "minervini_vcp_breakout",
        "near_52w_high_breakout",
        "swing_pullback_sma20",
        "unusual_volume_breakouts",
        "volatility_squeeze_breakout",
    }
)
PACKAGED_SCREEN_IDS = ACTIVE_SCREEN_IDS | DEPRECATED_SCREEN_IDS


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
        assert len(ids) == 29
        assert ids == PACKAGED_SCREEN_IDS
        assert ids == {tid for tid, answer in GOLDEN.items() if answer["usable"]}
        statuses = {template["id"]: template["status"] for template in templates}
        assert {template_id for template_id, value in statuses.items() if value == "deprecated"} == (
            DEPRECATED_SCREEN_IDS
        )
        assert {statuses[template_id] for template_id in ids - DEPRECATED_SCREEN_IDS} == {"active"}

        detail = client.get("/api/screens/templates/minervini_trend_template")
        assert detail.status_code == 200
        document = detail.json()
        assert document == {"id": "minervini_trend_template", "spec": GOLDEN["minervini_trend_template"]["query"]}
        assert list(document["spec"]["fields"]) == list(GOLDEN["minervini_trend_template"]["query"]["fields"])

        retired = client.get("/api/screens/templates/vcp_tight")
        assert retired.status_code == 404

        missing = client.get("/api/screens/templates/not_a_template")
        assert missing.status_code == 404
        legacy_request.assert_not_called()


def test_packaged_screen_templates_reject_unauthenticated_requests():
    response = APIClient().get("/api/screens/templates")

    assert response.status_code in (401, 403)
