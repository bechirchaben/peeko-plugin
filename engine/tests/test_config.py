import json

import pytest

from peeko_engine.config import SceneSettings, Settings, SettingsError, SettingsStore, normalize_kick_slug


@pytest.mark.parametrize(
    "raw",
    ["heyitsbach", "HeyItsBach", " kick.com/heyitsbach ", "https://kick.com/heyitsbach/", "https://www.kick.com/heyitsbach?x=1"],
)
def test_normalize_kick_slug_accepts_name_or_url(raw):
    assert normalize_kick_slug(raw) == "heyitsbach"


def test_normalize_kick_slug_empty_is_allowed():
    assert normalize_kick_slug("  ") == ""


@pytest.mark.parametrize("raw", ["hey its bach", "kick.com/a/b", "<script>", "a" * 51])
def test_normalize_kick_slug_rejects_garbage(raw):
    with pytest.raises(SettingsError):
        normalize_kick_slug(raw)


def test_gameplay_scene_is_complete_only_with_both_sources():
    assert not SceneSettings.from_dict({"layout": "gameplay", "camera_source": "Webcam"}, "Jeu").complete
    assert SceneSettings.from_dict(
        {"layout": "gameplay", "camera_source": "Webcam", "game_source": "Capture"}, "Jeu"
    ).complete
    assert SceneSettings.from_dict({"layout": "fullscreen"}, "Chat").complete


def test_scene_source_names_are_validated():
    assert SceneSettings.from_dict({"camera_source": ""}, "Jeu").camera_source is None
    with pytest.raises(SettingsError, match="source"):
        SceneSettings.from_dict({"camera_source": 42}, "Jeu")
    with pytest.raises(SettingsError, match="deux sources différentes"):
        SceneSettings.from_dict({"camera_source": "Cam", "game_source": "Cam"}, "Jeu")


def test_old_rectangle_settings_are_ignored():
    # settings.json v1 : zones dessinées à la main, remplacées par les sources
    scene = SceneSettings.from_dict({"layout": "gameplay", "camera": {"x": 0, "y": 0, "w": 0.3, "h": 0.3}}, "Jeu")
    assert "camera" not in scene.to_dict()
    assert not scene.complete


def test_scene_rejects_unknown_layout_and_bad_share():
    with pytest.raises(SettingsError, match="disposition"):
        SceneSettings.from_dict({"layout": "split"}, "S")
    with pytest.raises(SettingsError, match="part de la caméra"):
        SceneSettings.from_dict({"layout": "gameplay", "camera_share": 0.9}, "S")
    with pytest.raises(SettingsError, match="nombre"):
        SceneSettings.from_dict({"camera_share": True}, "S")


def test_settings_require_absolute_clips_dir():
    with pytest.raises(SettingsError, match="chemin complet"):
        Settings.from_dict({"clips_dir": "clips"})


def test_store_roundtrip(tmp_path):
    store = SettingsStore(tmp_path / "cfg")
    settings = Settings.from_dict(
        {
            "kick_slug": "kick.com/HeyItsBach",
            "clips_dir": str(tmp_path / "clips"),
            "scenes": {
                "Jeu": {"layout": "gameplay", "camera_source": "Webcam", "game_source": "Écran", "camera_share": 0.35}
            },
        }
    )
    store.save(settings)

    assert (tmp_path / "clips").is_dir()
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert "complete" not in saved["scenes"]["Jeu"]
    assert store.load() == settings
    assert store.load().scene("Inconnue").layout == "fullscreen"


def test_store_keeps_corrupt_file_aside(tmp_path):
    store = SettingsStore(tmp_path)
    store.path.write_text("{pas du json", encoding="utf-8")
    assert store.load() == Settings()
    assert store.path.with_suffix(".json.bak").exists()
    assert not store.path.exists()
