"""Dynamic client registration allowlist for the SigmaRail MCP OAuth gateway."""

from __future__ import annotations

import importlib.util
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
