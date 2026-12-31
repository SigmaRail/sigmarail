"""The MCP gateway passes on which panel a connection asks for, and nothing else from the query (ADR 0144)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

_APP = Path(__file__).resolve().parents[1] / "packages" / "mcp-gateway" / "app.py"
_spec = importlib.util.spec_from_file_location("sigmarail_mcp_gateway_app_query", _APP)
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)

UPSTREAM = "http://backend.invalid/api/ai-assistant/chatgpt/mcp/"
BODY = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}'


def _call(
    monkeypatch, *, path="/sigmarail/mcp", query=b"", headers=None, identity="signed.assertion", upstream_address=UPSTREAM
):
    """Send one request through the gateway; the sign-in service and SigmaRail MCP are stand-ins."""
    upstream: list[httpx.Request] = []
    checked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        upstream.append(request)
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(b"{}"))

    async def verified(token: str):
        checked.append(token)
        return identity

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        gateway.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    monkeypatch.setattr(gateway, "UPSTREAM", upstream_address)
    monkeypatch.setattr(gateway, "IDP", "https://idp.invalid")
    monkeypatch.setattr(gateway, "_verified_identity", verified)
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "query_string": query,
        "headers": [(b"authorization", b"Bearer synthetic-token")] if headers is None else headers,
    }
    messages = [{"type": "http.request", "body": BODY, "more_body": False}]
    sent: list[dict[str, object]] = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    asyncio.run(gateway.app(scope, receive, send))
    return sent, upstream, checked


@pytest.mark.parametrize("path", ["/sigmarail/mcp", "/"])
def test_app_is_passed_on(monkeypatch, path) -> None:
    sent, upstream, checked = _call(monkeypatch, path=path, query=b"app=strategy-change")
    assert sent[0]["status"] == 200
    assert checked == ["synthetic-token"]
    assert [str(r.url) for r in upstream] == [UPSTREAM + "?app=strategy-change"]
    assert upstream[0].headers["x-mcp-gateway-identity"] == "signed.assertion"
    assert "authorization" not in upstream[0].headers
    assert upstream[0].content == BODY


@pytest.mark.parametrize(
    "query",
    [
        b"app=strategy-change&token=abc",
        b"token=abc&app=strategy-change",
        b"next=https://evil.example/&app=strategy-change&tenant=1&x=app=other",
        b"app=strategy-change&&=&apps=other&app_name=other&APP=other",
    ],
)
def test_every_other_parameter_is_dropped(monkeypatch, query) -> None:
    _, upstream, _ = _call(monkeypatch, query=query)
    assert [str(r.url) for r in upstream] == [UPSTREAM + "?app=strategy-change"]


@pytest.mark.parametrize("query", [b"", b"token=abc", b"tenant=1&next=https://evil.example/", b"app", b"x=app=a"])
def test_a_query_without_app_is_dropped_whole_as_before(monkeypatch, query) -> None:
    sent, upstream, _ = _call(monkeypatch, query=query)
    assert sent[0]["status"] == 200
    assert [str(r.url) for r in upstream] == [UPSTREAM]


@pytest.mark.parametrize(
    "query",
    [
        b"app=",
        b"app=Strategy",
        b"app=strategy_change",
        b"app=-strategy",
        b"app=strategy-",
        b"app=../strategy",
        b"app=a/b",
        b"app=a.b",
        b"app=a%2Fb",
        b"app=a%26token=abc",
        b"app=a+b",
        b"app=a b",
        b"app=a;token=abc",
        b"app=a#b",
        b"app=a?b",
        b"app=a=b",
        b"app=a%0d%0ax-mcp-gateway-identity:forged",
        b"app=a\r\nx-mcp-gateway-identity: forged",
        b"app=a\n",
        b"app=caf\xc3\xa9",
        b"app=" + b"a" * 65,
        b"%61pp=strategy-change",
        b"app[]=strategy-change",
        b"app=one&app=two",
        b"app=one&app=one",
        b"app=one&app=",
    ],
)
def test_an_app_name_that_is_not_plain_is_not_passed_on(monkeypatch, query) -> None:
    sent, upstream, _ = _call(monkeypatch, query=query)
    assert sent[0]["status"] == 200
    assert [str(r.url) for r in upstream] == [UPSTREAM]


@pytest.mark.parametrize("name", ["7", "a" * 64, "a-b", "panel-2"])
def test_the_longest_and_shortest_names_pass(monkeypatch, name) -> None:
    _, upstream, _ = _call(monkeypatch, query=f"app={name}".encode())
    assert [str(r.url) for r in upstream] == [f"{UPSTREAM}?app={name}"]


def test_app_joins_an_upstream_address_that_already_has_a_query(monkeypatch) -> None:
    with_query = UPSTREAM + "?route=mcp"
    _, upstream, _ = _call(monkeypatch, query=b"app=strategy-change&token=abc", upstream_address=with_query)
    assert [str(r.url) for r in upstream] == [with_query + "&app=strategy-change"]


def test_no_sign_in_is_refused_before_anything_is_passed_on(monkeypatch) -> None:
    sent, upstream, checked = _call(monkeypatch, query=b"app=strategy-change", headers=[])
    assert sent[0]["status"] == 401
    assert json.loads(sent[1]["body"]) == {"error": "unauthorized"}
    assert checked == []
    assert upstream == []


def test_a_refused_token_is_refused_before_anything_is_passed_on(monkeypatch) -> None:
    sent, upstream, checked = _call(monkeypatch, query=b"app=strategy-change", identity=None)
    assert sent[0]["status"] == 401
    assert json.loads(sent[1]["body"]) == {"error": "invalid_token"}
    assert checked == ["synthetic-token"]
    assert upstream == []


def test_registration_still_forwards_its_query_unchanged(monkeypatch) -> None:
    """The registration relay is not the MCP route: what it forwards is as before this change."""
    upstream: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        upstream.append(request)
        return httpx.Response(201, headers={"content-type": "application/json"}, stream=httpx.ByteStream(b"{}"))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        gateway.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    monkeypatch.setattr(gateway, "IDP", "https://idp.invalid")
    body = json.dumps({"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "scope": "openid"}).encode()
    scope = {"type": "http", "method": "POST", "path": "/register", "query_string": b"app=one&x=1", "headers": []}
    messages = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        return messages.pop(0)

    async def send(message):
        pass

    asyncio.run(gateway.app(scope, receive, send))
    assert [str(r.url) for r in upstream] == ["https://idp.invalid/register?app=one&x=1"]
