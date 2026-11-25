"""TikTok : Login Kit for Desktop (PKCE, redirection vers 127.0.0.1) + Content Posting API, « Direct Post ».

- Le secret de l'app est exigé pour échanger le code, renouveler et révoquer les jetons : ces trois appels
  passent par le mini-serveur de connexion (relay/). La vidéo, elle, part directement du PC vers TikTok.
- Règles d'audit (Content Sharing Guidelines) respectées par l'écran de publication : pseudo du créateur,
  confidentialité choisie par le streamer sans valeur par défaut, interactions décochées par défaut,
  déclaration de contenu commercial, accord « Music Usage Confirmation », aperçu, accord explicite par clip.
  Juste avant l'envoi (même programmé), on revérifie les droits du créateur ; sans eux, on n'envoie rien.
- Rien n'est ajouté par Peeko à la vidéo ou à la légende (pas de filigrane ni de « fait avec Peeko »).
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode

from .base import Connector
from .oauth import Pending, challenge_hex
from .queue import PublishError

AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com"
SCOPES = "user.info.basic,video.publish"
MIN_CHUNK = 5 * 1024 * 1024
MAX_CHUNK = 64 * 1024 * 1024
CHUNK = 10 * 1024 * 1024
STATUS_TIMEOUT = 15 * 60
PRIVACY_LABELS = {
    "PUBLIC_TO_EVERYONE": "Tout le monde",
    "MUTUAL_FOLLOW_FRIENDS": "Amis",
    "FOLLOWER_OF_CREATOR": "Abonnés",
    "SELF_ONLY": "Moi uniquement",
}
FAIL_REASONS = {
    "spam_risk_too_many_posts": "TikTok : trop de publications aujourd'hui, réessaie demain",
    "spam_risk_user_banned_from_posting": "TikTok : ce compte n'a pas le droit de publier pour l'instant",
    "reached_active_user_cap": "TikTok : limite d'utilisateurs de Peeko atteinte aujourd'hui, réessaie demain",
    "unaudited_client_can_only_post_to_private_accounts":
        "TikTok : l'app Peeko n'est pas encore validée par TikTok (seuls les comptes privés sont acceptés)",
    "privacy_level_option_mismatch": "TikTok : cette confidentialité n'est plus disponible pour ce compte",
    "duration_check_failed": "TikTok : vidéo trop longue pour ce compte",
    "auth_removed": "TikTok : accès retiré par le créateur, reconnecte le compte",
    "access_token_invalid": "TikTok : connexion expirée, reconnecte le compte",
    "scope_not_authorized": "TikTok : autorisation manquante, reconnecte le compte",
}


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) selon les règles de TikTok : morceaux de 5 à 64 Mo,
    le dernier absorbe le reste (jusqu'à 128 Mo) ; un fichier de moins de 64 Mo part d'un bloc."""
    if size <= MAX_CHUNK:
        return size, 1
    return CHUNK, size // CHUNK


def chunk_ranges(size: int) -> list[tuple[int, int]]:
    chunk, count = chunk_plan(size)
    ranges = []
    for index in range(count):
        start = index * chunk
        end = size - 1 if index == count - 1 else start + chunk - 1
        ranges.append((start, end))
    return ranges


class TikTokConnector(Connector):
    name = "tiktok"
    label = "TikTok"

    def client_key(self) -> str:
        return str((self.config().get("tiktok") or {}).get("client_key") or "")

    def configured(self) -> bool:
        return bool(self.client_key() and self.config().get("relay_url"))

    def explain(self, status: int, data: dict) -> str:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        code = error.get("code") or data.get("error")
        if isinstance(code, str) and code in FAIL_REASONS:
            return FAIL_REASONS[code].removeprefix("TikTok : ")
        message = error.get("message") or data.get("error_description") or data.get("message")
        return f"{code or status} {message or ''}".strip()

    # --- connexion ---

    def begin_login(self, port: int) -> str:
        if not self.configured():
            raise PublishError("TikTok n'est pas encore configuré dans cette version de Peeko", retry=False)
        redirect = f"http://127.0.0.1:{port}/oauth/tiktok/callback"
        state, pending = self._logins.begin(self.name, redirect)
        return AUTHORIZE_URL + "?" + urlencode({
            "client_key": self.client_key(),
            "scope": SCOPES,
            "redirect_uri": redirect,
            "state": state,
            "response_type": "code",
            "code_challenge": challenge_hex(pending.verifier),
            "code_challenge_method": "S256",
        })

    async def finish_login(self, pending: Pending, query: dict) -> dict:
        if query.get("error"):
            raise PublishError(f"Connexion TikTok refusée : {query.get('error_description') or query['error']}",
                               retry=False)
        tokens = await self.relay("/tiktok/token", {
            "code": query.get("code", ""), "code_verifier": pending.verifier, "redirect_uri": pending.redirect_uri,
        })
        account = self._tokens(tokens, {})
        self.save_account(account)
        info = await self.creator_info()
        account.update(name=info.get("creator_nickname"), username=info.get("creator_username"),
                       avatar=info.get("creator_avatar_url"))
        self.save_account(account)
        return account

    def _tokens(self, tokens: dict, previous: dict) -> dict:
        if not tokens.get("access_token"):
            raise PublishError(f"TikTok : jeton refusé ({tokens.get('error_description') or tokens})", retry=False)
        now = time.time()
        return {
            **previous,
            "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token") or previous.get("refresh_token"),  # il change à chaque fois
            "expires_at": now + int(tokens.get("expires_in", 7200)),
            "refresh_expires_at": now + int(tokens.get("refresh_expires_in", 0)),
            "id": tokens.get("open_id") or previous.get("id"),
            "connected_at": previous.get("connected_at") or now,
        }

    async def refresh(self, account: dict) -> dict:
        if not account.get("refresh_token"):
            raise PublishError("TikTok : connexion expirée, reconnecte le compte", retry=False)
        tokens = await self.relay("/tiktok/refresh", {"refresh_token": account["refresh_token"]})
        return self._tokens(tokens, account)

    async def disconnect(self) -> None:
        account = self.account()
        if account and account.get("access_token"):
            try:
                await self.relay("/tiktok/revoke", {"token": account["access_token"]})
            except PublishError:
                pass  # hors ligne : on oublie quand même le compte sur ce PC
        self.forget()

    # --- publication ---

    async def creator_info(self) -> dict:
        token = await self.access_token()
        data = await self.request("POST", f"{API}/v2/post/publish/creator_info/query/",
                                  headers={"Authorization": f"Bearer {token}",
                                           "Content-Type": "application/json; charset=UTF-8"})
        self._check(data)
        return data.get("data") or {}

    @staticmethod
    def _check(data: dict) -> None:
        error = data.get("error") or {}
        code = error.get("code") if isinstance(error, dict) else error
        if code and code != "ok":
            message = FAIL_REASONS.get(code) or f"TikTok : {code} {error.get('message', '')}".strip()
            retry = code in ("rate_limit_exceeded", "internal_error")
            raise PublishError(message, retry=retry)

    async def publish(self, video: Path, details: dict, options: dict,
                      progress: Callable[[str, float], None]) -> dict:
        # Règle d'audit : on revérifie juste avant l'envoi, sans jamais remplacer le choix du streamer.
        info = await self.creator_info()
        privacy = options.get("privacy_level")
        if privacy not in (info.get("privacy_level_options") or []):
            raise PublishError(FAIL_REASONS["privacy_level_option_mismatch"], retry=False)
        max_duration = info.get("max_video_post_duration_sec")
        if max_duration and float(details.get("duration") or 0) > float(max_duration):
            raise PublishError(FAIL_REASONS["duration_check_failed"], retry=False)
        size = video.stat().st_size
        chunk, count = chunk_plan(size)
        token = await self.access_token()
        post_info = {
            "title": str(options.get("caption") or "")[:2200],
            "privacy_level": privacy,
            "disable_comment": not options.get("allow_comment", False) or bool(info.get("comment_disabled")),
            "disable_duet": not options.get("allow_duet", False) or bool(info.get("duet_disabled")),
            "disable_stitch": not options.get("allow_stitch", False) or bool(info.get("stitch_disabled")),
            "brand_content_toggle": bool(options.get("branded_content", False)),
            "brand_organic_toggle": bool(options.get("your_brand", False)),
        }
        init = await self.request("POST", f"{API}/v2/post/publish/video/init/", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
        }, json={"post_info": post_info, "source_info": {
            "source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count,
        }})
        self._check(init)
        publish_id, upload_url = init["data"]["publish_id"], init["data"]["upload_url"]
        loop = asyncio.get_running_loop()
        for start, end in chunk_ranges(size):
            body = await loop.run_in_executor(None, self.file_chunks, video, start, end - start + 1)
            await self.request("PUT", upload_url, expect=(200, 201, 206), data=body, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(body)),
                "Content-Range": f"bytes {start}-{end}/{size}",
            })
            progress("upload", (end + 1) / size)
        progress("processing", 1.0)
        post_id = await self.wait_published(publish_id)
        username = (self.account() or {}).get("username")
        url = f"https://www.tiktok.com/@{username}/video/{post_id}" if username and post_id else None
        return {"id": post_id or publish_id, "publish_id": publish_id, "url": url}

    async def wait_published(self, publish_id: str) -> str | None:
        deadline = time.monotonic() + STATUS_TIMEOUT
        while time.monotonic() < deadline:
            await asyncio.sleep(5)
            token = await self.access_token()
            data = await self.request("POST", f"{API}/v2/post/publish/status/fetch/", headers={
                "Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
            }, json={"publish_id": publish_id})
            self._check(data)
            status = (data.get("data") or {}).get("status")
            if status == "PUBLISH_COMPLETE":
                ids = (data.get("data") or {}).get("publicaly_available_post_id") or []
                return str(ids[0]) if ids else None
            if status == "FAILED":
                reason = (data.get("data") or {}).get("fail_reason") or "inconnue"
                raise PublishError(FAIL_REASONS.get(reason, f"TikTok : publication refusée ({reason})"), retry=False)
        raise PublishError("TikTok : toujours en traitement après 15 minutes", retry=False)

    async def composer_info(self) -> dict:
        """Ce dont l'écran de publication a besoin, frais à chaque ouverture (règle d'audit)."""
        info = await self.creator_info()
        return {
            "nickname": info.get("creator_nickname"),
            "username": info.get("creator_username"),
            "avatar": info.get("creator_avatar_url"),
            "privacy_options": [{"value": p, "label": PRIVACY_LABELS.get(p, p)}
                                for p in info.get("privacy_level_options") or []],
            "comment_disabled": bool(info.get("comment_disabled")),
            "duet_disabled": bool(info.get("duet_disabled")),
            "stitch_disabled": bool(info.get("stitch_disabled")),
            "max_duration": info.get("max_video_post_duration_sec"),
        }


__all__ = ["TikTokConnector", "chunk_plan", "chunk_ranges", "math"]
