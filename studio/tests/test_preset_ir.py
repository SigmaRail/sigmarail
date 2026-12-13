"""Studio's version 1 preset reader has no template left to read (ADR 0113 rule 4, #1142).

Every built-in screen is a version 3 query now, served by the backend's catalog; this reader
reads only version 1 and 2 bodies, so it refuses each preset. Stage 4 (#1144) deletes it.
"""

from __future__ import annotations

import pytest
from django.test import Client

from screens.adapter import ALL_SCREEN_PRESETS, list_screen_presets, preset_to_universe_spec


@pytest.mark.parametrize("preset_id", ALL_SCREEN_PRESETS)
def test_each_preset_target_is_a_version_3_query_the_reader_refuses(preset_id: str) -> None:
    with pytest.raises(ValueError, match="missing universe_query_v1 spec"):
        preset_to_universe_spec(preset_id)


@pytest.mark.django_db
def test_the_preset_endpoints_serve_no_version_1_preset() -> None:
    assert list_screen_presets() == []
    assert Client().get("/api/screens/presets").json() == []
    response = Client().get("/api/screens/presets/leaders/universe")
    assert response.status_code == 400
    assert response.json() == {"detail": "template 'minervini_trend_template' missing universe_query_v1 spec"}
