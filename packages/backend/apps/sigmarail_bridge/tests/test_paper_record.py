"""A paper deployment's alerts and skipped sessions, read from its monitor folder (#883)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.sigmarail_bridge import paper_record
from apps.sigmarail_bridge.paper_record import read_paper_record

# The finances app's autouse fixture reads the database for every test.
pytestmark = pytest.mark.django_db


def _lines(path, items, tail=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(item) + "\n" for item in items) + tail, encoding="utf-8")


def _alert(at, message, source="engine", **extra):
    return {"at": at, "source": source, "kind": "protection", "message": message, **extra}


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "dep-1"
    path.mkdir()
    return path


def test_skipped_sessions_newest_first_with_reasons(tmp_path, folder):
    _lines(folder / "sessions" / "index.json", [
        {"kind": "decision", "session": "2026-12-07", "skipped": True, "reason": "data stale"},
        {"kind": "decision", "session": "2026-12-08", "skipped": False},
        {"kind": "decision", "session": "2026-12-09", "skipped": True, "reason": "capture file missing"},
        {"kind": "decision", "session": "2026-12-10", "skipped": True},
    ])

    result = read_paper_record("dep-1", root=str(tmp_path))

    assert result["paper_record"] == "available"
    assert result["skipped_sessions"] == [
        {"session": "2026-12-10", "reason": None},
        {"session": "2026-12-09", "reason": "capture file missing"},
        {"session": "2026-12-07", "reason": "data stale"},
    ]


def test_decided_sessions_with_the_runfacts_arguments_for_their_records(tmp_path, folder):
    _lines(folder / "sessions" / "index.json", [
        {"kind": "decision", "session": "2026-12-08", "skipped": False},
        {"kind": "decision", "session": "2026-12-09", "skipped": True, "reason": "data stale"},
    ])
    (folder / "sessions" / "2026-12-08.json").write_text(json.dumps({"decision": {"session": "2026-12-08"}}))

    sessions = read_paper_record("dep-1", root=str(tmp_path))["sessions"]

    assert sessions == [
        {"session": "2026-12-09", "skipped": True, "reason": "data stale", "record": None},  # no copy yet
        {"session": "2026-12-08", "skipped": False, "reason": None,  # runFacts' arguments (ADR 0061 rule 4)
         "record": {"run": "paper:dep-1", "from": "2026-12-08", "to": "2026-12-08"}},
    ]


def test_status_files(tmp_path, folder):
    (folder / "engine-status.json").write_text(json.dumps(
        {"at": "2026-12-10T21:00:00Z", "open_positions": 4, "next_session": "2026-12-11"}))
    (folder / "runner-status.json").write_text(json.dumps({"at": "2026-12-10T13:00:00Z", "clock_skew_seconds": -0.4}))

    result = read_paper_record("dep-1", root=str(tmp_path))

    assert (result["open_positions"], result["next_session"], result["clock_skew_seconds"]) == (4, "2026-12-11", -0.4)
    assert (result["engine_status_at"], result["clock_checked_at"]) == ("2026-12-10T21:00:00Z", "2026-12-10T13:00:00Z")


def test_a_missing_or_bad_status_is_unknown_never_zero(tmp_path, folder):
    (folder / "engine-status.json").write_text(json.dumps({"open_positions": "four", "next_session": 7}))
    (folder / "runner-status.json").write_text("{not json")

    result = read_paper_record("dep-1", root=str(tmp_path))

    assert (result["open_positions"], result["next_session"], result["clock_skew_seconds"]) == (None, None, None)


def test_engine_and_runner_alerts_merge_newest_first(tmp_path, folder):
    _lines(folder / "alerts.jsonl", [
        _alert("2026-12-10T14:00:00Z", "engine one", ticker="AAPL"),
        _alert("2026-12-10T16:00:00Z", "engine two", session="2026-12-10"),
    ])
    _lines(folder / "runner-alerts.jsonl", [_alert("2026-12-10T15:00:00Z", "runner one", source="runner")])

    alerts = read_paper_record("dep-1", root=str(tmp_path))["alerts"]

    assert [alert["message"] for alert in alerts] == ["engine two", "runner one", "engine one"]
    assert alerts[2] == {"at": "2026-12-10T14:00:00Z", "source": "engine", "kind": "protection",
                         "ticker": "AAPL", "session": None, "message": "engine one"}


def test_alerts_are_bounded(tmp_path, folder):
    _lines(folder / "alerts.jsonl", [_alert(f"2026-12-0{day}T14:00:00Z", f"alert {day}") for day in range(1, 8)]
           + [{"at": "2026-12-08T14:00:00Z", "kind": "x"}])  # no message: not an alert
    _lines(folder / "runner-alerts.jsonl", [_alert("2026-12-01T00:00:00Z", "old", source="runner")])

    alerts = read_paper_record("dep-1", limit=3, root=str(tmp_path))["alerts"]

    assert [alert["message"] for alert in alerts] == ["alert 7", "alert 6", "alert 5"]


def test_a_cut_short_last_line_and_bad_lines_are_not_records(tmp_path, folder):
    _lines(folder / "alerts.jsonl", [_alert("a", "kept")], tail='not json\n{"at": "b", "message": "cut')

    assert [alert["message"] for alert in read_paper_record("dep-1", root=str(tmp_path))["alerts"]] == ["kept"]


def test_only_the_files_tail_is_read(tmp_path, folder, monkeypatch):
    monkeypatch.setattr(paper_record, "TAIL_BYTES", 300)
    _lines(folder / "alerts.jsonl", [_alert("t", f"alert {i:03d}") for i in range(100)])

    alerts = read_paper_record("dep-1", root=str(tmp_path))["alerts"]

    assert alerts and len(alerts) < 10  # about 300 bytes' worth, never a partial first line
    assert alerts[0]["message"] == "alert 099"
    assert all(alert["message"].startswith("alert ") for alert in alerts)


def test_no_folder_yet_and_no_root(tmp_path):
    assert read_paper_record("dep-1", root=str(tmp_path)) == {
        "alerts": [], "sessions": [], "skipped_sessions": [], "open_positions": None, "next_session": None,
        "engine_status_at": None, "clock_skew_seconds": None, "clock_checked_at": None,
        "paper_record": "not_started"}
    assert read_paper_record("dep-1", root="")["paper_record"] == "unavailable"
    assert read_paper_record("dep-1", root=str(tmp_path / "missing"))["paper_record"] == "unavailable"


def test_a_deployment_id_never_leaves_the_root(tmp_path):
    (tmp_path / "x").mkdir()
    assert read_paper_record("../x", root=str(tmp_path / "root"))["paper_record"] == "unavailable"
    assert read_paper_record("", root=str(tmp_path))["paper_record"] == "unavailable"


@pytest.mark.django_db
def test_live_deployment_returns_the_paper_record(user, tenant, tmp_path, monkeypatch):
    from apps.sigmarail_bridge.graphql import Query
    from apps.sigmarail_bridge.models import WorkspaceDeploymentReference

    WorkspaceDeploymentReference.objects.create(
        tenant=tenant, created_by=user, deployment_id="dep-1", ir_id="strategy-a", status="registered")
    _lines(tmp_path / "dep-1" / "alerts.jsonl", [_alert("t", "hello")])
    monkeypatch.setenv("SIGMARAIL_PAPER_MONITOR_ROOT", str(tmp_path))
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with (
        patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant),
        patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=RuntimeError("no warehouse")),
    ):
        result = Query.resolve_sigmarail_live_deployment(None, info, "dep-1", "tenant-id")

    assert result["paper_record"] == "available"
    assert result["alerts"][0]["message"] == "hello"
    assert result["skipped_sessions"] == []



@pytest.mark.django_db
def test_run_facts_reads_a_paper_session_through_the_deployments_ownership(
        user, tenant, tenant_factory, tmp_path, monkeypatch):
    """ADR 0099 rule 6, 0061 rules 3 and 4: runFacts answers for "paper:<id>" from the monitor
    folder, checking the tenant through the deployment, and never reads the warehouse."""
    import hashlib

    from apps.sigmarail_bridge.graphql import Query
    from apps.sigmarail_bridge.models import WorkspaceDeploymentReference

    WorkspaceDeploymentReference.objects.create(
        tenant=tenant, created_by=user, deployment_id="dep-1", ir_id="strategy-a", status="registered")
    WorkspaceDeploymentReference.objects.create(
        tenant=tenant_factory(), created_by=user, deployment_id="dep-2", ir_id="strategy-a", status="registered")
    sessions = tmp_path / "dep-1" / "sessions"
    sessions.mkdir(parents=True)
    index = []
    for day, tampered in (("2026-12-08", False), ("2026-12-09", True)):
        raw = json.dumps({"kind": "sigmarail.v3.paper_session", "version": 1,
                          "decision": {"session": day, "skipped": True, "reason": "capture file missing"},
                          "slot_record": None, "orders": []}).encode()
        (sessions / f"{day}.json").write_bytes(raw + (b" " if tampered else b""))
        index.append({"kind": "decision", "session": day, "file": f"{day}.json", "skipped": True,
                      "reason": "capture file missing", "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()})
    _lines(sessions / "index.json", index)
    monkeypatch.setenv("SIGMARAIL_PAPER_MONITOR_ROOT", str(tmp_path))
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with (
        patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant),
        patch("apps.sigmarail_bridge.graphql._clickhouse_client") as warehouse,
    ):
        result = Query.resolve_run_facts(None, info, "tenant-id", "paper:dep-1", "overview")
        other = Query.resolve_run_facts(None, info, "tenant-id", "paper:dep-2", "overview")
        unknown = Query.resolve_run_facts(None, info, "tenant-id", "paper:dep-3", "overview")

    assert "error" not in result, result
    assert result["run_id"] == "paper:dep-1" and result["source"] == "paper_sessions"
    assert [row["session"] for row in result["rows"]] == ["2026-12-08"]
    assert [item["session"] for item in result["unreadable"]] == ["2026-12-09"]  # its bytes don't match
    assert other["code"] == "not_found" and unknown["code"] == "not_found"  # another tenant's; none
    warehouse.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize("root", ["set", ""])
def test_an_owned_deployments_series_view_gives_the_paper_reason_before_it_has_a_folder(
        user, tenant, tenant_factory, tmp_path, monkeypatch, root):
    """#1554: the reason doesn't depend on the folder; the ownership check still comes first."""
    from apps.sigmarail_bridge.graphql import Query
    from apps.sigmarail_bridge.models import WorkspaceDeploymentReference

    for owner, deployment_id in ((tenant, "dep-1"), (tenant_factory(), "dep-2")):
        WorkspaceDeploymentReference.objects.create(
            tenant=owner, created_by=user, deployment_id=deployment_id, ir_id="strategy-a", status="registered")
    monkeypatch.setenv("SIGMARAIL_PAPER_MONITOR_ROOT", str(tmp_path) if root else "")
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        def read(deployment_id, view):
            return Query.resolve_run_facts(None, info, "tenant-id", f"paper:{deployment_id}", view)

        series, overview = read("dep-1", "series"), read("dep-1", "overview")
        other, missing = read("dep-2", "series"), read("dep-3", "series")

    assert (series["run_id"], series["rows"]) == ("paper:dep-1", [])
    assert series["reason"] == (
        "A paper deployment's record doesn't hold the account after each close, so it has no lines.")
    assert overview == {"error": "The deployment's record can't be read.",
                        "code": "not_started" if root else "unavailable"}
    assert other == missing == {"error": "Paper deployment not found.", "code": "not_found"}


@pytest.mark.django_db
def test_an_owned_deployments_trade_view_gives_the_paper_reason_before_it_has_a_folder(
        user, tenant, tenant_factory, tmp_path, monkeypatch):
    """#1558: as the series view does; another workspace's deployment is still not found."""
    from apps.sigmarail_bridge.graphql import Query
    from apps.sigmarail_bridge.models import WorkspaceDeploymentReference

    for owner, deployment_id in ((tenant, "dep-1"), (tenant_factory(), "dep-2")):
        WorkspaceDeploymentReference.objects.create(
            tenant=owner, created_by=user, deployment_id=deployment_id, ir_id="strategy-a", status="registered")
    monkeypatch.setenv("SIGMARAIL_PAPER_MONITOR_ROOT", str(tmp_path))
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant):
        mine, other = (Query.resolve_run_facts(
            None, info, "tenant-id", f"paper:{deployment_id}", "trade", tickers=["AAA"], entry_session="2024-07-01")
            for deployment_id in ("dep-1", "dep-2"))

    assert (mine["run_id"], mine["rows"], mine["trade"]) == ("paper:dep-1", [], None)
    assert mine["reason"] == (
        "A paper deployment's record doesn't hold fills or how a position closed, so its trades can't be "
        "explained. Read the deployment's sessions to see what each one decided.")
    assert other == {"error": "Paper deployment not found.", "code": "not_found"}


def test_monitor_folder(tmp_path):
    (tmp_path / "dep-1").mkdir()
    assert paper_record.monitor_folder("dep-1", root=str(tmp_path)) == (tmp_path / "dep-1", "available")
    assert paper_record.monitor_folder("dep-2", root=str(tmp_path)) == (None, "not_started")
    assert paper_record.monitor_folder("dep-1", root="") == (None, "unavailable")
