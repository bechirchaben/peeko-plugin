"""Publication façon « CrossPost » : un écran par clip validé, les 3 plateformes cochées, un clic.

Tant que les apps Peeko ne sont pas validées par Google, Meta et TikTok, la publication automatique est
« bientôt disponible » : désactivée par défaut (`"auto_publish": true` dans apps.json, ou PEEKO_AUTO_PUBLISH=1,
pour l'activer). En attendant, tout reste sur le PC : le streamer publie lui-même, Peeko l'aide (textes à
copier, fichier à retrouver) et il coche les plateformes où le clip est en ligne.

Règles communes aux plateformes (exigées pour leurs validations) :
- accord explicite du streamer pour CHAQUE clip (bouton « Publier » / « Programmer » + case d'accord) ;
- confidentialité choisie et visible ; légendes modifiables avant l'envoi ;
- TikTok : confidentialité sans valeur par défaut, interactions décochées par défaut, contenu commercial
  déclaré, accord « Music Usage Confirmation » ; droits du créateur revérifiés juste avant l'envoi.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import aiohttp

from .base import caption_for
from .instagram import InstagramConnector
from .oauth import PendingLogins, app_config
from .queue import PLATFORMS, PublishError, PublishQueue, next_slot, read_details, write_details
from .tiktok import TikTokConnector
from .vault import Vault
from .youtube import YouTubeConnector

log = logging.getLogger(__name__)


class Publisher:
    def __init__(self, config_dir: Path, http: Callable[[], aiohttp.ClientSession],
                 validated: Callable[[], Path], live: Callable[[], bool], slots: Callable[[], list[str]]):
        self.vault = Vault(config_dir / "accounts.bin")
        self.logins = PendingLogins()
        self.connectors = {
            "youtube": YouTubeConnector(self.vault, http, self.logins),
            "instagram": InstagramConnector(self.vault, http, self.logins),
            "tiktok": TikTokConnector(self.vault, http, self.logins),
        }
        if os.environ.get("PEEKO_PUBLISH_MOCK") == "1":  # développement de l'interface uniquement
            from .mock import MockConnector
            self.connectors = {name: MockConnector(name, self.vault) for name in self.connectors}
        self._validated = validated
        self._slots = slots
        self.queue = PublishQueue(validated, self.connectors, live)

    @staticmethod
    def enabled() -> bool:
        """Publication automatique ouverte ? (seulement une fois les apps validées par les plateformes)"""
        if os.environ.get("PEEKO_PUBLISH_MOCK") == "1" or os.environ.get("PEEKO_AUTO_PUBLISH") == "1":
            return True
        return app_config().get("auto_publish") is True

    def _require_enabled(self) -> None:
        if not self.enabled():
            raise PublishError("Publication automatique bientôt disponible : publie le clip toi-même pour l'instant",
                               retry=False)

    def connector(self, platform: str):
        if platform not in self.connectors:
            raise PublishError("Plateforme inconnue", retry=False)
        return self.connectors[platform]

    # --- comptes ---

    def accounts(self) -> dict:
        return {
            name: {"configured": c.configured(), "connected": c.connected(), "account": c.public_account()}
            for name, c in self.connectors.items()
        }

    def begin_login(self, platform: str, port: int) -> str:
        self._require_enabled()
        return self.connector(platform).begin_login(port)

    async def finish_login(self, platform: str, query: dict) -> dict:
        state = str(query.get("state", ""))
        if platform == "instagram" and "." in state:
            state = state.split(".", 1)[1]  # « port.state » (voir instagram.py)
        pending = self.logins.take(platform, state)
        if pending is None and os.environ.get("PEEKO_PUBLISH_MOCK") == "1" and state == "mock":
            pending = self.logins.begin(platform, "")[1]
        if pending is None:
            raise PublishError("Connexion expirée ou inconnue : recommence depuis Peeko", retry=False)
        account = await self.connector(platform).finish_login(pending, query)
        log.info("compte %s connecté", platform)
        return {k: account.get(k) for k in ("name", "username", "avatar")}

    async def disconnect(self, platform: str) -> None:
        await self.connector(platform).disconnect()
        log.info("compte %s déconnecté", platform)

    async def composer(self, platform: str) -> dict:
        connector = self.connector(platform)
        if not connector.connected():
            raise PublishError(f"Compte {connector.label} non connecté", retry=False)
        return await connector.composer_info()

    # --- clips ---

    def clips(self) -> list[dict]:
        items = self.queue.items()
        for item in items:
            item["defaults"] = self.defaults(item)
        return sorted(items, key=lambda i: str(i.get("validated_at", "")), reverse=True)

    @staticmethod
    def defaults(details: dict) -> dict:
        """Textes pré-remplis de l'écran de publication (modifiables)."""
        titles = details.get("titles") or {}
        lang = next(iter(titles), "en")
        hashtags = " ".join(details.get("hashtags") or [])
        description = "\n\n".join(p for p in ((details.get("descriptions") or {}).get(lang, ""), hashtags) if p)
        return {
            "youtube": {"title": titles.get(lang, "")[:100], "description": description},
            "tiktok": {"caption": caption_for(details, lang)},
            "instagram": {"caption": caption_for(details, lang)},
        }

    def video(self, file: str) -> Path:
        folder = self._validated()
        path = folder / file
        if Path(file).name != file or not path.is_file() or not path.with_suffix(".json").is_file():
            raise PublishError("Clip validé introuvable", retry=False)
        return path

    # --- programmation ---

    def when(self, value: str) -> datetime:
        now = datetime.now().astimezone()
        if value == "now":
            return now
        if value == "slot":
            return next_slot(self._slots(), self.queue.taken_slots(), now)
        try:
            moment = datetime.fromisoformat(value)
        except ValueError as exc:
            raise PublishError("Date de publication invalide", retry=False) from exc
        moment = moment if moment.tzinfo else moment.astimezone()
        return max(moment, now)

    def validate(self, platform: str, options: dict) -> dict:
        if platform == "youtube":
            if options.get("privacy") not in ("public", "unlisted", "private"):
                raise PublishError("YouTube : choisis la confidentialité", retry=False)
            if not str(options.get("title") or "").strip():
                raise PublishError("YouTube : le titre est vide", retry=False)
            return {k: options.get(k) for k in ("privacy", "title", "description")}
        if platform == "tiktok":
            privacy = options.get("privacy_level")
            if not privacy:
                raise PublishError("TikTok : choisis qui peut voir la vidéo", retry=False)
            commercial = bool(options.get("commercial"))
            your_brand, branded = bool(options.get("your_brand")), bool(options.get("branded_content"))
            if commercial and not (your_brand or branded):
                raise PublishError("TikTok : précise le type de contenu commercial", retry=False)
            if branded and privacy == "SELF_ONLY":
                raise PublishError("TikTok : un partenariat rémunéré ne peut pas être privé", retry=False)
            return {
                "privacy_level": privacy,
                "caption": str(options.get("caption") or ""),
                "allow_comment": bool(options.get("allow_comment")),
                "allow_duet": bool(options.get("allow_duet")),
                "allow_stitch": bool(options.get("allow_stitch")),
                "your_brand": commercial and your_brand,
                "branded_content": commercial and branded,
            }
        if platform == "instagram":
            return {"caption": str(options.get("caption") or ""), "share_to_feed": options.get("share_to_feed", True)}
        raise PublishError("Plateforme inconnue", retry=False)

    def schedule(self, file: str, request: dict) -> dict:
        self._require_enabled()
        if request.get("consent") is not True:
            raise PublishError("Coche l'accord avant de publier", retry=False)
        self.video(file)
        platforms = request.get("platforms") or {}
        if not isinstance(platforms, dict) or not platforms:
            raise PublishError("Choisis au moins une plateforme", retry=False)
        moment = self.when(str(request.get("when") or "now"))
        now = datetime.now().astimezone()
        jobs: dict[str, tuple[dict, datetime]] = {}
        for platform, options in platforms.items():
            if platform not in PLATFORMS:
                raise PublishError("Plateforme inconnue", retry=False)
            connector = self.connectors[platform]
            if not connector.connected():
                raise PublishError(f"Compte {connector.label} non connecté", retry=False)
            clean = self.validate(platform, options if isinstance(options, dict) else {})
            clean["consented_at"] = now.isoformat(timespec="seconds")
            if platform == "youtube":
                # YouTube programme lui-même : envoi tout de suite, mise en ligne à l'heure choisie
                clean["publish_at"] = moment.isoformat(timespec="seconds")
                jobs[platform] = (clean, now)
            else:
                jobs[platform] = (clean, moment)
        for platform, (options, at) in jobs.items():
            self.queue.schedule(file, {platform: options}, at)
        details = read_details(self.video(file).with_suffix(".json")) or {}
        return details.get("published") or {}

    def retry(self, file: str, platform: str) -> dict:
        self._require_enabled()
        details = read_details(self.video(file).with_suffix(".json")) or {}
        job = (details.get("published") or {}).get(platform)
        if not job or job.get("state") != "error":
            raise PublishError("Rien à relancer", retry=False)
        self.queue.schedule(file, {platform: job.get("options") or {}}, None)
        return (read_details(self.video(file).with_suffix(".json")) or {}).get("published") or {}

    # --- publication manuelle (en attendant la validation des apps) ---

    def mark_manual(self, file: str, platform: str, done: bool) -> dict:
        """Le streamer a publié le clip lui-même sur `platform` (ou annule cette coche)."""
        if platform not in PLATFORMS:
            raise PublishError("Plateforme inconnue", retry=False)
        path = self.video(file).with_suffix(".json")
        details = read_details(path) or {}
        published = details.setdefault("published", {})
        job = published.get(platform) or {}
        if job and not job.get("manual") and job.get("state") in ("scheduled", "uploading", "processing", "published"):
            raise PublishError("Cette plateforme est gérée par la publication automatique", retry=False)
        if done:
            published[platform] = {"state": "published", "manual": True,
                                   "done_at": datetime.now().astimezone().isoformat(timespec="seconds")}
        else:
            published.pop(platform, None)
        write_details(path, details)
        return published

    def reveal(self, file: str) -> Path:
        return self.video(file)

    def status(self) -> dict:
        return {"enabled": self.enabled(), "queue": self.queue.status(),
                "accounts": {k: v["connected"] for k, v in self.accounts().items()}}
