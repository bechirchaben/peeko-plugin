"""Réglages de Peeko : lecture, validation et sauvegarde (settings.json)."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SETTINGS_VERSION = 2
LAYOUTS = ("gameplay", "fullscreen", "ignore")
FULLSCREEN_MODES = ("blur_fit", "center_crop")
CAMERA_SHARE_RANGE = (0.2, 0.6)
MAX_SOURCE_NAME = 256
SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,50}$")


class SettingsError(ValueError):
    """Réglage invalide envoyé par l'interface. Le message est affiché tel quel."""


def default_clips_dir() -> str:
    return str(Path.home() / "Videos" / "Peeko")


def normalize_kick_slug(value: str) -> str:
    """Accepte « heyitsbach », « kick.com/heyitsbach » ou l'URL complète."""
    text = value.strip()
    if not text:
        return ""
    text = re.sub(r"^(https?://)?(www\.)?kick\.com/", "", text, flags=re.IGNORECASE)
    text = text.split("?")[0].split("#")[0].strip("/")
    if not SLUG_RE.match(text):
        raise SettingsError(f"Nom de chaîne Kick invalide : « {value} »")
    return text.lower()


def _source_name(data: dict, key: str, where: str) -> str | None:
    value = data.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > MAX_SOURCE_NAME:
        raise SettingsError(f"{where} : nom de source invalide")
    return value


def _number(data: dict, key: str, where: str) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"{where} : « {key} » doit être un nombre")
    return float(value)


@dataclass(frozen=True)
class SceneSettings:
    """Disposition d'une scène dans le clip vertical.

    « gameplay » : la source caméra en haut, la source jeu en bas. Chaque source est rendue seule
    (la webcam posée sur la capture d'écran n'apparaît donc pas en double dans la partie jeu).
    « fullscreen » : toute la scène. « ignore » : pas de clip pendant cette scène.
    """

    layout: str = "fullscreen"
    camera_source: str | None = None
    game_source: str | None = None
    camera_share: float = 0.4  # part de la hauteur 9:16 occupée par la caméra (disposition « jeu »)
    fullscreen_mode: str = "blur_fit"

    @property
    def complete(self) -> bool:
        return self.layout != "gameplay" or (self.camera_source is not None and self.game_source is not None)

    @classmethod
    def from_dict(cls, data: Any, scene: str) -> SceneSettings:
        where = f"Scène « {scene} »"
        if not isinstance(data, dict):
            raise SettingsError(f"{where} : réglage invalide")
        layout = data.get("layout", "fullscreen")
        if layout not in LAYOUTS:
            raise SettingsError(f"{where} : disposition inconnue « {layout} »")
        mode = data.get("fullscreen_mode", "blur_fit")
        if mode not in FULLSCREEN_MODES:
            raise SettingsError(f"{where} : mode plein écran inconnu « {mode} »")
        share = _number(data, "camera_share", where) if "camera_share" in data else 0.4
        low, high = CAMERA_SHARE_RANGE
        if not low <= share <= high:
            raise SettingsError(f"{where} : la part de la caméra doit être entre {low:.0%} et {high:.0%}")
        camera = _source_name(data, "camera_source", where)
        game = _source_name(data, "game_source", where)
        if camera is not None and camera == game:
            raise SettingsError(f"{where} : la caméra et le jeu doivent être deux sources différentes")
        return cls(layout=layout, camera_source=camera, game_source=game, camera_share=share, fullscreen_mode=mode)

    def to_dict(self) -> dict:
        return {
            "layout": self.layout,
            "camera_source": self.camera_source,
            "game_source": self.game_source,
            "camera_share": round(self.camera_share, 3),
            "fullscreen_mode": self.fullscreen_mode,
            "complete": self.complete,
        }


ENCODERS = ("auto", "obs_nvenc_h264_tex", "jim_nvenc", "h264_texture_amf", "obs_qsv11_v2", "obs_x264")
BUFFER_SECONDS_RANGE = (60, 600)
BITRATE_RANGE = (2000, 20000)
POST_ROLL_RANGE = (5, 60)


def _int_in(data: dict, key: str, default: int, bounds: tuple[int, int], label: str) -> int:
    if key not in data:
        return default
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"Capture : « {label} » doit être un nombre")
    low, high = bounds
    if not low <= value <= high:
        raise SettingsError(f"Capture : « {label} » doit être entre {low} et {high}")
    return int(value)


@dataclass(frozen=True)
class CaptureSettings:
    """Capture verticale pendant le live (canevas 1080×1920 et Replay Buffer de Peeko)."""

    auto_start: bool = True  # démarre et s'arrête avec le live
    buffer_seconds: int = 180  # durée gardée en mémoire vive
    bitrate_kbps: int = 6000
    post_roll_seconds: int = 30  # attente après un moment fort avant d'écrire le fichier (pour avoir la suite)
    encoder: str = "auto"

    @classmethod
    def from_dict(cls, data: Any) -> CaptureSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages de capture invalides")
        encoder = data.get("encoder", "auto")
        if encoder not in ENCODERS:
            raise SettingsError(f"Capture : encodeur inconnu « {encoder} »")
        return cls(
            auto_start=bool(data.get("auto_start", True)),
            buffer_seconds=_int_in(data, "buffer_seconds", 180, BUFFER_SECONDS_RANGE, "durée du buffer"),
            bitrate_kbps=_int_in(data, "bitrate_kbps", 6000, BITRATE_RANGE, "débit"),
            post_roll_seconds=_int_in(data, "post_roll_seconds", 30, POST_ROLL_RANGE, "attente après le moment"),
            encoder=encoder,
        )

    def to_dict(self) -> dict:
        return {
            "auto_start": self.auto_start,
            "buffer_seconds": self.buffer_seconds,
            "bitrate_kbps": self.bitrate_kbps,
            "post_roll_seconds": self.post_roll_seconds,
            "encoder": self.encoder,
        }


@dataclass(frozen=True)
class Settings:
    kick_slug: str = ""
    clips_dir: str = field(default_factory=default_clips_dir)
    scenes: dict[str, SceneSettings] = field(default_factory=dict)
    capture: CaptureSettings = field(default_factory=CaptureSettings)

    @classmethod
    def from_dict(cls, data: Any) -> Settings:
        if not isinstance(data, dict):
            raise SettingsError("Réglages invalides")
        kick_slug = normalize_kick_slug(str(data.get("kick_slug", "")))
        clips_dir = str(data.get("clips_dir") or default_clips_dir()).strip()
        if not Path(clips_dir).is_absolute():
            raise SettingsError("Le dossier des clips doit être un chemin complet (ex. C:\\Users\\…\\Videos\\Peeko)")
        raw_scenes = data.get("scenes") or {}
        if not isinstance(raw_scenes, dict):
            raise SettingsError("Réglages des scènes invalides")
        scenes = {str(name): SceneSettings.from_dict(value, str(name)) for name, value in raw_scenes.items()}
        capture = CaptureSettings.from_dict(data.get("capture"))
        return cls(kick_slug=kick_slug, clips_dir=clips_dir, scenes=scenes, capture=capture)

    def to_dict(self) -> dict:
        return {
            "version": SETTINGS_VERSION,
            "kick_slug": self.kick_slug,
            "clips_dir": self.clips_dir,
            "scenes": {name: scene.to_dict() for name, scene in self.scenes.items()},
            "capture": self.capture.to_dict(),
        }

    def scene(self, name: str) -> SceneSettings:
        return self.scenes.get(name, SceneSettings())


class SettingsStore:
    """Fichier settings.json dans le dossier de configuration du plugin."""

    def __init__(self, config_dir: Path):
        self.path = config_dir / "settings.json"

    def load(self) -> Settings:
        if not self.path.exists():
            return Settings()
        try:
            return Settings.from_dict(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            # Fichier abîmé : on le garde de côté plutôt que de l'écraser en silence.
            backup = self.path.with_suffix(".json.bak")
            log.warning("settings.json illisible (%s), copie dans %s, réglages par défaut", exc, backup)
            try:
                os.replace(self.path, backup)
            except OSError:
                log.exception("impossible de sauvegarder %s", self.path)
            return Settings()

    def save(self, settings: Settings) -> None:
        Path(settings.clips_dir).mkdir(parents=True, exist_ok=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        data = settings.to_dict()
        for scene in data["scenes"].values():
            scene.pop("complete", None)  # calculé, pas stocké
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
