"""Completion of expression text at the caret, read with the text form's own tokens (ADR 0107 rule 6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sigmarail_spec.lang.complete import Completion, Suggestion, UnknownSiteError, complete_text, word_at

SPEC = Path(__file__).resolve().parents[2]
DOC = json.loads((SPEC / "examples/v3/trend-template-breakout.json").read_text())
WHERE = "universe.query.where"


def texts(text: str, caret: int | None = None, site: str = WHERE) -> list[str]:
    return [s.text for s in complete_text(text, len(text) if caret is None else caret, site, DOC).suggestions]


def test_the_word_is_the_name_under_the_caret_with_its_prefix():
    assert word_at("px.rs_rating >= par", 19) == ((16, 19), None, "par")
    assert word_at("px.rs_r", 7) == ((0, 7), "px", "rs_r")
    # The word runs on past the caret to the end of the name.
    assert word_at("px.rs_rating >= 80", 5) == ((0, 12), "px", "rs")
    # Just after a dot: everything in the prefix, nothing typed yet.
    assert word_at("param.", 6) == ((0, 6), "param", "")


@pytest.mark.parametrize(
    ("text", "caret"),
    [
        ('px.sector == "Tech', 18),  # inside a quoted value
        ('px.sector == "a\\q', 17),  # a badly escaped quoted value is still one
        ("x >= 1.5", 8),  # a number
        ("x >= ", 5),  # nothing typed
        ("px.close > 1", 10),  # an operator
        ("(px.close).", 11),  # a dot after a bracket names no prefix
    ],
)
def test_no_word_where_the_caret_is_not_on_a_name(text, caret):
    assert word_at(text, caret) is None
    assert complete_text(text, caret, WHERE, DOC) == Completion(None, [])


def test_a_character_the_grammar_cant_read_does_not_stop_completion_later():
    assert word_at("px.close > 1 & adv2", 19) == ((15, 19), None, "adv2")


def test_a_table_prefix_offers_row_fields_spelled_with_their_own_table():
    answer = complete_text("px.rs_rating_1", 14, WHERE, DOC)
    assert answer.word == (0, 14)
    assert answer.suggestions == [
        Suggestion("px.rs_rating_12m", "row", "rs_rating_12m",
                   "Relative strength rating, 12 months (percentile 0-100)",
                   answer.suggestions[0].meaning),
        Suggestion("px.rs_rating_1m", "row", "rs_rating_1m",
                   "Relative strength rating, 1 month (percentile 0-100)",
                   answer.suggestions[1].meaning),
    ]
    assert all(s.meaning for s in answer.suggestions)


def test_a_bare_word_is_spelled_with_its_prefix():
    assert texts("adv20") == ["px.adv20_dollar"]


def test_param_and_def_offer_the_documents_own_in_its_order():
    assert texts("param.") == ["param.risk_pct", "param.stop_atr", "param.max_names"]
    assert texts("def.") == ["def.stop_distance"]
    assert texts("param.st") == ["param.stop_atr"]


def test_names_starting_with_the_word_come_before_names_holding_it():
    # close, closeadj and closeunadj start with "clo"; atr_14_pct's title holds "close".
    assert texts("clo")[:4] == ["px.close", "px.closeadj", "px.closeunadj", "px.atr_14_pct"]


def test_a_whole_keyword_is_not_completed():
    assert complete_text("px.is_etf == true", 17, WHERE, DOC) == Completion((13, 17), [])
    assert texts("px.close > 1 and") == []


def test_a_namespace_the_site_cant_read_is_never_offered():
    # pos is a Risk rule's namespace, not the Universe query's.
    assert texts("pos.en") == []
    assert texts("pos.entry_p", site="risk.rules[0].when") == [
        "pos.entry_price", "pos.first_entry_price", "pos.last_entry_price"]
    # A prefix that is neither a source table nor a namespace offers nothing.
    assert texts("pz.clo") == []


def test_at_most_eight_suggestions():
    assert len(texts("px.")) == 8


def test_an_unknown_site_is_refused():
    with pytest.raises(UnknownSiteError, match="unknown expression site"):
        complete_text("px.c", 4, "universe.nowhere", DOC)
