"""A paper deployment's alerts and skipped sessions, read from its folder (#883)."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.sigmarail_bridge import paper_record
from apps.sigmarail_bridge.paper_record import read_paper_record


def _lines(path, items, tail=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(item) + "\n" for item in items) + tail, encoding="utf-8")


@pytest.fixture
def output(tmp_path):
    folder = tmp_path / "dep-1" / "output"
    folder.mkdir(parents=True)
    return folder


def test_skipped_sessions_newest_first_with_reasons(tmp_path, output):
    sessions = output / "sessions"
    _lines(sessions / "index.json", [
        {"kind": "decision", "session": "2026-12-07", "file": "2026-12-07.json", "skipped": True},
        {"kind": "decision", "session": "2026-12-08", "file": "2026-12-08.json", "skipped": False},
        {"kind": "decision", "session": "2026-12-09", "file": "2026-12-09.json", "skipped": True,
         "reason": "capture file missing"},
    ])
    (sessions / "2026-12-07.json").write_text(
        json.dumps({"decision": {"session": "2026-12-07", "skipped": True, "reason": "data stale"}}),
        encoding="utf-8")

    result = read_paper_record("dep-1", root=str(tmp_path))

    assert result["paper_record"] == "available"
    assert result["skipped_sessions"] == [
        {"session": "2026-12-09", "reason": "capture file missing"},  # from the index line
        {"session": "2026-12-07", "reason": "data stale"},  # from the session's file
    ]


def test_alerts_newest_first_and_bounded(tmp_path, output):
    _lines(output / "alerts.jsonl", [
        {"at": f"2026-12-0{day}T14:00:00Z", "kind": "session_skipped", "message": f"alert {day}"}
        for day in range(1, 8)
    ] + [{"at": "2026-12-08T14:00:00Z", "kind": "x"}])  # no message: not an alert

    result = read_paper_record("dep-1", limit=3, root=str(tmp_path))

    assert [alert["message"] for alert in result["alerts"]] == ["alert 7", "alert 6", "alert 5"]
    assert result["alerts"][0] == {
        "at": "2026-12-07T14:00:00Z", "kind": "session_skipped", "message": "alert 7", "session": None}


def test_a_cut_short_last_line_and_bad_lines_are_not_records(tmp_path, output):
    _lines(output / "alerts.jsonl", [{"at": "a", "kind": "k", "message": "kept"}],
           tail='not json\n{"at": "b", "kind": "k", "message": "cut')

    assert [alert["message"] for alert in read_paper_record("dep-1", root=str(tmp_path))["alerts"]] == ["kept"]


def test_only_the_files_tail_is_read(tmp_path, output, monkeypatch):
    monkeypatch.setattr(paper_record, "TAIL_BYTES", 200)
    _lines(output / "alerts.jsonl", [{"at": "t", "kind": "k", "message": f"alert {i:03d}"} for i in range(100)])

    alerts = read_paper_record("dep-1", root=str(tmp_path))["alerts"]

    assert alerts and len(alerts) < 10  # about 200 bytes' worth, never a partial first line
    assert alerts[0]["message"] == "alert 099"
    assert all(alert["message"].startswith("alert ") for alert in alerts)


def test_no_folder_yet_and_no_root(tmp_path):
    assert read_paper_record("dep-1", root=str(tmp_path)) == {
        "alerts": [], "skipped_sessions": [], "paper_record": "not_started"}
    assert read_paper_record("dep-1", root="")["paper_record"] == "unavailable"
    assert read_paper_record("dep-1", root=str(tmp_path / "missing"))["paper_record"] == "unavailable"


def test_a_deployment_id_never_leaves_the_root(tmp_path):
    (tmp_path / "output").mkdir()
    assert read_paper_record("../x", root=str(tmp_path / "root"))["paper_record"] == "unavailable"
    assert read_paper_record("", root=str(tmp_path))["paper_record"] == "unavailable"


def test_a_session_name_never_leaves_the_sessions_folder(tmp_path, output):
    _lines(output / "sessions" / "index.json",
           [{"kind": "decision", "session": "../../secret", "skipped": True}])

    assert read_paper_record("dep-1", root=str(tmp_path))["skipped_sessions"] == []


@pytest.mark.django_db
def test_live_deployment_returns_the_paper_record(user, tenant, tmp_path, monkeypatch):
    from apps.sigmarail_bridge.graphql import Query
    from apps.sigmarail_bridge.models import WorkspaceDeploymentReference

    WorkspaceDeploymentReference.objects.create(
        tenant=tenant, created_by=user, deployment_id="dep-1", ir_id="strategy-a", status="registered")
    _lines(tmp_path / "dep-1" / "output" / "alerts.jsonl", [{"at": "t", "kind": "k", "message": "hello"}])
    monkeypatch.setenv("SIGMARAIL_PAPER_ROOT", str(tmp_path))
    info = SimpleNamespace(context=SimpleNamespace(user=user))
    with (
        patch("apps.sigmarail_bridge.graphql._authorize_tenant", return_value=tenant),
        patch("apps.sigmarail_bridge.graphql._clickhouse_client", side_effect=RuntimeError("no warehouse")),
    ):
        result = Query.resolve_sigmarail_live_deployment(None, info, "dep-1", "tenant-id")

    assert result["paper_record"] == "available"
    assert result["alerts"][0]["message"] == "hello"
    assert result["skipped_sessions"] == []
