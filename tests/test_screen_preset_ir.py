"""Screen templates built in ``screen_preset_ir`` (#534): only those that don't convert are left (#1142)."""

from sigmarail.features.screen_preset_ir import list_preset_ir_ids, preset_to_universe_query_v1


def test_only_the_presets_that_do_not_convert_keep_a_version_1_body():
    # Each converted one is a version 3 built-in screen; its version 1 body is deleted (ADR 0113 rule 4).
    assert list_preset_ir_ids() == [
        "canslim", "capex_disciplined", "capex_mrt_art_disagree", "capex_reinvesting", "insider_cluster_buy",
        "vcp_tight",
    ]


def test_no_template_gets_an_overall_score_tie_break():
    for preset in list_preset_ir_ids():
        order = [item["field"] for item in preset_to_universe_query_v1(preset)["order_by"]]
        # Only a template that ranks by overall_score names it, and then first.
        assert "overall_score" not in order[1:], preset
