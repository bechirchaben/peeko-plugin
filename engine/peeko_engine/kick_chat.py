"""Lecture du chat Kick en direct et des clips des viewers, sans compte.

Le chat passe par le WebSocket Pusher utilisé par le site kick.com (non officiel). Kick change parfois
la clé publique : elle peut être remplacée sans recompiler avec la variable d'environnement PEEKO_KICK_PUSHER_KEY.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

import aiohttp

from .kick import HEADERS, TIMEOUT, KickError

log = logging.getLogger(__name__)

PUSHER_KEY = os.environ.get("PEEKO_KICK_PUSHER_KEY", "34bf7a0ff419a2a775b9")
PUSHER_URL = f"wss://ws-us2.pusher.com/app/{PUSHER_KEY}?protocol=7&client=js&version=8.4.0&flash=false"
CHANNEL_API = "https://kick.com/api/v2/channels/{slug}"
CLIPS_API = "https://kick.com/api/v2/channels/{slug}/clips?sort=date&time=day"
PING_INTERVAL = 60.0
MAX_BACKOFF = 60.0

MessageHandler = Callable[[float, str, str], None]


@dataclass(frozen=True)
class ChatRoom:
    username: str
    chatroom_id: int
    channel_id: int


async def fetch_chatroom(session: aiohttp.ClientSession, slug: str) -> ChatRoom:
    try:
        async with session.get(CHANNEL_API.format(slug=slug), headers=HEADERS, timeout=TIMEOUT) as resp:
            if resp.status == 404:
                raise KickError(f"La chaîne Kick « {slug} » n'existe pas")
            resp.raise_for_status()
            data = await resp.json(content_type=None)
        return ChatRoom(
            username=(data.get("user") or {}).get("username") or slug,
            chatroom_id=int(data["chatroom"]["id"]),
            channel_id=int(data["id"]),
        )
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise KickError(f"Impossible de joindre Kick : {exc}") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise KickError("Réponse inattendue de Kick (chat introuvable)") from exc


def parse_chat_event(raw: str) -> tuple[str, str] | None:
    """Renvoie (pseudo, texte) si le message Pusher est un message du chat."""
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    if not str(message.get("event", "")).endswith("ChatMessageEvent"):
        return None
    data = message.get("data")
    try:
        payload = json.loads(data) if isinstance(data, str) else data
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    user = (payload.get("sender") or {}).get("username") or "?"
    return str(user), str(payload.get("content") or "")


class KickChatClient:
    """Connexion au chat, reconnexion automatique. Appelle `on_message(heure, pseudo, texte)`."""

    def __init__(self, session: aiohttp.ClientSession, room: ChatRoom, on_message: MessageHandler):
        self._session = session
        self._room = room
        self._on_message = on_message
        self.connected = False
        self.error: str | None = None

    async def run(self) -> None:
        backoff = 2.0
        while True:
            try:
                await self._connect_once()
                backoff = 2.0
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                self.error = f"Chat Kick déconnecté : {exc or type(exc).__name__}"
                log.warning("%s (nouvel essai dans %.0f s)", self.error, backoff)
            finally:
                self.connected = False
            await asyncio.sleep(backoff)
            backoff = min(MAX_BACKOFF, backoff * 2)

    async def _connect_once(self) -> None:
        async with self._session.ws_connect(PUSHER_URL) as ws:
            for channel in (f"chatrooms.{self._room.chatroom_id}.v2", f"channel.{self._room.channel_id}"):
                await ws.send_json({"event": "pusher:subscribe", "data": {"auth": "", "channel": channel}})
            pinger = asyncio.create_task(self._ping(ws))
            try:
                async for message in ws:
                    if message.type != aiohttp.WSMsgType.TEXT:
                        if message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
                        continue
                    await self._handle(ws, message.data)
            finally:
                pinger.cancel()
        raise aiohttp.ClientConnectionError("connexion fermée par Kick")

    async def _handle(self, ws: aiohttp.ClientWebSocketResponse, raw: str) -> None:
        if '"pusher:ping"' in raw:
            await ws.send_json({"event": "pusher:pong", "data": {}})
            return
        if "subscription_succeeded" in raw:
            if not self.connected:
                log.info("chat Kick de %s connecté", self._room.username)
            self.connected = True
            self.error = None
            return
        if '"pusher:error"' in raw:
            log.warning("erreur Pusher : %s", raw[:200])
            return
        parsed = parse_chat_event(raw)
        if parsed:
            self._on_message(time.time(), *parsed)

    @staticmethod
    async def _ping(ws: aiohttp.ClientWebSocketResponse) -> None:
        while True:
            await asyncio.sleep(PING_INTERVAL)
            await ws.send_json({"event": "pusher:ping", "data": {}})


@dataclass(frozen=True)
class KickClip:
    id: str
    title: str
    creator: str
    duration: float
    created_at: float  # horodatage

    @property
    def moment_time(self) -> float:
        """Heure estimée du moment : milieu du clip, en tenant compte du retard du stream chez le viewer."""
        return self.created_at - VIEWER_LATENCY - self.duration / 2


VIEWER_LATENCY = 5.0


def parse_clip(data: dict) -> KickClip | None:
    try:
        created = datetime.fromisoformat(str(data["created_at"]).replace("Z", "+00:00")).timestamp()
        return KickClip(
            id=str(data["id"]),
            title=str(data.get("title") or ""),
            creator=str((data.get("creator") or {}).get("username") or "?"),
            duration=float(data.get("duration") or 30),
            created_at=created,
        )
    except (KeyError, TypeError, ValueError):
        return None


async def fetch_clips(session: aiohttp.ClientSession, slug: str) -> list[KickClip]:
    try:
        async with session.get(CLIPS_API.format(slug=slug), headers=HEADERS, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise KickError(f"Clips Kick indisponibles : {exc}") from exc
    clips = data.get("clips") if isinstance(data, dict) else None
    if isinstance(clips, dict):  # selon les versions de l'API : {"clips": {"data": [...]}}
        clips = clips.get("data")
    return [clip for clip in (parse_clip(c) for c in clips or [] if isinstance(c, dict)) if clip]


ClipHandler = Callable[[KickClip], Awaitable[None] | None]
