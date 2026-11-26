import asyncio
import json
from pathlib import Path

import pytest

from peeko_engine.bridge import ObsBridge, ObsError
from peeko_engine.capture import CaptureError, CaptureManager
from peeko_engine.config import CaptureSettings, SceneSettings, Settings, SettingsError


class CaptureBridge(ObsBridge):
    """Faux plugin : « saveVertical » écrit un fichier puis envoie verticalSaved, comme OBS."""

    def __init__(self, directory_holder: dict):
        super().__init__(None, None)
        self.closed.clear()
        self._writer = object()
        self.calls: list[tuple[str, dict]] = []
        self.dirs = directory_holder
        self.state["currentScene"] = "Jeu"
        self.fail_start = False
        self.saves = 0

    async def request(self, method, params=None, timeout=None):
        self.calls.append((method, params or {}))
        if method == "startVertical":
            if self.fail_start:
                raise ObsError("Aucun encodeur vidéo n'a démarré")
            self.dirs["dir"] = Path(params["directory"])
            return {"active": True, "encoder": "h264_texture_amf", "encoderName": "AMD AMF"}
        if method == "saveVertical":
            self.saves += 1
            path = self.dirs["dir"] / f"Peeko {self.saves}.mp4"
            path.write_bytes(b"video")
            asyncio.get_running_loop().call_later(0.01, self._handle_event, "verticalSaved", {"path": str(path)})
            return {"ok": True}
        if method == "getStatus":
            return {"perf": {"cpu": 12.5, "fps": 60}, "vertical": {"skippedFrames": 0, "totalFrames": 100}}
        return {"ok": True}

    def methods(self):
        return [method for method, _ in self.calls]


def make_settings(tmp_path, post_roll=0.05, **capture):
    return Settings(
        clips_dir=str(tmp_path / "clips"),
        scenes={"Jeu": SceneSettings(layout="gameplay", camera_source="Webcam", game_source="Écran")},
        capture=CaptureSettings(post_roll_seconds=post_roll, **capture),
    )


@pytest.fixture
def setup(tmp_path):
    holder: dict = {}
    bridge = CaptureBridge(holder)
    settings = {"value": make_settings(tmp_path)}
    manager = CaptureManager(bridge, lambda: settings["value"])
    return bridge, manager, settings


async def test_start_creates_session_and_sends_layouts(setup):
    bridge, manager, _ = setup
    status = await manager.start("test")
    assert status["active"] and status["encoder"] == "AMD AMF"
    assert bridge.methods()[:2] == ["setVerticalConfig", "startVertical"]
    config = bridge.calls[0][1]
    assert config["scenes"]["Jeu"]["camera_source"] == "Webcam"
    params = bridge.calls[1][1]
    assert params["bufferSeconds"] == 180 and params["bitrateKbps"] == 6000
    session = Path(params["directory"])
    assert session.name.endswith(" test")
    info = json.loads((session / "session.json").read_text(encoding="utf-8"))
    assert info["kind"] == "test" and info["encoder"] == "AMD AMF"
    await manager.stop()


async def test_start_failure_keeps_engine_idle(setup, tmp_path):
    bridge, manager, _ = setup
    bridge.fail_start = True
    with pytest.raises(ObsError):
        await manager.start("test")
    assert not manager.active
    assert "encodeur" in manager.status()["error"]
    assert not any((tmp_path / "clips").iterdir())  # dossier vide supprimé


async def test_moment_is_saved_after_post_roll_with_info_file(setup):
    bridge, manager, _ = setup
    await manager.start("test")
    manager.mark("hotkey")
    assert manager.status()["pending"] == 1
    await asyncio.sleep(0.2)
    assert bridge.saves == 1
    clip = manager.clips[0]
    info = json.loads(Path(clip["path"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert info["file"] == "Peeko 1.mp4"
    assert [m["reason"] for m in info["moments"]] == ["hotkey"]
    assert info["moments"][0]["scene"] == "Jeu"
    assert 0.0 <= info["moments"][0]["seconds_before_end"] < 1.0
    assert manager.status()["pending"] == 0
    await manager.stop()


async def test_close_moments_share_one_file(setup):
    bridge, manager, _ = setup
    await manager.start("test")
    manager.mark("hotkey")
    await asyncio.sleep(0.02)
    manager.mark("button")
    await asyncio.sleep(0.25)
    assert bridge.saves == 1
    assert [m["reason"] for m in manager.clips[0]["moments"]] == ["hotkey", "button"]
    await manager.stop()


async def test_moments_too_far_apart_get_separate_files(tmp_path):
    holder: dict = {}
    bridge = CaptureBridge(holder)
    settings = make_settings(tmp_path, post_roll=0.05, buffer_seconds=60)
    clock = {"now": 1_800_000_000.0}
    manager = CaptureManager(bridge, lambda: settings, clock=lambda: clock["now"])
    await manager.start("test")
    manager.mark("hotkey")
    clock["now"] += 50  # 50 s plus tard : le premier moment sortirait du buffer de 60 s
    manager.mark("button")
    await asyncio.sleep(0.1)
    assert bridge.saves >= 1
    assert [m["reason"] for m in manager.clips[0]["moments"]] == ["hotkey"]
    await manager.stop()
    assert bridge.saves == 2
    assert [m["reason"] for m in manager.clips[1]["moments"]] == ["button"]


async def test_stop_saves_pending_moments_first(setup):
    bridge, manager, settings = setup
    settings["value"] = make_settings(Path(settings["value"].clips_dir).parent, post_roll=30)
    await manager.start("test")
    manager.mark("hotkey")
    await manager.stop()
    methods = bridge.methods()
    assert methods.index("saveVertical") < methods.index("stopVertical")
    assert len(manager.clips) == 1 and not manager.active


async def test_mark_requires_active_capture(setup):
    _, manager, _ = setup
    with pytest.raises(CaptureError):
        manager.mark("button")
    await manager.handle_event("clipHotkey", {"time": 1.0})  # ignoré, sans erreur
    assert manager.status()["pending"] == 0


async def test_capture_follows_the_live(setup):
    bridge, manager, _ = setup
    await manager.handle_event("streamingStarted", {})
    assert manager.active and manager.kind == "live"
    assert Path(bridge.calls[1][1]["directory"]).name.endswith(" live")
    await manager.handle_event("clipHotkey", {"time": None})
    assert manager.status()["pending"] == 1
    await manager.handle_event("streamingStopped", {})
    assert not manager.active
    assert len(manager.clips) == 1  # le moment en attente a été écrit


async def test_no_auto_start_when_disabled(setup, tmp_path):
    _, manager, settings = setup
    settings["value"] = make_settings(tmp_path, auto_start=False)
    await manager.handle_event("streamingStarted", {})
    assert not manager.active


async def test_test_capture_is_not_stopped_by_end_of_live(setup):
    _, manager, _ = setup
    await manager.start("test")
    await manager.handle_event("streamingStopped", {})
    assert manager.active
    await manager.stop()


async def test_obs_stopping_the_output_is_reported(setup):
    _, manager, _ = setup
    await manager.start("test")
    await manager.handle_event("verticalStopped", {"code": -4, "error": "encodeur perdu"})
    status = manager.status()
    assert not status["active"]
    assert "encodeur perdu" in status["error"]


def test_capture_settings_validation():
    assert Settings.from_dict({}).capture == CaptureSettings()
    capture = Settings.from_dict({"capture": {"bitrate_kbps": 8000, "auto_start": False}}).capture
    assert capture.bitrate_kbps == 8000 and capture.auto_start is False
    with pytest.raises(SettingsError):
        Settings.from_dict({"capture": {"encoder": "inconnu"}})
    with pytest.raises(SettingsError):
        Settings.from_dict({"capture": {"buffer_seconds": 5}})
    with pytest.raises(SettingsError):
        Settings.from_dict({"capture": {"bitrate_kbps": "beaucoup"}})
    assert Settings.from_dict(Settings().to_dict()) == Settings()


async def test_hotkey_gives_feedback(setup):
    _, manager, _ = setup
    await manager.handle_event("clipHotkey", {"time": None})
    notice = manager.status()["notice"]
    assert notice["id"] == 1 and notice["kind"] == "error"
    assert "pas lancée" in notice["message"]
    await manager.start("test")
    await manager.handle_event("clipHotkey", {"time": None})
    notice = manager.status()["notice"]
    assert notice["id"] == 2 and notice["kind"] == "ok"
    assert "moment noté" in notice["message"]
    await manager.stop()


async def test_late_moments_are_accepted_but_not_too_old(tmp_path):
    holder: dict = {}
    bridge = CaptureBridge(holder)
    settings = make_settings(tmp_path, post_roll=30)
    clock = {"now": 1_800_000_000.0}
    manager = CaptureManager(bridge, lambda: settings, clock=lambda: clock["now"])
    await manager.start("test")
    with pytest.raises(CaptureError):
        manager.mark("chat_laugh", clock["now"] - 5)  # avant le début de la capture
    clock["now"] += 200
    with pytest.raises(CaptureError):
        manager.mark("kick_clip", clock["now"] - 170)  # plus dans le buffer de 180 s
    moment = manager.mark("chat_laugh", clock["now"] - 8, {"score": 1.5})
    assert moment.details == {"score": 1.5}
    assert manager.save_at == pytest.approx(clock["now"] - 8 + 30)
    await manager.stop()
    assert manager.clips[0]["moments"][0]["details"] == {"score": 1.5}


async def test_last_seconds_mode_saves_right_away(setup, tmp_path):
    from dataclasses import replace

    from peeko_engine.config import MontageSettings

    _, manager, settings = setup
    settings["value"] = replace(make_settings(tmp_path, post_roll=30),
                                montage=MontageSettings(manual_mode="last", last_seconds=20))
    await manager.start("test")
    manager.mark("hotkey")
    assert manager.status()["save_in"] <= 2.0  # pas d'attente de 30 s après le moment
    manager.mark("chat_laugh")  # un moment automatique garde son attente normale
    assert manager.status()["save_in"] > 20
    await manager.stop()
