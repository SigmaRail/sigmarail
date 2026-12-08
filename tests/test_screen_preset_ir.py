"""Screen templates built in ``screen_preset_ir`` (#534)."""

from sigmarail.features.screen_preset_ir import list_preset_ir_ids, preset_to_universe_query_v1


def test_high_rs_ranks_by_rs_rating_only():
    # Unedited, it opens as a version 3 Universe query: every field it filters and sorts on is one.
    spec = preset_to_universe_query_v1("high_rs")
    assert spec["order_by"] == [{"field": "rs_rating", "direction": "desc"}]


def test_no_template_gets_an_overall_score_tie_break():
    for preset in list_preset_ir_ids():
        order = [item["field"] for item in preset_to_universe_query_v1(preset)["order_by"]]
        # Only a template that ranks by overall_score names it, and then first.
        assert "overall_score" not in order[1:], preset
