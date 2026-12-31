"""The assistant's chat holds no database connection while it waits on OpenAI (#1254).

It checks the person's permissions, which reads the database, just before each of those waits.
"""

import json
from types import SimpleNamespace

import pytest
from django.db import connection

from apps.integrations.ai_assistant import views


class _OpenAI:
    """Asks for one tool, then answers; records whether the waiting thread held a connection."""

    def __init__(self):
        self.held = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.held.append(connection.connection is not None)
        call = SimpleNamespace(id="call-1", type="function",
                               function=SimpleNamespace(name="get_documents", arguments="{}"))
        message = (SimpleNamespace(content=None, tool_calls=[call]) if len(self.held) == 1
                   else SimpleNamespace(content="Done", tool_calls=None))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.mark.django_db(transaction=True)
def test_the_chat_holds_no_connection_while_it_waits_on_openai(user, tenant, monkeypatch):
    # A person with no membership has no permission, so the refused tool never reaches the MCP server.
    mcp = views.MCPClient("http://mcp.invalid", user=user, tenant=tenant)
    monkeypatch.setattr(mcp, "list_tools", lambda: [{"name": "get_documents"}, {"name": "get_current_user"}])
    openai = _OpenAI()

    events = list(views.MCPChatView()._stream_chat_response(openai, mcp, "Hello", [], str(tenant.pk)))

    assert openai.held == [False, False]
    done = json.loads(events[-1].split("data: ", 1)[1])
    assert done["iterations"] == 1
    assert [tool["name"] for tool in done["tools_used"]] == ["get_documents"]
