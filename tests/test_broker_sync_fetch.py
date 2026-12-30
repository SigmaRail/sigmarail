"""``sigmarail.broker_sync fetch``: what is saved, what counts as failed, and what is never shown (issue #1659)."""

from __future__ import annotations

import json
import stat
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from sigmarail.broker_sync import bundle, cli, fetch

NOW = datetime(2026, 12, 29, 21, 30, 0, 123456, tzinfo=timezone.utc)
ACCOUNT = {
    "id": "acct-1",
    "name": "Private name",
    "brokerage_authorization": "conn-1",
    "sync_status": {"holdings": {"initial_sync_completed": True, "last_successful_sync": "2026-12-28T22:00:00Z"}},
}
USER = {"user_id": "user-1", "user_secret": "SECRET"}


class ApiException(Exception):
    def __init__(self, status, headers=None):
        super().__init__("GET /accounts?userSecret=SECRET acct-1 1234.56")
        self.status, self.headers = status, headers


class Api:
    """SnapTrade's account calls. An answer that is an exception is raised; a list of answers is given in turn."""

    def __init__(self, **answers):
        self.answers = {
            "list_user_accounts": [ACCOUNT],
            "list_brokerage_authorizations": [{"id": "conn-1", "disabled": False}],
            "get_account_activities": {"data": [], "pagination": {"total": 0}},
            "get_all_account_positions": {"results": []},
            "get_user_account_balance": [],
            "get_user_account_orders": [],
            "get_account_balance_history": {"history": []},
            **answers,
        }
        self.calls = []

    def __getattr__(self, name):
        def call(**arguments):
            self.calls.append((name, arguments))
            answer = self.answers[name]
            if isinstance(answer, tuple):
                answer, self.answers[name] = answer[0], answer[1:]
            if isinstance(answer, Exception):
                raise answer
            return SimpleNamespace(body=answer)

        return call


def _client(api):
    return SimpleNamespace(account_information=api, connections=api)


def _fetch(api, sleep=lambda seconds: None, now=NOW):
    return fetch.fetch(_client(api), USER, now=now, sleep=sleep)


def test_a_fetch_keeps_each_answer_as_snaptrade_gave_it():
    activity = {"id": "a1", "amount": -12.5}
    order = {"brokerage_order_id": "o1"}
    api = Api(
        get_account_activities={"data": [activity], "pagination": {"total": 1}},
        get_user_account_orders=[order],
    )

    assert _fetch(api) == {
        "version": 2,
        "fetched_at": "2026-12-29T21:30:00.123000+00:00",
        "accounts": {"status": "ok", "rows": [ACCOUNT]},
        "by_account": {
            "acct-1": {
                "activities": {"status": "ok", "rows": [activity]},
                "positions": {"status": "ok", "rows": []},
                "balances": {"status": "ok", "rows": []},
                "orders": {"status": "ok", "rows": [order]},
                "balance_history": {"status": "ok", "rows": []},
            }
        },
    }
    # Unasked, SnapTrade gives 30 days of orders.
    assert dict(api.calls)["get_user_account_orders"]["days"] == 90


def test_activities_are_read_to_the_last_page():
    pages = (
        {"data": [{"id": "a1"}, {"id": "a2"}], "pagination": {"total": 3}},
        {"data": [{"id": "a3"}], "pagination": {"total": 3}},
    )
    api = Api(get_account_activities=pages)

    rows = _fetch(api)["by_account"]["acct-1"]["activities"]["rows"]

    assert [row["id"] for row in rows] == ["a1", "a2", "a3"]
    assert [call["offset"] for name, call in api.calls if name == "get_account_activities"] == [0, 2]


@pytest.mark.parametrize(
    "request_name, method, answer, error",
    [
        ("balance_history", "get_account_balance_history", ApiException(500), "ApiException 500"),
        ("positions", "get_all_account_positions", None, "the answer has no results"),
        ("balances", "get_user_account_balance", None, "the answer is not a list of rows"),
        ("orders", "get_user_account_orders", [{"status": "FILLED"}], "a row has no brokerage_order_id"),
        (
            "activities",
            "get_account_activities",
            ({"data": [{"id": "a1"}], "pagination": {"total": 2}}, ApiException(502)),
            "ApiException 502",
        ),
        (
            "activities",
            "get_account_activities",
            ({"data": [{"id": "a1"}], "pagination": {"total": 2}}, {"data": [], "pagination": {"total": 2}}),
            "the pages hold fewer rows than SnapTrade counts",
        ),
        (
            "activities",
            "get_account_activities",
            {"data": [{"id": "a1"}]},
            "SnapTrade does not say how many activities there are",
        ),
    ],
)
def test_a_failed_or_partial_answer_is_saved_as_failed_and_the_rest_is_kept(request_name, method, answer, error):
    saved = _fetch(Api(**{method: answer}))

    requests = dict(saved["by_account"]["acct-1"])
    assert requests.pop(request_name) == {"status": "failed", "error": error}
    assert {one["status"] for one in requests.values()} == {"ok"}
    lines, complete = fetch.summary(saved)
    assert not complete
    assert f"{request_name}: failed for 1 account(s) ({error})" in lines


def test_an_account_snaptrade_cannot_read_is_not_an_empty_account():
    account = {
        "id": "acct-1",
        "sync_status": {"holdings": {"holdings_unavailable": True}, "transactions": {"initial_sync_completed": False}},
    }

    requests = _fetch(Api(list_user_accounts=[account]))["by_account"]["acct-1"]

    assert {name: one["status"] for name, one in requests.items()} == {
        "activities": "failed",
        "positions": "failed",
        "balances": "failed",
        "orders": "ok",
        "balance_history": "ok",
    }


def _synced(at):
    return {**ACCOUNT, "sync_status": {"holdings": {"last_successful_sync": at}}}


DISABLED = {"list_brokerage_authorizations": [{"id": "conn-1", "disabled": True}]}


@pytest.mark.parametrize(
    "answers, error",
    [
        (DISABLED, "the connection is disabled"),
        ({"list_brokerage_authorizations": ApiException(500)}, "SnapTrade does not say whether the connection works"),
        (
            {
                **DISABLED,
                "list_user_accounts": [{**ACCOUNT, "sync_status": {"holdings": {"holdings_unavailable": True}}}],
            },
            "the connection is disabled",
        ),
        ({"list_brokerage_authorizations": []}, "SnapTrade does not say whether the connection works"),
        ({"list_user_accounts": [_synced(None)]}, "SnapTrade gives no time for its last holdings sync"),
        (
            {"list_user_accounts": [{"id": "acct-1", "brokerage_authorization": "conn-1"}]},
            "SnapTrade gives no time for its last holdings sync",
        ),
        # 04:59 UTC on the 28th is still the 27th in New York.
        (
            {"list_user_accounts": [_synced("2026-12-28T04:59:00Z")]},
            "the last holdings sync is before the last completed weekday",
        ),
    ],
)
def test_holdings_that_are_not_known_to_be_current_are_failed(answers, error):
    saved = _fetch(Api(**answers))

    requests = saved["by_account"]["acct-1"]
    assert requests["positions"] == requests["balances"] == {"status": "failed", "error": error}
    assert [requests[name]["status"] for name in ("activities", "orders", "balance_history")] == ["ok"] * 3
    lines, complete = fetch.summary(saved)
    assert (lines[-1], complete) == ("accounts whose holdings are out of date: 1", False)


@pytest.mark.parametrize(
    "now, synced, status",
    [
        (NOW, "2026-12-28T05:00:00Z", "ok"),
        (NOW, "2026-12-28", "ok"),
        # On a Monday, and on the Sunday before it, the last completed weekday is the Friday.
        (datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc), "2026-12-25T21:00:00Z", "ok"),
        (datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc), "2026-12-25T21:00:00Z", "ok"),
        (datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc), "2026-12-24T21:00:00Z", "failed"),
    ],
)
def test_holdings_count_as_current_from_the_last_completed_weekday(now, synced, status):
    saved = _fetch(Api(list_user_accounts=[_synced(synced)]), now=now)

    assert saved["by_account"]["acct-1"]["positions"]["status"] == status


@pytest.mark.parametrize("answer", [ApiException(410), [], [{"id": "acct-1"}, {"id": "acct-1"}]])
def test_without_the_account_list_the_fetch_failed(answer):
    saved = _fetch(Api(list_user_accounts=answer))

    assert saved["accounts"]["status"] == "failed"
    assert saved["by_account"] == {}
    assert fetch.summary(saved)[1] is False


def test_a_rate_limit_is_waited_out_and_only_so_often():
    waits = []
    answers = (ApiException(429, {"Retry-After": "7"}), ApiException(429), [{"currency": {"code": "USD"}}])
    saved = _fetch(Api(get_user_account_balance=answers), sleep=waits.append)
    assert saved["by_account"]["acct-1"]["balances"]["status"] == "ok"
    assert waits == [7, 30]

    waits.clear()
    saved = _fetch(Api(get_user_account_balance=ApiException(429, {"Retry-After": "900"})), sleep=waits.append)
    assert saved["by_account"]["acct-1"]["balances"]["error"] == "ApiException 429"
    assert waits == [65, 65, 65]


def _credentials(monkeypatch, tmp_path, **config):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    monkeypatch.setenv("SNAPTRADE_CONFIG_PATH", str(path))
    for name in ("CLIENT_ID", "CONSUMER_KEY", "USER_ID", "USER_SECRET"):
        monkeypatch.delenv(f"SNAPTRADE_{name}", raising=False)


def test_an_environment_variable_wins_over_the_config_file(monkeypatch, tmp_path):
    _credentials(monkeypatch, tmp_path, client_id="c", consumer_key="k", user_id="u", user_secret="s")
    monkeypatch.setenv("SNAPTRADE_USER_ID", "from-env")

    assert fetch._credentials() == ("c", "k", "from-env", "s")


def test_missing_credentials_are_named_and_none_is_shown(monkeypatch, tmp_path, capsys):
    _credentials(monkeypatch, tmp_path, client_id="CLIENT", consumer_key="KEY")

    assert cli.main(["fetch", "--out", str(tmp_path / "out")]) == 1

    assert capsys.readouterr() == ("", "Missing SnapTrade credentials: SNAPTRADE_USER_ID, SNAPTRADE_USER_SECRET.\n")


@pytest.fixture
def at_now(monkeypatch):
    """The command reads the clock; hold it at NOW, so the fixtures' sync times stay current."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(cli, "datetime", Clock)


def test_the_command_saves_an_owner_only_file_and_shows_only_counts(monkeypatch, tmp_path, capsys, at_now):
    api = Api(get_account_balance_history=ApiException(500))
    monkeypatch.setattr(fetch, "build_client", lambda: (_client(api), USER))
    out = tmp_path / "new" / "out"

    assert cli.main(["fetch", "--out", str(out)]) == 1

    saved = out / bundle.FILE_NAME
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    text = saved.read_text()
    assert json.loads(text)["by_account"]["acct-1"]["balance_history"]["error"] == "ApiException 500"
    assert "SECRET" not in text and "1234.56" not in text
    assert capsys.readouterr() == (
        "accounts: 1\nactivities: 0 rows\npositions: 0 rows\nbalances: 0 rows\norders: 0 rows\n"
        "balance_history: 0 rows\nbalance_history: failed for 1 account(s) (ApiException 500)\n"
        "accounts whose holdings are out of date: 0\n",
        "",
    )


@pytest.mark.parametrize("git", ["folder", "worktree file"])
def test_a_folder_in_a_git_checkout_is_refused_before_snaptrade_is_asked(monkeypatch, tmp_path, capsys, git):
    monkeypatch.setattr(fetch, "build_client", lambda: pytest.fail("SnapTrade was asked"))
    (tmp_path / ".git").mkdir() if git == "folder" else (tmp_path / ".git").write_text("gitdir: elsewhere")

    assert cli.main(["fetch", "--out", str(tmp_path / "a" / "b")]) == 1

    assert "inside a git checkout" in capsys.readouterr().err
    assert not (tmp_path / "a").exists()


def test_a_saved_fetch_is_never_overwritten(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(fetch, "build_client", lambda: pytest.fail("SnapTrade was asked"))
    (tmp_path / bundle.FILE_NAME).write_text("earlier")

    assert cli.main(["fetch", "--out", str(tmp_path)]) == 1

    assert (tmp_path / bundle.FILE_NAME).read_text() == "earlier"


def test_an_unexpected_error_is_named_and_its_text_is_not_shown(monkeypatch, tmp_path, capsys):
    def fail():
        raise ValueError("SECRET acct-1")

    monkeypatch.setattr(fetch, "build_client", fail)

    assert cli.main(["fetch", "--out", str(tmp_path / "out")]) == 1

    assert capsys.readouterr() == ("", "Stopped: ValueError\n")


def test_fetch_needs_no_clickhouse_driver(monkeypatch, tmp_path, at_now):
    monkeypatch.setitem(sys.modules, "sigmarail.database", None)
    monkeypatch.setitem(sys.modules, "clickhouse_connect", None)
    monkeypatch.setattr(fetch, "build_client", lambda: (_client(Api()), USER))

    assert cli.main(["fetch", "--out", str(tmp_path / "out")]) == 0
