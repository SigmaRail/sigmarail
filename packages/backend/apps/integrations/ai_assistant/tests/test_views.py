"""
Tests for AI Assistant views.
"""

import json
import logging

import pytest
import httpx
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework import status
from unittest.mock import patch, MagicMock

from apps.multitenancy.models import TenantMembership


@pytest.mark.django_db
class TestMCPProxyView:
    """Tests for the MCP proxy endpoint."""

    @pytest.fixture(autouse=True)
    def setup(self, user_factory, tenant_factory, tenant_membership_factory):
        self.client = APIClient()
        self.user = user_factory()
        self.tenant = tenant_factory()
        self.membership = tenant_membership_factory(user=self.user, tenant=self.tenant, is_accepted=True)
        self.client.force_authenticate(user=self.user)
        self.url = reverse('ai_assistant_mcp_proxy', kwargs={'tenant_id': str(self.tenant.id)})

    def test_unauthenticated_request_fails(self):
        """Test that unauthenticated requests are rejected."""
        self.client.force_authenticate(user=None)
        response = self.client.post(self.url, {}, format='json')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_unauthorized_tenant_access_fails(self, tenant_factory):
        """Test that users cannot access tenants they don't belong to."""
        other_tenant = tenant_factory()
        url = reverse('ai_assistant_mcp_proxy', kwargs={'tenant_id': str(other_tenant.id)})
        response = self.client.post(url, {'method': 'chat'}, format='json')
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    def test_mcp_proxy_injects_tenant_id(self, mock_client_class):
        """Test that tenant ID is injected into request variables."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'response': 'Test response'}

        mock_client = MagicMock()
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client.post.return_value = mock_response
        mock_client_class.return_value = mock_client

        response = self.client.post(self.url, {'method': 'query', 'variables': {'someParam': 'value'}}, format='json')

        # Verify tenant ID was injected
        call_args = mock_client.post.call_args
        json_data = call_args.kwargs.get('json', {})
        assert json_data['variables']['tenantId'] == str(self.tenant.id)

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    @override_settings(MCP_SERVER_URL='http://test-mcp-server:4000')
    def test_mcp_proxy_uses_correct_url(self, mock_client_class):
        """Test that the proxy uses the configured MCP server URL."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'response': 'Test'}

        mock_client = MagicMock()
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client.post.return_value = mock_response
        mock_client_class.return_value = mock_client

        self.client.post(self.url, {'method': 'chat'}, format='json')

        call_args = mock_client.post.call_args
        assert call_args.args[0].startswith('http://test-mcp-server:4000')


@pytest.mark.django_db
class TestChatGPTMCPProxyView:
    """ChatGPT-facing MCP adapter protocol compatibility."""

    @pytest.fixture(autouse=True)
    def setup(self, user_factory):
        self.client = APIClient()
        self.client.force_authenticate(user=user_factory())
        self.url = reverse('ai_assistant_chatgpt_mcp_proxy')

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    @override_settings(MCP_SERVER_URL='http://test-mcp-server:4000')
    def test_server_discover_reaches_apollo_with_modern_protocol_header(self, mock_client_class):
        """Modern protocol discovery must reach Apollo rather than be downgraded in the adapter."""
        upstream_payload = {
            'jsonrpc': '2.0',
            'id': 'discover-1',
            'result': {
                'resultType': 'complete',
                'supportedVersions': ['2025-11-25', '2026-07-28'],
                'capabilities': {'tools': {}},
                'instructions': 'Upstream workflow schema is authoritative.',
            },
        }
        upstream = httpx.Response(200, json=upstream_payload)

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.post.return_value = upstream
        mock_client_class.return_value = mock_client

        request = {
            'jsonrpc': '2.0',
            'id': 'discover-1',
            'method': 'server/discover',
            'params': {'_meta': {'io.modelcontextprotocol/protocolVersion': '2026-07-28'}},
        }
        response = self.client.post(
            self.url,
            request,
            format='json',
            HTTP_MCP_PROTOCOL_VERSION='2026-07-28',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()['result']['supportedVersions'] == ['2025-11-25', '2026-07-28']
        assert 'get_user_tenants' in response.json()['result']['instructions']
        assert 'GetSigmaRailReadiness' in response.json()['result']['instructions']
        assert 'permission requirement needs clarification' in response.json()['result']['instructions']
        assert 'Upstream workflow schema is authoritative.' in response.json()['result']['instructions']
        args, kwargs = mock_client.post.call_args
        assert args[0] == 'http://test-mcp-server:4000/mcp'
        assert kwargs['json']['method'] == 'server/discover'
        assert kwargs['headers']['Mcp-Protocol-Version'] == '2026-07-28'
        assert kwargs['headers']['Mcp-Method'] == 'server/discover'

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    def test_tools_list_preserves_readiness_tool_and_replaces_tenant_id_with_selector(self, mock_client_class):
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.post.return_value = httpx.Response(
            200,
            json={
                'jsonrpc': '2.0',
                'id': 2,
                'result': {
                    'tools': [
                        {
                            'name': 'GetSigmaRailReadiness',
                            'description': 'Check data readiness and effective permission codes.',
                            'inputSchema': {
                                'type': 'object',
                                'properties': {'tenantId': {'type': 'string'}},
                                'required': ['tenantId'],
                            },
                        }
                    ]
                },
            },
        )
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url,
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list', 'params': {}},
            format='json',
        )

        assert response.status_code == status.HTTP_200_OK
        tool = response.json()['result']['tools'][0]
        assert tool['name'] == 'GetSigmaRailReadiness'
        assert 'tenantId' not in tool['inputSchema']['properties']
        assert 'tenantContext' in tool['inputSchema']['properties']
        assert tool['inputSchema']['required'] == []

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    @override_settings(MCP_SERVER_URL='http://test-mcp-server:4000')
    def test_modern_tool_call_forwards_standard_method_and_name_headers(self, mock_client_class):
        """Modern tool calls include body-matched headers required by Apollo."""
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.post.return_value = httpx.Response(
            200,
            json={'jsonrpc': '2.0', 'id': 2, 'result': {'content': []}},
        )
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url,
            {
                'jsonrpc': '2.0',
                'id': 2,
                'method': 'tools/call',
                'params': {
                    'name': 'GetUserTenants',
                    'arguments': {},
                    '_meta': {
                        'io.modelcontextprotocol/protocolVersion': '2026-07-28',
                        'io.modelcontextprotocol/clientCapabilities': {},
                    },
                },
            },
            format='json',
            HTTP_MCP_PROTOCOL_VERSION='2026-07-28',
        )

        assert response.status_code == status.HTTP_200_OK
        _, kwargs = mock_client.post.call_args
        assert kwargs['headers']['Mcp-Method'] == 'tools/call'
        assert kwargs['headers']['Mcp-Name'] == 'GetUserTenants'

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    def test_initialize_completes_apollo_legacy_handshake(self, mock_client_class):
        """Legacy clients that omit notifications/initialized still get a ready Apollo session."""
        initialize_payload = {
            'jsonrpc': '2.0',
            'id': 1,
            'result': {
                'protocolVersion': '2025-11-25',
                'capabilities': {'tools': {}},
                'serverInfo': {'name': 'Apollo', 'version': '2.2.1'},
            },
        }
        initialize_response = httpx.Response(
            200,
            json=initialize_payload,
            headers={'Mcp-Session-Id': 'apollo-session'},
        )
        notification_response = httpx.Response(202, headers={'content-type': 'application/json'})

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.post.side_effect = [initialize_response, notification_response]
        mock_client_class.return_value = mock_client

        response = self.client.post(
            self.url,
            {
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'initialize',
                'params': {
                    'protocolVersion': '2025-11-25',
                    'capabilities': {},
                    'clientInfo': {'name': 'ChatGPT', 'version': '1'},
                },
            },
            format='json',
            HTTP_MCP_PROTOCOL_VERSION='2025-11-25',
        )

        assert response.status_code == status.HTTP_200_OK
        assert mock_client.post.call_count == 2
        notification = mock_client.post.call_args_list[1]
        assert notification.kwargs['json']['method'] == 'notifications/initialized'
        assert notification.kwargs['headers']['Mcp-Session-Id'] == 'apollo-session'


@pytest.mark.django_db
class TestMCPProxyPassesOnThePanelName:
    """A chat panel is listed only at an address that names it, so one plain name reaches the MCP server (#1502)."""

    @pytest.fixture(autouse=True)
    def setup(self, user_factory):
        self.client = APIClient()
        self.client.force_authenticate(user=user_factory())
        self.url = reverse('ai_assistant_chatgpt_mcp_proxy')

    def _post(self, mock_client_class, query, body):
        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.post.return_value = httpx.Response(
            200, json={'jsonrpc': '2.0', 'id': 1, 'result': {}}, headers={'Mcp-Session-Id': 'session-1'}
        )
        mock_client_class.return_value = mock_client
        response = self.client.post(self.url + query, body, format='json')
        assert response.status_code == status.HTTP_200_OK
        return [call.args[0] for call in mock_client.post.call_args_list]

    @pytest.mark.parametrize(
        'query, upstream_url',
        [
            ('', 'http://test-mcp-server:4000/mcp'),
            ('?app=panel-test', 'http://test-mcp-server:4000/mcp?app=panel-test'),
            ('?x=1&app=strategy-change&appTarget=openai', 'http://test-mcp-server:4000/mcp?app=strategy-change'),
            # Two names, an encoded name, a name with other characters, an empty name: none is passed on.
            ('?app=panel-test&app=strategy-change', 'http://test-mcp-server:4000/mcp'),
            ('?app=panel%2Dtest', 'http://test-mcp-server:4000/mcp'),
            ('?app=Panel-Test', 'http://test-mcp-server:4000/mcp'),
            ('?app=panel-test-', 'http://test-mcp-server:4000/mcp'),
            ('?app=', 'http://test-mcp-server:4000/mcp'),
            ('?appTarget=openai', 'http://test-mcp-server:4000/mcp'),
        ],
    )
    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    @override_settings(MCP_SERVER_URL='http://test-mcp-server:4000')
    def test_only_one_plain_panel_name_reaches_the_mcp_server(self, mock_client_class, query, upstream_url):
        body = {'jsonrpc': '2.0', 'id': 1, 'method': 'prompts/list', 'params': {}}
        assert self._post(mock_client_class, query, body) == [upstream_url]

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    @override_settings(MCP_SERVER_URL='http://test-mcp-server:4000')
    def test_both_requests_that_open_a_session_name_the_panel(self, mock_client_class):
        body = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-11-25'}}
        assert self._post(mock_client_class, '?app=panel-test&other=1', body) == [
            'http://test-mcp-server:4000/mcp?app=panel-test',
            'http://test-mcp-server:4000/mcp?app=panel-test',
        ]


PLAIN = '/mcp'
PANEL_TEST = '/mcp?app=panel-test'
STRATEGY_CHANGE = '/mcp?app=strategy-change'
TEST_URI = 'ui://widget/panel-test#ec65'
CHANGE_URI = 'ui://widget/strategy-change#ac30'
SELECTOR = {
    'type': 'string',
    'description': 'Optional tenant ID from GetUserTenants. Omit for one tenant. '
                   'SigmaRail validates and removes this selector before forwarding.',
}


def _tool(name, description='ordinary', uri=None, tenant=True):
    """A tool as Apollo lists it: a panel's own list puts the panel's resource on each of its tools."""
    schema = {'type': 'object', 'properties': {'tenantId': {'type': 'string'}} if tenant else {}}
    if tenant:
        schema['required'] = ['tenantId']
    tool = {'name': name, 'description': description, 'inputSchema': schema}
    if uri:
        tool['_meta'] = {'ui/resourceUri': uri, 'ui': {'resourceUri': uri, 'visibility': ['model', 'app']}}
    return tool


def _listed(name, description='ordinary', uri=None):
    """The same tool as the person's app sees it."""
    tool = _tool(name, description, uri)
    tool['inputSchema'] = {'type': 'object', 'properties': {'tenantContext': SELECTOR}, 'required': []}
    return tool


class FakeApollo:
    """The MCP server's side of the network: an answer for each address and method, and what it was sent."""

    def __init__(self, sse):
        self.sse = sse
        self.requests = []
        self.answers = {
            (PLAIN, 'tools/list'): {'tools': [_tool('GetSigmaRailReadiness'), _tool('EditSigmaRailStrategy')]},
            (PANEL_TEST, 'tools/list'): {'tools': [
                _tool('GetSigmaRailReadiness'), _tool('EditSigmaRailStrategy'),
                {'name': 'execute', 'inputSchema': {'type': 'object'}, '_meta': {'ui': {'visibility': ['app']}}},
                _tool('ShowSigmaRailPanelTest', 'opens the test', TEST_URI, tenant=False),
                _tool('GetSigmaRailReadiness', 'the read button', TEST_URI),
                _tool('EditSigmaRailStrategy', 'the save button', TEST_URI),
            ]},
            (STRATEGY_CHANGE, 'tools/list'): {'tools': [
                _tool('TrySigmaRailStrategyEdit'),
                _tool('TrySigmaRailStrategyEdit', 'opens the changes', CHANGE_URI),
                _tool('EditSigmaRailStrategy', 'the save button', CHANGE_URI),
            ]},
            (PLAIN, 'resources/list'): {'resources': [{'uri': 'file://guide', 'name': 'guide'}]},
            (PANEL_TEST, 'resources/list'): {'resources': [
                {'uri': 'file://guide', 'name': 'guide'}, {'uri': TEST_URI, 'name': 'panel-test'}]},
            (STRATEGY_CHANGE, 'resources/list'): {'resources': [{'uri': CHANGE_URI, 'name': 'strategy-change'}]},
        }

    def body(self, message):
        """A message as Apollo sends it; its event stream opens with an empty event."""
        if not self.sse:
            return httpx.Response(200, json=message)
        text = f'data: \nid: 0/0\nretry: 3000\n\ndata: {json.dumps(message)}\nid: 1/0\n\n'
        return httpx.Response(200, text=text, headers={'content-type': 'text/event-stream'})

    def __call__(self, request):
        message = json.loads(request.content)
        address = request.url.raw_path.decode()
        self.requests.append((address, message, request))
        answer = self.answers.get((address, message['method']), {'answered_by': address})
        if callable(answer):
            answer = answer(message)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if 'code' in answer:
            return self.body({'jsonrpc': '2.0', 'id': message['id'], 'error': answer})
        return self.body({'jsonrpc': '2.0', 'id': message['id'], 'result': answer})

    @property
    def addresses(self):
        return [address for address, _, _ in self.requests]


@pytest.mark.django_db
class TestPanelsAtTheOrdinaryAddress:
    """A connector whose address names no panel still shows the panels, and keeps every ordinary tool (#1502)."""

    @pytest.fixture(autouse=True, params=[False, True], ids=['json', 'sse'])
    def setup(self, request, monkeypatch, settings, user_factory, tenant_factory, tenant_membership_factory):
        settings.MCP_SERVER_URL = 'http://test-mcp-server:4000'
        self.apollo = FakeApollo(sse=request.param)
        real_client = httpx.Client
        monkeypatch.setattr(
            'apps.integrations.ai_assistant.views.httpx.Client',
            lambda **kwargs: real_client(transport=httpx.MockTransport(self.apollo), **kwargs),
        )
        self.join = lambda: tenant_membership_factory(user=self.user, tenant=tenant_factory(), is_accepted=True)
        self.user = user_factory()
        TenantMembership.objects.filter(user=self.user).delete()  # a new user gets one of their own
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.url = reverse('ai_assistant_chatgpt_mcp_proxy')

    def ask(self, method, params=None, query='', **headers):
        response = self.client.post(
            self.url + query, {'jsonrpc': '2.0', 'id': 7, 'method': method, 'params': params or {}},
            format='json', **headers,
        )
        assert response.status_code == status.HTTP_200_OK
        text = response.content.decode()
        if response['content-type'].startswith('text/event-stream'):
            text = next(line[5:] for line in text.splitlines() if line.startswith('data: {'))
        message = json.loads(text)
        assert message['id'] == 7
        return message

    ORDINARY = [_listed('GetSigmaRailReadiness'), _listed('EditSigmaRailStrategy')]
    TEST_TOOL = _tool('ShowSigmaRailPanelTest', 'opens the test', TEST_URI, tenant=False)
    CHANGE_TOOL = _listed('TrySigmaRailStrategyEdit', 'opens the changes', CHANGE_URI)

    def test_the_tool_list_adds_only_each_panels_opening_tool(self):
        assert self.ask('tools/list')['result'] == {'tools': [*self.ORDINARY, self.TEST_TOOL, self.CHANGE_TOOL]}
        assert self.apollo.addresses == [PLAIN, PANEL_TEST, STRATEGY_CHANGE]

    def test_an_ordinary_tool_of_the_same_name_is_replaced_in_its_place(self):
        self.apollo.answers[PLAIN, 'tools/list'] = {
            'tools': [_tool('TrySigmaRailStrategyEdit'), _tool('GetSigmaRailReadiness')]}
        assert self.ask('tools/list')['result']['tools'] == [
            self.CHANGE_TOOL, _listed('GetSigmaRailReadiness'), self.TEST_TOOL]

    def test_each_panel_is_asked_as_the_same_person_in_the_same_session(self):
        self.ask('tools/list', {'_meta': {'k': 'v'}}, HTTP_MCP_SESSION_ID='session-1',
                 HTTP_MCP_PROTOCOL_VERSION='2026-07-28')
        plain, *panels = [(message, request.headers) for _, message, request in self.apollo.requests]
        assert len(panels) == 2
        assert plain[1]['Mcp-Session-Id'] == 'session-1'
        assert plain[1]['Mcp-Method'] == 'tools/list'
        assert plain[1]['Authorization'].startswith('Bearer ')
        for message, headers in panels:
            assert message == plain[0]
            assert headers == plain[1]

    def test_an_opening_tool_is_called_at_its_panels_address(self):
        self.join()
        for tool, address in (('ShowSigmaRailPanelTest', PANEL_TEST), ('TrySigmaRailStrategyEdit', STRATEGY_CHANGE)):
            self.apollo.requests.clear()
            answer = self.ask('tools/call', {'name': tool, 'arguments': {}}, HTTP_MCP_PROTOCOL_VERSION='2026-07-28')
            assert answer['result'] == {'answered_by': address}
            assert self.apollo.addresses == [address]
            headers = self.apollo.requests[0][2].headers
            assert (headers['Mcp-Method'], headers['Mcp-Name']) == ('tools/call', tool)

    def test_every_other_call_is_one_request_to_the_plain_address(self):
        self.join()
        for name in ('GetUserTenants', 'GetSigmaRailReadiness', 'EditSigmaRailStrategy'):
            self.apollo.requests.clear()
            answer = self.ask('tools/call', {'name': name, 'arguments': {}})
            assert answer['result'] == {'answered_by': PLAIN}
            assert self.apollo.addresses == [PLAIN]

    def test_a_panels_call_carries_the_chosen_organization_and_the_test_needs_none(self):
        from graphql_relay import to_global_id

        self.join()
        chosen = to_global_id('TenantType', str(self.join().tenant_id))
        self.ask('tools/call', {'name': 'TrySigmaRailStrategyEdit', 'arguments': {'tenantContext': chosen}})
        _, message, request = self.apollo.requests.pop()
        assert message['params']['arguments'] == {'tenantId': chosen}
        assert request.headers['X-Tenant-ID'] == chosen

        refused = self.ask('tools/call', {'name': 'TrySigmaRailStrategyEdit', 'arguments': {}})
        assert refused['result']['isError'] is True
        assert self.apollo.requests == []

        shown = self.ask('tools/call', {'name': 'ShowSigmaRailPanelTest', 'arguments': {}})
        assert shown['result'] == {'answered_by': PANEL_TEST}
        _, message, request = self.apollo.requests.pop()
        assert message['params']['arguments'] == {}
        assert 'X-Tenant-ID' not in request.headers

    def test_a_disconnected_app_cannot_open_a_panel(self):
        from django.utils import timezone

        from apps.integrations.ai_assistant.models import ConnectedApp

        self.ask('tools/call', {'name': 'ShowSigmaRailPanelTest', 'arguments': {}})
        ConnectedApp.objects.filter(user=self.user).update(disconnected_at=timezone.now())
        self.apollo.requests.clear()
        refused = self.ask('tools/call', {'name': 'ShowSigmaRailPanelTest', 'arguments': {}})
        assert refused['result']['isError'] is True
        assert self.apollo.requests == []

    def test_an_opening_tool_its_panel_does_not_hold_is_called_as_the_ordinary_tool(self):
        self.join()
        call = {'name': 'TrySigmaRailStrategyEdit', 'arguments': {}}
        self.apollo.answers[STRATEGY_CHANGE, 'tools/call'] = {
            'code': -32602, 'message': 'Tool TrySigmaRailStrategyEdit not found'}
        assert self.ask('tools/call', call)['result'] == {'answered_by': PLAIN}
        assert self.apollo.addresses == [STRATEGY_CHANGE, PLAIN]
        # Any other refusal is the panel's own answer, and is not asked again.
        self.apollo.requests.clear()
        refusal = {'code': -32602, 'message': 'missing field operations'}
        self.apollo.answers[STRATEGY_CHANGE, 'tools/call'] = refusal
        assert self.ask('tools/call', call)['error'] == refusal
        assert self.apollo.addresses == [STRATEGY_CHANGE]

    def test_the_resource_list_adds_each_panels_resource(self):
        assert self.ask('resources/list')['result'] == {'resources': [
            {'uri': 'file://guide', 'name': 'guide'}, {'uri': TEST_URI, 'name': 'panel-test'},
            {'uri': CHANGE_URI, 'name': 'strategy-change'}]}
        assert self.apollo.addresses == [PLAIN, PANEL_TEST, STRATEGY_CHANGE]

    @pytest.mark.parametrize('uri, address', [
        (TEST_URI, PANEL_TEST), (CHANGE_URI, STRATEGY_CHANGE), ('ui://widget/panel-test-2#1', PLAIN),
        ('ui://widget/other#1', PLAIN), ('file://guide', PLAIN),
    ])
    def test_a_panels_resource_is_read_at_its_address(self, uri, address):
        answer = self.ask('resources/read', {'uri': uri}, HTTP_MCP_PROTOCOL_VERSION='2026-07-28')
        assert answer['result'] == {'answered_by': address}
        assert self.apollo.addresses == [address]
        assert self.apollo.requests[0][2].headers['Mcp-Name'] == uri

    @pytest.mark.parametrize('failure', [
        httpx.ReadTimeout('slow'),
        httpx.ConnectError('refused'),
        httpx.Response(500, text='broken'),
        httpx.Response(200, text='not JSON'),
        httpx.Response(200, text='data: {broken\n\n', headers={'content-type': 'text/event-stream'}),
        {'code': -32600, 'message': 'App panel-test not found'},
        {'tools': 'none', 'resources': 'none'},
        {'tools': [None, _tool('GetSigmaRailReadiness', uri=TEST_URI)], 'resources': [None, {'uri': 5}]},
        # The opening tool without the panel's own resource would open nothing.
        {'tools': [_tool('ShowSigmaRailPanelTest'), _tool('ShowSigmaRailPanelTest', uri=CHANGE_URI)],
         'resources': []},
    ], ids=['timeout', 'connect', 'status', 'not-json', 'broken-sse', 'error', 'shape', 'no-tool', 'no-resource'])
    def test_a_panel_that_fails_is_left_out_and_logged(self, failure, caplog):
        self.apollo.answers[PANEL_TEST, 'tools/list'] = self.apollo.answers[PANEL_TEST, 'resources/list'] = failure
        with caplog.at_level(logging.WARNING, logger='apps.integrations.ai_assistant.views'):
            tools = self.ask('tools/list')['result']['tools']
            resources = self.ask('resources/list')['result']['resources']
        assert tools == [*self.ORDINARY, self.CHANGE_TOOL]
        assert [resource['uri'] for resource in resources] == ['file://guide', CHANGE_URI]
        assert [record.getMessage().split(':')[0] for record in caplog.records] == [
            'Chat panel panel-test left out of tools/list', 'Chat panel panel-test left out of resources/list']

    def test_the_wait_for_panels_is_bounded(self, monkeypatch):
        """A panel request gets 3 seconds, and none starts once 5 have gone."""
        now = [100.0]
        monkeypatch.setattr('apps.integrations.ai_assistant.views.time.monotonic', lambda: now[0])

        def slow(message):
            now[0] += 2.5
            return {'tools': [], 'nextCursor': str(now[0])}

        self.apollo.answers[PANEL_TEST, 'tools/list'] = slow
        assert self.ask('tools/list')['result']['tools'] == self.ORDINARY
        assert self.apollo.addresses == [PLAIN, PANEL_TEST, PANEL_TEST]
        timeouts = [request.extensions['timeout']['read'] for _, _, request in self.apollo.requests]
        assert timeouts == [60.0, 3.0, 2.5]

    def test_a_failed_ordinary_list_is_returned_without_asking_the_panels(self):
        error = {'code': -32603, 'message': 'broken'}
        self.apollo.answers[PLAIN, 'tools/list'] = error
        assert self.ask('tools/list')['error'] == error
        assert self.apollo.addresses == [PLAIN]

    def test_a_request_the_mcp_server_refuses_for_its_method_is_passed_on(self):
        self.apollo = lambda request: httpx.Response(400, json={'error': 'bad method'})
        response = self.client.post(self.url, {'jsonrpc': '2.0', 'id': 7, 'method': ['tools/list']}, format='json')
        assert (response.status_code, json.loads(response.content)) == (400, {'error': 'bad method'})

    def _pages(self, message):
        """The ordinary tools on two pages, the second with a tool that a panel replaces."""
        if message['params'].get('cursor') == 'p2':
            return {'tools': [_tool('TrySigmaRailStrategyEdit'), _tool('EditSigmaRailStrategy')]}
        return {'tools': [_tool('GetSigmaRailReadiness')], 'nextCursor': 'p2'}

    def test_the_pages_of_a_list_are_joined_so_no_tool_appears_twice(self):
        self.apollo.answers[PLAIN, 'tools/list'] = self._pages
        opening = self.apollo.answers[PANEL_TEST, 'tools/list']
        self.apollo.answers[PANEL_TEST, 'tools/list'] = lambda message: (
            opening if message['params'].get('cursor') == 'b' else {'tools': [], 'nextCursor': 'b'})
        assert self.ask('tools/list')['result'] == {'tools': [
            _listed('GetSigmaRailReadiness'), self.CHANGE_TOOL, _listed('EditSigmaRailStrategy'), self.TEST_TOOL]}

    def test_a_list_whose_next_page_fails_is_returned_as_it_came(self):
        self.apollo.answers[PLAIN, 'tools/list'] = lambda message: (
            httpx.Response(500) if 'cursor' in message['params'] else self._pages(message))
        assert self.ask('tools/list')['result'] == {
            'tools': [_listed('GetSigmaRailReadiness')], 'nextCursor': 'p2'}
        # The app then asks for the next page itself: that is one ordinary request.
        self.apollo.answers[PLAIN, 'tools/list'] = self._pages
        self.apollo.requests.clear()
        assert self.ask('tools/list', {'cursor': 'p2'})['result'] == {
            'tools': [_listed('TrySigmaRailStrategyEdit'), _listed('EditSigmaRailStrategy')]}
        assert self.apollo.addresses == [PLAIN]

    def test_an_address_that_names_a_panel_is_passed_on_as_before(self):
        self.join()
        query = '?app=panel-test'
        names = [tool['name'] for tool in self.ask('tools/list', query=query)['result']['tools']]
        assert names == [
            'GetSigmaRailReadiness', 'EditSigmaRailStrategy', 'execute', 'ShowSigmaRailPanelTest',
            'GetSigmaRailReadiness', 'EditSigmaRailStrategy']
        self.ask('resources/list', query=query)
        self.ask('resources/read', {'uri': CHANGE_URI}, query=query)
        self.ask('tools/call', {'name': 'TrySigmaRailStrategyEdit', 'arguments': {}}, query=query)
        assert self.apollo.addresses == [PANEL_TEST] * 4


@pytest.mark.django_db
class TestMCPChatView:
    """Tests for the high-level chat endpoint."""

    @pytest.fixture(autouse=True)
    def setup(self, user_factory, tenant_factory, tenant_membership_factory):
        self.client = APIClient()
        self.user = user_factory()
        self.tenant = tenant_factory()
        self.membership = tenant_membership_factory(user=self.user, tenant=self.tenant, is_accepted=True)
        self.client.force_authenticate(user=self.user)
        self.url = reverse('ai_assistant_chat', kwargs={'tenant_id': str(self.tenant.id)})

    def test_chat_requires_message(self):
        """Test that chat endpoint requires a message."""
        response = self.client.post(self.url, {}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'error' in response.data

    @patch('apps.integrations.ai_assistant.views.MCPClient')
    @patch('apps.integrations.ai_assistant.views.MCPChatView.get_openai_client')
    def test_chat_returns_streaming_response(self, mock_get_openai, mock_mcp_class):
        """Test that chat endpoint returns SSE streaming response."""
        # Mock OpenAI client
        mock_openai = MagicMock()
        mock_get_openai.return_value = mock_openai

        # Mock OpenAI completion response
        mock_choice = MagicMock()
        mock_choice.message.tool_calls = None
        mock_choice.message.content = 'You have 5 active projects.'
        mock_completion = MagicMock()
        mock_completion.choices = [mock_choice]
        mock_openai.chat.completions.create.return_value = mock_completion

        # Mock MCP client
        mock_mcp = MagicMock()
        mock_mcp.list_tools.return_value = []
        mock_mcp.get_user_permissions.return_value = set()
        mock_mcp_class.return_value = mock_mcp

        response = self.client.post(self.url, {'message': 'How many active projects?'}, format='json')

        # Should return streaming response
        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'] == 'text/event-stream'

        # Read streaming content
        content = b''.join(response.streaming_content).decode('utf-8')
        # Should contain SSE events with content
        assert 'event:' in content or 'data:' in content


@pytest.mark.django_db
class TestMCPHealthView:
    """Tests for the MCP health check endpoint."""

    @pytest.fixture(autouse=True)
    def setup(self, user_factory):
        self.client = APIClient()
        self.user = user_factory()
        self.client.force_authenticate(user=self.user)
        self.url = reverse('ai_assistant_health')

    def test_health_check_requires_auth(self):
        """Test that health check requires authentication."""
        self.client.force_authenticate(user=None)
        response = self.client.get(self.url)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch('apps.integrations.ai_assistant.views.httpx.Client')
    def test_health_check_returns_healthy(self, mock_client_class):
        """Test health check returns healthy when MCP server is up."""
        mock_response = MagicMock()
        mock_response.status_code = 200

        mock_client = MagicMock()
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client.get.return_value = mock_response
        mock_client_class.return_value = mock_client

        response = self.client.get(self.url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['status'] == 'healthy'
