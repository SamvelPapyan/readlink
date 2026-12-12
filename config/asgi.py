import os
from urllib.parse import urlsplit

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler
from django.core.asgi import get_asgi_application
from django.urls import path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_app = get_asgi_application()

from books.notes_chat import NotesChat


def same_origin(scope):
    headers = dict(scope.get("headers", []))
    try:
        origin = urlsplit(headers.get(b"origin", b"").decode("latin-1"))
    except ValueError:
        return False
    host = headers.get(b"host", b"").decode("latin-1")
    forwarded_proto = headers.get(b"x-forwarded-proto", b"").split(b",", 1)[0].strip()
    scheme = "https" if scope.get("scheme") == "wss" or forwarded_proto == b"https" else "http"
    return origin.scheme == scheme and bool(host) and origin.netloc.casefold() == host.casefold()


chat = AuthMiddlewareStack(URLRouter([path("ws/notes/", NotesChat.as_asgi())]))


async def notes_websocket(scope, receive, send):
    if not same_origin(scope):
        await send({"type": "websocket.close", "code": 4403})
        return
    await chat(scope, receive, send)


application = ProtocolTypeRouter({
    "http": ASGIStaticFilesHandler(django_app),
    "websocket": AllowedHostsOriginValidator(notes_websocket),
})
