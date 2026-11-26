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
TWITCH_RE = re.compile(r"^[A-Za-z0-9_]{3,25}$")
PLATFORMS = ("kick", "twitch")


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


def normalize_twitch_login(value: str) -> str:
    """Accepte « heyitsbach », « twitch.tv/heyitsbach » ou l'URL complète."""
    text = value.strip()
    if not text:
        return ""
    text = re.sub(r"^(https?://)?(www\.|m\.)?twitch\.tv/", "", text, flags=re.IGNORECASE)
    text = text.split("?")[0].split("#")[0].strip("/")
    if not TWITCH_RE.match(text):
        raise SettingsError(f"Nom de chaîne Twitch invalide : « {value} »")
    return text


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


SENSITIVITIES = ("low", "normal", "high")
MAX_LAUGH_WORDS = 50
MAX_LAUGH_WORD_LENGTH = 40


@dataclass(frozen=True)
class ChatSettings:
    """Détection des moments forts dans le chat Kick."""

    enabled: bool = True
    sensitivity: str = "normal"  # low / normal / high
    laugh_words: tuple[str, ...] = ()  # mots de rire en plus de la liste intégrée
    kick_clips: bool = True  # les clips créés par les viewers sont aussi des moments forts

    @classmethod
    def from_dict(cls, data: Any) -> ChatSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages du chat invalides")
        sensitivity = data.get("sensitivity", "normal")
        if sensitivity not in SENSITIVITIES:
            raise SettingsError(f"Chat : sensibilité inconnue « {sensitivity} »")
        raw_words = data.get("laugh_words") or []
        if isinstance(raw_words, str):
            raw_words = raw_words.split(",")
        if not isinstance(raw_words, (list, tuple)):
            raise SettingsError("Chat : liste des mots de rire invalide")
        words: list[str] = []
        for raw in raw_words:
            word = str(raw).strip().lower()
            if not word or word in words:
                continue
            if len(word) > MAX_LAUGH_WORD_LENGTH:
                raise SettingsError(f"Chat : mot de rire trop long « {word[:20]}… »")
            words.append(word)
        if len(words) > MAX_LAUGH_WORDS:
            raise SettingsError(f"Chat : {MAX_LAUGH_WORDS} mots de rire au maximum")
        return cls(
            enabled=bool(data.get("enabled", True)),
            sensitivity=sensitivity,
            laugh_words=tuple(words),
            kick_clips=bool(data.get("kick_clips", True)),
        )

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "sensitivity": self.sensitivity,
            "laugh_words": list(self.laugh_words),
            "kick_clips": self.kick_clips,
        }


THRESHOLD_RANGE = (0.5, 3.0)


SUBTITLE_MODES = ("auto", "english")
# « original » (derja sans traduction) a été retiré : Whisper et les modèles tunisiens testés écrivaient mal
# la derja mélangée de français/anglais. Les anciens réglages repassent en « auto ».
RETIRED_SUBTITLE_MODES = {"original": "auto"}
SUBTITLE_QUALITIES = ("auto", "fast", "balanced", "best")
SUBTITLE_POSITIONS = ("under_camera", "bottom", "middle")


@dataclass(frozen=True)
class SubtitleSettings:
    """Sous-titres incrustés dans les clips montés (transcription locale avec Whisper)."""

    enabled: bool = True
    mode: str = "auto"  # auto : derja / arabe → anglais, français et anglais gardés ; english
    quality: str = "auto"  # auto : large-v3 avec carte NVIDIA, medium sur processeur ; fast = small ; best = large-v3
    position: str = "under_camera"  # sous le badge de la chaîne ; bottom ; middle

    @classmethod
    def from_dict(cls, data: Any) -> SubtitleSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages des sous-titres invalides")
        mode = data.get("mode", "auto")
        mode = RETIRED_SUBTITLE_MODES.get(mode, mode)
        quality = data.get("quality", "auto")
        if mode not in SUBTITLE_MODES:
            raise SettingsError(f"Sous-titres : langue inconnue « {mode} »")
        if quality not in SUBTITLE_QUALITIES:
            raise SettingsError(f"Sous-titres : qualité inconnue « {quality} »")
        position = data.get("position", "under_camera")
        if position not in SUBTITLE_POSITIONS:
            raise SettingsError(f"Sous-titres : position inconnue « {position} »")
        return cls(enabled=bool(data.get("enabled", True)), mode=mode, quality=quality, position=position)

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "mode": self.mode, "quality": self.quality, "position": self.position}


SLOT_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


@dataclass(frozen=True)
class PublishSettings:
    """Créneaux quotidiens proposés par « Programmer au prochain créneau » (heure locale)."""

    slots: tuple[str, ...] = ("18:00",)

    @classmethod
    def from_dict(cls, data: Any) -> PublishSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages de publication invalides")
        raw = data.get("slots", ["18:00"])
        if not isinstance(raw, list) or not raw or len(raw) > 12:
            raise SettingsError("Publication : indique de 1 à 12 créneaux")
        slots = []
        for slot in raw:
            value = str(slot).strip()
            if len(value) == 4:
                value = "0" + value  # « 9:30 » → « 09:30 »
            if not SLOT_RE.match(value):
                raise SettingsError(f"Publication : créneau invalide « {slot} » (format 18:00)")
            if value not in slots:
                slots.append(value)
        return cls(slots=tuple(sorted(slots)))

    def to_dict(self) -> dict:
        return {"slots": list(self.slots)}


TITLE_LANGUAGES = ("en", "fr", "es", "ar")


@dataclass(frozen=True)
class TitleSettings:
    """Titres, descriptions et hashtags proposés par l'IA locale (liste de validation)."""

    auto: bool = True  # écrire les textes juste après le montage
    languages: tuple[str, ...] = TITLE_LANGUAGES  # le titre principal est dans la première langue

    @classmethod
    def from_dict(cls, data: Any) -> TitleSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages des titres invalides")
        raw = data.get("languages", list(TITLE_LANGUAGES))
        if not isinstance(raw, list) or not raw:
            raise SettingsError("Titres : choisis au moins une langue")
        unknown = [lang for lang in raw if lang not in TITLE_LANGUAGES]
        if unknown:
            raise SettingsError(f"Titres : langue inconnue « {unknown[0]} »")
        languages = tuple(dict.fromkeys(raw))  # sans doublon, dans l'ordre choisi
        return cls(auto=bool(data.get("auto", True)), languages=languages)

    def to_dict(self) -> dict:
        return {"auto": self.auto, "languages": list(self.languages)}


MANUAL_MODES = ("around", "last")


def _choice(data: dict, key: str, default: str, allowed: tuple[str, ...], what: str) -> str:
    value = data.get(key, default)
    if value not in allowed:
        raise SettingsError(f"Réglage inconnu pour « {what} » : {value}")
    return value


@dataclass(frozen=True)
class MontageSettings:
    """Montage des clips verticaux à la fin du live."""

    auto: bool = True  # monter automatiquement à la fin de chaque capture
    before: int = 15  # secondes gardées avant un moment automatique
    after: int = 20  # secondes gardées après
    max_length: int = 60
    overlay: bool = True  # badge « logo + Kick : chaîne » (ou Twitch) sous la webcam, avec le nom de la carte Chaîne
    # Clip à la main (raccourci, bouton, « Peeko clip ») : « around » = autour du moment (avant + un peu après),
    # « last » = seulement les `last_seconds` dernières secondes, écrites tout de suite (pas d'attente).
    manual_mode: str = "around"
    last_seconds: int = 30

    @classmethod
    def from_dict(cls, data: Any) -> MontageSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages du montage invalides")
        return cls(
            auto=bool(data.get("auto", True)),
            before=_int_in(data, "before", 15, (5, 40), "secondes avant"),
            after=_int_in(data, "after", 20, (5, 40), "secondes après"),
            max_length=_int_in(data, "max_length", 60, (20, 180), "durée maximale"),
            overlay=bool(data.get("overlay", True)),
            manual_mode=_choice(data, "manual_mode", "around", MANUAL_MODES, "mode du clip à la main"),
            last_seconds=_int_in(data, "last_seconds", 30, (10, 120), "dernières secondes"),
        )

    def to_dict(self) -> dict:
        return {
            "auto": self.auto,
            "before": self.before,
            "after": self.after,
            "max_length": self.max_length,
            "overlay": self.overlay,
            "manual_mode": self.manual_mode,
            "last_seconds": self.last_seconds,
        }


@dataclass(frozen=True)
class VoiceSettings:
    """Commande vocale « Peeko clip » : comme le raccourci, le moment devient toujours un clip."""

    enabled: bool = True

    @classmethod
    def from_dict(cls, data: Any) -> VoiceSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages de la commande vocale invalides")
        return cls(enabled=bool(data.get("enabled", True)))

    def to_dict(self) -> dict:
        return {"enabled": self.enabled}


@dataclass(frozen=True)
class AudioSettings:
    """Détection des moments forts au son du micro (le streamer crie ou rit fort)."""

    enabled: bool = True
    source: str = ""  # source audio d'OBS ; vide = choix automatique du micro
    sensitivity: str = "normal"

    @classmethod
    def from_dict(cls, data: Any) -> AudioSettings:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise SettingsError("Réglages du micro invalides")
        sensitivity = data.get("sensitivity", "normal")
        if sensitivity not in SENSITIVITIES:
            raise SettingsError(f"Micro : sensibilité inconnue « {sensitivity} »")
        return cls(
            enabled=bool(data.get("enabled", True)),
            source=_source_name(data, "source", "Micro") or "",
            sensitivity=sensitivity,
        )

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "source": self.source, "sensitivity": self.sensitivity}


@dataclass(frozen=True)
class Settings:
    kick_slug: str = ""
    platform: str = "kick"  # plateforme du live : badge des clips (logo, couleurs) et lecture du chat
    twitch_login: str = ""
    clips_dir: str = field(default_factory=default_clips_dir)
    scenes: dict[str, SceneSettings] = field(default_factory=dict)
    capture: CaptureSettings = field(default_factory=CaptureSettings)
    chat: ChatSettings = field(default_factory=ChatSettings)
    audio: AudioSettings = field(default_factory=AudioSettings)
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    montage: MontageSettings = field(default_factory=MontageSettings)
    subtitles: SubtitleSettings = field(default_factory=SubtitleSettings)
    titles: TitleSettings = field(default_factory=TitleSettings)
    publish: PublishSettings = field(default_factory=PublishSettings)
    language: str = "auto"  # interface : auto (langue de Windows), fr, en
    onboarded: bool = False  # premier lancement guidé terminé (ou passé)
    # Score combiné (chat + micro) à atteindre pour garder un moment. Le raccourci et les clips Kick passent toujours.
    threshold: float = 1.0

    @classmethod
    def from_dict(cls, data: Any) -> Settings:
        if not isinstance(data, dict):
            raise SettingsError("Réglages invalides")
        kick_slug = normalize_kick_slug(str(data.get("kick_slug", "")))
        platform = data.get("platform", "kick")
        if platform not in PLATFORMS:
            raise SettingsError(f"Plateforme inconnue « {platform} »")
        twitch_login = normalize_twitch_login(str(data.get("twitch_login", "")))
        clips_dir = str(data.get("clips_dir") or default_clips_dir()).strip()
        if not Path(clips_dir).is_absolute():
            raise SettingsError("Le dossier des clips doit être un chemin complet (ex. C:\\Users\\…\\Videos\\Peeko)")
        raw_scenes = data.get("scenes") or {}
        if not isinstance(raw_scenes, dict):
            raise SettingsError("Réglages des scènes invalides")
        scenes = {str(name): SceneSettings.from_dict(value, str(name)) for name, value in raw_scenes.items()}
        capture = CaptureSettings.from_dict(data.get("capture"))
        chat = ChatSettings.from_dict(data.get("chat"))
        audio = AudioSettings.from_dict(data.get("audio"))
        voice = VoiceSettings.from_dict(data.get("voice"))
        montage = MontageSettings.from_dict(data.get("montage"))
        subtitles = SubtitleSettings.from_dict(data.get("subtitles"))
        titles = TitleSettings.from_dict(data.get("titles"))
        publish = PublishSettings.from_dict(data.get("publish"))
        language = data.get("language", "auto")
        # Réglages d'avant l'assistant : déjà configuré si une chaîne ou une scène est renseignée
        onboarded = bool(data.get("onboarded", bool(kick_slug or twitch_login or raw_scenes)))
        if language not in ("auto", "fr", "en"):
            raise SettingsError(f"Langue de l'interface inconnue « {language} »")
        threshold = _number(data, "threshold", "Seuil") if "threshold" in data else 1.0
        low, high = THRESHOLD_RANGE
        if not low <= threshold <= high:
            raise SettingsError(f"Le seuil de déclenchement doit être entre {low} et {high}")
        return cls(
            kick_slug=kick_slug,
            platform=platform,
            twitch_login=twitch_login,
            clips_dir=clips_dir,
            scenes=scenes,
            capture=capture,
            chat=chat,
            audio=audio,
            voice=voice,
            montage=montage,
            subtitles=subtitles,
            titles=titles,
            publish=publish,
            language=language,
            onboarded=onboarded,
            threshold=round(threshold, 2),
        )

    def to_dict(self) -> dict:
        return {
            "version": SETTINGS_VERSION,
            "kick_slug": self.kick_slug,
            "platform": self.platform,
            "twitch_login": self.twitch_login,
            "clips_dir": self.clips_dir,
            "scenes": {name: scene.to_dict() for name, scene in self.scenes.items()},
            "capture": self.capture.to_dict(),
            "chat": self.chat.to_dict(),
            "audio": self.audio.to_dict(),
            "voice": self.voice.to_dict(),
            "montage": self.montage.to_dict(),
            "subtitles": self.subtitles.to_dict(),
            "titles": self.titles.to_dict(),
            "publish": self.publish.to_dict(),
            "language": self.language,
            "onboarded": self.onboarded,
            "threshold": self.threshold,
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
