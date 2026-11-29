"""The runner forwards the run's stated costs to LEAN and never takes them from the strategy."""

import json

from sigmarail_studio_mcp.backtest_runner import runner

COSTS = json.dumps({"commission_per_share": 0.005, "commission_minimum": 1.0, "slippage_bps": 5.0})


def _cmd(tmp_path, monkeypatch, *, extra_env, algorithm_parameters=None):
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text("")
    overlay = tmp_path / "lean.json"
    overlay.write_text("{}")
    monkeypatch.setattr(runner, "python_for_lean", lambda: "python")
    return runner._build_lean_cmd(
        lean_root=tmp_path,
        project={"composite_wrapper": "wrapper.py", "lean_config_overlay": str(overlay), "id": "P"},
        output_rel="out",
        image="img",
        start_date="2025-01-02",
        end_date="2025-02-03",
        job_id="job-1",
        ir_id="ir-1",
        extra_docker_config="{}",
        container_ch_host="h",
        container_ch_port="8123",
        container_ch_user="u",
        container_ch_database="d",
        algorithm_parameters=algorithm_parameters,
        extra_env=extra_env,
    )


def _params(cmd):
    out = {}
    for i, token in enumerate(cmd):
        if token == "--parameter":
            out.setdefault(cmd[i + 1], []).append(cmd[i + 2])
    return out


def test_forwards_stated_costs(tmp_path, monkeypatch):
    params = _params(_cmd(tmp_path, monkeypatch, extra_env={"run-costs": COSTS}))
    assert params["run-costs"] == [COSTS]


def test_strategy_parameters_cannot_set_costs(tmp_path, monkeypatch):
    params = _params(_cmd(
        tmp_path, monkeypatch,
        extra_env={"run-costs": COSTS},
        algorithm_parameters={"run-costs": '{"commission_per_share": 0}', "regime-source": "screener"},
    ))
    assert params["run-costs"] == [COSTS]
    assert params["regime-source"] == ["screener"]
