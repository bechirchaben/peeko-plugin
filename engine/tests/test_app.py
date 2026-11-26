import pytest

from peeko_engine.app import TOKEN_HEADER, create_app
from peeko_engine.bridge import ObsBridge, ObsError
from peeko_engine.config import SettingsStore

TOKEN = "jeton-de-test"


class FakeBridge(ObsBridge):
    def __init__(self, responses: dict):
        super().__init__(None, None)
        self.closed.clear()
        self._writer = object()  # « connecté »
        self.responses = responses
        self.calls: list[tuple[str, dict]] = []

    async def request(self, method, params=None, timeout=None):
        self.calls.append((method, params or {}))
        response = self.responses[method]
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def make_client(aiohttp_client, tmp_path):
    async def make(bridge=None):
        app = create_app(SettingsStore(tmp_path / "cfg"), bridge or ObsBridge.disconnected(), TOKEN)
        return await aiohttp_client(app)

    return make


def auth(**extra):
    return {TOKEN_HEADER: TOKEN, **extra}


async def test_index_is_served_without_token(make_client):
    client = await make_client()
    resp = await client.get("/")
    assert resp.status == 200
    assert "Peeko" in await resp.text()


async def test_api_requires_token(make_client):
    client = await make_client()
    assert (await client.get("/api/state")).status == 403
    assert (await client.get("/api/state", headers={TOKEN_HEADER: "faux"})).status == 403
    assert (await client.get("/api/state", headers=auth())).status == 200


async def test_foreign_host_is_refused(make_client):
    client = await make_client()
    resp = await client.get("/api/state", headers=auth(Host="evil.example.com"))
    assert resp.status == 403


async def test_state_reports_obs_disconnected(make_client):
    client = await make_client()
    data = await (await client.get("/api/state", headers=auth())).json()
    assert data["obs"]["connected"] is False
    assert data["settings"]["kick_slug"] == ""


async def test_settings_are_validated_saved_and_reloaded(make_client, tmp_path):
    client = await make_client()
    body = {
        "kick_slug": "https://kick.com/HeyItsBach",
        "clips_dir": str(tmp_path / "clips"),
        "scenes": {"Jeu": {"layout": "gameplay", "camera_source": "Webcam"}},
    }
    resp = await client.put("/api/settings", json=body, headers=auth())
    assert resp.status == 200
    saved = (await resp.json())["settings"]
    assert saved["kick_slug"] == "heyitsbach"
    assert saved["scenes"]["Jeu"]["complete"] is False

    reloaded = SettingsStore(tmp_path / "cfg").load()
    assert reloaded.kick_slug == "heyitsbach"


async def test_invalid_settings_return_readable_error(make_client):
    client = await make_client()
    resp = await client.put("/api/settings", json={"clips_dir": "relatif"}, headers=auth())
    assert resp.status == 400
    assert "chemin complet" in (await resp.json())["error"]


async def test_obs_routes_without_obs_return_503(make_client):
    client = await make_client()
    resp = await client.get("/api/obs/scenes", headers=auth())
    assert resp.status == 503


async def test_scenes_and_screenshot_go_through_bridge(make_client):
    bridge = FakeBridge(
        {
            "getScenes": {"scenes": [{"name": "Jeu"}], "current": "Jeu"},
            "screenshotSource": {"image": "data:image/jpeg;base64,AAAA", "width": 960, "height": 540},
        }
    )
    client = await make_client(bridge)

    scenes = await (await client.get("/api/obs/scenes", headers=auth())).json()
    assert scenes["current"] == "Jeu"

    resp = await client.get("/api/obs/screenshot", params={"source": "Webcam", "width": "99999"}, headers=auth())
    assert resp.status == 200
    assert bridge.calls[-1] == ("screenshotSource", {"name": "Webcam", "width": 1920})

    missing = await client.get("/api/obs/screenshot", headers=auth())
    assert missing.status == 400


async def test_scene_items_include_suggestions(make_client):
    zone = {"x": 0.7, "y": 0.6, "w": 0.25, "h": 0.3}
    bridge = FakeBridge(
        {
            "getSceneItems": {
                "canvasWidth": 1920,
                "canvasHeight": 1080,
                "items": [
                    {"name": "Webcam", "type": "dshow_input", "visible": True, "rect": zone},
                    {"name": "Jeu", "type": "game_capture", "visible": True, "rect": zone},
                ],
            }
        }
    )
    client = await make_client(bridge)
    data = await (await client.get("/api/obs/scene-items", params={"scene": "Scène"}, headers=auth())).json()
    assert data["suggested"] == {"camera": "Webcam", "game": "Jeu"}
    assert bridge.calls[-1] == ("getSceneItems", {"name": "Scène"})


async def test_obs_error_is_reported(make_client):
    client = await make_client(FakeBridge({"getScenes": ObsError("scène introuvable")}))
    resp = await client.get("/api/obs/scenes", headers=auth())
    assert resp.status == 502
    assert "scène introuvable" in (await resp.json())["error"]


async def test_clip_without_capture_is_a_conflict(make_client):
    client = await make_client()
    resp = await client.post("/api/capture/clip", headers=auth())
    assert resp.status == 409
    assert "pas lancée" in (await resp.json())["error"]


async def test_state_includes_capture(make_client):
    client = await make_client()
    data = await (await client.get("/api/state", headers=auth())).json()
    assert data["capture"]["active"] is False
    assert data["settings"]["capture"]["auto_start"] is True


def test_site_links_include_discord(monkeypatch):
    from peeko_engine import app as app_module

    monkeypatch.setattr(app_module, "app_config", lambda: {})
    assert app_module.site_links()["discord"] == app_module.DISCORD_DEFAULT
    monkeypatch.setattr(app_module, "app_config", lambda: {"discord": "https://discord.gg/autre"})
    assert app_module.site_links()["discord"] == "https://discord.gg/autre"
    monkeypatch.setattr(app_module, "app_config", lambda: {"discord": "https://evil.example/x"})
    assert "discord" not in app_module.site_links()  # seuls les liens d'invitation Discord


async def test_open_link_only_opens_https(make_client, monkeypatch):
    opened = []
    monkeypatch.setattr("peeko_engine.app.webbrowser.open", opened.append)
    client = await make_client()
    resp = await client.post("/api/open-link", headers=auth(), json={"url": "https://buymeacoffee.com/0.bach"})
    assert resp.status == 200 and opened == ["https://buymeacoffee.com/0.bach"]
    for bad in ("file:///C:/Windows/system32/calc.exe", "javascript:alert(1)", "http://example.com"):
        assert (await client.post("/api/open-link", headers=auth(), json={"url": bad})).status == 400
    assert (await client.post("/api/open-link", json={"url": "https://x.com"})).status == 403  # jeton obligatoire
    assert len(opened) == 1


async def test_publish_api_and_localized_oauth_pages(make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("PEEKO_PUBLISH_MOCK", "1")
    client = await make_client()
    state = await (await client.get("/api/publish", headers=auth())).json()
    assert set(state["accounts"]) == {"youtube", "instagram", "tiktok"} and state["slots"] == ["18:00"]
    assert (await client.get("/api/publish")).status == 403  # jeton obligatoire
    assert (await client.get("/api/publish/video?file=x.mp4&token=faux")).status == 403
    # page de retour de connexion : sans jeton Peeko, protégée par le « state » OAuth
    resp = await client.get("/oauth/youtube/callback?state=inconnu&code=x", headers={"Accept-Language": "en-US"})
    text = await resp.text()
    assert "Connection failed" in text and "Sign-in expired" in text
    resp = await client.get("/oauth/youtube/callback?state=inconnu&code=x", headers={"Accept-Language": "fr-FR"})
    assert "Connexion impossible" in await resp.text()
    settings = (await (await client.get("/api/state", headers=auth())).json())["settings"]
    assert settings["language"] == "auto"
    resp = await client.put("/api/settings", headers=auth(), json={**settings, "language": "de"})
    assert resp.status == 400


def test_logs_hide_tokens_and_report_excludes_accounts(tmp_path, monkeypatch):
    import zipfile

    from peeko_engine.support import build_report, redact

    assert "abc123" not in redact("mode autonome : http://127.0.0.1:48620/#token=abc123")
    assert "s3cr3t" not in redact('{"access_token": "s3cr3t", "x": 1}') and "Bearer ***" in redact("Bearer s3cr3t")
    config = tmp_path / "cfg"
    (config / "logs").mkdir(parents=True)
    (config / "logs" / "engine.log").write_text("INFO prêt http://127.0.0.1:1/#token=zzz\n", encoding="utf-8")
    (config / "settings.json").write_text('{"kick_slug": "heyitsbach"}', encoding="utf-8")
    (config / "accounts.bin").write_bytes(b"secret")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    obs_logs = tmp_path / "appdata" / "obs-studio" / "logs"
    obs_logs.mkdir(parents=True)
    (obs_logs / "2026-11-25 20-00-00.txt").write_text("OBS log", encoding="utf-8")
    report = build_report(config, tmp_path / "Rapports", {"obs": {"connected": False}})
    with zipfile.ZipFile(report) as archive:
        names = archive.namelist()
        assert "logs/engine.log" in names and "obs/2026-11-25 20-00-00.txt" in names and "system.json" in names
        assert not any("accounts" in n for n in names)
        assert "zzz" not in archive.read("logs/engine.log").decode("utf-8")


async def test_update_checker(aiohttp_server, monkeypatch, tmp_path):
    import json as _json

    import aiohttp
    from aiohttp import web

    from peeko_engine import updates

    payload = {"version": "9.0.0", "url": "https://example.com/Peeko-Setup-9.0.0.exe", "notes": "Nouveautés"}

    async def version(request):
        return web.json_response(payload)

    app = web.Application()
    app.router.add_get("/version.json", version)
    server = await aiohttp_server(app)
    base = str(server.make_url("")).rstrip("/")
    monkeypatch.setattr(updates, "app_config", lambda: {"site_url": base.replace("http://", "https://")})
    async with aiohttp.ClientSession() as session:
        class Http:  # le vrai site est en HTTPS ; ici on redirige vers le faux serveur en HTTP
            def get(self, url, **kw):
                return session.get(url.replace("https://", "http://"), **kw)

        checker = updates.UpdateChecker(lambda: Http())
        assert (await checker.check())["version"] == "9.0.0"
        payload["version"] = "0.0.1"
        assert await checker.check() is None and checker.status() is None
    assert updates.newer("0.2.0", "0.1.9") and not updates.newer("0.1.0", "0.1.0")
    monkeypatch.setattr(updates, "app_config", lambda: {})
    assert await updates.UpdateChecker(lambda: None).check() is None  # pas de site : aucune requête
    _json.dumps(payload)


async def test_ui_files_are_not_cached(make_client):
    import re

    client = await make_client()
    resp = await client.get("/ui/style.css")
    assert resp.status == 200 and resp.headers["Cache-Control"] == "no-cache"
    page = await (await client.get("/")).text()
    version = re.search(r'"/ui-([0-9a-f]{10})/style\.css"', page).group(1)  # adresse qui change à chaque version
    assert '"/ui/' not in page
    assert (await client.get(f"/ui-{version}/app.js")).status == 200
    assert (await client.get(f"/ui-{version}/i18n.js")).status == 200  # import relatif de app.js
    assert (await client.get(f"/ui-{version}/..%5Capp.py")).status == 404
