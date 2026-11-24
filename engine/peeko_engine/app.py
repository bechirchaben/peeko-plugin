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
from .voice import VoiceCommand
from .config import Settings, SettingsError, SettingsStore, normalize_kick_slug
from .kick import KickError, fetch_channel
from .sources import suggest_sources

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

_dialog_lock = threading.Lock()


def json_error(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status)


@web.middleware
async def guard(request: web.Request, handler):
    if request.url.host not in LOCAL_HOSTNAMES:
        return json_error(403, "Hôte refusé")
    if request.path.startswith("/api/") and not secrets.compare_digest(
        request.headers.get(TOKEN_HEADER, ""), request.app[TOKEN]
    ):
        return json_error(403, "Jeton Peeko manquant ou invalide")
    try:
        return await handler(request)
    except SettingsError as exc:
        return json_error(400, str(exc))
    except CaptureError as exc:
        return json_error(409, str(exc))
    except KickError as exc:
        return json_error(502, str(exc))
    except ObsUnavailable as exc:
        return json_error(503, str(exc))
    except ObsError as exc:
        return json_error(502, f"OBS : {exc}")


# --- pages ---


async def index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(UI_DIR / "index.html", headers={"Cache-Control": "no-store"})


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
        }
    )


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
    app[MONTAGE] = MontageManager(app[CAPTURE], lambda: app[HTTP], lambda: holder.value)
    app[AUDIO] = AudioMonitor(bridge, app[CAPTURE], app[MOMENTS], lambda: holder.value, app[VOICE])
    app.cleanup_ctx.append(_http_session)
    app.add_routes(
        [
            web.get("/", index),
            web.static("/ui", UI_DIR, append_version=False),
            web.get("/api/state", get_state),
            web.put("/api/settings", put_settings),
            web.get("/api/obs/scenes", get_scenes),
            web.get("/api/obs/scene-items", get_scene_items),
            web.get("/api/obs/screenshot", get_screenshot),
            web.get("/api/obs/audio-sources", get_audio_sources),
            web.get("/api/kick/channel", get_kick_channel),
            web.post("/api/browse-folder", browse_folder),
            web.post("/api/open-external", open_external),
            web.post("/api/capture/start", capture_start),
            web.post("/api/capture/stop", capture_stop),
            web.post("/api/capture/clip", capture_clip),
            web.post("/api/capture/open-folder", capture_open_folder),
            web.post("/api/montage/run", montage_run),
            web.post("/api/montage/open-folder", montage_open_folder),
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
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s")
    config_dir = args.config_dir or Path(os.environ.get("PEEKO_CONFIG_DIR") or default_config_dir())
    bridge = ObsBridge.from_stdio() if os.environ.get("PEEKO_BRIDGE") == "stdio" else ObsBridge.disconnected()
    try:
        asyncio.run(serve(config_dir, bridge, args.port, args.open))
    except KeyboardInterrupt:
        pass
