"""Direct gateway routes to owner-run host MCP servers (ADR 0028)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

_APP = Path(__file__).resolve().parents[1] / "packages" / "mcp-gateway" / "app.py"
_spec = importlib.util.spec_from_file_location("sigmarail_mcp_gateway_local_routes", _APP)
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)

DEEPVUE = "http://host.docker.internal:8765/mcp"
CHARTMILL = "http://host.docker.internal:8766/mcp"


@pytest.fixture(autouse=True)
def _routes(monkeypatch):
    monkeypatch.setitem(gateway.LOCAL_MCP_ROUTES, "/deepvue/mcp", DEEPVUE)
    monkeypatch.setitem(gateway.LOCAL_MCP_ROUTES, "/chartmill/mcp", CHARTMILL)
    monkeypatch.setattr(gateway, "IDP", "https://idp.example")
    monkeypatch.setattr(gateway, "RESOURCE", "https://turnip.tail850cb1.ts.net")


@pytest.fixture
def proxied(monkeypatch):
    calls: list[dict] = []

    async def fake_proxy(scope, receive, send, url, identity=None, body_override=None):
        calls.append({"url": url, "identity": identity, "method": scope["method"]})
        await gateway._send(send, *gateway._json(200, {"proxied": url}))

    monkeypatch.setattr(gateway, "_proxy", fake_proxy)
    return calls


def _token(monkeypatch, result):
    async def fake_identity(token):
        if isinstance(result, Exception):
            raise result
        return result if token == "good" else None

    monkeypatch.setattr(gateway, "_verified_identity", fake_identity)


def _call(path: str, method: str = "POST", token: str | None = None, query: bytes = b""):
    headers = [(b"content-type", b"application/json")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    scope = {"type": "http", "path": path, "method": method, "headers": headers, "query_string": query}
    messages = [{"type": "http.request", "body": b"{}", "more_body": False}]
    sent: list[dict] = []

    async def receive():
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(gateway.app(scope, receive, send))
    start = sent[0]
    body = b"".join(m.get("body", b"") for m in sent[1:])
    return start["status"], dict(start["headers"]), json.loads(body) if body else None


@pytest.mark.parametrize("route,upstream", [("/deepvue/mcp", DEEPVUE), ("/chartmill/mcp", CHARTMILL)])
@pytest.mark.parametrize("method", ["POST", "GET", "DELETE"])
def test_valid_token_proxies_to_route_upstream(monkeypatch, proxied, route, upstream, method):
    _token(monkeypatch, "signed-identity")
    status, _, body = _call(route, method, token="good")
    assert status == 200 and body == {"proxied": upstream}
    assert proxied == [{"url": upstream, "identity": None, "method": method}]


def test_query_string_is_forwarded(monkeypatch, proxied):
    _token(monkeypatch, "signed-identity")
    _call("/deepvue/mcp", token="good", query=b"a=1")
    assert proxied[0]["url"] == f"{DEEPVUE}?a=1"


@pytest.mark.parametrize("route", ["/deepvue/mcp", "/chartmill/mcp"])
def test_missing_token_challenges_with_route_metadata(proxied, route):
    status, headers, body = _call(route)
    assert status == 401 and body == {"error": "unauthorized"}
    assert f"/.well-known/oauth-protected-resource{route}" in headers[b"www-authenticate"].decode()
    assert proxied == []


def test_invalid_token_is_rejected(monkeypatch, proxied):
    _token(monkeypatch, "signed-identity")
    status, _, body = _call("/chartmill/mcp", token="bad")
    assert status == 401 and body == {"error": "invalid_token"}
    assert proxied == []


def test_identity_provider_failure_is_503(monkeypatch, proxied):
    _token(monkeypatch, RuntimeError("gateway OAuth and identity settings are incomplete"))
    status, _, body = _call("/deepvue/mcp", token="good")
    assert status == 503 and body == {"error": "identity_provider_unavailable"}
    assert proxied == []


def test_other_methods_are_not_allowed(proxied):
    status, headers, _ = _call("/deepvue/mcp", "PUT", token="good")
    assert status == 405 and headers[b"allow"] == b"POST, GET, DELETE"


@pytest.mark.parametrize("route", ["/deepvue/mcp", "/chartmill/mcp"])
def test_route_publishes_protected_resource_metadata(route):
    status, _, body = _call(f"/.well-known/oauth-protected-resource{route}", "GET")
    assert status == 200
    assert body["resource"] == "https://turnip.tail850cb1.ts.net"
    assert body["authorization_servers"] == ["https://idp.example"]


def test_unconfigured_route_is_not_served(monkeypatch, proxied):
    monkeypatch.setitem(gateway.LOCAL_MCP_ROUTES, "/chartmill/mcp", "")
    assert _call("/chartmill/mcp", token="good")[0] == 404
    assert _call("/.well-known/oauth-protected-resource/chartmill/mcp", "GET")[0] == 404
    assert proxied == []


def test_upstream_failure_is_502(monkeypatch):
    _token(monkeypatch, "signed-identity")

    async def failing_proxy(*args, **kwargs):
        raise gateway.httpx.ConnectError("refused")

    monkeypatch.setattr(gateway, "_proxy", failing_proxy)
    status, _, body = _call("/deepvue/mcp", token="good")
    assert status == 502 and body == {"error": "mcp_upstream_unavailable", "route": "/deepvue/mcp"}


def test_vera_route_stays_retired(proxied):
    status, _, body = _call("/mcp", token="good")
    assert status == 410 and "ADR 0019" in body["message"]
    assert proxied == []


def test_sigmarail_route_still_forwards_identity(monkeypatch, proxied):
    _token(monkeypatch, "signed-identity")
    status, _, _ = _call("/sigmarail/mcp", token="good")
    assert status == 200
    assert proxied == [{"url": gateway.UPSTREAM, "identity": "signed-identity", "method": "POST"}]
