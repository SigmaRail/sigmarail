import graphene
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.users.services.users import get_user_from_resolver
from common.graphql import ratelimit
from .ai_assistant.app_access import PERMISSION_BY_CODE, PERMISSIONS
from .ai_assistant.models import ConnectedApp
from .openai import client


class AppPermissionType(graphene.ObjectType):
    code = graphene.String(required=True)
    kind = graphene.String(required=True, description="read or write.")
    title = graphene.String(required=True)
    description = graphene.String(required=True)
    allowed = graphene.Boolean(required=True)


class ConnectedAppType(graphene.ObjectType):
    """An app that uses SigmaRail as the current person, and what it may do."""

    id = graphene.ID(required=True)
    name = graphene.String(required=True, description="What the app calls itself.")
    shared = graphene.Boolean(
        required=True, description="True when apps SigmaRail can't tell apart use this one entry."
    )
    connected = graphene.Boolean(required=True)
    first_connected_at = graphene.DateTime(required=True)
    last_used_at = graphene.DateTime(required=True)
    permissions = graphene.List(graphene.NonNull(AppPermissionType), required=True)

    @staticmethod
    def resolve_name(app, info):
        return app.label

    @staticmethod
    def resolve_shared(app, info):
        return not app.client_id

    @staticmethod
    def resolve_connected(app, info):
        return app.disconnected_at is None

    @staticmethod
    def resolve_first_connected_at(app, info):
        return app.created_at

    @staticmethod
    def resolve_permissions(app, info):
        return [
            AppPermissionType(
                code=permission.code,
                kind=permission.kind,
                title=permission.title,
                description=permission.description,
                allowed=permission.code in app.permissions,
            )
            for permission in PERMISSIONS
        ]


class Query(graphene.ObjectType):
    my_connected_apps = graphene.List(
        graphene.NonNull(ConnectedAppType),
        required=True,
        description="Every app that has used SigmaRail as the current person, last used first.",
    )

    @staticmethod
    def resolve_my_connected_apps(root, info):
        return ConnectedApp.objects.filter(user=get_user_from_resolver(info))


class UpdateConnectedAppMutation(graphene.Mutation):
    """Change what one app may do, disconnect it, or allow it again."""

    class Arguments:
        id = graphene.ID(required=True)
        permission = graphene.String(description="The one permission to change, by code. The others stay as they are.")
        allowed = graphene.Boolean(description="Whether the app has that permission. Sent together with permission.")
        connected = graphene.Boolean()

    connected_app = graphene.Field(ConnectedAppType)

    @classmethod
    @transaction.atomic
    def mutate(cls, root, info, id, *, permission=None, allowed=None, connected=None):
        if (permission is None) != (allowed is None):
            raise ValidationError({"permission": "Send permission and allowed together."})
        apps = ConnectedApp.objects.select_for_update()
        app = get_object_or_404(apps, pk=id, user=get_user_from_resolver(info))
        changed = []
        if permission is not None:
            if permission not in PERMISSION_BY_CODE:
                raise ValidationError({"permission": f"There is no permission named {permission}."})
            kept = set(app.permissions) - {permission} | ({permission} if allowed else set())
            app.permissions = [code for code in PERMISSION_BY_CODE if code in kept]
            changed.append("permissions")
        if connected is not None and connected != (app.disconnected_at is None):
            app.disconnected_at = None if connected else timezone.now()
            changed.append("disconnected_at")
        if changed:
            app.save(update_fields=changed)
        return cls(connected_app=app)


class GenerateSaasIdeasMutation(graphene.relay.ClientIDMutation):
    class Input:
        keywords = graphene.List(graphene.String)

    response = graphene.String()

    @classmethod
    @ratelimit.ratelimit(key="ip", rate="3/min")
    def mutate_and_get_payload(cls, root, info, keywords):
        # Get raw text response from OpenAI
        try:
            response_text = client.OpenAIClient.get_saas_ideas(keywords)
        except client.OpenAIClientException as e:
            raise Exception(str(e))

        return cls(response=response_text)


class Mutation(graphene.ObjectType):
    generate_saas_ideas = GenerateSaasIdeasMutation.Field()
    update_connected_app = UpdateConnectedAppMutation.Field()
