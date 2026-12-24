"""Dynamic client registration allowlist for the SigmaRail MCP OAuth gateway."""

from __future__ import annotations

import base64
import importlib.util
import json
from pathlib import Path

import pytest

_APP = Path(__file__).resolve().parents[1] / "packages" / "mcp-gateway" / "app.py"
_spec = importlib.util.spec_from_file_location("sigmarail_mcp_gateway_app", _APP)
gateway = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gateway)


def _registration(*redirect_uris: str, **extra: object) -> dict[str, object]:
    return {"redirect_uris": list(redirect_uris), "scope": "openid profile email", **extra}


@pytest.mark.parametrize(
    "uri",
    [
        "https://chatgpt.com/connector/oauth/abc_123",
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "https://claude.ai/api/mcp/auth_callback",
        "https://claude.com/api/mcp/auth_callback",
        "http://localhost:53682/callback",
        "http://127.0.0.1:8123/callback",
    ],
)
def test_accepts_known_client_callbacks(uri: str) -> None:
    assert gateway._dcr_rejection(_registration(uri)) is None


@pytest.mark.parametrize(
    "uri",
    [
        "https://evil.example/api/mcp/auth_callback",
        "https://claude.ai.evil.example/api/mcp/auth_callback",
        "https://claude.ai/other_callback",
        "https://claude.ai:8443/api/mcp/auth_callback",
        "http://claude.ai/api/mcp/auth_callback",
        "https://claude.ai/api/mcp/auth_callback?next=https://evil.example",
        "https://claude.ai/api/mcp/auth_callback#frag",
        "https://user@claude.ai/api/mcp/auth_callback",
        "http://localhost/callback",
        "http://localhost:8123/other",
        "https://localhost:8123/callback",
        "http://192.168.1.5:8123/callback",
        "https://chatgpt.com/api/mcp/auth_callback",
    ],
)
def test_rejects_other_callbacks(uri: str) -> None:
    assert gateway._dcr_rejection(_registration(uri)) == "redirect_uri_not_allowed"


def test_rejects_mixed_list_with_one_disallowed_callback() -> None:
    payload = _registration(
        "https://claude.ai/api/mcp/auth_callback", "https://evil.example/callback"
    )
    assert gateway._dcr_rejection(payload) == "redirect_uri_not_allowed"


def test_accepts_offline_access_advertised_by_idp() -> None:
    payload = _registration(
        "https://claude.ai/api/mcp/auth_callback", scope="openid profile email offline_access"
    )
    assert gateway._dcr_rejection(payload) is None


def test_claude_callback_still_enforces_scope_and_grants() -> None:
    uri = "https://claude.ai/api/mcp/auth_callback"
    assert gateway._dcr_rejection(_registration(uri, scope="openid admin")) == "scope"
    assert (
        gateway._dcr_rejection(_registration(uri, grant_types=["client_credentials"]))
        == "grant_types"
    )


def test_rewritten_registration_body_is_forwarded_with_matching_length(monkeypatch) -> None:
    """A public-client ("none") registration is rewritten before relay; the
    forwarded Content-Length must describe the rewritten body, not the original."""
    import asyncio
    import json

    import httpx

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content
        captured["length"] = request.headers.get("content-length")
        return httpx.Response(
            201,
            headers={"content-type": "application/json"},
            stream=httpx.ByteStream(b'{"client_id":"synthetic"}'),
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        gateway.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(gateway, "IDP", "https://idp.invalid")

    original = json.dumps(
        {
            "client_name": "Claude",
            "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": "openid profile email offline_access",
        },
        indent=2,
    ).encode()
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/register",
        "query_string": b"",
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(original)).encode()),
        ],
    }
    messages = [{"type": "http.request", "body": original, "more_body": False}]
    sent: list[dict[str, object]] = []

    async def receive() -> dict[str, object]:
        return messages.pop(0)

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    asyncio.run(gateway.app(scope, receive, send))

    assert sent[0]["status"] == 201
    forwarded = json.loads(captured["body"])
    assert forwarded["token_endpoint_auth_method"] == "client_secret_post"
    assert captured["length"] == str(len(captured["body"]))


@pytest.mark.parametrize("path", ["/mcp", "/mcp/sse"])
def test_retired_vera_routes_answer_gone(path: str) -> None:
    import asyncio
    import json

    scope = {"type": "http", "method": "POST", "path": path, "query_string": b"", "headers": []}
    sent: list[dict[str, object]] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    asyncio.run(gateway.app(scope, receive, send))
    assert sent[0]["status"] == 410
    payload = json.loads(b"".join(m.get("body", b"") for m in sent[1:]))
    assert payload["error"] == "gone"
    assert "/sigmarail/mcp" in payload["message"]
    assert not hasattr(gateway, "LEGACY")


@pytest.mark.parametrize(
    ("client_id", "passed_on"),
    [("app-1", "app-1"), (None, None), ("", None), ("x" * 256, None), (7, None)],
)
def test_assertion_names_the_app_only_when_the_sign_in_service_does(monkeypatch, client_id, passed_on) -> None:
    monkeypatch.setattr(gateway, "IDENTITY_HMAC_SECRET", "synthetic-secret")
    assertion = gateway._identity_assertion(
        {"sub": "userid:1", "email": "person@example.com"}, {"sub": "1", "client_id": client_id}
    )
    encoded = assertion.split(".")[0]
    payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert payload.get("client_id") == passed_on
