"""Infos publiques d'une chaîne Kick (API non officielle du site, sans compte)."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import aiohttp

CHANNEL_API = "https://kick.com/api/v2/channels/{slug}"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Peeko/0.1", "Accept": "application/json"}
TIMEOUT = aiohttp.ClientTimeout(total=15)


class KickError(RuntimeError):
    """Message affiché tel quel dans l'interface."""


@dataclass(frozen=True)
class KickChannel:
    slug: str
    username: str
    avatar: str | None
    followers: int | None
    is_live: bool
    category: str | None
    title: str | None

    def to_dict(self) -> dict:
        return asdict(self)


def parse_channel(slug: str, data: dict) -> KickChannel:
    user = data.get("user") or {}
    live = data.get("livestream") or None
    categories = (live or {}).get("categories") or []
    return KickChannel(
        slug=data.get("slug") or slug,
        username=user.get("username") or slug,
        avatar=user.get("profile_pic"),
        followers=data.get("followers_count"),
        is_live=bool(live),
        category=categories[0].get("name") if categories else None,
        title=(live or {}).get("session_title"),
    )


async def fetch_channel(session: aiohttp.ClientSession, slug: str) -> KickChannel:
    try:
        async with session.get(CHANNEL_API.format(slug=slug), headers=HEADERS, timeout=TIMEOUT) as resp:
            if resp.status == 404:
                raise KickError(f"La chaîne Kick « {slug} » n'existe pas")
            if resp.status in (403, 429):
                raise KickError("Kick refuse temporairement la vérification, réessaie dans une minute")
            resp.raise_for_status()
            data = await resp.json(content_type=None)
    except aiohttp.ClientError as exc:
        raise KickError(f"Impossible de joindre Kick : {exc}") from exc
    if not isinstance(data, dict):
        raise KickError("Réponse inattendue de Kick")
    return parse_channel(slug, data)
