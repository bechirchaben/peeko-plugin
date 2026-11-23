"""Mesure du micro pendant une session de capture.

Demande au plugin de mesurer la source micro (choisie dans l'onglet ou trouvée automatiquement),
reçoit les niveaux 4 fois par seconde, les enregistre dans `audio.jsonl` (pour rejouer le live) et
envoie les passages forts au juge des moments.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import IO

from .audio_detector import AUDIO_SENSITIVITY, AudioDetector
from .bridge import ObsBridge, ObsError, ObsUnavailable
from .capture import CaptureManager
from .config import Settings
from .moments import MomentJudge
from .voice import VoiceCommand

log = logging.getLogger(__name__)

MIC_TYPES = ("wasapi_input_capture", "dshow_input")
MIC_WORDS = ("mic", "micro", "voix", "voice")


def suggest_audio_source(sources: list[dict]) -> str | None:
    """Le micro le plus probable parmi les sources audio d'OBS."""
    def name(source: dict) -> str:
        return str(source.get("name") or "")

    inputs = [s for s in sources if s.get("type") == "wasapi_input_capture"]
    for source in inputs:
        if any(word in name(source).lower() for word in MIC_WORDS):
            return name(source)
    if inputs:
        return name(inputs[0])
    for source in sources:
        if any(word in name(source).lower() for word in MIC_WORDS):
            return name(source)
    return None


class AudioMonitor:
    def __init__(
        self,
        bridge: ObsBridge,
        capture: CaptureManager,
        judge: MomentJudge,
        settings: Callable[[], Settings],
        voice: VoiceCommand | None = None,
    ):
        self._bridge = bridge
        self._judge = judge
        self._settings = settings
        self._voice = voice
        self._voice_task: asyncio.Task | None = None
        self._file: IO[str] | None = None
        self.detector: AudioDetector | None = None
        self.state = "off"  # off, disabled, no_source, listening, error
        self.source: str | None = None
        self.error: str | None = None
        bridge.on_event(self.handle_event)
        capture.add_listener(self)

    def status(self) -> dict:
        detector = self.detector
        return {
            "state": self.state,
            "source": self.source,
            "error": self.error,
            "level_db": round(detector.level_db, 1) if detector else None,
            "usual_db": round(detector.baseline_db, 1) if detector and detector.baseline_db is not None else None,
        }

    async def list_sources(self) -> dict:
        result = await self._bridge.request("getAudioSources")
        sources = result.get("sources") or []
        return {"sources": sources, "suggested": suggest_audio_source(sources)}

    # --- cycle de vie (appelé par la capture) ---

    async def session_started(self, session_dir: Path, kind: str) -> None:
        self.session_stopped()
        all_settings = self._settings()
        settings = all_settings.audio
        use_voice = all_settings.voice.enabled and self._voice is not None
        self.error = None
        self.detector = None
        if not settings.enabled and not use_voice:
            self.state = "disabled"
            return
        try:
            source = settings.source or (await self.list_sources())["suggested"]
            if not source:
                self.state, self.source = "no_source", None
                return
            await self._bridge.request("setAudioMeter", {"source": source, "pcm": use_voice})
        except (ObsError, ObsUnavailable) as exc:
            self.state, self.error = "error", str(exc)
            log.warning("micro : %s", exc)
            return
        self.source = source
        self.state = "listening"
        if use_voice:  # le modèle peut devoir être téléchargé : on ne bloque pas le démarrage de la capture
            self._voice_task = asyncio.create_task(self._voice.start())
        if not settings.enabled:
            return  # micro utilisé seulement pour la commande vocale
        self.detector = AudioDetector(AUDIO_SENSITIVITY[settings.sensitivity])
        try:
            self._file = (session_dir / "audio.jsonl").open("a", encoding="utf-8", buffering=1)
        except OSError:
            log.exception("audio.jsonl non créé")
        log.info("micro surveillé : %s", source)

    def session_stopped(self) -> None:
        if self._voice_task:
            self._voice_task.cancel()
            self._voice_task = None
        if self._voice:
            self._voice.stop()
        if self._file:
            self._file.close()
            self._file = None
        if self.state == "listening":
            self.state = "off"
            if self._bridge.connected:
                asyncio.ensure_future(self._stop_meter())

    async def _stop_meter(self) -> None:
        try:
            await self._bridge.request("setAudioMeter", {"source": ""})
        except (ObsError, ObsUnavailable):
            pass

    # --- niveaux reçus du plugin ---

    def handle_event(self, name: str, data: dict) -> None:
        if name != "audioLevel" or self.state != "listening":
            return
        try:
            at, rms = float(data["t"]), float(data["rms"])
        except (KeyError, TypeError, ValueError):
            return
        if self._voice and data.get("pcm"):
            self._voice.feed(str(data["pcm"]), at)
        if self.detector is None:
            return
        detection = self.detector.add(at, rms)
        if self._file:
            try:
                self._file.write(json.dumps({"t": round(at, 2), "rms": round(rms, 1)}) + "\n")
            except OSError:
                log.exception("écriture de audio.jsonl")
        if detection:
            self._judge.submit(detection.reason, detection.time, detection.score, detection.details)
