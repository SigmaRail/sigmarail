"""The file of a run's session record: written as the run goes, read a part at a time (#1669)."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime

import pytest

from sigmarail.artifact_codec import ArtifactCodecError, encode
from sigmarail.features import run_results
from sigmarail.features.backtest_report import get_backtest_accounting, get_backtest_report
from sigmarail.features.run_facts import get_run_facts
from sigmarail_lab.v3.session_record_file import NotARecordFile, RecordFile, RecordWriter, write_record
from tests import test_run_results as results
from tests.test_backtest_report_v3 import DIVIDEND_SESSIONS, V3_SESSIONS, RUN_ID, _Client as _ReportClient
from tests.test_run_facts import DAYS
from tests.test_run_facts_trade import D1, STRATEGY, _record as trade_record
from tests.test_session_record import RUN, _Client, _odd_record, _views
from tests.test_v3_lean_harness_record_size import _algorithm, harness  # noqa: F401


def in_parts(record) -> str:
    """A record as a backtest's file stores it."""
    file = io.BytesIO()
    write_record(file, record)
    return file.getvalue().decode()


def _slot(day, *symbols, on=True):
    return {"session": day, "data_through": day, "regime": {"on": on},
            "alpha": [{"symbol": s, "rules": [{"id": "a1", "status": "matched",
                                               "effects": [{"kind": "insight", "setup": f"setup-{s}"}]}]}
                      for s in symbols],
            "universe": [{"symbol": s, "included": True} for s in symbols], "unsized": []}


def _small(days=("2025-01-02", "2025-01-03")):
    return {"kind": "sigmarail.v3.sessions", "params": {"n": 1},
            "decisions": [{"session": d, "skipped": False} for d in days],
            "slot_records": [_slot(d, "AAA", "BBB", on=d == days[0]) for d in days],
            "sessions": [{"session": d, "equity": 100.5} for d in days],
            "corporate_actions": [], "orders": [{"order_id": 1, "submitted_for": days[1]}]}


# -- the file -----------------------------------------------------------------------------------


@pytest.mark.parametrize("record", [_odd_record(), _small(), {"kind": "sigmarail.v3.sessions", "params": {}}],
                         ids=["odd", "small", "no lists"])
def test_a_record_comes_back_exactly_and_states_its_size(record):
    file = RecordFile.of_text(in_parts(record))

    text = json.dumps(record, separators=(",", ":"))
    assert json.dumps(file.whole(), separators=(",", ":")) == text  # key order too
    assert file.json_bytes() == len(text)


def test_the_file_is_one_json_object():
    value = json.loads(in_parts(_small()))

    assert (value["kind"], value["version"], value["encoding"]) == ("sigmarail.session_record", 1, "zlib+base64")
    # Two sessions of decisions, two of slot records in two parts each, two sessions, one order, the
    # insight rows and the head.
    assert len(value["parts"]) == 2 + 4 + 2 + 1 + 1 + 1


def test_one_session_is_read_without_the_others(monkeypatch):
    file = RecordFile.of_text(in_parts(_small()))
    decoded, text = [], RecordFile._text
    monkeypatch.setattr(RecordFile, "_text", lambda self, *place: decoded.append(place) or text(self, *place))

    rows = list(file.items("slot_records", ["2025-01-03"]))
    assert rows == [_slot("2025-01-03", "AAA", "BBB", on=False)]
    assert len(decoded) == 2  # the session's traces, and the rest of its slot record

    decoded.clear()
    assert list(file.items("slot_records", ["2025-01-03"], ("session", "regime"))) == [
        {"session": "2025-01-03", "regime": {"on": False}}]
    assert len(decoded) == 1  # no trace asked for, none decoded


def test_the_index_answers_for_the_sessions_insights_and_risk_switch():
    file = RecordFile.of_text(in_parts(_small()))

    assert file.days() == ["2025-01-02", "2025-01-03"]
    assert (file.count("slot_records"), file.count("orders"), file.count("corporate_actions")) == (2, 1, 0)
    assert file.insights("BBB") == [("2025-01-02", "a1", "setup-BBB"), ("2025-01-03", "a1", "setup-BBB")]
    assert file.insights("ZZZ") == []
    assert file.regimes() == {"2025-01-02": True, "2025-01-03": False}


def test_a_record_written_as_the_run_goes_is_the_same_as_one_written_at_the_end(tmp_path):
    record, writer = _small(), RecordWriter(tmp_path / "record.json")
    lists = {name: record[name] for name in ("decisions", "slot_records", "sessions", "corporate_actions", "orders")}

    for name in ("decisions", "slot_records", "sessions"):
        writer.add(name, lists[name][:1])
    writer.finish({k: v for k, v in record.items() if k not in lists} | {name: [] for name in lists},
                  lists | {name: lists[name][1:] for name in ("decisions", "slot_records", "sessions")})

    assert RecordFile.of_text((tmp_path / "record.json").read_text()).whole() == record
    assert [p.name for p in tmp_path.iterdir()] == ["record.json"]


def test_a_run_killed_midway_leaves_no_finished_record(tmp_path):
    path = tmp_path / "record.json"
    path.write_text("an earlier run's record")
    writer = RecordWriter(path)
    writer.add("sessions", _small()["sessions"])
    writer._file.flush()  # what the disk may hold when the process is killed

    assert [p.name for p in tmp_path.iterdir()] == ["record.json.partial"]
    left = (tmp_path / "record.json.partial").read_text()
    with pytest.raises(json.JSONDecodeError):
        json.loads(left)
    with pytest.raises(NotARecordFile, match="no index, so it was cut short"):
        RecordFile.of_text(left)


def test_a_record_finished_twice_holds_the_second(tmp_path):
    path, record = tmp_path / "record.json", _small()
    writer = RecordWriter(path)
    writer.add("sessions", record["sessions"][:1])
    writer.finish({"kind": "k", "note": "x" * 5000}, {"sessions": record["sessions"][1:]})
    writer.finish({"kind": "k", "failure": {"error": "stopped"}}, {"sessions": record["sessions"][1:]})

    assert RecordFile.of_text(path.read_text()).whole() == {
        "kind": "k", "failure": {"error": "stopped"}, "sessions": record["sessions"]}


@pytest.mark.parametrize("damage", [lambda t: t[:-40], lambda t: t.replace('"index":"', '"index":"!!!', 1),
                                    lambda t: json.dumps({"kind": "sigmarail.v3.sessions"})],
                         ids=["cut short", "index", "another artifact"])
def test_a_damaged_file_is_refused(damage):
    with pytest.raises(NotARecordFile):
        RecordFile.of_text(damage(in_parts(_small())))


def test_a_key_the_worker_adds_to_a_finished_record_belongs_to_it():
    text = in_parts(_small())[:-1] + ',"capture_index_sha256":"sha256:ab"}'

    file = RecordFile.of_text(text)

    assert file.added == {"capture_index_sha256": "sha256:ab"}
    assert file.whole() == _small() | {"capture_index_sha256": "sha256:ab"}


# -- storing it ---------------------------------------------------------------------------------


def test_the_file_is_stored_as_it_is_up_to_its_own_limit(monkeypatch):
    text = in_parts(_small())
    monkeypatch.setattr("sigmarail.artifact_codec.MAX_JSON_BYTES", 10)  # the plain form's limit
    monkeypatch.setattr("sigmarail.artifact_codec.SESSION_RECORD_MAX_STORED_BYTES", len(text))
    assert encode(text, inline_bytes=1) == text

    monkeypatch.setattr("sigmarail.artifact_codec.SESSION_RECORD_MAX_STORED_BYTES", len(text) - 1)
    with pytest.raises(ArtifactCodecError, match=f"{len(text)} bytes, above the supported {len(text) - 1}"):
        encode(text)


# -- the harness --------------------------------------------------------------------------------


def _run(harness, algorithm, days):  # noqa: F811
    """Record these sessions as the harness does, and return the most it held of any list."""
    held = 0
    for index, day in enumerate(days):
        algorithm.Time = datetime.fromisoformat(day + "T16:00:00")
        algorithm._decisions.append({"session": day, "skipped": False})
        algorithm._runtime.records.append(_slot(day, "AAA", on=True))
        algorithm._corporate_actions.append({"session": day, "symbol": "AAA", "type": "dividend"})
        algorithm._check_record_size()
        algorithm._sessions.append({"session": day, "equity": 100.0 + index})
        algorithm._rerecord_session = None  # not under test
        held = max(held, *(len(x) for x in (algorithm._decisions, algorithm._runtime.records,
                                            algorithm._sessions, algorithm._corporate_actions)))
    algorithm._write_sessions_artifact()
    return held


def test_a_backtest_writes_its_sessions_as_it_goes_and_lets_them_go(harness, tmp_path, monkeypatch):  # noqa: F811
    records = []
    for name in ("memory", "file"):
        (tmp_path / name).mkdir()
        algorithm = _algorithm(harness, tmp_path / name, monkeypatch)
        algorithm._decisions = []
        if name == "file":
            algorithm._record_file = RecordWriter(tmp_path / name / harness.SESSIONS_ARTIFACT, sort_keys=True)
        held = _run(harness, algorithm, DAYS[:30])
        records.append((held, (tmp_path / name / harness.SESSIONS_ARTIFACT).read_text()))

    (all_held, plain), (held, file) = records
    assert (all_held, held) == (30, 2)
    # Byte for byte the JSON it would have written, and a paper run still writes.
    assert json.dumps(RecordFile.of_text(file).whole(), separators=(",", ":")) == plain


def test_a_backtest_is_stopped_at_the_size_of_its_file(harness, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(harness, "SESSION_RECORD_MAX_STORED_BYTES", 100_000)
    algorithm = _algorithm(harness, tmp_path, monkeypatch)
    algorithm._decisions, algorithm._record_bytes, algorithm._total_sessions = [], 0, 20
    algorithm._record_file = RecordWriter(tmp_path / harness.SESSIONS_ARTIFACT, sort_keys=True)
    _run(harness, algorithm, DAYS[:20])  # small: 20 sessions of under 1 KB

    algorithm._total_sessions = 5000
    with pytest.raises(RuntimeError, match="over its 5000 sessions, and SigmaRail stores up to 0 MB, so the run was "
                                           "stopped after 20 sessions"):
        algorithm._check_record_size()


# -- its readers --------------------------------------------------------------------------------


def _stored(client, text):
    client.stored = dict.fromkeys(client.stored, text)
    return client


@pytest.mark.parametrize("kept", [False, True], ids=["no copy", "copy"])
def test_run_facts_answer_the_same_from_either_form(tmp_path, monkeypatch, kept):
    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    record = _odd_record()
    plain = _views(_Client(record))
    if kept:
        monkeypatch.setenv("SIGMARAIL_REPORT_CACHE_DIR", str(tmp_path))

    client = _stored(_Client(record), in_parts(record))

    assert json.dumps(_views(client)) == json.dumps(plain)
    assert json.dumps(_views(client)) == json.dumps(plain)


def test_a_trade_is_explained_the_same_from_either_form(monkeypatch):
    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    plain, parts = (get_run_facts(client, RUN, "trade", tickers=["AAA"], entry_session=D1, strategy=STRATEGY)
                    for client in (_Client(trade_record()), _stored(_Client(), in_parts(trade_record()))))

    assert plain["trade"] is not None
    assert parts == plain


@pytest.mark.parametrize("inline", [100_000, 1], ids=["whole", "index"])
@pytest.mark.parametrize("record", [V3_SESSIONS, DIVIDEND_SESSIONS], ids=["orders", "dividend"])
def test_a_report_and_its_accounting_are_the_same_from_either_form(monkeypatch, record, inline):
    monkeypatch.delenv("SIGMARAIL_REPORT_CACHE_DIR", raising=False)
    monkeypatch.setattr("sigmarail.features.backtest_report.REPORT_INLINE_SESSION_BYTES", inline)
    answers = []
    for text in (json.dumps(record), in_parts(record)):
        client = _ReportClient({"v3_sessions": text})
        report = get_backtest_report(client, RUN_ID)
        assert report["artifact_refs"].pop() == {"artifact_type": "v3_sessions", "json_bytes": len(text)}
        assert report["status"] == "completed"
        assert ("inline" in report["v3_sessions"]) is (inline == 1)
        answers.append((report, get_backtest_accounting(client, RUN_ID)))

    assert answers[1] == answers[0]


class _InParts(results._Client):
    def query(self, sql, parameters=None, settings=None):
        found = super().query(sql, parameters, settings)
        stored = "SELECT artifact_json" in sql and "'v3_sessions'" in sql
        return results._Rows([(in_parts(self.record),)]) if stored else found


def test_result_rows_are_built_from_either_form():
    record = results._record()

    (from_plain, lean, _), (from_parts, lean_again, digest) = (
        run_results.read_run(client(record, results._lean()), results.RUN) for client in (results._Client, _InParts))

    assert from_parts == from_plain and lean_again == lean
    assert "decisions" not in from_parts and "slot_records" not in from_parts
    assert digest == hashlib.sha256(in_parts(record).encode()).hexdigest()
