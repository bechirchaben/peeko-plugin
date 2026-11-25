"""Instagram Reels : « Instagram API with Facebook Login for Business » + envoi « resumable » du fichier local.

- Seul ce parcours permet d'envoyer une vidéo du PC sans l'héberger sur Internet (doc Meta). Il demande un
  compte Instagram professionnel relié à une page Facebook.
- Connexion sans secret : `response_type=token`, Meta met le jeton longue durée dans le fragment (#…) de
  l'adresse de retour. Cette adresse doit être en HTTPS pour une app « Live » : c'est la page
  `oauth/instagram.html` du site de Peeko (docs/site), qui renvoie le fragment vers le moteur local
  (http://127.0.0.1:<port>/oauth/instagram/done). Le port voyage dans le `state`.
- On garde le jeton de la page Facebook (sans date d'expiration quand il vient d'un jeton longue durée).
- Programmation : Peeko appelle `media_publish` à l'heure choisie (Meta n'a pas de paramètre de date).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlencode

from .base import Connector
from .oauth import Pending
from .queue import PublishError

GRAPH_VERSION = "v27.0"
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}"
DIALOG = f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth"
SCOPES = "instagram_basic,instagram_content_publish,pages_show_list,pages_read_engagement,business_management"
STATUS_POLL = 20  # secondes ; Meta conseille ~1 fois par minute, nos clips sont courts
STATUS_TIMEOUT = 10 * 60
CAPTION_MAX = 2200
HASHTAGS_MAX = 30


def trim_caption(caption: str) -> str:
    """Instagram refuse plus de 30 hashtags et 2200 caractères : on coupe les hashtags en trop."""
    words, tags = [], 0
    for word in caption.split(" "):
        if word.startswith("#"):
            tags += 1
            if tags > HASHTAGS_MAX:
                continue
        words.append(word)
    return " ".join(words)[:CAPTION_MAX]


class InstagramConnector(Connector):
    name = "instagram"
    label = "Instagram"

    def app_id(self) -> str:
        return str((self.config().get("meta") or {}).get("app_id") or "")

    def site_url(self) -> str:
        return str(self.config().get("site_url") or "").rstrip("/")

    def configured(self) -> bool:
        return bool(self.app_id() and self.site_url().startswith("https://"))

    def redirect_uri(self) -> str:
        return f"{self.site_url()}/oauth/instagram.html"

    def explain(self, status: int, data: dict) -> str:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        message = error.get("error_user_msg") or error.get("message") or data.get("raw") or ""
        code = error.get("code")
        if code == 190:
            return "connexion expirée, reconnecte le compte"
        if code in (4, 9, 17, 32, 613) or error.get("error_subcode") == 2207042:
            return f"limite de publications atteinte, nouvel essai plus tard ({message})"
        return f"{code or status} {message}".strip()

    # --- connexion ---

    def begin_login(self, port: int) -> str:
        if not self.configured():
            raise PublishError("Instagram n'est pas encore configuré dans cette version de Peeko", retry=False)
        state, _pending = self._logins.begin(self.name, self.redirect_uri())
        return DIALOG + "?" + urlencode({
            "client_id": self.app_id(),
            "display": "page",
            "extras": json.dumps({"setup": {"channel": "IG_API_ONBOARDING"}}),
            "redirect_uri": self.redirect_uri(),
            "response_type": "token",
            "scope": SCOPES,
            "state": f"{port}.{state}",  # la page relais lit le port avant le point
        })

    async def finish_login(self, pending: Pending, query: dict) -> dict:
        if query.get("error"):
            raise PublishError(f"Connexion Instagram refusée : {query.get('error_description') or query['error']}",
                               retry=False)
        user_token = query.get("long_lived_token") or query.get("access_token")
        if not user_token:
            raise PublishError("Instagram : aucun jeton reçu", retry=False)
        pages = await self.request("GET", f"{GRAPH}/me/accounts", params={
            "fields": "id,name,access_token,instagram_business_account{id,username,name,profile_picture_url}",
            "access_token": user_token,
        })
        page = next((p for p in pages.get("data") or [] if p.get("instagram_business_account")), None)
        if page is None:
            raise PublishError(
                "Aucun compte Instagram professionnel relié à une page Facebook n'a été autorisé. "
                "Dans Instagram : Paramètres › Type de compte › Professionnel, puis relie-le à une page.",
                retry=False,
            )
        ig = page["instagram_business_account"]
        account = {
            "access_token": page["access_token"],  # jeton de page : pas d'expiration
            "expires_at": time.time() + 10 * 365 * 86400,
            "id": ig["id"],
            "username": ig.get("username"),
            "name": ig.get("name") or ig.get("username"),
            "avatar": ig.get("profile_picture_url"),
            "page": {"id": page["id"], "name": page.get("name")},
            "connected_at": time.time(),
        }
        self.save_account(account)
        return account

    async def refresh(self, account: dict) -> dict:
        raise PublishError("Instagram : connexion expirée, reconnecte le compte", retry=False)

    async def disconnect(self) -> None:
        account = self.account()
        if account:
            try:  # retire l'autorisation donnée à Peeko côté Facebook
                await self.request("DELETE", f"{GRAPH}/me/permissions",
                                   params={"access_token": account["access_token"]})
            except PublishError:
                pass
        self.forget()

    # --- publication ---

    async def publish(self, video: Path, details: dict, options: dict,
                      progress: Callable[[str, float], None]) -> dict:
        token = await self.access_token()
        account = self.account() or {}
        ig_id = account["id"]
        container = await self.request("POST", f"{GRAPH}/{ig_id}/media", data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": trim_caption(str(options.get("caption") or "")),
            "share_to_feed": "true" if options.get("share_to_feed", True) else "false",
            "access_token": token,
        })
        container_id = container.get("id")
        if not container_id:
            raise PublishError(f"Instagram : conteneur refusé ({container})")
        size = video.stat().st_size
        body = await asyncio.get_running_loop().run_in_executor(None, video.read_bytes)
        await self.request("POST", f"{RUPLOAD}/{container_id}", data=body, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
        })
        progress("processing", 1.0)
        await self.wait_ready(container_id, token)
        published = await self.request("POST", f"{GRAPH}/{ig_id}/media_publish",
                                       data={"creation_id": container_id, "access_token": token})
        media_id = published.get("id")
        link = None
        if media_id:
            info = await self.request("GET", f"{GRAPH}/{media_id}",
                                      params={"fields": "permalink", "access_token": token})
            link = info.get("permalink")
        return {"id": media_id, "url": link}

    async def wait_ready(self, container_id: str, token: str) -> None:
        deadline = time.monotonic() + STATUS_TIMEOUT
        while time.monotonic() < deadline:
            await asyncio.sleep(STATUS_POLL)
            data = await self.request("GET", f"{GRAPH}/{container_id}",
                                      params={"fields": "status_code,status", "access_token": token})
            code = data.get("status_code")
            if code == "FINISHED":
                return
            if code in ("ERROR", "EXPIRED"):
                raise PublishError(f"Instagram : vidéo refusée ({data.get('status') or code})", retry=False)
        raise PublishError("Instagram : toujours en traitement après 10 minutes")

    async def composer_info(self) -> dict:
        account = self.public_account() or {}
        return {"username": account.get("username"), "name": account.get("name"), "avatar": account.get("avatar")}
