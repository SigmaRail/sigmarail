"""What a connected app may do with a person's account (ADR 0146)."""

import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from graphql import get_named_type, is_abstract_type, is_object_type
from graphql_relay import to_global_id
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.integrations.ai_assistant import app_access
from apps.integrations.ai_assistant.models import ConnectedApp
from apps.multitenancy.constants import TenantUserRole
from apps.multitenancy.models import ActionLog
from apps.sigmarail_bridge.tests.v3_examples import example
from apps.users.authentication import JSONWebTokenChannelsAuthentication
from config.schema import schema

GRAPHQL = "/api/graphql/"
EVERY_CODE = [permission.code for permission in app_access.PERMISSIONS]


@pytest.mark.django_db
class TestEveryFieldIsPlaced:
    """A field added to the schema must be put in a permission or closed before it ships."""

    @pytest.mark.parametrize(
        ("root", "open_fields", "closed_fields"),
        [
            ("query_type", app_access.QUERY_FIELDS, app_access.CLOSED_QUERY_FIELDS),
            ("mutation_type", app_access.MUTATION_FIELDS, app_access.CLOSED_MUTATION_FIELDS),
        ],
    )
    def test_root_fields(self, root, open_fields, closed_fields):
        in_schema = set(getattr(schema.graphql_schema, root).fields)
        assert in_schema - set(open_fields) - closed_fields == set(), "Place these in app_access.py"
        assert (set(open_fields) | closed_fields) - in_schema == set(), "These are no longer in the schema"
        assert set(open_fields) & closed_fields == set()

    def test_every_account_field_an_app_can_reach_exists(self):
        types = schema.graphql_schema.type_map
        for name, fields in app_access.TYPE_FIELDS.items():
            assert set(fields) - set(types[name].fields) == set(), name

    def test_every_type_an_open_field_leads_to_is_placed(self):
        graph = schema.graphql_schema
        todo = [(graph.query_type, field) for field in app_access.QUERY_FIELDS]
        todo += [(graph.mutation_type, field) for field in app_access.MUTATION_FIELDS]
        seen = set()
        while todo:
            parent, field = todo.pop()
            found = get_named_type(parent.fields[field].type)
            for found in graph.get_possible_types(found) if is_abstract_type(found) else [found]:
                if not is_object_type(found) or found.name in seen:
                    continue
                seen.add(found.name)
                if found.name.startswith(app_access.OPEN_TYPE_PREFIXES):
                    todo += [(found, name) for name in found.fields]
                    continue
                assert found.name in app_access.TYPE_FIELDS, f"{parent.name}.{field} leads to {found.name}"
                todo += [(found, name) for name in app_access.TYPE_FIELDS[found.name]]

    def test_every_open_write_is_logged(self):
        assert set(app_access.WRITE_LOG) == set(app_access.MUTATION_FIELDS)

    def test_every_field_uses_a_known_permission(self):
        placed = [app_access.QUERY_FIELDS, app_access.MUTATION_FIELDS, *app_access.TYPE_FIELDS.values()]
        assert {code for fields in placed for code in fields.values()} <= {*EVERY_CODE, app_access.BASIC}


@pytest.fixture
def person(user_factory, tenant_factory, tenant_membership_factory):
    user = user_factory()
    user.tenant_memberships.all().delete()  # a new user starts with a tenant of their own
    tenant = tenant_factory()
    tenant_membership_factory(user=user, tenant=tenant, is_accepted=True)
    user.tenant_gid = to_global_id("TenantType", tenant.pk)
    user.first_tenant = tenant
    return user


@pytest.fixture
def app(person):
    return ConnectedApp.objects.create(user=person, client_id="app-1", name="Claude")


def send(user, app, query, variables=None):
    """One GraphQL request as this app, or as the person's own session when app is None."""
    token = AccessToken.for_user(user)
    if app is not None:
        token[app_access.APP_CLAIM] = getattr(app, "pk", app)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client.post(GRAPHQL, {"query": query, "variables": variables or {}}, format="json").json()


def strategy_hash(ir_id):
    from apps.sigmarail_bridge.models import WorkspaceStrategyReference

    return WorkspaceStrategyReference.objects.get(ir_id=ir_id).content_hash


def messages(body):
    return [error["message"] for error in body.get("errors", [])]


SAVE = """mutation($t: ID!) {
  sigmarailSaveStrategy(tenantId: $t, irId: "s1", title: "Leaders", pipelineDocument: {}, expectedHash: "")
}"""


DEPLOYMENT = {"deployment_id": "d1", "requested_action": "stop", "ir_id": "s1",
              "starting_cash": 100000.0, "account_type": "cash"}
STOP = 'mutation($t: ID!) { sigmarailRequestDeployment(tenantId: $t, action: "stop", deploymentId: "d1") }'


@pytest.fixture
def writes(monkeypatch):
    """Stand in for the write resolvers; what is tested is whether a request reaches them."""
    reached = []

    def stand_in(name, result):
        def resolve(root, info, **args):
            reached.append(name)
            return result

        field = schema.graphql_schema.mutation_type.fields[name]
        monkeypatch.setattr(field, "resolve", resolve)

    stand_in("sigmarailSaveStrategy", {"ok": True, "irId": "s1", "created": True, "written": True})
    stand_in("sigmarailRequestDeployment", {"ok": True, "deployment": DEPLOYMENT})
    stand_in("sigmarailSubmitBacktest", {"ok": False, "code": "X", "message": "Refused."})
    stand_in("sigmarailOverrideValidatorRejection", {"ok": True})
    return reached


@pytest.mark.django_db
class TestWhatAnAppMayDo:
    def test_a_new_app_starts_with_everything_but_organization_settings(self, app):
        assert set(EVERY_CODE) - set(app.permissions) == {"organization.read"}

    def test_basic_details_need_no_permission(self, person, app):
        ConnectedApp.objects.update(permissions=[])
        body = send(person, app, "{ __typename currentUser { __typename email tenants { name } } }")
        assert body.get("errors") is None
        assert body["data"]["currentUser"]["email"] == person.email

    def test_a_switched_off_permission_is_refused_on_the_next_request(self, person, app, writes):
        assert messages(send(person, app, SAVE, {"t": person.tenant_gid})) == []
        ConnectedApp.objects.update(permissions=["market.read"])
        assert messages(send(person, app, SAVE, {"t": person.tenant_gid})) == [
            "Claude isn't allowed to do this: Save strategies and screens is off. "
            "You can turn it on in SigmaRail, in your profile under Connected apps."
        ]
        assert writes == ["sigmarailSaveStrategy"]

    def test_an_alias_or_a_fragment_does_not_hide_a_field(self, person, app, writes):
        ConnectedApp.objects.update(permissions=["market.read"])
        hidden = """mutation($t: ID!) { currentUser: sigmarailSaveStrategy(
            tenantId: $t, irId: "s1", title: "L", pipelineDocument: {}, expectedHash: "") ...More }
            fragment More on ApiMutation { __typename }"""
        hidden = hidden.replace("ApiMutation", schema.graphql_schema.mutation_type.name)
        assert "Save strategies and screens is off" in messages(send(person, app, hidden, {"t": person.tenant_gid}))[0]
        assert writes == []

    def test_listing_methods_needs_see_strategies_and_inserting_one_needs_save(self, person, app):
        listing = """query($t: ID!) { sigmarailStrategyMethods(tenantId: $t, slot: "execution") }"""
        save = """mutation($t: ID!, $d: GenericScalar!) { sigmarailSaveStrategy(
            tenantId: $t, irId: "app-strategy", title: "Buy and hold", pipelineDocument: $d) }"""
        insert = """mutation($t: ID!, $h: String!, $o: GenericScalar!) { sigmarailEditStrategy(
            tenantId: $t, irId: "app-strategy", expectedHash: $h, operations: $o) }"""
        operations = [{"op": "insert_method", "method": "time_stop"}]
        off = (
            "Claude isn't allowed to do this: {} is off. "
            "You can turn it on in SigmaRail, in your profile under Connected apps."
        )
        saved = send(person, app, save, {"t": person.tenant_gid, "d": example("spy-buy-and-hold")})
        first = saved["data"]["sigmarailSaveStrategy"]["irContentHash"]

        ConnectedApp.objects.update(permissions=["strategies.write"])
        assert messages(send(person, app, listing, {"t": person.tenant_gid})) == [
            off.format("See strategies and backtests")
        ]

        ConnectedApp.objects.update(permissions=["strategies.read"])
        body = send(person, app, listing, {"t": person.tenant_gid})
        assert [row["id"] for row in body["data"]["sigmarailStrategyMethods"]["methods"]] == [
            "market_on_open", "pivot_buy_stop_limit", "sell_open",
        ]
        variables = {"t": person.tenant_gid, "h": first, "o": operations}
        assert messages(send(person, app, insert, variables)) == [off.format("Save strategies and screens")]
        assert strategy_hash("app-strategy") == first

        ConnectedApp.objects.update(permissions=["strategies.write"])
        edited = send(person, app, insert, variables)["data"]["sigmarailEditStrategy"]
        assert (edited["ok"], edited["irContentHash"]) == (True, strategy_hash("app-strategy"))
        assert edited["irContentHash"] != first

    def test_each_field_of_one_request_is_checked(self, person, app):
        body = send(person, app, "{ currentUser { email } mySessions { edges { node { id } } } }")
        assert body["data"]["currentUser"]["email"] == person.email
        assert messages(body) == [app_access.CLOSED_MESSAGE]

    def test_a_basic_field_does_not_lead_to_the_members(self, person, app):
        query = "{ allTenants { edges { node { name userMemberships { userEmail } } } } }"
        assert "See organization settings is off" in messages(send(person, app, query))[0]

    def test_an_invitation_token_is_never_given_to_an_app(self, person, app):
        ConnectedApp.objects.update(permissions=EVERY_CODE)
        query = "{ allTenants { edges { node { membership { invitationToken } } } } }"
        assert messages(send(person, app, query)) == [app_access.CLOSED_MESSAGE]

    @pytest.mark.parametrize(("action", "allowed"), [("stop", True), ("start", False), ("stop_and_liquidate", False)])
    def test_an_app_can_only_stop_paper_trading(self, person, app, writes, action, allowed):
        ConnectedApp.objects.update(permissions=EVERY_CODE)
        query = """mutation($t: ID!, $a: String!) {
            sigmarailRequestDeployment(tenantId: $t, action: $a, deploymentId: "d1") }"""
        body = send(person, app, query, {"t": person.tenant_gid, "a": action})
        assert messages(body) == ([] if allowed else [app_access.CLOSED_MESSAGE])
        assert bool(writes) is allowed

    def test_a_stop_tells_only_what_the_app_may_see(self, person, app, writes):
        def stop():
            return send(person, app, STOP, {"t": person.tenant_gid})["data"]["sigmarailRequestDeployment"]["deployment"]

        assert stop() == DEPLOYMENT
        ConnectedApp.objects.update(permissions=["deployments.stop"])
        assert stop() == {"deployment_id": "d1", "requested_action": "stop"}

    @pytest.mark.parametrize("run", ["paper:d1", "  paper:d1"])
    def test_a_paper_deployments_run_facts_need_see_paper_trading(self, person, app, run):
        query = 'query($t: ID!, $r: String!) { runFacts(tenantId: $t, run: $r, view: "summary") }'
        ConnectedApp.objects.update(permissions=["strategies.read"])
        assert messages(send(person, app, query, {"t": person.tenant_gid, "r": run})) == [
            app_access.switched_off_message("Claude", "deployments.read")
        ]
        backtest = send(person, app, query, {"t": person.tenant_gid, "r": "r1"})
        assert backtest["data"]["runFacts"]["code"] == "not_found"

    def test_an_apps_token_works_only_on_graphql(self, person, app):
        token = AccessToken.for_user(person)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_TENANT_ID=person.tenant_gid)
        assert client.get("/api/screens/saved").status_code == 200
        token[app_access.APP_CLAIM] = app.pk
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_TENANT_ID=person.tenant_gid)
        assert client.get("/api/screens/saved").status_code == 401
        scope = {"headers": [(b"cookie", f"{settings.ACCESS_TOKEN_COOKIE}={token}".encode())]}
        assert JSONWebTokenChannelsAuthentication().authenticate(scope) is None

    def test_no_permission_lets_an_app_override_the_validator(self, person, app, writes):
        ConnectedApp.objects.update(permissions=EVERY_CODE)
        query = 'mutation($t: ID!) { sigmarailOverrideValidatorRejection(tenantId: $t, rejectionId: "r", reason: "x") }'
        assert messages(send(person, app, query, {"t": person.tenant_gid})) == [app_access.CLOSED_MESSAGE]
        assert writes == []

    def test_no_permission_lets_an_app_read_the_stored_accounts(self, person, app):
        """Closed even when the person owns the workspace that the accounts belong to (issue 1659)."""
        ConnectedApp.objects.update(permissions=EVERY_CODE)
        person.tenant_memberships.update(role=TenantUserRole.OWNER)
        query = "query($t: ID!) { sigmarailAccounts(tenantId: $t) { refusal snapshotAt accounts { name } } }"
        with override_settings(SIGMARAIL_ACCOUNTS_TENANT_ID=str(person.first_tenant.pk)):
            body = send(person, app, query, {"t": person.tenant_gid})
        assert messages(body) == [app_access.CLOSED_MESSAGE]
        assert not (body.get("data") or {}).get("sigmarailAccounts")

    def test_an_app_cannot_read_or_change_what_apps_may_do(self, person, app):
        ConnectedApp.objects.update(permissions=EVERY_CODE)
        change = "mutation($i: ID!) { updateConnectedApp(id: $i, connected: true) { connectedApp { id } } }"
        assert messages(send(person, app, "{ myConnectedApps { id } }")) == [app_access.CLOSED_MESSAGE]
        assert messages(send(person, app, change, {"i": app.pk})) == [app_access.CLOSED_MESSAGE]
        app.refresh_from_db()
        assert app.permissions == EVERY_CODE

    def test_a_disconnected_app_gets_nothing(self, person, app):
        ConnectedApp.objects.update(disconnected_at=timezone.now())
        assert messages(send(person, app, "{ currentUser { email } }")) == [
            "SigmaRail refused this request because Claude is disconnected. "
            "You can allow it again in SigmaRail, in your profile under Connected apps."
        ]

    def test_an_app_no_row_matches_gets_nothing(self, person, app, user_factory):
        other = user_factory()
        for user, claim in ((person, 10**9), (other, app.pk)):
            body = send(user, claim, "{ currentUser { email } }")
            assert not (body.get("data") or {}).get("currentUser")
            assert messages(body)[0] == app_access.UNKNOWN_APP_MESSAGE

    def test_the_person_is_not_limited_in_their_own_session(self, person, app, writes):
        ConnectedApp.objects.update(permissions=[], disconnected_at=timezone.now())
        assert messages(send(person, None, SAVE, {"t": person.tenant_gid})) == []
        assert not ActionLog.objects.filter(actor_type="AI_AGENT").exists()

    def test_an_app_never_gets_more_than_the_person(self, person, app, tenant_factory):
        ConnectedApp.objects.update(permissions=EVERY_CODE)
        other = to_global_id("TenantType", tenant_factory().pk)
        query = "query($t: ID!) { sigmarailStrategySavedSpecs(tenantId: $t) }"
        assert "You are not a member of this tenant." in messages(send(person, app, query, {"t": other}))[0]

    def test_trying_an_edit_needs_see_strategies_and_saving_it_needs_save(self, person, app):
        save = """mutation($t: ID!, $d: GenericScalar!) { sigmarailSaveStrategy(
            tenantId: $t, irId: "app-strategy", title: "Buy and hold", pipelineDocument: $d) }"""
        trial = """query($t: ID!, $h: String!, $o: GenericScalar!) { sigmarailStrategyTryEdit(
            tenantId: $t, irId: "app-strategy", expectedHash: $h, operations: $o) }"""
        edit = """mutation($t: ID!, $h: String!, $o: GenericScalar!) { sigmarailEditStrategy(
            tenantId: $t, irId: "app-strategy", expectedHash: $h, operations: $o) }"""
        off = (
            "Claude isn't allowed to do this: {} is off. "
            "You can turn it on in SigmaRail, in your profile under Connected apps."
        )
        saved = send(person, app, save, {"t": person.tenant_gid, "d": example("spy-buy-and-hold")})
        first = saved["data"]["sigmarailSaveStrategy"]["irContentHash"]
        variables = {"t": person.tenant_gid, "h": first, "o": [{"op": "set_name", "value": "Mine"}]}

        ConnectedApp.objects.update(permissions=["strategies.write"])
        assert messages(send(person, app, trial, variables)) == [off.format("See strategies and backtests")]

        ConnectedApp.objects.update(permissions=["strategies.read"])
        tried = send(person, app, trial, variables)["data"]["sigmarailStrategyTryEdit"]
        assert (tried["ok"], tried["saved"], tried["base_hash"]) == (True, False, first)
        assert [(c["item"], c["after"]) for c in tried["changes"]] == [("name", "Mine")]
        assert messages(send(person, app, edit, variables)) == [off.format("Save strategies and screens")]
        assert strategy_hash("app-strategy") == first
        assert "sigmarailStrategyTryEdit" not in app_access.WRITE_LOG


@pytest.mark.django_db
class TestActivityLog:
    @pytest.mark.parametrize("bare_id", [False, True])
    def test_a_change_names_the_app_that_made_it(self, person, app, writes, bare_id):
        send(person, app, SAVE, {"t": str(person.first_tenant.pk) if bare_id else person.tenant_gid})
        entry = ActionLog.objects.get(actor_type="AI_AGENT")
        assert (entry.tenant_id, entry.actor_user_id) == (person.first_tenant.pk, person.pk)
        assert (entry.action_type, entry.entity_type, entry.entity_id) == ("CREATE", "strategy", "s1")
        assert (entry.entity_name, entry.metadata["app"]) == ("Leaders", "Claude")

    def test_a_strategy_and_a_screen_an_app_really_saves_are_logged(self, person, app):
        from sigmarail.features.template_catalog import get_template

        strategy = """mutation($t: ID!, $d: GenericScalar!) { sigmarailSaveStrategy(
            tenantId: $t, irId: "app-strategy", title: "Leaders", pipelineDocument: $d) }"""
        screen = """mutation($t: ID!, $d: GenericScalar!) { sigmarailSaveScreen(
            tenantId: $t, screenName: "App screen", spec: $d) }"""
        for query, document in ((strategy, example("liquid-rs-leaders")), (screen, get_template("leaders")["body"])):
            body = send(person, app, query, {"t": person.tenant_gid, "d": document})
            assert "errors" not in body
            assert next(iter(body["data"].values()))["ok"] is True, body
        logged = ActionLog.objects.filter(actor_type="AI_AGENT", tenant=person.first_tenant)
        assert set(logged.values_list("entity_type", "entity_name")) == {
            ("strategy", "Leaders"),
            ("screen", "App screen"),
        }

    def test_a_refused_write_is_not_logged_as_a_change(self, person, app, writes):
        query = """mutation($t: ID!) { sigmarailSubmitBacktest(
            tenantId: $t, irId: "s1", startDate: "2024-01-02", endDate: "2024-02-01", idempotencyKey: "k",
            costAssumptions: {}) }"""
        send(person, app, query, {"t": person.tenant_gid})
        assert writes == ["sigmarailSubmitBacktest"]
        assert not ActionLog.objects.filter(actor_type="AI_AGENT").exists()


@pytest.mark.django_db
class TestAccountSettings:
    LIST = """{ myConnectedApps { id name shared connected firstConnectedAt lastUsedAt
        permissions { code kind title description allowed } } }"""
    CHANGE = """mutation($i: ID!, $p: String, $a: Boolean, $c: Boolean) {
        updateConnectedApp(id: $i, permission: $p, allowed: $a, connected: $c) {
            connectedApp { connected permissions { code allowed } } } }"""

    def test_lists_only_the_persons_own_apps(self, person, app, user_factory):
        ConnectedApp.objects.create(user=user_factory(), client_id="app-1", name="Other")
        apps = send(person, None, self.LIST)["data"]["myConnectedApps"]
        assert [found["name"] for found in apps] == ["Claude"]
        assert [permission["code"] for permission in apps[0]["permissions"]] == EVERY_CODE

    def test_says_which_entry_apps_share(self, person, app):
        ConnectedApp.seen(person, "")
        apps = send(person, None, self.LIST)["data"]["myConnectedApps"]
        assert {a["name"]: a["shared"] for a in apps} == {"Claude": False, "Unidentified app": True}

    def test_changes_one_app_and_leaves_the_others(self, person, app):
        other = ConnectedApp.objects.create(user=person, client_id="app-2", name="ChatGPT")
        ConnectedApp.objects.filter(pk=app.pk).update(permissions=["market.read", "backtests.run"])
        for code, allowed, expected in (
            ("backtests.run", False, ["market.read"]),
            ("strategies.read", True, ["market.read", "strategies.read"]),
        ):
            body = send(person, None, self.CHANGE, {"i": app.pk, "p": code, "a": allowed})
            changed = body["data"]["updateConnectedApp"]["connectedApp"]
            assert [found["code"] for found in changed["permissions"] if found["allowed"]] == expected
        before = other.permissions
        other.refresh_from_db()
        assert other.permissions == before

    def test_disconnects_and_allows_again_with_the_same_permissions(self, person, app):
        ConnectedApp.objects.update(permissions=["market.read"])
        for connected in (False, True):
            body = send(person, None, self.CHANGE, {"i": app.pk, "c": connected})
            assert body["data"]["updateConnectedApp"]["connectedApp"]["connected"] is connected
        app.refresh_from_db()
        assert app.permissions == ["market.read"]

    def test_refuses_an_unknown_permission_and_another_persons_app(self, person, app, user_factory):
        unknown = send(person, None, self.CHANGE, {"i": app.pk, "p": "everything", "a": True})
        assert "There is no permission named everything." in json.dumps(unknown["errors"])
        half = send(person, None, self.CHANGE, {"i": app.pk, "p": "market.read"})
        assert "Send permission and allowed together." in json.dumps(half["errors"])
        off = {"i": app.pk, "p": "market.read", "a": False}
        assert send(user_factory(), None, self.CHANGE, off)["errors"]
        app.refresh_from_db()
        assert "market.read" in app.permissions


@pytest.mark.django_db
class TestTheAppIsRecognised:
    @pytest.fixture
    def call(self, person):
        """Send one MCP request as an app; returns what reached Apollo."""

        def post(method, params=None, client_id="app-1"):
            client = APIClient()
            client.force_authenticate(user=person, token={"gateway": True, "client_id": client_id})
            answer = MagicMock(status_code=200, headers={"content-type": "application/json"})
            answer.json.return_value = {"jsonrpc": "2.0", "id": 1, "result": {}}
            answer.text = json.dumps(answer.json.return_value)
            with patch("apps.integrations.ai_assistant.views.httpx.Client") as http:
                http.return_value.__enter__.return_value.post.return_value = answer
                response = client.post(
                    reverse("ai_assistant_chatgpt_mcp_proxy"),
                    {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                    format="json",
                )
                sent = http.return_value.__enter__.return_value.post.call_args_list
            return response, (sent[0].kwargs if sent else None)

        return post

    def test_the_forwarded_token_names_the_app(self, person, call):
        call("initialize", {"clientInfo": {"name": "claude-ai", "title": "Claude"}})
        _, sent = call("tools/list")
        app = ConnectedApp.objects.get(user=person)
        assert (app.client_id, app.name) == ("app-1", "Claude")
        token = AccessToken(sent["headers"]["Authorization"].removeprefix("Bearer "))
        assert token[app_access.APP_CLAIM] == app.pk

    def test_each_client_is_its_own_app(self, person, call):
        call("tools/list", client_id="app-1")
        call("tools/list", client_id="app-2")
        assert ConnectedApp.objects.filter(user=person).count() == 2

    def test_an_unnamed_client_is_shown_as_unidentified(self, person, call):
        call("initialize", {"clientInfo": {"name": "Something"}}, client_id="")
        assert ConnectedApp.objects.get(user=person).label == "Unidentified app"

    def test_a_disconnected_app_is_refused_before_apollo(self, person, call):
        call("tools/list")
        ConnectedApp.objects.update(disconnected_at=timezone.now(), name="Claude")
        response, sent = call("tools/call", {"name": "introspect", "arguments": {}})
        assert sent is None
        assert "Claude is disconnected" in json.dumps(response.json())

    def test_last_used_is_written_at_most_once_a_minute(self, person):
        app = ConnectedApp.seen(person, "app-1")
        first = app.last_used_at
        assert ConnectedApp.seen(person, "app-1").last_used_at == first
        ConnectedApp.objects.update(last_used_at=first - timedelta(minutes=2))
        assert ConnectedApp.seen(person, "app-1").last_used_at >= first

    @pytest.mark.parametrize("variables", [None, "", "{}", {"limit": 5}, '{"limit": 5}'])
    def test_an_apps_own_request_gets_the_only_tenant(self, person, call, variables):
        arguments = {"query": "query($tenantId: ID!) { x }"}
        if variables is not None:
            arguments["variables"] = variables
        _, sent = call("tools/call", {"name": "execute", "arguments": arguments})
        got = sent["json"]["params"]["arguments"]["variables"]
        assert got["tenantId"] == person.tenant_gid
        assert got.get("limit") == (5 if variables and "limit" in variables else None)

    def test_an_apps_own_request_may_name_its_tenant_or_none(
        self, person, call, tenant_factory, tenant_membership_factory
    ):
        second = tenant_factory()
        tenant_membership_factory(user=person, tenant=second, is_accepted=True)
        second_gid = to_global_id("TenantType", second.pk)
        for arguments in (
            {"query": "x", "variables": {"tenantId": second_gid}},
            {"query": "x", "tenantContext": second_gid},
        ):
            _, sent = call("tools/call", {"name": "execute", "arguments": arguments})
            assert sent["json"]["params"]["arguments"]["variables"]["tenantId"] == second_gid
        _, sent = call("tools/call", {"name": "execute", "arguments": {"query": "{ currentUser { id } }"}})
        assert sent["json"]["params"]["arguments"] == {"query": "{ currentUser { id } }"}


@pytest.mark.django_db
def test_studios_assistant_does_not_get_the_general_tool():
    """It acts with the person's own session, which no app permission limits."""
    from apps.integrations.ai_assistant.views import MCPClient

    client = MCPClient.__new__(MCPClient)
    client.user, client.tenant = None, None
    assert client.check_tool_access("ListSigmaRailStrategies") == (True, None)
    allowed, reason = client.check_tool_access("execute")
    assert not allowed and "named tools" in reason
    assert client.call_tool("execute", {"query": "{ currentUser { id } }"})["permission_denied"] is True


@pytest.mark.django_db
def test_a_signed_out_request_sees_no_apps():
    from rest_framework.test import APIClient

    body = APIClient().post("/api/graphql/", {"query": "{ myConnectedApps { id } }"}, format="json").json()
    assert body.get("errors") and not (body.get("data") or {}).get("myConnectedApps")
