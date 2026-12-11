"""
ASGI config for project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/3.0/howto/deployment/asgi/
"""

import os
import time

from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application
from django.urls import path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()

from apps.users.authentication import JSONWebTokenCookieMiddleware  # noqa
from apps.websockets.consumers import DefaultGraphqlWsConsumer  # noqa



def _stamp_arrival(app):
    """Note when each HTTP request reached the worker, before it waits for Django's one sync
    thread, so the slow-request log can say how long it queued (#484)."""

    async def stamped(scope, receive, send):
        scope["sigmarail.received"] = time.monotonic()
        return await app(scope, receive, send)

    return stamped


application = ProtocolTypeRouter(
    {
        "http": _stamp_arrival(django_asgi_app),
        "websocket": JSONWebTokenCookieMiddleware(
            URLRouter(
                [
                    path("api/graphql/", DefaultGraphqlWsConsumer.as_asgi()),
                ]
            )
        ),
    }
)
