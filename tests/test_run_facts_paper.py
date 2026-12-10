"""runFacts for a paper deployment, from its monitor folder's session files (ADR 0099 rule 6, #883).

The files are built as ``_write_paper_session`` writes them: one compact, key-sorted JSON
document per decision and one index line, with the document's sha256, per file.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

import pytest

from sigmarail.features import run_facts
from sigmarail.features.run_facts import get_paper_run_facts, get_run_facts
from sigmarail_lab.v3.limits import RUN_FACTS_PAGE

RUN = "paper:00000000-0000-0000-0000-000000000883"
DAYS = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(270)]
SKIPPED = 2  # the session a missing capture file skipped
SKIP_REASON = f"no capture file for {DAYS[SKIPPED - 1]}"
PACKAGE = {"package": "sha256:p", "strategy": "sha256:s"}


def _rule(rule_id, status, read=None):
    rule = {"id": rule_id, "status": status, "unknown": [], "skipped": None, "effects": []}
    if read is not None:
        rule["read"] = read
    return rule


def _slot_record(day: str, data_through: str) -> dict:
    return {
        "session": day,
        "data_through": data_through,
        "regime": {"score": 3, "on": True, "market_row": True},
        "universe": [{"symbol": s, "rules": [_rule("u1", "matched" if s != "CCC" else "false")],
                      "stopped_by": None, "included": s != "CCC"} for s in ("AAA", "BBB", "CCC")],
        "alpha": [{"symbol": s, "rules": [_rule("a1", "matched" if s == "AAA" else "false",
                                                read={"pos.held": s == "AAA"})], "stopped_by": None}
                  for s in ("AAA", "BBB")],
        "portfolio": [{"symbol": "AAA", "rules": [_rule("p1", "matched")], "stopped_by": None}],
        "allocation": {"limits": {"max_positions": 5},
                       "decisions": [{"symbol": "AAA", "status": "kept", "weight": 0.5, "reason": "held"},
                                     {"symbol": "BBB", "status": "skipped", "weight": 0.0, "reason": "room"}],
                       "targets": {"AAA": 0.5, "BBB": 0.0}},
        "no_price": {"holdings": ["BBB"], "candidates": []},
        "risk": [{"symbol": "AAA", "rules": [_rule("r1", "matched") | {"pass": 1}], "stopped_by": None}],
        "execution": [{"symbol": "AAA", "rules": [_rule("x1", "matched")], "stopped_by": "x1", "quantity": 10}],
        "orders": [{"symbol": "AAA", "quantity": 10, "order_type": "moo"}],
        "unsized": [{"symbol": "BBB", "reason": "no price"}],
        "side_changed": [],
        "stops": [{"symbol": "AAA", "stop": 9.5, "rule": "r1"}, {"symbol": "BBB", "stop": None, "rule": None}],
        "state": {"cash": 50.0, "equity": 100.0, "peak_equity": 110.0, "drawdown": 0.0909, "paused_until": None},
    }


def _document(i: int, day: str) -> dict:
    data_through = DAYS[i - 1] if i else "2025-12-31"
    decision = {"session": day, "data_through": data_through}
    if i == SKIPPED:
        decision.update({"skipped": True, "reason": SKIP_REASON})
        return {"kind": "sigmarail.v3.paper_session", "version": 1, "run_package": PACKAGE, "decision": decision,
                "slot_record": None, "orders": [], "universe_classification": None}
    decision.update({"skipped": False, "cash": 50.0, "equity": 100.0, "positions": {"AAA": 5}, "open_orders": [],
                     "intents": [{"symbol": "AAA", "quantity": 10}], "order_ids": [i + 1],
                     "capture_sha256": "sha256:c"})
    return {
        "kind": "sigmarail.v3.paper_session", "version": 1, "run_package": PACKAGE, "decision": decision,
        "slot_record": _slot_record(day, data_through),
        "orders": [{"order_id": i + 1, "symbol": "AAA", "quantity": 10, "submitted_for": day, "status": "pending",
                    "fill_price": None, "events": []}],
        "universe_classification": {"rows": 3, "not_pit": 1},
    }


def _encode(document: dict) -> bytes:
    return json.dumps(document, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8")


def _line(line: dict) -> str:
    return json.dumps(line, separators=(",", ":"), sort_keys=True) + "\n"


def _monitor(tmp_path, days=DAYS, documents=None):
    """A monitor folder as the engine copies it: ``sessions/<day>.json`` and ``sessions/index.json``."""
    folder = tmp_path / "monitor"
    sessions = folder / "sessions"
    sessions.mkdir(parents=True)
    index = []
    for i, day in enumerate(days):
        document = (documents or {}).get(day) or _document(i, day)
        raw = _encode(document)
        (sessions / f"{day}.json").write_bytes(raw)
        skipped = bool(document["decision"].get("skipped"))
        index.append(_line({"kind": "decision", "session": day, "file": f"{day}.json", "skipped": skipped,
                            **({"reason": document["decision"].get("reason")} if skipped else {}),
                            "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()}))
    (sessions / "index.json").write_text("".join(index), encoding="utf-8")
    return folder


def test_a_decided_session_is_served_in_the_backtest_rows_shape(tmp_path):
    folder = _monitor(tmp_path)
    facts = get_paper_run_facts(folder, "overview", DAYS[1], DAYS[1], run_id=RUN)

    assert facts["run_id"] == RUN and facts["source"] == "paper_sessions"
    assert facts["sessions_total"] == len(DAYS) and facts["unreadable"] == []
    row = facts["rows"][0]
    assert set(row) == {"session", "data_through", "skipped", "regime", "decision", "account", "allocation_limits",
                        "counts", "corporate_actions", "benchmark"}
    assert row["session"] == DAYS[1] and row["data_through"] == DAYS[0] and row["skipped"] is None
    assert row["counts"] == {"universe_rows": 3, "universe_members": 2, "alpha_traced": 2, "alpha_matched": 1,
                             "portfolio_traced": 1, "allocation_decisions": 2, "risk_traced": 1, "risk_matched": 1,
                             "execution_traced": 1, "orders_submitted": 1, "unsized": 1, "side_changed": 0,
                             "stops": 1}
    assert row["decision"]["drawdown"] == 0.0909 and row["allocation_limits"] == {"max_positions": 5}
    # A session file holds no account after the close, corporate actions or benchmark.
    assert (row["account"], row["corporate_actions"], row["benchmark"]) == (None, [], None)


def test_paper_rows_have_the_same_keys_as_backtest_rows(tmp_path):
    """The backtest reader, given the same session as a one-session ``v3_sessions`` record."""
    from tests.test_run_facts import _Client

    folder = _monitor(tmp_path)
    document = _document(1, DAYS[1])
    record = {"kind": "sigmarail.v3.sessions", "version": 0, "run_package": PACKAGE, "run_spec": {},
              "decisions": [document["decision"]], "slot_records": [document["slot_record"]],
              "sessions": [], "orders": document["orders"], "corporate_actions": [], "benchmark": {},
              "universe_classification": {"rows": 3, "not_pit": 1}}
    for view in run_facts.VIEWS:
        backtest = get_run_facts(_Client(record), "00000000-0000-0000-0000-000000000329", view)
        paper = get_paper_run_facts(folder, view, DAYS[1], DAYS[1])
        assert set(paper) - set(backtest) == {"unreadable"}
        assert set(backtest) <= set(paper) | {"benchmark"}
        assert paper["rows"] == backtest["rows"]


def test_a_skipped_session_says_why(tmp_path):
    facts = get_paper_run_facts(_monitor(tmp_path), "alpha", DAYS[SKIPPED], DAYS[SKIPPED])

    assert facts["rows"] == [{"session": DAYS[SKIPPED], "data_through": DAYS[SKIPPED - 1],
                              "skipped": SKIP_REASON, "traces": []}]
    overview = get_paper_run_facts(_monitor(tmp_path / "o"), "overview", DAYS[SKIPPED], DAYS[SKIPPED])
    assert overview["rows"][0]["skipped"] == SKIP_REASON
    assert overview["rows"][0]["counts"]["orders_submitted"] == 0


def test_a_file_that_does_not_match_its_index_hash_is_left_out_and_named(tmp_path):
    folder = _monitor(tmp_path)
    path = folder / "sessions" / f"{DAYS[4]}.json"
    path.write_bytes(path.read_bytes().replace(b'"AAA"', b'"ZZZ"'))

    facts = get_paper_run_facts(folder, "execution", DAYS[3], DAYS[5])

    assert [r["session"] for r in facts["rows"]] == [DAYS[3], DAYS[5]]
    assert facts["unreadable"] == [{"session": DAYS[4],
                                    "reason": f"sessions/{DAYS[4]}.json does not match its sha256 in the index"}]
    assert facts["sessions_total"] == len(DAYS)


def test_a_missing_file_is_left_out_and_named(tmp_path):
    folder = _monitor(tmp_path)
    (folder / "sessions" / f"{DAYS[4]}.json").unlink()

    facts = get_paper_run_facts(folder, "overview", DAYS[3], DAYS[5])

    assert [r["session"] for r in facts["rows"]] == [DAYS[3], DAYS[5]]
    assert facts["unreadable"] == [{"session": DAYS[4], "reason": f"sessions/{DAYS[4]}.json is missing"}]


def test_a_file_over_the_session_record_cap_is_not_read(tmp_path, monkeypatch):
    folder = _monitor(tmp_path, DAYS[:3])
    size = (folder / "sessions" / f"{DAYS[1]}.json").stat().st_size
    monkeypatch.setattr(run_facts, "SESSION_RECORD_MAX_JSON_BYTES", size - 1)

    facts = get_paper_run_facts(folder, "universe", DAYS[0], DAYS[1])

    assert [r["session"] for r in facts["rows"]] == []  # both decided files are over the lowered cap
    assert all("larger than the session record cap" in u["reason"] for u in facts["unreadable"])


def test_the_index_never_leads_outside_the_sessions_folder(tmp_path):
    folder = _monitor(tmp_path, DAYS[:2])
    index = folder / "sessions" / "index.json"
    lines = index.read_text().splitlines(keepends=True)
    lines[1] = lines[1].replace(f'"file":"{DAYS[1]}.json"', '"file":"../../secret.json"')
    lines.append('{"kind":"decision","session":"../x","sha256":"sha256:00"}\n')
    lines.append("not json\n")
    lines.append('{"kind":"decision","session":"2026-02-01"')  # cut short by a crash: not a line yet
    index.write_text("".join(lines))

    facts = get_paper_run_facts(folder, "overview")

    assert [r["session"] for r in facts["rows"]] == [DAYS[0]]
    assert facts["unreadable"] == [
        {"line": 3, "reason": "index line names no session date"},
        {"line": 4, "reason": "index line is not JSON"},
        {"session": DAYS[1], "reason": f"the index names another file for {DAYS[1]}, not sessions/{DAYS[1]}.json"},
    ]


def test_slot_views_keep_only_the_requested_tickers(tmp_path):
    folder = _monitor(tmp_path)
    portfolio = get_paper_run_facts(folder, "portfolio", DAYS[3], DAYS[3], tickers=["bbb"])
    row = portfolio["rows"][0]
    assert portfolio["tickers"] == ["BBB"] and row["traces"] == []
    assert row["allocation"]["decisions"] == [{"symbol": "BBB", "status": "skipped", "weight": 0.0, "reason": "room"}]
    assert row["allocation"]["targets"] == {"BBB": 0.0}
    assert row["no_price"] == {"holdings": ["BBB"], "candidates": []}

    risk = get_paper_run_facts(folder, "risk", DAYS[3], DAYS[3], tickers=["AAA"])["rows"][0]
    assert risk["stops"] == [{"symbol": "AAA", "stop": 9.5, "rule": "r1"}]
    assert risk["traces"][0]["rules"][0]["pass"] == 1 and risk["positions"] == {}

    execution = get_paper_run_facts(folder, "execution", DAYS[3], DAYS[3], tickers=["AAA"])["rows"][0]
    assert execution["intents"] == [{"symbol": "AAA", "quantity": 10, "order_type": "moo"}]
    assert [o["order_id"] for o in execution["orders"]] == [4] and execution["unsized"] == []
    assert get_paper_run_facts(folder, "execution", DAYS[3], DAYS[3], tickers=["CCC"])["rows"][0]["orders"] == []

    universe = get_paper_run_facts(folder, "universe", DAYS[3], DAYS[3])["rows"][0]
    assert [(t["symbol"], t["included"]) for t in universe["traces"]] == [
        ("AAA", True), ("BBB", True), ("CCC", False)]


@pytest.mark.parametrize("view", run_facts.VIEWS)
def test_each_view_pages_at_260_sessions_with_a_cursor(tmp_path, view):
    folder = _monitor(tmp_path)
    first = get_paper_run_facts(folder, view)

    assert len(first["rows"]) == RUN_FACTS_PAGE and first["next_cursor"] == DAYS[RUN_FACTS_PAGE]
    assert (first["from"], first["to"]) == (DAYS[0], DAYS[RUN_FACTS_PAGE - 1])
    assert (first["first_session"], first["last_session"]) == (DAYS[0], DAYS[-1])
    rest = get_paper_run_facts(folder, view, cursor=first["next_cursor"])
    assert [r["session"] for r in rest["rows"]] == DAYS[RUN_FACTS_PAGE:] and rest["next_cursor"] is None
    if view != "overview":
        assert set(first["rows"][0]) >= {"session", "data_through", "skipped", "traces"}


def test_a_slot_view_reads_only_its_page(tmp_path):
    folder = _monitor(tmp_path)
    (folder / "sessions" / f"{DAYS[100]}.json").unlink()

    assert get_paper_run_facts(folder, "alpha", DAYS[3], DAYS[5])["unreadable"] == []
    overview = get_paper_run_facts(folder, "overview", DAYS[3], DAYS[5])
    assert [u["session"] for u in overview["unreadable"]] == [DAYS[100]]


def test_the_overview_passes_evidence_through_and_totals_the_run(tmp_path):
    evidence = {"status": "paper", "sign_off_id": "risk-1"}
    facts = get_paper_run_facts(_monitor(tmp_path), "overview", DAYS[0], DAYS[5], evidence=evidence)

    assert facts["evidence"] == evidence and facts["evidence"] is not evidence
    assert facts["run_package"] == PACKAGE and facts["run_spec"] is None
    assert facts["orders_total"] == len(DAYS) - 1  # every decided session placed one order
    assert facts["universe_classification"] == {"rows": 3 * (len(DAYS) - 1), "not_pit": len(DAYS) - 1}
    assert "evidence" not in get_paper_run_facts(_monitor(tmp_path / "s"), "alpha", DAYS[0], DAYS[0])
    assert get_paper_run_facts(_monitor(tmp_path / "n"), "overview", DAYS[0], DAYS[0])["evidence"] is None


def test_a_later_index_line_never_replaces_a_sessions_first(tmp_path):
    folder = _monitor(tmp_path, DAYS[:2])
    index = folder / "sessions" / "index.json"
    index.write_text(index.read_text() + _line({"kind": "decision", "session": DAYS[1], "file": f"{DAYS[1]}.json",
                                                "skipped": False, "sha256": "sha256:" + "0" * 64}))

    facts = get_paper_run_facts(folder, "alpha")

    assert [r["session"] for r in facts["rows"]] == DAYS[:2] and facts["unreadable"] == []


def test_a_deployment_that_decided_nothing_yet_has_no_rows(tmp_path):
    folder = tmp_path / "monitor"
    folder.mkdir()

    facts = get_paper_run_facts(folder, "overview", evidence={"status": "paper"})

    assert facts["rows"] == [] and facts["sessions_total"] == 0 and facts["orders_total"] == 0
    assert get_paper_run_facts(tmp_path / "absent", "overview")["code"] == "not_found"


@pytest.mark.parametrize("kwargs, message", [
    ({"view": "trades"}, "view must be one of"),
    ({"view": "alpha", "from_session": "2026/01/01"}, "from must be a session date"),
    ({"view": "alpha", "from_session": DAYS[5], "to_session": DAYS[1]}, "from is after to"),
    ({"view": "overview", "tickers": ["AAA"]}, "tickers apply to slot views"),
    ({"view": "alpha", "tickers": ["not a ticker"]}, "tickers must be"),
])
def test_bad_arguments_are_refused_before_reading(tmp_path, kwargs, message):
    facts = get_paper_run_facts(tmp_path / "absent", **kwargs)

    assert facts["code"] == "invalid_argument" and facts["error"].startswith(message)
