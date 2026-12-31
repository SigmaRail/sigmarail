"""Pareto non-dominated sorting, and the sweep's stability score (#1459).

The frontier tests exercise the same math as ``screens.optimizer`` heatmap assembly (return vs
drawdown, constraint filtering) on synthetic grids. The stability tests call the served function.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock

from screens.optimizer import get_optimizer_session_heatmap


def pareto_frontier(points: list[dict]) -> list[dict]:
    """Mirror of the dominance loop in get_optimizer_session_heatmap."""
    compliant = [p for p in points if p.get("passes_constraints", True)]
    frontier = []
    for p1 in compliant:
        if any(
            (p2["total_return"] >= p1["total_return"] and p2["max_drawdown"] <= p1["max_drawdown"])
            and (p2["total_return"] > p1["total_return"] or p2["max_drawdown"] < p1["max_drawdown"])
            for p2 in compliant
            if p2["run_id"] != p1["run_id"]
        ):
            continue
        frontier.append(p1)
    return sorted(frontier, key=lambda p: p["max_drawdown"])


def _grid() -> list[dict]:
    return [
        {"run_id": f"r{i}", "total_return": r, "max_drawdown": dd, "passes_constraints": True}
        for i, (r, dd) in enumerate(
            [
                (0.10, 0.05),  # frontier
                (0.08, 0.04),  # frontier
                (0.09, 0.06),  # dominated by (0.10, 0.05)
                (0.05, 0.03),  # frontier
                (0.05, 0.05),  # dominated by (0.05, 0.03)
            ]
        )
    ]


def test_non_dominated_sorting():
    frontier = pareto_frontier(_grid())
    ids = {p["run_id"] for p in frontier}
    assert ids == {"r0", "r1", "r3"}


def test_constraint_filtering():
    pts = _grid()
    pts[0]["passes_constraints"] = False
    frontier = pareto_frontier(pts)
    assert "r0" not in {p["run_id"] for p in frontier}


def _sweep(runs: list[tuple[str, dict, float | None]], *, param_y: str | None = None, oos_days: int = 0) -> dict:
    """The served points by run id, for runs given as (run id, parameters, stored Sharpe ratio)."""
    session = (
        "opt-1", "lab", "base", "Sweep", "sharpe_ratio", "stop", [0.1, 0.2], param_y, [], len(runs),
        "done", None, None, None, "grid", oos_days, "[]", "2026-01-01", "2026-01-01",
    )
    rows = [
        (run_id, f"base-opt-{run_id}", 0.1, 0.1, sharpe, 1.0, 0.05, 0.5, 1.5, 10, json.dumps(params), "2026-01-01")
        for run_id, params, sharpe in runs
    ]
    client = MagicMock()
    client.query.side_effect = [MagicMock(result_rows=r) for r in ([session], rows, [])]
    return {p["run_id"]: p for p in get_optimizer_session_heatmap("opt-1", client=client)["all_points"]}


def _scores(runs: list[tuple[str, dict, float | None]], *, param_y: str | None = None) -> dict:
    return {run_id: p["stability_score"] for run_id, p in _sweep(runs, param_y=param_y).items()}


def test_a_single_run_has_no_stability_score():
    assert _scores([("a", {"stop": 0.1}, 1.0)]) == {"a": None}


def test_a_run_with_no_nearby_run_has_no_stability_score():
    assert _scores([("a", {"stop": 1}, 1.0), ("b", {"stop": 5}, 1.0), ("c", {"stop": 9}, 1.0)]) == {
        "a": None, "b": None, "c": None,
    }


def test_one_nearby_run_is_no_stability_score():
    """One value has no spread, so it would always score 100%."""
    assert _scores([("a", {"stop": 0.1}, 2.0), ("b", {"stop": 0.2}, 0.1)]) == {"a": None, "b": None}


def test_two_nearby_runs_give_the_spread_of_their_sharpe_over_this_runs():
    # a: neighbours 1.0 and 1.4 spread 0.2; 1 - 0.2/2.0. b: 2.0 and 1.4 spread 0.3; 1 - 0.3/1.0.
    # c: 2.0 and 1.0 spread 0.5; 1 - 0.5/1.4 = 0.643.
    assert _scores([("a", {"stop": 0.10}, 2.0), ("b", {"stop": 0.15}, 1.0), ("c", {"stop": 0.20}, 1.4)]) == {
        "a": 0.9, "b": 0.7, "c": 0.643,
    }


def test_repeats_of_the_same_parameters_are_not_nearby_runs():
    """A sweep launched three times: every run has two twins with the same Sharpe ratio."""
    runs = [(f"{name}{n}", {"stop": stop}, sharpe) for n in (3, 2, 1) for name, stop, sharpe in [("a", 0.1, 2.0), ("b", 0.2, 1.0)]]
    assert _scores(runs) == dict.fromkeys(["a1", "a2", "a3", "b1", "b2", "b3"])


def test_nearby_repeats_count_once_by_the_newest():
    # a's neighbours are 1.0 (b's newest, listed first) and 1.4, spread 0.2: 1 - 0.2/2.0.
    runs = [("b2", {"stop": 0.15}, 1.0), ("b1", {"stop": 0.15}, 9.0), ("a", {"stop": 0.10}, 2.0), ("c", {"stop": 0.20}, 1.4)]
    assert _scores(runs)["a"] == 0.9


def test_a_calculated_zero_is_served_as_zero():
    # a: neighbours 1.0 and 3.0 spread 1.0, more than its own 0.5.
    assert _scores([("a", {"stop": 0.10}, 0.5), ("b", {"stop": 0.15}, 1.0), ("c", {"stop": 0.20}, 3.0)])["a"] == 0.0


def test_a_run_without_a_swept_value_has_no_score_and_is_no_neighbour():
    runs = [("a", {"stop": 0.10}, 2.0), ("b", {"stop": 0.15}, 1.0), ("c", {}, 1.4)]
    assert _scores(runs) == {"a": None, "b": None, "c": None}
    # The second parameter counts too; a missing one is not 0.
    runs = [
        ("a", {"stop": 0.10, "risk": 0.01}, 2.0),
        ("b", {"stop": 0.15, "risk": 0.01}, 1.0),
        ("c", {"stop": 0.20, "risk": 0.01}, 1.4),
        ("d", {"stop": 0.20}, 9.0),
    ]
    assert _scores(runs, param_y="risk") == {"a": 0.9, "b": 0.7, "c": 0.643, "d": None}


def test_a_run_without_a_stored_sharpe_has_no_score_and_is_no_neighbour():
    runs = [
        ("a", {"stop": 0.10}, 2.0), ("b", {"stop": 0.15}, 1.0), ("c", {"stop": 0.20}, 1.4), ("d", {"stop": 0.12}, None),
    ]
    assert _scores(runs) == {"a": 0.9, "b": 0.7, "c": 0.643, "d": None}
    # A stored 0 is a Sharpe ratio: b's neighbours are 2.0 and 0.0, spread 1.0.
    assert _scores([("a", {"stop": 0.10}, 2.0), ("b", {"stop": 0.15}, 4.0), ("c", {"stop": 0.20}, 0.0)])["b"] == 0.75


def test_no_out_of_sample_figure_is_served_for_a_sweep_that_asked_for_one():
    point = _sweep([("a", {"stop": 0.1}, 2.0)], oos_days=60)["a"]
    assert [key for key in point if key.startswith("oos")] == []
