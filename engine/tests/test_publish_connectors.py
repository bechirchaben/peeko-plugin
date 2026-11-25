"""Connecteurs testés contre de faux serveurs qui imitent les API de TikTok, YouTube et Instagram."""

import json
import time
from urllib.parse import parse_qs, urlparse

import aiohttp
import pytest
from aiohttp import web

from peeko_engine.publish import instagram, tiktok, youtube
from peeko_engine.publish.manager import Publisher
from peeko_engine.publish.oauth import PendingLogins, challenge_hex, challenge_s256
from peeko_engine.publish.queue import PublishError
from peeko_engine.publish.vault import Vault

VIDEO = b"\x00" * (3 * 1024 * 1024 + 123)


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(VIDEO)
    return path


@pytest.fixture
async def http():
    session = aiohttp.ClientSession()
    yield session
    await session.close()


@pytest.fixture
def apps(monkeypatch, tmp_path):
    config = tmp_path / "apps.json"
    monkeypatch.setattr("peeko_engine.publish.oauth.APPS_FILE", config)

    def write(base):
        config.write_text(json.dumps({
            "relay_url": base.replace("http://", "https://") + "/relay",
            "site_url": "https://peeko.example",
            "google": {"client_id": "gid", "client_secret": "gsecret"},
            "tiktok": {"client_key": "tkey"},
            "meta": {"app_id": "mid"},
        }), encoding="utf-8")
    return write


async def no_sleep(_):
    return None


def test_pkce_challenges():
    assert challenge_s256("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert challenge_hex("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_tiktok_chunk_rules():
    assert tiktok.chunk_plan(3_000_000) == (3_000_000, 1)
    size = 90 * 1024 * 1024 + 5
    chunk, count = tiktok.chunk_plan(size)
    ranges = tiktok.chunk_ranges(size)
    assert count == len(ranges) == 9 and ranges[0] == (0, chunk - 1) and ranges[-1][1] == size - 1
    assert ranges[-1][1] - ranges[-1][0] + 1 < 128 * 1024 * 1024  # le dernier morceau absorbe le reste


def test_instagram_caption_and_youtube_metadata():
    caption = " ".join(f"#t{i}" for i in range(40))
    assert instagram.trim_caption(caption).count("#") == 30
    assert youtube.tags_for(["#fps", "#gaming"]) == ["fps", "gaming"]
    connector = youtube.YouTubeConnector(None, None, None)
    body = connector.metadata({"hashtags": ["#a"]}, {"privacy": "public", "title": "x <b>" * 40,
                                                     "publish_at": "2099-01-01T18:00:00+01:00"})
    assert len(body["snippet"]["title"]) <= 100 and "<" not in body["snippet"]["title"]
    assert body["status"]["privacyStatus"] == "private" and body["status"]["publishAt"].startswith("2099")
    with pytest.raises(PublishError):
        connector.metadata({}, {"privacy": None})


async def test_tiktok_login_and_direct_post(aiohttp_server, http, apps, video, tmp_path, monkeypatch):
    seen = {"puts": []}

    async def token(request):
        seen["token"] = await request.json()
        return web.json_response({"access_token": "at", "refresh_token": "rt", "expires_in": 7200,
                                  "refresh_expires_in": 86400, "open_id": "oid", "scope": "video.publish"})

    async def creator(request):
        assert request.headers["Authorization"] == "Bearer at"
        return web.json_response({"data": {
            "creator_nickname": "Bach", "creator_username": "heyitsbach", "creator_avatar_url": "https://a/x.jpg",
            "privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"], "comment_disabled": False,
            "duet_disabled": True, "stitch_disabled": False, "max_video_post_duration_sec": 600,
        }, "error": {"code": "ok"}})

    async def init(request):
        seen["init"] = await request.json()
        return web.json_response({"data": {"publish_id": "p1", "upload_url": str(request.url.with_path("/up"))},
                                  "error": {"code": "ok"}})

    async def upload(request):
        seen["puts"].append(request.headers["Content-Range"])
        await request.read()
        return web.Response(status=201)

    async def status(request):
        return web.json_response({"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [777]},
                                  "error": {"code": "ok"}})

    app = web.Application(client_max_size=16 * 1024 * 1024)
    app.router.add_post("/relay/tiktok/token", token)
    app.router.add_post("/v2/post/publish/creator_info/query/", creator)
    app.router.add_post("/v2/post/publish/video/init/", init)
    app.router.add_put("/up", upload)
    app.router.add_post("/v2/post/publish/status/fetch/", status)
    server = await aiohttp_server(app)
    base = str(server.make_url("")).rstrip("/")
    apps(base)
    monkeypatch.setattr(tiktok, "API", base)
    monkeypatch.setattr(tiktok.asyncio, "sleep", no_sleep)
    # le mini-serveur est en HTTPS en vrai ; ici on vise le faux serveur en HTTP
    monkeypatch.setattr(tiktok.TikTokConnector, "relay_url", lambda self: base + "/relay")

    logins = PendingLogins()
    connector = tiktok.TikTokConnector(Vault(tmp_path / "v.bin"), lambda: http, logins)
    url = urlparse(connector.begin_login(48620))
    query = parse_qs(url.query)
    assert query["redirect_uri"] == ["http://127.0.0.1:48620/oauth/tiktok/callback"]
    assert query["code_challenge_method"] == ["S256"] and len(query["code_challenge"][0]) == 64  # hexadécimal
    pending = logins.take("tiktok", query["state"][0])
    account = await connector.finish_login(pending, {"code": "c1"})
    assert seen["token"]["code_verifier"] == pending.verifier and account["username"] == "heyitsbach"
    assert b"rt" not in (tmp_path / "v.bin").read_bytes()  # jetons chiffrés

    info = await connector.composer_info()
    assert info["duet_disabled"] and [o["value"] for o in info["privacy_options"]][0] == "PUBLIC_TO_EVERYONE"
    result = await connector.publish(video, {"duration": 30}, {
        "privacy_level": "PUBLIC_TO_EVERYONE", "caption": "Clutch! #fps", "allow_comment": True,
    }, lambda step, f: None)
    post = seen["init"]["post_info"]
    assert post["privacy_level"] == "PUBLIC_TO_EVERYONE" and post["title"] == "Clutch! #fps"
    assert post["disable_comment"] is False and post["disable_duet"] is True and post["disable_stitch"] is True
    assert seen["init"]["source_info"] == {"source": "FILE_UPLOAD", "video_size": len(VIDEO),
                                           "chunk_size": len(VIDEO), "total_chunk_count": 1}
    assert seen["puts"] == [f"bytes 0-{len(VIDEO) - 1}/{len(VIDEO)}"]
    assert result["url"] == "https://www.tiktok.com/@heyitsbach/video/777"

    with pytest.raises(PublishError) as refused:  # confidentialité plus proposée : on n'envoie rien
        await connector.publish(video, {"duration": 30}, {"privacy_level": "FOLLOWER_OF_CREATOR"}, lambda s, f: None)
    assert refused.value.retry is False


async def test_youtube_login_and_resumable_upload(aiohttp_server, http, apps, video, tmp_path, monkeypatch):
    seen = {"ranges": []}

    async def token(request):
        form = await request.post()
        seen.setdefault("token", []).append(dict(form))
        return web.json_response({"access_token": "yat", "refresh_token": "yrt", "expires_in": 3600,
                                  "scope": "https://www.googleapis.com/auth/youtube.upload openid"})

    async def channels(request):
        return web.json_response({"items": [{"id": "UC1", "snippet": {"title": "Bach", "customUrl": "@bach",
                                                                       "thumbnails": {"default": {"url": "u"}}}}]})

    async def start(request):
        seen["meta"] = await request.json()
        assert request.headers["X-Upload-Content-Length"] == str(len(VIDEO))
        return web.Response(headers={"Location": str(request.url.with_path("/session").with_query({}))})

    async def session(request):
        content_range = request.headers["Content-Range"]
        seen["ranges"].append(content_range)
        await request.read()
        end = int(content_range.split("-")[1].split("/")[0])
        if end + 1 < len(VIDEO):
            return web.Response(status=308, headers={"Range": f"bytes=0-{end}"})
        return web.json_response({"id": "vid1"}, status=201)

    app = web.Application(client_max_size=16 * 1024 * 1024)
    app.router.add_post("/token", token)
    app.router.add_get("/channels", channels)
    app.router.add_post("/upload", start)
    app.router.add_put("/session", session)
    server = await aiohttp_server(app)
    base = str(server.make_url("")).rstrip("/")
    apps(base)
    monkeypatch.setattr(youtube, "TOKEN_URL", base + "/token")
    monkeypatch.setattr(youtube, "API", base)
    monkeypatch.setattr(youtube, "UPLOAD_URL", base + "/upload")
    monkeypatch.setattr(youtube, "CHUNK", 1024 * 1024)

    logins = PendingLogins()
    connector = youtube.YouTubeConnector(Vault(tmp_path / "v.bin"), lambda: http, logins)
    query = parse_qs(urlparse(connector.begin_login(48621)).query)
    assert query["redirect_uri"] == ["http://127.0.0.1:48621/oauth/youtube/callback"]
    pending = logins.take("youtube", query["state"][0])
    account = await connector.finish_login(pending, {"code": "g1"})
    assert account["name"] == "Bach" and seen["token"][0]["code_verifier"] == pending.verifier

    result = await connector.publish(video, {"hashtags": ["#fps"]}, {
        "privacy": "public", "title": "Clutch!", "description": "wow", "publish_at": "2099-01-01T18:00:00+01:00",
    }, lambda step, f: None)
    assert result == {"id": "vid1", "url": "https://youtube.com/shorts/vid1", "scheduled_by_platform": True}
    assert seen["meta"]["status"]["publishAt"].startswith("2099") and seen["meta"]["snippet"]["tags"] == ["fps"]
    assert len(seen["ranges"]) == 4 and seen["ranges"][-1].endswith(f"/{len(VIDEO)}")

    account = connector.account()  # jeton expiré : renouvelé automatiquement
    account["expires_at"] = time.time() - 10
    connector.save_account(account)
    assert await connector.access_token() == "yat" and seen["token"][-1]["grant_type"] == "refresh_token"


async def test_instagram_login_and_resumable_reel(aiohttp_server, http, apps, video, tmp_path, monkeypatch):
    seen = {}

    async def accounts(request):
        assert request.query["access_token"] == "long"
        return web.json_response({"data": [
            {"id": "page0", "name": "Sans IG", "access_token": "x"},
            {"id": "page1", "name": "Bach", "access_token": "page-token",
             "instagram_business_account": {"id": "ig1", "username": "bach.reels", "profile_picture_url": "p"}},
        ]})

    async def media(request):
        seen["container"] = dict(await request.post())
        return web.json_response({"id": "c1", "uri": "x"})

    async def rupload(request):
        seen["upload"] = (request.headers["Authorization"], request.headers["file_size"], len(await request.read()))
        return web.json_response({"success": True})

    async def node(request):
        if request.match_info["id"] == "c1":
            return web.json_response({"status_code": "FINISHED"})
        return web.json_response({"permalink": "https://www.instagram.com/reel/abc/"})

    async def publish(request):
        seen["publish"] = dict(await request.post())
        return web.json_response({"id": "m1"})

    app = web.Application(client_max_size=16 * 1024 * 1024)
    app.router.add_get("/me/accounts", accounts)
    app.router.add_post("/ig1/media", media)
    app.router.add_post("/rupload/c1", rupload)
    app.router.add_post("/ig1/media_publish", publish)
    app.router.add_get("/{id}", node)
    server = await aiohttp_server(app)
    base = str(server.make_url("")).rstrip("/")
    apps(base)
    monkeypatch.setattr(instagram, "GRAPH", base)
    monkeypatch.setattr(instagram, "RUPLOAD", base + "/rupload")
    monkeypatch.setattr(instagram.asyncio, "sleep", no_sleep)

    vault = Vault(tmp_path / "v.bin")
    publisher = Publisher(tmp_path, lambda: http, lambda: tmp_path, lambda: False, lambda: ["18:00"])
    publisher.vault = vault
    connector = instagram.InstagramConnector(vault, lambda: http, publisher.logins)
    publisher.connectors["instagram"] = connector
    url = urlparse(connector.begin_login(48622))
    query = parse_qs(url.query)
    assert query["redirect_uri"] == ["https://peeko.example/oauth/instagram.html"]
    assert query["response_type"] == ["token"] and query["state"][0].startswith("48622.")
    account = await publisher.finish_login("instagram", {"state": query["state"][0], "long_lived_token": "long"})
    assert account["username"] == "bach.reels"

    result = await connector.publish(video, {}, {"caption": "Clutch! #fps", "share_to_feed": True}, lambda s, f: None)
    assert seen["container"]["media_type"] == "REELS" and seen["container"]["upload_type"] == "resumable"
    assert seen["upload"] == ("OAuth page-token", str(len(VIDEO)), len(VIDEO))
    assert seen["publish"]["creation_id"] == "c1"
    assert result == {"id": "m1", "url": "https://www.instagram.com/reel/abc/"}
    with pytest.raises(PublishError):  # « state » rejoué : refusé
        await publisher.finish_login("instagram", {"state": query["state"][0], "long_lived_token": "long"})


def test_publisher_requires_consent_and_tiktok_choices(tmp_path, monkeypatch):
    monkeypatch.setenv("PEEKO_PUBLISH_MOCK", "1")
    folder = tmp_path / "Validés"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(b"v")
    (folder / "a.json").write_text(json.dumps({"file": "a.mp4", "titles": {"en": "T"}, "hashtags": ["#x"]}),
                                   encoding="utf-8")
    publisher = Publisher(tmp_path, lambda: None, lambda: folder, lambda: False, lambda: ["18:00"])
    for name in ("youtube", "tiktok", "instagram"):
        publisher.vault.put(name, {"name": name})
    with pytest.raises(PublishError):
        publisher.schedule("a.mp4", {"platforms": {"youtube": {"privacy": "public", "title": "T"}}})
    with pytest.raises(PublishError):  # pas de confidentialité par défaut sur TikTok
        publisher.schedule("a.mp4", {"consent": True, "platforms": {"tiktok": {"caption": "x"}}})
    with pytest.raises(PublishError):  # partenariat rémunéré privé : interdit
        publisher.schedule("a.mp4", {"consent": True, "platforms": {"tiktok": {
            "privacy_level": "SELF_ONLY", "commercial": True, "branded_content": True}}})
    published = publisher.schedule("a.mp4", {"consent": True, "when": "slot", "platforms": {
        "youtube": {"privacy": "public", "title": "T"},
        "tiktok": {"privacy_level": "PUBLIC_TO_EVERYONE", "caption": "T #x"},
    }})
    assert published["youtube"]["options"]["publish_at"].endswith(published["tiktok"]["at"][-6:])
    assert published["tiktok"]["at"][11:16] == "18:00" and published["tiktok"]["options"]["allow_comment"] is False
    assert publisher.clips()[0]["defaults"]["tiktok"]["caption"].startswith("T")


def test_auto_publishing_is_coming_soon_and_manual_marks_work(tmp_path, monkeypatch, apps):
    monkeypatch.delenv("PEEKO_PUBLISH_MOCK", raising=False)
    monkeypatch.delenv("PEEKO_AUTO_PUBLISH", raising=False)
    apps("http://relay.example")  # apps configurées, mais pas encore validées : pas d'« auto_publish »
    folder = tmp_path / "Validés"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(b"v")
    (folder / "a.json").write_text(json.dumps({"file": "a.mp4", "titles": {"en": "T"}}), encoding="utf-8")
    publisher = Publisher(tmp_path, lambda: None, lambda: folder, lambda: False, lambda: ["18:00"])
    assert publisher.enabled() is False and publisher.status()["enabled"] is False
    with pytest.raises(PublishError):
        publisher.begin_login("youtube", 48620)
    with pytest.raises(PublishError):
        publisher.schedule("a.mp4", {"consent": True, "platforms": {"youtube": {"privacy": "public", "title": "T"}}})
    published = publisher.mark_manual("a.mp4", "tiktok", True)
    assert published["tiktok"]["state"] == "published" and published["tiktok"]["manual"] is True
    assert publisher.queue.due() == []  # rien n'est envoyé automatiquement
    assert "tiktok" not in publisher.mark_manual("a.mp4", "tiktok", False)
    assert publisher.reveal("a.mp4") == folder / "a.mp4"
    with pytest.raises(PublishError):
        publisher.reveal("..\a.mp4")
    monkeypatch.setenv("PEEKO_AUTO_PUBLISH", "1")
    assert publisher.enabled() is True
