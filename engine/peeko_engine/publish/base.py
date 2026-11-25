"""Socle commun des connecteurs (YouTube, Instagram, TikTok)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

import aiohttp

from .oauth import Pending, PendingLogins, app_config
from .queue import PublishError
from .vault import Vault

log = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=120)
REFRESH_MARGIN = 300  # on renouvelle le jeton 5 minutes avant son expiration


class Connector:
    name = ""
    label = ""

    def __init__(self, vault: Vault, http: Callable[[], aiohttp.ClientSession], logins: PendingLogins):
        self._vault = vault
        self._http = http
        self._logins = logins

    # --- réglages des apps ---

    def config(self) -> dict:
        return app_config()

    def configured(self) -> bool:
        """L'app développeur de Peeko est-elle renseignée pour cette plateforme ?"""
        raise NotImplementedError

    def relay_url(self) -> str:
        url = str(self.config().get("relay_url") or "").rstrip("/")
        if not url.startswith("https://"):
            raise PublishError("Mini-serveur de connexion non configuré (relay_url)", retry=False)
        return url

    # --- compte ---

    def account(self) -> dict | None:
        return self._vault.get(self.name)

    def connected(self) -> bool:
        return self.account() is not None

    def public_account(self) -> dict | None:
        """Ce que l'interface a le droit de voir (jamais les jetons)."""
        account = self.account()
        if not account:
            return None
        return {k: account.get(k) for k in ("name", "username", "avatar", "connected_at", "id")}

    def save_account(self, account: dict) -> None:
        self._vault.put(self.name, account)

    def forget(self) -> None:
        self._vault.remove(self.name)

    # --- connexion ---

    def begin_login(self, port: int) -> str:
        """URL de la page de connexion de la plateforme."""
        raise NotImplementedError

    async def finish_login(self, pending: Pending, query: dict) -> dict:
        raise NotImplementedError

    async def disconnect(self) -> None:
        self.forget()

    async def access_token(self) -> str:
        account = self.account()
        if not account:
            raise PublishError(f"Compte {self.label} non connecté", retry=False)
        if account.get("expires_at", 0) - REFRESH_MARGIN > time.time():
            return account["access_token"]
        account = await self.refresh(account)
        self.save_account(account)
        return account["access_token"]

    async def refresh(self, account: dict) -> dict:
        raise NotImplementedError

    # --- HTTP ---

    async def request(self, method: str, url: str, *, expect=(200,), **kwargs) -> dict:
        try:
            async with self._http().request(method, url, timeout=TIMEOUT, **kwargs) as resp:
                try:
                    data = await resp.json(content_type=None)
                except ValueError:
                    data = {"raw": (await resp.text())[:300]}
                if resp.status not in expect:
                    raise PublishError(f"{self.label} : {self.explain(resp.status, data)}",
                                       retry=resp.status >= 500 or resp.status == 429)
                return data if isinstance(data, dict) else {"data": data}
        except aiohttp.ClientError as exc:
            raise PublishError(f"{self.label} : réseau ({exc.__class__.__name__})") from exc

    def explain(self, status: int, data: dict) -> str:
        return f"erreur {status} {str(data)[:300]}"

    async def relay(self, path: str, payload: dict) -> dict:
        """Appelle le mini-serveur de connexion (qui garde le secret de l'app)."""
        return await self.request("POST", f"{self.relay_url()}{path}", json=payload)

    @staticmethod
    def file_chunks(path: Path, start: int, length: int) -> bytes:
        with path.open("rb") as file:
            file.seek(start)
            return file.read(length)


def caption_for(details: dict, language: str | None = None, limit: int = 2200) -> str:
    """Légende par défaut : titre, description, hashtags (dans la langue principale du clip)."""
    titles, descriptions = details.get("titles") or {}, details.get("descriptions") or {}
    lang = language or next(iter(titles), "en")
    parts = [titles.get(lang, ""), descriptions.get(lang, ""), " ".join(details.get("hashtags") or [])]
    return "\n\n".join(p for p in parts if p).strip()[:limit]
