import json
from importlib import import_module
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.http import JsonResponse
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from redis import Redis
from redis.exceptions import RedisError

from .notes_bot import answer_notes, question_language, reply


@database_sync_to_async
def session_matches_user(session_key, user_id):
    if not session_key:
        return False
    store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=session_key)
    return store.load().get("_auth_user_id") == str(user_id)


def chat_redis():
    return Redis.from_url(settings.NOTES_CHAT_REDIS_URL, decode_responses=True,
                          socket_connect_timeout=2, socket_timeout=2)


def history_key(user_id):
    return f"readlink:notes-chat:v1:{user_id}"


def recent_language(history, fallback):
    languages = dict(settings.LANGUAGES)
    return next((msg["language"] for msg in reversed(history) if msg.get("language") in languages), fallback)


def load_history(redis, user_id):
    return [json.loads(item) for item in redis.lrange(history_key(user_id), 0, -1)]


def chat_history(user_id, language):
    with chat_redis() as redis:
        history = load_history(redis, user_id)
    if history:
        return history
    with translation.override(language):
        welcome = reply(_("Բարև։ Կարող եմ գտնել քո նշումները ըստ ամսաթվի, գրքի կամ բառի։ Ի՞նչ ես ուզում գտնել։"))
    return [{**welcome, "language": language}]


def record_question(user_id, question, fallback_language):
    key = history_key(user_id)
    with chat_redis() as redis:
        language = question_language(question, recent_language(load_history(redis, user_id), fallback_language))
        with translation.override(language):
            answer = {**answer_notes(user_id, question), "language": language}
        user_message = {"role": "user", "text": question, "language": language}
        with redis.pipeline() as pipe:
            pipe.rpush(key, json.dumps(user_message, ensure_ascii=False), json.dumps(answer, ensure_ascii=False))
            pipe.ltrim(key, -60, -1)
            pipe.expire(key, settings.NOTES_CHAT_TTL)
            pipe.execute()
    return answer


def valid_question(value):
    question = value.strip() if isinstance(value, str) else ""
    return question if 0 < len(question) <= 500 else None


def error_event(message):
    return {"type": "error", "text": message}


@never_cache
@require_http_methods(["GET", "POST"])
def notes_chat(request):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({}, status=401)
    try:
        if request.method == "GET":
            return JsonResponse({"type": "history", "messages": chat_history(user.pk, request.LANGUAGE_CODE)})
        question = valid_question(request.POST.get("text"))
        if question is None:
            return JsonResponse(error_event(_("Մուտքագրիր մինչև 500 նիշ պարունակող հարց։")), status=400)
        answer = record_question(user.pk, question, request.LANGUAGE_CODE)
        return JsonResponse({"type": "reply", "message": answer})
    except RedisError:
        return JsonResponse(error_event(_("Չատն այս պահին անհասանելի է։ Փորձիր նորից։")), status=503)


class NotesChat(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated or not user.is_active:
            await self.close(code=4401)
            return
        self.user_id = user.pk
        self.session_key = self.scope["session"].session_key
        query = parse_qs(self.scope["query_string"].decode("ascii", errors="ignore"))
        language = query.get("lang", [settings.LANGUAGE_CODE])[0]
        self.language = language if language in dict(settings.LANGUAGES) else settings.LANGUAGE_CODE
        await self.accept()
        try:
            history = await database_sync_to_async(chat_history)(self.user_id, self.language)
        except RedisError:
            await self.storage_error()
            return
        self.language = recent_language(history, self.language)
        await self.send_event({"type": "history", "messages": history})

    async def receive(self, text_data=None, bytes_data=None):
        data = None
        if text_data and len(text_data) <= 4096:
            try:
                data = json.loads(text_data)
            except ValueError:
                pass
        question = valid_question(data.get("text") if isinstance(data, dict) else None)
        if question is None:
            with translation.override(self.language):
                await self.send_event(error_event(_("Մուտքագրիր մինչև 500 նիշ պարունակող հարց։")))
            return
        if not await session_matches_user(self.session_key, self.user_id):
            await self.close(code=4401)
            return
        try:
            answer = await database_sync_to_async(record_question)(self.user_id, question, self.language)
        except RedisError:
            await self.storage_error()
            return
        self.language = answer["language"]
        await self.send_event({"type": "reply", "message": answer})

    async def send_event(self, data):
        await self.send(text_data=json.dumps(data, ensure_ascii=False))

    async def storage_error(self):
        with translation.override(self.language):
            message = _("Չատն այս պահին անհասանելի է։ Փորձիր նորից։")
        await self.send_event(error_event(message))
        await self.close(code=1011)
