import json
from importlib import import_module
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.utils import translation
from django.utils.translation import gettext as _
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .notes_bot import answer_notes, question_language, reply


@database_sync_to_async
def session_matches_user(session_key, user_id):
    if not session_key:
        return False
    store = import_module(settings.SESSION_ENGINE).SessionStore(session_key=session_key)
    return store.load().get("_auth_user_id") == str(user_id)


def bot_answer(user_id, question, language):
    with translation.override(language):
        return {**answer_notes(user_id, question), "language": language}


class NotesChat(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated or not user.is_active:
            await self.close(code=4401)
            return
        self.user_id = user.pk
        self.key = f"readlink:notes-chat:v1:{user.pk}"
        self.session_key = self.scope["session"].session_key
        query = parse_qs(self.scope["query_string"].decode("ascii", errors="ignore"))
        language = query.get("lang", [settings.LANGUAGE_CODE])[0]
        self.language = language if language in dict(settings.LANGUAGES) else settings.LANGUAGE_CODE
        self.redis = Redis.from_url(settings.NOTES_CHAT_REDIS_URL, decode_responses=True,
                                    socket_connect_timeout=2, socket_timeout=2)
        await self.accept()
        try:
            history = [json.loads(item) for item in await self.redis.lrange(self.key, 0, -1)]
        except RedisError:
            await self.storage_error()
            return
        recent_language = next((msg["language"] for msg in reversed(history)
                                if msg.get("language") in dict(settings.LANGUAGES)), self.language)
        self.language = recent_language
        with translation.override(self.language):
            welcome = reply(_("Բարև։ Կարող եմ գտնել քո նշումները ըստ ամսաթվի, գրքի կամ բառի։ Ի՞նչ ես ուզում գտնել։"))
        await self.send_event({"type": "history", "messages": history or [{**welcome, "language": self.language}]})

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data or len(text_data) > 4096:
            await self.send_event({"type": "error", "text": self.localized_error()})
            return
        try:
            data = json.loads(text_data)
        except ValueError:
            data = None
        question = data.get("text") if isinstance(data, dict) else None
        if not isinstance(question, str) or not question.strip() or len(question.strip()) > 500:
            await self.send_event({"type": "error", "text": self.localized_error()})
            return
        if not await session_matches_user(self.session_key, self.user_id):
            await self.close(code=4401)
            return

        question = question.strip()
        language = question_language(question, self.language)
        user_message = {"role": "user", "text": question, "language": language}
        answer = await database_sync_to_async(bot_answer)(self.user_id, question, language)
        try:
            async with self.redis.pipeline() as pipe:
                pipe.rpush(self.key, json.dumps(user_message, ensure_ascii=False), json.dumps(answer, ensure_ascii=False))
                pipe.ltrim(self.key, -60, -1)
                pipe.expire(self.key, settings.NOTES_CHAT_TTL)
                await pipe.execute()
        except RedisError:
            await self.storage_error()
            return
        self.language = language
        await self.send_event({"type": "reply", "message": answer})

    async def send_event(self, data):
        await self.send(text_data=json.dumps(data, ensure_ascii=False))

    def localized_error(self):
        with translation.override(self.language):
            return _("Մուտքագրիր մինչև 500 նիշ պարունակող հարց։")

    async def storage_error(self):
        with translation.override(self.language):
            message = _("Չատն այս պահին անհասանելի է։ Փորձիր նորից։")
        await self.send_event({"type": "error", "text": message})
        await self.close(code=1011)

    async def disconnect(self, code):
        if hasattr(self, "redis"):
            await self.redis.aclose()
