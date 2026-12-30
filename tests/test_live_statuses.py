"""The paper runner's statuses are named once and classified for each set (ADR 0103 rule 1, #960)."""

from __future__ import annotations

import ast
import inspect

from sigmarail_lab.live import paper_runner, statuses

# Each status, and whether it is in ENDED, SALE_DONE and SALE_NOT_DONE. A status added to the
# module must be placed here, in every set, before this test passes.
CLASSIFIED = {
    statuses.RUNNING: (False, False, False),
    statuses.STARTING: (False, False, False),
    statuses.WAITING_SLOT: (False, False, False),
    statuses.CLOCK_SKEW: (False, False, False),
    statuses.CLOCK_ALERT: (False, False, False),
    statuses.START_FAILED: (False, False, False),
    statuses.STOPPED: (True, False, False),
    statuses.FAILED: (True, False, False),
    statuses.LIQUIDATED: (True, True, False),
    statuses.PARTIALLY_LIQUIDATED: (True, False, True),
    statuses.LIQUIDATION_FAILED: (True, False, True),
    statuses.LIQUIDATION_UNKNOWN: (True, False, True),
}
SETS = ("ENDED", "SALE_DONE", "SALE_NOT_DONE")


def _constants() -> dict[str, str]:
    return {name: value for name, value in vars(statuses).items() if name.isupper() and isinstance(value, str)}


def test_the_module_names_each_status_the_issue_lists_and_nothing_else():
    assert set(_constants().values()) == statuses.STATUSES == {
        "running", "starting", "waiting_slot", "clock_skew", "clock_alert", "start_failed",
        "stopped", "failed", "liquidated", "partially_liquidated", "liquidation_failed",
        "liquidation_unknown"}
    assert len(_constants()) == len(statuses.STATUSES)  # one name per status


def test_every_status_is_classified_for_each_set():
    assert set(CLASSIFIED) == statuses.STATUSES
    for index, name in enumerate(SETS):
        members = getattr(statuses, name)
        assert members <= statuses.STATUSES, name
        assert members == {status for status, places in CLASSIFIED.items() if places[index]}, name
    # A sale's end is either done or not done, never both, and always ends the request.
    assert not statuses.SALE_DONE & statuses.SALE_NOT_DONE
    assert statuses.SALE_DONE | statuses.SALE_NOT_DONE <= statuses.ENDED


def test_the_module_imports_nothing_from_lean_or_docker():
    tree = ast.parse(inspect.getsource(statuses))
    imported = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert [getattr(node, "module", None) for node in imported] == ["__future__"]


def _self_calls(tree: ast.AST, method: str) -> list[ast.Call]:
    return [node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == method
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"]


def _reported_statuses() -> list[ast.expr]:
    """The status each report names. ``_sale_ended`` reports the status its caller gives it, so
    what its callers pass is read in place of that one report."""
    tree = ast.parse(inspect.getsource(paper_runner))
    ended = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_sale_ended")
    position = [arg.arg for arg in ended.args.args].index("status") - 1  # self isn't passed
    passed_on = _self_calls(ended, "_report")
    assert [ast.unparse(call.args[1]) for call in passed_on] == ["status"]
    stores = [node for node in ast.walk(ended)
              if isinstance(node, ast.Name) and node.id == "status" and isinstance(node.ctx, ast.Store)]
    assert not stores, "_sale_ended reports the status it was given, unchanged"
    direct = [call.args[1] for call in _self_calls(tree, "_report") if ast.dump(call, include_attributes=True)
              != ast.dump(passed_on[0], include_attributes=True)]
    return direct + [call.args[position] for call in _self_calls(tree, "_sale_ended")]


def test_the_runner_reports_only_the_modules_constants():
    named = _reported_statuses()
    assert named, "the runner reports through self._report"
    reported = set()
    for status in named:
        assert isinstance(status, ast.Name), f"line {status.lineno}: a status is reported as a literal"
        assert status.id in _constants(), f"line {status.lineno}: {status.id} isn't a statuses constant"
        assert getattr(paper_runner, status.id) is getattr(statuses, status.id)
        reported.add(getattr(statuses, status.id))
    # Every status the module names is one the runner writes.
    assert reported == statuses.STATUSES


def test_the_runner_writes_the_record_only_through_its_report():
    tree = ast.parse(inspect.getsource(paper_runner))
    writes = [node for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "report"]
    report = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_report")
    inside = {id(node) for node in ast.walk(report)}
    assert writes and all(id(node) in inside for node in writes)
