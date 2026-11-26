"""Alerte de mise à jour : Peeko lit `version.json` sur son site (une fois au démarrage, puis toutes les 12 h).

    {"version": "0.2.0", "url": "https://…/Peeko-Setup-0.2.0.exe", "notes": "…"}

Aucune donnée n'est envoyée (simple lecture d'un fichier public). Sans `site_url` dans apps.json : rien.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable

import aiohttp

from . import __version__
from .publish.oauth import app_config

log = logging.getLogger(__name__)

CHECK_EVERY = 12 * 3600


def parse_version(text: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", str(text))[:3]
    return tuple(int(n) for n in numbers) + (0,) * (3 - len(numbers))


def newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


class UpdateChecker:
    def __init__(self, http: Callable[[], aiohttp.ClientSession]):
        self._http = http
        self.available: dict | None = None
        self._task: asyncio.Task | None = None

    def status(self) -> dict | None:
        return self.available

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            await self.check()
            await asyncio.sleep(CHECK_EVERY)

    async def check(self) -> dict | None:
        site = str(app_config().get("site_url") or "").rstrip("/")
        if not site.startswith("https://"):
            return None
        try:
            timeout = aiohttp.ClientTimeout(total=15)
            async with self._http().get(f"{site}/version.json", timeout=timeout) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None  # hors ligne : on réessaiera plus tard
        if not isinstance(data, dict) or not newer(str(data.get("version", ""))):
            self.available = None
            return None
        url = str(data.get("url") or f"{site}/")
        if not url.startswith("https://"):
            return None
        self.available = {"version": str(data["version"]), "url": url, "notes": str(data.get("notes") or "")[:300]}
        log.info("nouvelle version de Peeko disponible : %s", self.available["version"])
        return self.available
