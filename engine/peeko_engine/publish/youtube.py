"""YouTube Shorts : OAuth « Desktop app » (PKCE, retour sur 127.0.0.1) + envoi « resumable » (videos.insert).

- Le secret d'une app de bureau n'est pas confidentiel pour Google : il peut être dans Peeko (apps.json).
- Une vidéo verticale de moins de 3 minutes devient un Short automatiquement.
- Programmation : `status.privacyStatus=private` + `status.publishAt` ; YouTube la publie lui-même.
- Règles YouTube respectées par l'écran de publication : accord explicite par clip, choix de confidentialité
  visible, lien vers les Conditions d'utilisation de YouTube.
- Quota : 100 envois par jour pour tout le projet Google de Peeko (tous les streamers ensemble), d'où la
  demande d'augmentation à faire avant la sortie publique (voir docs/validation/youtube.md).
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from .base import Connector
from .oauth import Pending, challenge_s256
from .queue import PublishError

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SCOPES = "https://www.googleapis.com/auth/youtube.upload openid profile"
CHUNK = 8 * 1024 * 1024  # multiple de 256 Ko
PRIVACY = ("public", "unlisted", "private")
GAMING_CATEGORY = "20"


def clean_text(text: str, limit_chars: int | None = None, limit_bytes: int | None = None) -> str:
    """YouTube refuse « < » et « > » ; le titre fait 100 caractères, la description 5000 octets."""
    value = re.sub(r"[<>]", "", text or "").strip()
    if limit_chars:
        value = value[:limit_chars]
    if limit_bytes:
        while len(value.encode("utf-8")) > limit_bytes:
            value = value[:-1]
    return value


def tags_for(hashtags: list[str]) -> list[str]:
    """Tags sans « # », 500 caractères en tout (virgules comprises)."""
    tags, total = [], 0
    for tag in hashtags:
        word = tag.lstrip("#")
        cost = len(word) + (1 if tags else 0)
        if word and total + cost <= 500:
            tags.append(word)
            total += cost
    return tags


class YouTubeConnector(Connector):
    name = "youtube"
    label = "YouTube"

    def client(self) -> dict:
        return self.config().get("google") or {}

    def configured(self) -> bool:
        return bool(self.client().get("client_id"))

    def explain(self, status: int, data: dict) -> str:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        reasons = [e.get("reason") for e in error.get("errors") or [] if isinstance(e, dict)]
        if "quotaExceeded" in reasons or "uploadLimitExceeded" in reasons:
            return "limite d'envois du jour atteinte, nouvel essai demain"
        if status == 401 or data.get("error") == "invalid_grant":
            return "connexion expirée, reconnecte le compte"
        return f"{status} {error.get('message') or data.get('error_description') or data.get('error') or ''}".strip()

    # --- connexion ---

    def begin_login(self, port: int) -> str:
        if not self.configured():
            raise PublishError("YouTube n'est pas encore configuré dans cette version de Peeko", retry=False)
        redirect = f"http://127.0.0.1:{port}/oauth/youtube/callback"
        state, pending = self._logins.begin(self.name, redirect)
        return AUTHORIZE_URL + "?" + urlencode({
            "client_id": self.client()["client_id"],
            "redirect_uri": redirect,
            "response_type": "code",
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge_s256(pending.verifier),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        })

    async def finish_login(self, pending: Pending, query: dict) -> dict:
        if query.get("error"):
            raise PublishError(f"Connexion YouTube refusée : {query['error']}", retry=False)
        payload = {
            "client_id": self.client()["client_id"],
            "code": query.get("code", ""),
            "code_verifier": pending.verifier,
            "grant_type": "authorization_code",
            "redirect_uri": pending.redirect_uri,
        }
        if self.client().get("client_secret"):
            payload["client_secret"] = self.client()["client_secret"]
        tokens = await self.request("POST", TOKEN_URL, data=payload)
        if "youtube.upload" not in str(tokens.get("scope", "")):
            raise PublishError("YouTube : coche l'autorisation « Gérer vos vidéos YouTube » pour publier",
                               retry=False)
        account = self._tokens(tokens, {"connected_at": time.time()})
        self.save_account(account)
        account.update(await self.profile(account["access_token"]))
        self.save_account(account)
        return account

    def _tokens(self, tokens: dict, previous: dict) -> dict:
        if not tokens.get("access_token"):
            raise PublishError("YouTube : jeton refusé", retry=False)
        return {
            **previous,
            "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token") or previous.get("refresh_token"),
            "expires_at": time.time() + int(tokens.get("expires_in", 3600)),
        }

    async def profile(self, token: str) -> dict:
        """Nom et image de la chaîne ; à défaut, ceux du compte Google."""
        headers = {"Authorization": f"Bearer {token}"}
        try:
            data = await self.request("GET", f"{API}/channels", params={"part": "snippet", "mine": "true"},
                                      headers=headers)
            items = data.get("items") or []
            if items:
                snippet = items[0].get("snippet") or {}
                return {"id": items[0].get("id"), "name": snippet.get("title"),
                        "username": snippet.get("customUrl"),
                        "avatar": ((snippet.get("thumbnails") or {}).get("default") or {}).get("url")}
        except PublishError:
            pass  # youtube.upload seul ne suffit peut-être pas pour channels.list : on prend le compte Google
        info = await self.request("GET", USERINFO_URL, headers=headers)
        return {"name": info.get("name"), "avatar": info.get("picture"), "id": info.get("sub")}

    async def refresh(self, account: dict) -> dict:
        if not account.get("refresh_token"):
            raise PublishError("YouTube : connexion expirée, reconnecte le compte", retry=False)
        payload = {"client_id": self.client()["client_id"], "grant_type": "refresh_token",
                   "refresh_token": account["refresh_token"]}
        if self.client().get("client_secret"):
            payload["client_secret"] = self.client()["client_secret"]
        try:
            tokens = await self.request("POST", TOKEN_URL, data=payload)
        except PublishError as exc:
            raise PublishError("YouTube : connexion expirée ou retirée, reconnecte le compte", retry=False) from exc
        return self._tokens(tokens, account)

    async def disconnect(self) -> None:
        account = self.account()
        if account:
            try:
                await self.request("POST", REVOKE_URL, data={"token": account.get("refresh_token")
                                                                       or account.get("access_token")})
            except PublishError:
                pass
        self.forget()

    # --- publication ---

    def metadata(self, details: dict, options: dict) -> dict:
        privacy = options.get("privacy")
        if privacy not in PRIVACY:
            raise PublishError("YouTube : choisis la confidentialité de la vidéo", retry=False)
        status: dict = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
        publish_at = options.get("publish_at")
        if publish_at and privacy == "public":
            moment = datetime.fromisoformat(publish_at)
            if moment.timestamp() > time.time() + 120:  # programmation native : YouTube publiera lui-même
                status = {**status, "privacyStatus": "private", "publishAt": moment.isoformat()}
        return {
            "snippet": {
                "title": clean_text(str(options.get("title") or "Clip"), limit_chars=100),
                "description": clean_text(str(options.get("description") or ""), limit_bytes=5000),
                "tags": tags_for(details.get("hashtags") or []),
                "categoryId": GAMING_CATEGORY,
            },
            "status": status,
        }

    async def publish(self, video: Path, details: dict, options: dict,
                      progress: Callable[[str, float], None]) -> dict:
        body = self.metadata(details, options)
        size = video.stat().st_size
        token = await self.access_token()
        session = await self._start(token, body, size)
        loop = asyncio.get_running_loop()
        offset, result = 0, None
        while offset < size:
            length = min(CHUNK, size - offset)
            data = await loop.run_in_executor(None, self.file_chunks, video, offset, length)
            end = offset + length - 1
            try:
                async with self._http().put(session, data=data, headers={
                    "Authorization": f"Bearer {await self.access_token()}",
                    "Content-Length": str(length), "Content-Range": f"bytes {offset}-{end}/{size}",
                }) as resp:
                    if resp.status in (200, 201):
                        result = await resp.json(content_type=None)
                        offset = size
                    elif resp.status == 308:
                        received = resp.headers.get("Range", "")
                        offset = int(received.split("-")[-1]) + 1 if received else 0
                    elif resp.status == 404:
                        raise PublishError("YouTube : session d'envoi expirée, nouvel essai")
                    elif resp.status >= 500:
                        await asyncio.sleep(5)
                        offset = await self._resume_offset(session, size)
                    else:
                        raise PublishError(f"YouTube : {self.explain(resp.status, await resp.json(content_type=None))}",
                                           retry=False)
            except PublishError:
                raise
            except Exception:  # coupure réseau : on demande à YouTube où il en est
                await asyncio.sleep(5)
                offset = await self._resume_offset(session, size)
            progress("upload", min(1.0, offset / size))
        video_id = (result or {}).get("id")
        if not video_id:
            raise PublishError(f"YouTube : réponse inattendue {str(result)[:200]}")
        return {"id": video_id, "url": f"https://youtube.com/shorts/{video_id}",
                "scheduled_by_platform": "publishAt" in body["status"]}

    async def _start(self, token: str, body: dict, size: int) -> str:
        async with self._http().post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                                     json=body, headers={
                                         "Authorization": f"Bearer {token}",
                                         "X-Upload-Content-Length": str(size),
                                         "X-Upload-Content-Type": "video/mp4",
                                     }) as resp:
            if resp.status != 200 or "Location" not in resp.headers:
                data = await resp.json(content_type=None) if resp.content_length != 0 else {}
                raise PublishError(f"YouTube : {self.explain(resp.status, data or {})}",
                                   retry=resp.status >= 500)
            return resp.headers["Location"]

    async def _resume_offset(self, session: str, size: int) -> int:
        async with self._http().put(session, headers={
            "Authorization": f"Bearer {await self.access_token()}", "Content-Range": f"bytes */{size}",
            "Content-Length": "0",
        }) as resp:
            if resp.status == 308:
                received = resp.headers.get("Range", "")
                return int(received.split("-")[-1]) + 1 if received else 0
            if resp.status == 404:
                raise PublishError("YouTube : session d'envoi expirée, nouvel essai")
            return 0

    async def composer_info(self) -> dict:
        account = self.public_account() or {}
        return {"name": account.get("name"), "avatar": account.get("avatar"),
                "privacy_options": [{"value": "public", "label": "Public"},
                                    {"value": "unlisted", "label": "Non répertoriée"},
                                    {"value": "private", "label": "Privée"}]}
