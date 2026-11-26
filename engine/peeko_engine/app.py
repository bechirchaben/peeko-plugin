"""Serveur web local du moteur : interface de l'onglet Peeko et API.

Sécurité : le serveur n'écoute que sur 127.0.0.1. L'API exige un jeton aléatoire (en-tête X-Peeko-Token)
transmis à l'interface dans l'ancre de l'URL. Un site web ouvert dans un navigateur ne peut donc ni lire
ni modifier les réglages. L'en-tête Host est vérifié contre le « DNS rebinding ».
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

import aiohttp
from aiohttp import web

from . import __version__
from .bridge import ObsBridge, ObsError, ObsUnavailable
from .capture import CaptureError, CaptureManager
from .audio_monitor import AudioMonitor
from .chat_monitor import ChatMonitor
from .editor import MontageManager
from .moments import MomentJudge
from .review import ClipReview, ReviewError
from .publish.manager import Publisher
from .publish.oauth import app_config
from .publish.queue import PublishError
from .voice import VoiceCommand
from .config import Settings, SettingsError, SettingsStore, normalize_kick_slug
from .kick import KickError, fetch_channel
from .sources import suggest_sources
from .support import build_report, setup_logging
from .models import ModelStore
from .updates import UpdateChecker
from .subtitles import model_for

log = logging.getLogger("peeko")

UI_DIR = Path(__file__).resolve().parent / "ui"
PREFERRED_PORTS = range(48620, 48630)
TOKEN_HEADER = "X-Peeko-Token"
LOCAL_HOSTNAMES = {"127.0.0.1", "localhost"}
SCREENSHOT_MAX_WIDTH = 1920

class SettingsHolder:
    """Réglages courants (l'application aiohttp ne doit plus être modifiée une fois démarrée)."""

    def __init__(self, value: Settings):
        self.value = value


BRIDGE = web.AppKey("bridge", ObsBridge)
STORE = web.AppKey("store", SettingsStore)
SETTINGS = web.AppKey("settings", SettingsHolder)
TOKEN = web.AppKey("token", str)
PUBLIC_URL = web.AppKey("public_url", dict)  # {"url": …} : connu seulement une fois le port choisi
HTTP = web.AppKey("http", aiohttp.ClientSession)
CAPTURE = web.AppKey("capture", CaptureManager)
CHAT = web.AppKey("chat", ChatMonitor)
AUDIO = web.AppKey("audio", AudioMonitor)
MOMENTS = web.AppKey("moments", MomentJudge)
VOICE = web.AppKey("voice", VoiceCommand)
MONTAGE = web.AppKey("montage", MontageManager)
REVIEW = web.AppKey("review", ClipReview)
PUBLISHER = web.AppKey("publisher", Publisher)
MODELS = web.AppKey("models", ModelStore)
UPDATES = web.AppKey("updates", UpdateChecker)
PORT = web.AppKey("port", dict)  # {"port": …} : connu une fois le serveur lancé
# Une balise <video> ne peut pas envoyer d'en-tête : pour la vidéo, le jeton passe dans l'adresse.
TOKEN_IN_QUERY = {"/api/clips/video", "/api/publish/video"}

_dialog_lock = threading.Lock()


def json_error(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status)


@web.middleware
async def guard(request: web.Request, handler):
    if request.url.host not in LOCAL_HOSTNAMES:
        return json_error(403, "Hôte refusé")
    sent = request.headers.get(TOKEN_HEADER, "")
    if not sent and request.path in TOKEN_IN_QUERY:
        sent = request.query.get("token", "")
    if request.path.startswith("/api/") and not secrets.compare_digest(sent, request.app[TOKEN]):
        return json_error(403, "Jeton Peeko manquant ou invalide")
    try:
        response = await handler(request)
        if request.path.startswith("/ui/") and "Cache-Control" not in response.headers:
            # après une mise à jour, le dock d'OBS doit recharger l'interface (pas l'ancienne en cache)
            response.headers["Cache-Control"] = "no-cache"
        return response
    except SettingsError as exc:
        return json_error(400, str(exc))
    except CaptureError as exc:
        return json_error(409, str(exc))
    except ReviewError as exc:
        return json_error(400, str(exc))
    except PublishError as exc:
        return json_error(400, str(exc))
    except KickError as exc:
        return json_error(502, str(exc))
    except ObsUnavailable as exc:
        return json_error(503, str(exc))
    except ObsError as exc:
        return json_error(502, f"OBS : {exc}")


# --- pages ---


def ui_version() -> str:
    """Empreinte des fichiers de l'interface : elle change à chaque mise à jour de Peeko."""
    import hashlib

    digest = hashlib.sha1()
    for path in sorted(UI_DIR.iterdir()):
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


UI_VERSION = ui_version()


async def index(request: web.Request) -> web.Response:
    """La page pointe vers /ui-<empreinte>/ : après une mise à jour, le dock d'OBS ne peut pas réutiliser
    d'anciens fichiers gardés en cache (l'adresse a changé). Les imports relatifs (./i18n.js) suivent."""
    html = (UI_DIR / "index.html").read_text(encoding="utf-8").replace('"/ui/', f'"/ui-{UI_VERSION}/')
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


async def versioned_ui(request: web.Request) -> web.FileResponse:
    name = request.match_info["name"]
    path = (UI_DIR / name).resolve()
    if path.parent != UI_DIR.resolve() or not path.is_file():
        raise web.HTTPNotFound()
    # même contenu tant que l'empreinte ne change pas : on peut le garder en cache longtemps
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


# --- API ---


def obs_state(app: web.Application) -> dict:
    bridge = app[BRIDGE]
    return {"connected": bridge.connected, **bridge.state}


async def get_state(request: web.Request) -> web.Response:
    return web.json_response(
        {
            "version": __version__,
            "obs": obs_state(request.app),
            "settings": request.app[SETTINGS].value.to_dict(),
            "capture": request.app[CAPTURE].status(),
            "chat": request.app[CHAT].status(),
            "audio": request.app[AUDIO].status(),
            "moments": request.app[MOMENTS].status(),
            "voice": request.app[VOICE].status(),
            "montage": request.app[MONTAGE].status(),
            "review": request.app[REVIEW].status(),
            "publish": request.app[PUBLISHER].status(),
            "links": site_links(),
            "models": models_status(request.app),
            "update": request.app[UPDATES].status(),
        }
    )


# Liens de don de l'auteur de Peeko (modifiables dans apps.json → "donate")
DONATE_DEFAULTS = {
    "buymeacoffee": "https://buymeacoffee.com/0.bach",
    "bakchich": "https://ba9chich.com/fr/bach",
}


# Serveur Discord de la communauté (modifiable dans apps.json → "discord")
DISCORD_DEFAULT = "https://discord.gg/ZXZQdCDD3h"
DISCORD_PREFIXES = ("https://discord.gg/", "https://discord.com/invite/")


def site_links() -> dict:
    """Liens vers le site public de Peeko (guide), s'il est renseigné dans apps.json."""
    site = str(app_config().get("site_url") or "").rstrip("/")
    config = app_config()
    donate = {k: v for k, v in {**DONATE_DEFAULTS, **(config.get("donate") or {})}.items()
              if k in DONATE_DEFAULTS and str(v).startswith("https://")}
    links: dict = {"donate": donate}
    discord = str(config.get("discord") or DISCORD_DEFAULT)
    if discord.startswith(DISCORD_PREFIXES):
        links["discord"] = discord
    if site.startswith("https://"):
        links.update(guide=f"{site}/guide.html", guide_fr=f"{site}/guide-fr.html")
    return links


async def put_settings(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise SettingsError("Réglages illisibles") from exc
    settings = Settings.from_dict(payload)
    try:
        request.app[STORE].save(settings)
    except OSError as exc:
        raise SettingsError(f"Impossible d'enregistrer : {exc}") from exc
    request.app[SETTINGS].value = settings
    log.info("réglages enregistrés (%d scènes)", len(settings.scenes))
    await request.app[CAPTURE].push_config()
    if settings.voice.enabled and request.app[BRIDGE].connected:
        request.app[VOICE].prepare()  # télécharge le modèle dès l'activation
    return web.json_response({"settings": settings.to_dict()})


async def get_scenes(request: web.Request) -> web.Response:
    result = await request.app[BRIDGE].request("getScenes")
    return web.json_response(result)


async def get_scene_items(request: web.Request) -> web.Response:
    scene = request.query.get("scene", "").strip()
    if not scene:
        raise SettingsError("Scène manquante")
    result = await request.app[BRIDGE].request("getSceneItems", {"name": scene})
    result["suggested"] = suggest_sources(result.get("items") or [])
    return web.json_response(result)


async def get_audio_sources(request: web.Request) -> web.Response:
    return web.json_response(await request.app[AUDIO].list_sources())


async def get_screenshot(request: web.Request) -> web.Response:
    """Capture d'une scène ou d'une source seule (?source=…)."""
    source = request.query.get("source", "").strip()
    if not source:
        raise SettingsError("Source manquante")
    try:
        width = int(request.query.get("width", "960"))
    except ValueError as exc:
        raise SettingsError("Largeur invalide") from exc
    width = max(160, min(width, SCREENSHOT_MAX_WIDTH))
    result = await request.app[BRIDGE].request("screenshotSource", {"name": source, "width": width}, timeout=20)
    return web.json_response(result)


async def get_kick_channel(request: web.Request) -> web.Response:
    slug = normalize_kick_slug(request.query.get("slug", ""))
    if not slug:
        raise SettingsError("Indique le nom de ta chaîne Kick")
    channel = await fetch_channel(request.app[HTTP], slug)
    return web.json_response(channel.to_dict())


def ask_directory(initial: str | None) -> str | None:
    """Ouvre le sélecteur de dossier de Windows (bloquant : à lancer hors de la boucle asyncio)."""
    import tkinter as tk
    from tkinter import filedialog

    with _dialog_lock:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            path = filedialog.askdirectory(
                parent=root, title="Dossier des clips Peeko", initialdir=initial or None, mustexist=False
            )
        finally:
            root.destroy()
    return os.path.normpath(path) if path else None


async def browse_folder(request: web.Request) -> web.Response:
    initial = request.app[SETTINGS].value.clips_dir
    path = await asyncio.get_running_loop().run_in_executor(None, ask_directory, initial)
    return web.json_response({"path": path})


async def open_link(request: web.Request) -> web.Response:
    """Ouvre un lien externe dans le navigateur de Windows : le dock d'OBS n'ouvre pas les nouvelles fenêtres."""
    try:
        payload = await request.json()
    except ValueError as exc:
        raise SettingsError("Lien illisible") from exc
    url = str((payload or {}).get("url", "")) if isinstance(payload, dict) else ""
    if not url.startswith("https://") or len(url) > 2048 or any(c in url for c in "\r\n\"<>"):
        raise SettingsError("Lien refusé")
    webbrowser.open(url)
    return web.json_response({"ok": True})


async def open_external(request: web.Request) -> web.Response:
    webbrowser.open(request.app[PUBLIC_URL]["url"])
    return web.json_response({"ok": True})


async def capture_start(request: web.Request) -> web.Response:
    return web.json_response(await request.app[CAPTURE].start("test"))


async def capture_stop(request: web.Request) -> web.Response:
    return web.json_response(await request.app[CAPTURE].stop())


async def capture_clip(request: web.Request) -> web.Response:
    capture = request.app[CAPTURE]
    capture.mark("button")
    return web.json_response(capture.status())


async def capture_open_folder(request: web.Request) -> web.Response:
    folder = request.app[CAPTURE].session_dir
    if folder is None or not folder.is_dir():
        raise CaptureError("Aucun dossier de capture pour l'instant")
    os.startfile(folder)  # type: ignore[attr-defined]  # Windows : ouvre l'explorateur
    return web.json_response({"ok": True})


async def montage_run(request: web.Request) -> web.Response:
    montage = request.app[MONTAGE]
    if request.app[CAPTURE].active:
        raise CaptureError("Le montage se lance après la capture : arrête-la d'abord")
    session = montage.latest_session()
    if session is None:
        raise CaptureError("Aucune capture à monter pour l'instant")
    montage.start(session)
    return web.json_response(montage.status())


async def montage_open_folder(request: web.Request) -> web.Response:
    session = request.app[MONTAGE].session
    folder = session / "montés" if session else None
    if folder is None or not folder.is_dir():
        raise CaptureError("Aucun clip monté pour l'instant")
    os.startfile(folder)  # type: ignore[attr-defined]
    return web.json_response({"ok": True})


# --- liste de validation ---


async def clips_list(request: web.Request) -> web.Response:
    review = request.app[REVIEW]
    sessions = review.sessions()
    name = request.query.get("session") or (sessions[0]["name"] if sessions else "")
    return web.json_response({
        "sessions": sessions,
        "session": name,
        "clips": review.clips(name) if name else [],
        "languages": list(request.app[SETTINGS].value.titles.languages),
    })


async def clips_video(request: web.Request) -> web.FileResponse:
    path = request.app[REVIEW].video(request.query.get("session", ""), request.query.get("file", ""))
    return web.FileResponse(path, headers={"Cache-Control": "no-store"})


async def _clip_payload(request: web.Request) -> dict:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise ReviewError("Requête illisible") from exc
    if not isinstance(payload, dict):
        raise ReviewError("Requête illisible")
    return payload


async def clips_update(request: web.Request) -> web.Response:
    payload = await _clip_payload(request)
    clip = request.app[REVIEW].update(str(payload.get("session", "")), str(payload.get("file", "")), payload)
    return web.json_response({"clip": clip})


async def clips_sort(request: web.Request) -> web.Response:
    """« Garder » (déplacé dans Validés) ou « Jeter » (supprimé définitivement) : le clip quitte la liste."""
    payload = await _clip_payload(request)
    review = request.app[REVIEW]
    session, file, action = str(payload.get("session", "")), str(payload.get("file", "")), payload.get("action")
    if action not in ("keep", "discard"):
        raise ReviewError("Action inconnue")
    clip = review.take(session, file)
    loop = asyncio.get_running_loop()
    if action == "keep":
        target = await loop.run_in_executor(None, review.keep, session, clip)
        result = {"kept": target.name, "folder": str(target.parent)}
    else:
        await loop.run_in_executor(None, review.discard, session, clip)
        result = {"discarded": file}
    review.forget(session, file)
    return web.json_response(result)


async def clips_open_validated(request: web.Request) -> web.Response:
    os.startfile(request.app[REVIEW].validated_folder())  # type: ignore[attr-defined]
    return web.json_response({"ok": True})


async def clips_write(request: web.Request) -> web.Response:
    """Demande à l'IA d'écrire (ou réécrire) les textes d'un clip, ou de tous les clips sans texte."""
    payload = await _clip_payload(request)
    file = payload.get("file")
    added = request.app[REVIEW].enqueue(
        str(payload.get("session", "")), [str(file)] if file else None, force=bool(file)
    )
    return web.json_response({"added": added, "review": request.app[REVIEW].status()})


async def clips_open_folder(request: web.Request) -> web.Response:
    folder = request.app[REVIEW].folder(request.query.get("session", ""))
    os.startfile(folder)  # type: ignore[attr-defined]
    return web.json_response({"ok": True})


# --- publication (Sprint 8) ---


async def publish_state(request: web.Request) -> web.Response:
    publisher = request.app[PUBLISHER]
    return web.json_response({
        "enabled": publisher.enabled(),
        "accounts": publisher.accounts(),
        "clips": publisher.clips(),
        "queue": publisher.queue.status(),
        "slots": list(request.app[SETTINGS].value.publish.slots),
    })


async def publish_video(request: web.Request) -> web.FileResponse:
    path = request.app[PUBLISHER].video(request.query.get("file", ""))
    return web.FileResponse(path, headers={"Cache-Control": "no-store"})


async def account_connect(request: web.Request) -> web.Response:
    url = request.app[PUBLISHER].begin_login(request.match_info["platform"], request.app[PORT]["port"])
    if os.environ.get("PEEKO_PUBLISH_MOCK") != "1":
        webbrowser.open(url)  # la connexion se fait dans le navigateur (pas dans la fenêtre d OBS)
    return web.json_response({"url": url})


async def account_disconnect(request: web.Request) -> web.Response:
    await request.app[PUBLISHER].disconnect(request.match_info["platform"])
    return web.json_response({"accounts": request.app[PUBLISHER].accounts()})


async def publish_composer(request: web.Request) -> web.Response:
    return web.json_response(await request.app[PUBLISHER].composer(request.query.get("platform", "")))


async def publish_schedule(request: web.Request) -> web.Response:
    payload = await _clip_payload(request)
    published = request.app[PUBLISHER].schedule(str(payload.get("file", "")), payload)
    return web.json_response({"published": published})


async def publish_cancel(request: web.Request) -> web.Response:
    payload = await _clip_payload(request)
    request.app[PUBLISHER].queue.cancel(str(payload.get("file", "")), str(payload.get("platform", "")))
    return web.json_response({"ok": True})


async def publish_manual(request: web.Request) -> web.Response:
    """Publication faite à la main par le streamer : il coche la plateforme."""
    payload = await _clip_payload(request)
    published = request.app[PUBLISHER].mark_manual(
        str(payload.get("file", "")), str(payload.get("platform", "")), bool(payload.get("done", True))
    )
    return web.json_response({"published": published})


async def publish_reveal(request: web.Request) -> web.Response:
    """Ouvre l'explorateur Windows sur le fichier du clip (pour le glisser dans YouTube, TikTok…)."""
    payload = await _clip_payload(request)
    path = request.app[PUBLISHER].reveal(str(payload.get("file", "")))
    subprocess.Popen(["explorer", f"/select,{path}"])  # noqa: S603,S607 - chemin vérifié, dans « Validés »
    return web.json_response({"ok": True})


async def publish_retry(request: web.Request) -> web.Response:
    payload = await _clip_payload(request)
    published = request.app[PUBLISHER].retry(str(payload.get("file", "")), str(payload.get("platform", "")))
    return web.json_response({"published": published})


OAUTH_PAGE = """<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>Peeko</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font-family:"Segoe UI",system-ui,sans-serif;background:#1d1f26;color:#e8e9ef;display:grid;
place-items:center;min-height:100vh;margin:0}}main{{max-width:28rem;padding:1.5rem;text-align:center}}
h1{{color:{color};font-size:1.25rem}}</style></head><body><main><h1>{title}</h1><p>{text}</p>{script}</main></body></html>"""


OAUTH_TEXTS = {
    "fr": {"ok": "Compte connecté ✓", "fail": "Connexion impossible", "pending": "Connexion en cours…",
           "done": "{name} est relié à Peeko. Tu peux fermer cet onglet et revenir dans OBS.",
           "lang": "fr"},
    "en": {"ok": "Account connected ✓", "fail": "Connection failed", "pending": "Connecting…",
           "done": "{name} is now connected to Peeko. You can close this tab and go back to OBS.",
           "lang": "en"},
}


# Messages d'erreur de connexion, en anglais pour les pages vues dans le navigateur
OAUTH_ERRORS_EN = (
    ("Connexion expirée ou inconnue : recommence depuis Peeko", "Sign-in expired or unknown: start again from Peeko"),
    ("Connexion TikTok refusée : ", "TikTok sign-in declined: "),
    ("Connexion YouTube refusée : ", "YouTube sign-in declined: "),
    ("Connexion Instagram refusée : ", "Instagram sign-in declined: "),
    ("Aucun compte Instagram professionnel relié à une page Facebook n'a été autorisé.",
     "No Instagram professional account linked to a Facebook Page was authorized."),
    (" Dans Instagram : Paramètres › Type de compte › Professionnel, puis relie-le à une page.",
     " In Instagram: Settings › Account type › Switch to professional account, then link it to a Page."),
    ("YouTube : coche l'autorisation « Gérer vos vidéos YouTube » pour publier",
     "YouTube: allow “Manage your YouTube videos” to publish"),
    ("Instagram : aucun jeton reçu", "Instagram: no token received"),
    ("TikTok : jeton refusé", "TikTok: token refused"),
    ("YouTube : jeton refusé", "YouTube: token refused"),
    ("Mini-serveur de connexion non configuré (relay_url)", "Connection relay not configured (relay_url)"),
)


def localized(message: str, texts: dict) -> str:
    if texts.get("lang") != "en":
        return message
    for fr, en in OAUTH_ERRORS_EN:
        message = message.replace(fr, en)
    return message


def page_language(request: web.Request) -> dict:
    setting = request.app[SETTINGS].value.language
    if setting not in ("fr", "en"):
        setting = "fr" if request.headers.get("Accept-Language", "").lower().startswith("fr") else "en"
    return OAUTH_TEXTS[setting]


def oauth_page(ok: bool, text: str, script: str = "", texts: dict | None = None) -> web.Response:
    import html
    texts = texts or OAUTH_TEXTS["fr"]
    return web.Response(
        text=OAUTH_PAGE.format(color="#53fc18" if ok else "#ff5c6c",
                               title=texts["ok"] if ok else texts["fail"], lang=texts["lang"],
                               text=html.escape(text), script=script),
        content_type="text/html", headers={"Cache-Control": "no-store"},
    )


async def oauth_callback(request: web.Request) -> web.Response:
    """Retour de Google ou TikTok (le code est dans l'adresse). Protégé par le `state` OAuth."""
    platform = request.match_info["platform"]
    texts = page_language(request)
    try:
        account = await request.app[PUBLISHER].finish_login(platform, dict(request.query))
    except PublishError as exc:
        return oauth_page(False, localized(str(exc), texts), texts=texts)
    name = account.get("name") or account.get("username") or ""
    return oauth_page(True, texts["done"].format(name=name), texts=texts)


INSTAGRAM_DONE_SCRIPT = """<script>
const params = Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
history.replaceState(null, "", location.pathname);
fetch("/oauth/instagram/complete", {method: "POST", headers: {"Content-Type": "application/json"},
  body: JSON.stringify(params)}).then((r) => r.json()).then((d) => {
  document.querySelector("h1").textContent = d.ok ? "Compte connecté ✓" : "Connexion impossible";
  document.querySelector("h1").style.color = d.ok ? "#53fc18" : "#ff5c6c";
  document.querySelector("p").textContent = d.message;
});
</script>"""


async def oauth_instagram_done(request: web.Request) -> web.Response:
    """Page d'arrivée après la page relais HTTPS : le jeton est dans le fragment (#…), lu par le script."""
    texts = page_language(request)
    script = INSTAGRAM_DONE_SCRIPT.replace("Compte connecté ✓", texts["ok"]).replace("Connexion impossible", texts["fail"])
    return oauth_page(True, texts["pending"], script, texts=texts)


async def oauth_instagram_complete(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise ValueError
    except ValueError:
        return web.json_response({"ok": False, "message": "Réponse illisible"})
    try:
        account = await request.app[PUBLISHER].finish_login("instagram", {k: str(v) for k, v in payload.items()})
    except PublishError as exc:
        return web.json_response({"ok": False, "message": localized(str(exc), page_language(request))})
    name = account.get("username") or account.get("name") or ""
    return web.json_response({"ok": True, "message": page_language(request)["done"].format(name=f"@{name}")})


# --- modèles d'IA ---


def models_status(app: web.Application) -> dict:
    return app[MODELS].status(model_for(app[SETTINGS].value.subtitles.quality))


async def models_download(request: web.Request) -> web.Response:
    """Téléchargement lancé par le streamer (jamais automatiquement)."""
    name = request.match_info["name"]
    try:
        request.app[MODELS].start(name)
    except ValueError as exc:
        raise SettingsError(str(exc)) from exc
    return web.json_response({"models": models_status(request.app)})


# --- aide ---


async def support_report(request: web.Request) -> web.Response:
    """Rapport de bug : un .zip créé sur le PC (rien n'est envoyé), puis affiché dans l'explorateur."""
    settings = request.app[SETTINGS].value
    extra = {"obs": obs_state(request.app), "capture": request.app[CAPTURE].status()}
    target_dir = Path(settings.clips_dir) / "Rapports"
    path = await asyncio.get_running_loop().run_in_executor(
        None, build_report, request.app[STORE].path.parent, target_dir, extra
    )
    log.info("rapport de bug créé : %s", path)
    subprocess.Popen(["explorer", f"/select,{path}"])  # noqa: S603,S607
    return web.json_response({"path": str(path)})


# --- application ---


async def _http_session(app: web.Application):
    app[HTTP] = aiohttp.ClientSession()
    yield
    await app[HTTP].close()


def create_app(store: SettingsStore, bridge: ObsBridge, token: str) -> web.Application:
    app = web.Application(middlewares=[guard], client_max_size=2 * 1024 * 1024)
    app[STORE] = store
    app[SETTINGS] = SettingsHolder(store.load())
    app[BRIDGE] = bridge
    app[TOKEN] = token
    app[PUBLIC_URL] = {"url": ""}
    holder = app[SETTINGS]
    app[CAPTURE] = CaptureManager(bridge, lambda: holder.value)
    app[MOMENTS] = MomentJudge(app[CAPTURE], lambda: holder.value)  # avant les détecteurs (ordre des listeners)
    app[CHAT] = ChatMonitor(app[CAPTURE], app[MOMENTS], lambda: app[HTTP], lambda: holder.value)
    app[VOICE] = VoiceCommand(store.path.parent / "models", lambda: app[HTTP], lambda at: voice_clip(app, at))
    app[MODELS] = ModelStore(store.path.parent / "models")
    app[UPDATES] = UpdateChecker(lambda: app[HTTP])
    app[REVIEW] = ClipReview(app[CAPTURE], lambda: holder.value)
    app[PORT] = {"port": 0}
    app[PUBLISHER] = Publisher(
        store.path.parent, lambda: app[HTTP], lambda: app[REVIEW].root() / "Validés",
        lambda: app[CAPTURE].active, lambda: list(holder.value.publish.slots),
    )
    app[MONTAGE] = MontageManager(
        app[CAPTURE], lambda: app[HTTP], lambda: holder.value, on_done=app[REVIEW].montage_done
    )
    app[AUDIO] = AudioMonitor(bridge, app[CAPTURE], app[MOMENTS], lambda: holder.value, app[VOICE])
    app.cleanup_ctx.append(_http_session)
    app.add_routes(
        [
            web.get("/", index),
            web.static("/ui", UI_DIR, append_version=False),
            web.get(r"/ui-{version:[0-9a-f]{10}}/{name}", versioned_ui),
            web.get("/api/state", get_state),
            web.put("/api/settings", put_settings),
            web.get("/api/obs/scenes", get_scenes),
            web.get("/api/obs/scene-items", get_scene_items),
            web.get("/api/obs/screenshot", get_screenshot),
            web.get("/api/obs/audio-sources", get_audio_sources),
            web.get("/api/kick/channel", get_kick_channel),
            web.post("/api/browse-folder", browse_folder),
            web.post("/api/open-external", open_external),
            web.post("/api/open-link", open_link),
            web.post("/api/capture/start", capture_start),
            web.post("/api/capture/stop", capture_stop),
            web.post("/api/capture/clip", capture_clip),
            web.post("/api/capture/open-folder", capture_open_folder),
            web.post("/api/montage/run", montage_run),
            web.post("/api/montage/open-folder", montage_open_folder),
            web.get("/api/clips", clips_list),
            web.get("/api/clips/video", clips_video),
            web.post("/api/clips/update", clips_update),
            web.post("/api/clips/write", clips_write),
            web.post("/api/clips/sort", clips_sort),
            web.post("/api/clips/open-validated", clips_open_validated),
            web.get("/api/publish", publish_state),
            web.get("/api/publish/video", publish_video),
            web.get("/api/publish/composer", publish_composer),
            web.post("/api/publish/schedule", publish_schedule),
            web.post("/api/publish/cancel", publish_cancel),
            web.post("/api/publish/retry", publish_retry),
            web.post("/api/publish/manual", publish_manual),
            web.post("/api/support/report", support_report),
            web.post("/api/models/{name}/download", models_download),
            web.post("/api/publish/reveal", publish_reveal),
            web.post("/api/accounts/{platform}/connect", account_connect),
            web.post("/api/accounts/{platform}/disconnect", account_disconnect),
            web.get("/oauth/instagram/done", oauth_instagram_done),
            web.post("/oauth/instagram/complete", oauth_instagram_complete),
            web.get("/oauth/{platform}/callback", oauth_callback),
            web.post("/api/clips/open-folder", clips_open_folder),
        ]
    )
    return app


async def bind(runner: web.AppRunner, port: int | None) -> int:
    candidates = [port] if port else [*PREFERRED_PORTS, 0]
    for candidate in candidates:
        site = web.TCPSite(runner, "127.0.0.1", candidate)
        try:
            await site.start()
        except OSError:
            continue
        server = site._server  # le port réel quand candidate vaut 0
        return server.sockets[0].getsockname()[1] if server and server.sockets else candidate
    raise OSError("aucun port local disponible")


async def serve(config_dir: Path, bridge: ObsBridge, port: int | None, open_browser: bool) -> None:
    token = secrets.token_urlsafe(24)
    app = create_app(SettingsStore(config_dir), bridge, token)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    real_port = await bind(runner, port)
    url = f"http://127.0.0.1:{real_port}/#token={token}"
    app[PUBLIC_URL]["url"] = url
    app[PORT]["port"] = real_port
    if app[PUBLISHER].enabled():
        app[PUBLISHER].queue.start()  # reprend les publications programmées
    app[UPDATES].start()

    bridge.start()
    bridge.send({"type": "ready", "url": url, "version": __version__})
    log.info("moteur Peeko %s prêt sur http://127.0.0.1:%d (réglages : %s)", __version__, real_port, config_dir)

    if bridge.connected:
        try:
            bridge.apply_event("status", await bridge.request("getStatus"))
        except (ObsError, ObsUnavailable):
            log.warning("état initial d'OBS indisponible")
        await start_capture_if_live(app)
        await bridge.closed.wait()  # OBS fermé : on s'arrête
    else:
        log.info("mode autonome (sans OBS) : %s", url)
        if open_browser:
            webbrowser.open(url)
        await asyncio.Event().wait()  # jusqu'à Ctrl+C

    await runner.cleanup()


def voice_clip(app: web.Application, at: float) -> None:
    """« Peeko clip » : comme le raccourci, le moment devient toujours un clip."""
    capture = app[CAPTURE]
    if not capture.active:
        capture.notify("« Peeko clip » entendu, mais la capture verticale n'est pas lancée.", "error")
        return
    try:
        capture.mark("voice", at)
        capture.notify("Commande vocale « Peeko clip » : moment noté")
    except CaptureError as exc:
        capture.notify(str(exc), "error")


async def start_capture_if_live(app: web.Application) -> None:
    """Envoie les dispositions au plugin ; si le live a déjà commencé (moteur relancé), reprend la capture."""
    capture = app[CAPTURE]
    if app[SETTINGS].value.voice.enabled:
        app[VOICE].prepare()  # en arrière-plan : prêt avant le live
    await capture.push_config()
    if app[BRIDGE].state.get("streaming") and app[SETTINGS].value.capture.auto_start:
        await capture.handle_event("streamingStarted", {})


def default_config_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home())
    return Path(appdata) / "obs-studio" / "plugin_config" / "peeko"


def main() -> None:
    parser = argparse.ArgumentParser(prog="peeko-engine", description="Moteur de Peeko")
    parser.add_argument("--config-dir", type=Path, help="dossier des réglages (défaut : plugin_config\\peeko d'OBS)")
    parser.add_argument("--port", type=int, help="port local (défaut : 48620 à 48629, sinon libre)")
    parser.add_argument("--open", action="store_true", help="mode autonome : ouvrir l'interface dans le navigateur")
    parser.add_argument("--self-test", action="store_true", help="vérifier l'installation puis quitter")
    args = parser.parse_args()
    if args.self_test:
        import json

        from .support import self_test

        print(json.dumps(self_test(), ensure_ascii=False))
        return

    config_dir = args.config_dir or Path(os.environ.get("PEEKO_CONFIG_DIR") or default_config_dir())
    setup_logging(config_dir)
    bridge = ObsBridge.from_stdio() if os.environ.get("PEEKO_BRIDGE") == "stdio" else ObsBridge.disconnected()
    try:
        asyncio.run(serve(config_dir, bridge, args.port, args.open))
    except KeyboardInterrupt:
        pass
