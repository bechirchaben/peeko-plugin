"""Faux connecteurs pour développer l'écran de publication sans les vraies apps (PEEKO_PUBLISH_MOCK=1).

Ils ne contactent aucune plateforme : connexion immédiate, publication simulée en quelques secondes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from .oauth import Pending
from .queue import PublishError

PROFILES = {
    "youtube": {"name": "Chaîne de démo", "username": "@demo"},
    "instagram": {"name": "Démo", "username": "demo.reels"},
    "tiktok": {"name": "Démo TikTok", "username": "demo.tiktok"},
}


class MockConnector:
    label = ""

    def __init__(self, name: str, vault):
        self.name = name
        self.label = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok"}[name]
        self._vault = vault

    def configured(self) -> bool:
        return True

    def connected(self) -> bool:
        return self._vault.get(self.name) is not None

    def public_account(self) -> dict | None:
        return self._vault.get(self.name)

    def begin_login(self, port: int) -> str:
        self._vault.put(self.name, {**PROFILES[self.name], "connected_at": 0})  # connexion immédiate
        return f"http://127.0.0.1:{port}/oauth/{self.name}/callback?state=mock"

    async def finish_login(self, pending: Pending, query: dict) -> dict:
        return self._vault.get(self.name) or {}

    async def disconnect(self) -> None:
        self._vault.remove(self.name)

    async def composer_info(self) -> dict:
        if self.name == "tiktok":
            return {
                "nickname": "Démo TikTok", "username": "demo.tiktok", "avatar": None,
                "privacy_options": [{"value": "PUBLIC_TO_EVERYONE", "label": "Tout le monde"},
                                    {"value": "MUTUAL_FOLLOW_FRIENDS", "label": "Amis"},
                                    {"value": "SELF_ONLY", "label": "Moi uniquement"}],
                "comment_disabled": False, "duet_disabled": True, "stitch_disabled": False, "max_duration": 600,
            }
        if self.name == "youtube":
            return {"name": "Chaîne de démo", "privacy_options": [
                {"value": "public", "label": "Public"}, {"value": "unlisted", "label": "Non répertoriée"},
                {"value": "private", "label": "Privée"}]}
        return {"username": "demo.reels", "name": "Démo"}

    async def publish(self, video: Path, details: dict, options: dict,
                      progress: Callable[[str, float], None]) -> dict:
        for step in range(5):
            await asyncio.sleep(0.4)
            progress("upload", (step + 1) / 5)
        if options.get("caption", "").startswith("ERREUR"):
            raise PublishError(f"{self.label} : erreur simulée", retry=False)
        scheduled = bool(options.get("publish_at")) and self.name == "youtube"
        return {"id": "demo", "url": f"https://example.com/{self.name}/demo", "scheduled_by_platform": scheduled}
