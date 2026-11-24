"""Surveillance du chat Kick pendant une session de capture.

Démarre avec la capture verticale (live ou test) et s'arrête avec elle :
  - lit le chat, l'enregistre dans `chat.jsonl` (pour rejouer le live et régler les seuils sans streamer) ;
  - passe chaque message au détecteur (rires, pics) ;
  - surveille les nouveaux clips Kick créés par les viewers ;
  - chaque moment détecté est envoyé au juge des moments (score combiné avec le micro).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO

import aiohttp

from .capture import CaptureManager
from .config import Settings
from .detector import SENSITIVITY, ChatDetector, laugh_matcher
from .kick import KickError
from .kick_chat import KickChatClient, KickClip, fetch_chatroom, fetch_clips
from .moments import MomentJudge

log = logging.getLogger(__name__)

CLIPS_INTERVAL = 30.0
RETRY_INTERVAL = 30.0


class ChatMonitor:
    def __init__(
        self,
        capture: CaptureManager,
        judge: MomentJudge,
        http: Callable[[], aiohttp.ClientSession],
        settings: Callable[[], Settings],
        clock: Callable[[], float] = time.time,
    ):
        self._judge = judge
        self._http = http
        self._settings = settings
        self._clock = clock
        self._task: asyncio.Task | None = None
        self._file: IO[str] | None = None
        self._client: KickChatClient | None = None
        self.detector: ChatDetector | None = None
        self.state = "off"  # off, disabled, unsupported, no_channel, connecting, connected, error
        self.channel: str | None = None
        self.error: str | None = None
        self.started_at: float | None = None
        capture.add_listener(self)

    # --- état pour l'interface ---

    def status(self) -> dict:
        if self._client is not None and self.state in ("connecting", "connected"):
            self.state = "connected" if self._client.connected else "connecting"
            self.error = self._client.error
        detector = self.detector
        now = self._clock()
        return {
            "state": self.state,
            "channel": self.channel,
            "error": self.error,
            "messages": detector.total if detector else 0,
            "laughs": detector.laughs if detector else 0,
            "per_minute": detector.rate_per_minute(now) if detector else 0,
        }

    # --- cycle de vie (appelé par la capture) ---

    async def session_started(self, session_dir: Path, kind: str) -> None:
        self.session_stopped()
        settings = self._settings()
        self.detector = None
        self.error = None
        if not settings.chat.enabled:
            self.state = "disabled"
            return
        if settings.platform != "kick":
            self.state = "unsupported"  # chat Twitch : plus tard
            return
        if not settings.kick_slug:
            self.state = "no_channel"
            return
        self.started_at = self._clock()
        self.detector = ChatDetector(
            SENSITIVITY[settings.chat.sensitivity], laugh_matcher(settings.chat.laugh_words)
        )
        try:
            self._file = (session_dir / "chat.jsonl").open("a", encoding="utf-8", buffering=1)
        except OSError:
            log.exception("chat.jsonl non créé : le chat ne sera pas enregistré")
        self.state = "connecting"
        self.channel = settings.kick_slug
        self._task = asyncio.create_task(self._run(settings))

    def session_stopped(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        if self._file:
            self._file.close()
            self._file = None
        self._client = None
        if self.state in ("connecting", "connected", "error"):
            self.state = "off"

    # --- lecture ---

    async def _run(self, settings: Settings) -> None:
        slug = settings.kick_slug
        while True:
            try:
                room = await fetch_chatroom(self._http(), slug)
                break
            except KickError as exc:
                self.state, self.error = "error", str(exc)
                log.warning("chat Kick : %s (nouvel essai dans %.0f s)", exc, RETRY_INTERVAL)
                await asyncio.sleep(RETRY_INTERVAL)
        self.channel = room.username
        self.state = "connecting"
        self._client = KickChatClient(self._http(), room, self.on_message)
        tasks = [asyncio.create_task(self._client.run())]
        if settings.chat.kick_clips:
            tasks.append(asyncio.create_task(self._watch_clips(slug)))
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()

    def on_message(self, at: float, user: str, text: str) -> None:
        if self.detector is None:
            return
        message, detection = self.detector.add(at, user, text)
        if self._file:
            line = {"t": round(at, 3), "user": user, "text": text, "laugh": message.laugh}
            try:
                self._file.write(json.dumps(line, ensure_ascii=False) + "\n")
            except OSError:
                log.exception("écriture de chat.jsonl")
        if detection:
            self._judge.submit(detection.reason, detection.time, detection.score, detection.details)

    async def _watch_clips(self, slug: str) -> None:
        seen: set[str] = set()
        warned = False
        while True:
            try:
                for clip in await fetch_clips(self._http(), slug):
                    if clip.id in seen:
                        continue
                    seen.add(clip.id)
                    if self.started_at and clip.created_at >= self.started_at:
                        self._on_clip(clip)
                warned = False
            except KickError as exc:
                if not warned:
                    log.warning("%s", exc)
                    warned = True
            await asyncio.sleep(CLIPS_INTERVAL)

    def _on_clip(self, clip: KickClip) -> None:
        log.info("nouveau clip Kick « %s » par %s", clip.title, clip.creator)
        details = {"title": clip.title, "creator": clip.creator, "duration": clip.duration, "clip_id": clip.id}
        self._judge.submit("kick_clip", clip.moment_time, 1.0, details)
