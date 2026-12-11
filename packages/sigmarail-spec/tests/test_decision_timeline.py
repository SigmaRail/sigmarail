"""One decision session's timeline restates accepted records and names every difference (ADR 0101)."""

from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path

import pytest

from sigmarail_spec.decision_timeline import (
    DIFFERENCE_KINDS,
    SALE_OUTCOMES,
    SLOT_ORDER,
    STEP_IDS,
    decision_timeline,
    decision_timelines,
)
from sigmarail_spec.document import DECIDE_VALUES, RUNTIME_ORDERS

ROOT = Path(__file__).resolve().parents[1]
ADR_DIR = ROOT.parents[1] / "docs" / "adr"
TIMELINES = {decide: decision_timeline(decide) for decide in DECIDE_VALUES}


def _entries(timeline):
    for step in timeline["steps"]:
        yield step["id"], step
        for row in step.get("orders", []):
            yield f"{step['id']}.{row['order']}", row


def _cites(timeline):
    for _, holder in _entries(timeline):
        for stage in ("backtest", "paper"):
            yield from holder[stage]["cites"]
    for step in timeline["steps"]:
        yield from step.get("measurement", {}).get("cites", [])
    for difference in timeline["differences"]:
        yield from difference["cites"]


def test_shipped_document_matches_the_module():
    shipped = json.loads(files("sigmarail_spec").joinpath("data/strategy/decision-timeline.json")
                         .read_text(encoding="utf-8"))
    assert shipped == decision_timelines(), "run tools/build.py"


def test_every_decide_value_has_a_timeline_and_no_other():
    assert set(TIMELINES) == set(DECIDE_VALUES) == {"before_open", "at_close"}
    with pytest.raises(ValueError, match="ADR 0101"):
        decision_timeline("intraday")


@pytest.mark.parametrize("decide", sorted(DECIDE_VALUES))
def test_steps_are_one_session_in_order_with_three_stages(decide):
    timeline = TIMELINES[decide]
    assert [step["id"] for step in timeline["steps"]] == list(STEP_IDS)
    assert timeline["stages"] == ["backtest", "paper", "live"]
    decision = next(step for step in timeline["steps"] if step["id"] == "decision")
    assert decision["slots"] == list(SLOT_ORDER) == ["Universe", "Alpha", "Portfolio", "Risk", "Execution"]
    for name, holder in _entries(timeline):
        for stage in ("backtest", "paper"):
            entry = holder[stage]
            assert entry["text"].strip(), f"{decide} {name} {stage}: no text"
            assert entry["cites"], f"{decide} {name} {stage}: cites no record"


@pytest.mark.parametrize("decide", sorted(DECIDE_VALUES))
def test_live_is_not_available_with_no_times_or_fills(decide):
    for name, holder in _entries(TIMELINES[decide]):
        assert holder["live"] == {"available": False, "text": "not available yet"}, f"{decide} {name}"


@pytest.mark.parametrize("decide", sorted(DECIDE_VALUES))
def test_every_order_type_the_runtime_places_has_a_fill_row(decide):
    fills = next(step for step in TIMELINES[decide]["steps"] if step["id"] == "fills")
    assert {row["order"] for row in fills["orders"]} == {f"{t}:{s}" for t, s in RUNTIME_ORDERS[decide]}


@pytest.mark.parametrize("decide", sorted(DECIDE_VALUES))
def test_every_difference_cites_a_record_and_is_named_by_a_paper_entry(decide):
    timeline = TIMELINES[decide]
    ids = [d["id"] for d in timeline["differences"]]
    assert len(ids) == len(set(ids))
    named = {d for _, holder in _entries(timeline) for d in holder["paper"].get("differences", [])}
    assert named == set(ids), f"named but not listed: {named - set(ids)}; listed but not named: {set(ids) - named}"
    steps = {step["id"] for step in timeline["steps"]}
    for difference in timeline["differences"]:
        assert difference["cites"], difference["id"]
        assert difference["kind"] in DIFFERENCE_KINDS, difference["id"]
        assert difference["step"] in steps, difference["id"]
        assert difference["text"].strip(), difference["id"]
    for _, holder in _entries(timeline):
        assert "differences" not in holder["backtest"]


def test_the_differences_are_rule_3s_list():
    kinds = {decide: {d["kind"] for d in t["differences"]} for decide, t in TIMELINES.items()}
    assert kinds["at_close"] == set(DIFFERENCE_KINDS)
    assert kinds["before_open"] == {"inputs", "skipped_sessions", "sales_and_stops"}
    for decide, timeline in TIMELINES.items():
        others = next(d for d in timeline["differences"] if d["id"] == "others_through_d")
        assert others["kind"] == "inputs" and {"record": "0099", "rule": "1"} in others["cites"], decide
    early = next(d for d in TIMELINES["at_close"]["differences"] if d["id"] == "early_close_skipped")
    assert early["kind"] == "skipped_sessions" and early["cites"] == [{"record": "0098", "rule": "2"}]
    for timeline in TIMELINES.values():
        sale = next(d for d in timeline["differences"] if d["kind"] == "sales_and_stops")
        assert sale["outcomes"] == list(SALE_OUTCOMES) and sale["reconcile"] is True


def test_the_stand_in_carries_the_816_measurement_labelled_as_one():
    data = {decide: next(s for s in t["steps"] if s["id"] == "data") for decide, t in TIMELINES.items()}
    assert "measurement" not in data["before_open"]
    measurement = data["at_close"]["measurement"]
    assert measurement["label"] == "measurement" and measurement["source"] == "#816"
    assert (measurement["median_gap_to_close_bp"], measurement["p90_gap_to_close_bp"],
            measurement["breakout_rule_disagreement_pct"]) == (24, 76, 15.8)
    assert {"record": "0098", "rule": "2"} in measurement["cites"]


@pytest.mark.parametrize("decide", sorted(DECIDE_VALUES))
def test_records_lists_every_cited_record(decide):
    timeline = TIMELINES[decide]
    cited = ({c["record"] for c in _cites(timeline)} | {c["record"] for c in timeline["paper"]["cites"]}
             | {c["record"] for c in timeline["definitions"]["cites"]})
    assert set(timeline["records"]) == cited | {"0101"}


def test_paper_availability_says_at_close_is_not_runnable_yet():
    assert TIMELINES["before_open"]["paper"]["available"] is True
    at_close = TIMELINES["at_close"]["paper"]
    assert at_close["available"] is False
    assert {"record": "0096", "rule": "7"} in at_close["cites"] and {"record": "0098", "rule": "8"} in at_close["cites"]


def test_every_cited_record_exists_and_is_accepted():
    if not ADR_DIR.is_dir():
        pytest.skip("design records are not in this checkout")
    for record in sorted({r for t in TIMELINES.values() for r in t["records"]}):
        found = list(ADR_DIR.glob(f"{record}-*.md"))
        assert len(found) == 1, f"ADR {record}: {len(found)} files"
        status = next(line for line in found[0].read_text().splitlines() if "**Status:**" in line)
        assert status.split("**Status:**", 1)[1].strip().startswith("Accepted"), f"ADR {record}: {status}"


def test_d_is_defined_for_both_timings():
    for timeline in TIMELINES.values():
        definitions = timeline["definitions"]
        assert definitions["session"].startswith("D is the trading day the decision is made on.")
        assert set(definitions["timings"]) == set(DECIDE_VALUES)


def test_the_teaching_differences_have_a_plain_first_sentence_before_the_detail():
    """#946: a plain summary leads; the record's text stays as the detail."""
    wanted = {"others_through_d", "capture_missing", "sale_waits_for_stop_change", "stand_in_prices",
              "close_fills_simulated"}
    seen = set()
    for timeline in TIMELINES.values():
        for difference in timeline["differences"]:
            if "summary" in difference:
                seen.add(difference["id"])
                assert difference["summary"].strip() and difference["summary"] != difference["text"]
                assert "_" not in difference["summary"], f"{difference['id']}: engine word in the summary"
    assert seen == wanted


def _texts(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            if key not in {"id", "step", "kind", "outcomes", "differences", "cites", "order", "decide", "stages"}:
                yield from _texts(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _texts(item, f"{path}[{index}]")
    elif isinstance(value, str):
        yield path, value


@pytest.mark.parametrize("decide", sorted(DECIDE_VALUES))
def test_the_words_a_person_reads_hold_no_raw_identifiers(decide):
    """#946: the text says identifiers in words; codes stay in their own keys (outcomes, ids)."""
    raw = re.compile(r"\b[a-z]+_[a-z_]+\b|\bcls\b|\bcapture\b|\bproducer\b|\breconcile\b")
    timeline = TIMELINES[decide]
    for path, text in _texts({k: v for k, v in timeline.items() if k != "differences"}):
        assert not raw.search(text), f"{decide}{path}: {raw.findall(text)}"
    for difference in timeline["differences"]:
        for key in ("text", "summary"):
            text = difference.get(key, "")
            assert not raw.search(text), f"{decide} {difference['id']}.{key}: {raw.findall(text)}"


def test_every_sale_outcome_is_said_in_words():
    for timeline in TIMELINES.values():
        sale = next(d for d in timeline["differences"] if d["id"] == "sale_waits_for_stop_change")
        assert list(sale["outcome_words"]) == sale["outcomes"]
        assert all(words.strip() for words in sale["outcome_words"].values())
