"""Commande vocale « Peeko clip » (reconnaissance locale avec Vosk, sans Internet après le téléchargement du modèle).

Le plugin envoie le son du micro en 16 kHz mono. Vosk ne cherche que quelques mots (« pico », « clip »…) :
c'est léger pour le processeur et ça limite les erreurs, même quand le streamer parle derja.
« Peeko » n'existe pas dans le vocabulaire français de Vosk : « pico » se prononce pareil.
La commande n'est reconnue que si « pico » est immédiatement suivi de « clip ».

Le modèle (vosk-model-small-fr-0.22, ~42 Mo) est téléchargé une fois dans plugin_config/peeko/models.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import queue
import shutil
import threading
import zipfile
from collections import deque
from collections.abc import Callable
from pathlib import Path

import aiohttp

try:  # chargé dans le fil principal (voir montage.py) ; absent = commande vocale indisponible
    import vosk
except ImportError:  # pragma: no cover
    vosk = None

log = logging.getLogger(__name__)

MODEL_NAME = "vosk-model-small-fr-0.22"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2
FIRST_WORDS = {"pico", "picot"}
SECOND_WORDS = {"clip", "clips"}
GRAMMAR = ["pico clip", "picot clip", "pico clips", "[unk]"]
MAX_GAP = 0.8  # secondes entre « pico » et « clip »
COOLDOWN = 5.0


def find_commands(words: list[dict]) -> list[float]:
    """Débuts (en secondes de son) des « pico clip » dans un résultat Vosk."""
    starts = []
    for first, second in zip(words, words[1:]):
        if (
            str(first.get("word")) in FIRST_WORDS
            and str(second.get("word")) in SECOND_WORDS
            and float(second.get("start", 0)) - float(first.get("end", 0)) <= MAX_GAP
        ):
            starts.append(float(first.get("start", 0)))
    return starts


class AudioClock:
    """Convertit une position dans le flux audio (secondes) en heure réelle."""

    def __init__(self) -> None:
        self.seconds = 0.0
        self._marks: deque[tuple[float, float]] = deque(maxlen=600)  # (fin du morceau en s de son, heure)

    def add(self, pcm_bytes: int, end_time: float) -> None:
        self.seconds += pcm_bytes / BYTES_PER_SECOND
        self._marks.append((self.seconds, end_time))

    def to_time(self, position: float) -> float:
        for audio_end, wall_end in self._marks:
            if audio_end >= position:
                return wall_end - (audio_end - position)
        audio_end, wall_end = self._marks[-1] if self._marks else (self.seconds, 0.0)
        return wall_end - (audio_end - position)


class VoiceCommand:
    """Gère le modèle et un fil de reconnaissance. Appelle `on_command(heure)` sur la boucle asyncio."""

    def __init__(self, models_dir: Path, http: Callable[[], aiohttp.ClientSession], on_command: Callable[[float], None]):
        self.models_dir = models_dir
        self._http = http
        self._on_command = on_command
        self.state = "off"  # off, disabled, downloading, loading, ready, listening, error
        self.progress: float | None = None
        self.error: str | None = None
        self.detections = 0
        self._model = None
        self._prepare_task: asyncio.Task | None = None
        self._queue: queue.Queue | None = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._last_command = -COOLDOWN

    @property
    def model_dir(self) -> Path:
        return self.models_dir / MODEL_NAME

    def status(self) -> dict:
        return {"state": self.state, "progress": self.progress, "error": self.error, "detections": self.detections}

    # --- modèle ---

    def prepare(self) -> asyncio.Task:
        """Télécharge (si besoin) et charge le modèle, en arrière-plan. Sans effet s'il est déjà prêt."""
        if self._prepare_task is None or (self._prepare_task.done() and self._model is None):
            self._prepare_task = asyncio.create_task(self._prepare())
        return self._prepare_task

    async def _prepare(self) -> None:
        try:
            if not (self.model_dir / "am").is_dir():
                await self._download()
            self.state, self.progress = "loading", None
            self._model = await asyncio.get_running_loop().run_in_executor(None, self._load_model)
            self.state, self.error = "ready", None
            log.info("commande vocale prête (%s)", MODEL_NAME)
        except Exception as exc:  # réseau, disque, Vosk absent… : la capture continue sans commande vocale
            self.state, self.error = "error", f"Commande vocale indisponible : {exc}"
            log.exception("préparation de la commande vocale")

    def _load_model(self):
        if vosk is None:
            raise RuntimeError("module vosk absent")
        vosk.SetLogLevel(-1)
        return vosk.Model(str(self.model_dir))

    async def _download(self) -> None:
        self.state, self.progress = "downloading", 0.0
        self.models_dir.mkdir(parents=True, exist_ok=True)
        archive = self.models_dir / f"{MODEL_NAME}.zip.part"
        log.info("téléchargement du modèle vocal : %s", MODEL_URL)
        timeout = aiohttp.ClientTimeout(total=None, sock_read=60)
        async with self._http().get(MODEL_URL, timeout=timeout) as resp:
            resp.raise_for_status()
            total = resp.content_length or 0
            done = 0
            with archive.open("wb") as file:
                async for chunk in resp.content.iter_chunked(256 * 1024):
                    file.write(chunk)
                    done += len(chunk)
                    if total:
                        self.progress = round(done / total, 3)
        await asyncio.get_running_loop().run_in_executor(None, self._extract, archive)

    def _extract(self, archive: Path) -> None:
        target = self.model_dir
        temp = self.models_dir / f"{MODEL_NAME}.tmp"
        shutil.rmtree(temp, ignore_errors=True)
        with zipfile.ZipFile(archive) as zf:
            for member in zf.namelist():  # pas de chemin qui sorte du dossier
                resolved = (temp / member).resolve()
                if not str(resolved).startswith(str(temp.resolve())):
                    raise ValueError(f"archive du modèle invalide : {member}")
            zf.extractall(temp)
        extracted = temp / MODEL_NAME
        shutil.rmtree(target, ignore_errors=True)
        (extracted if extracted.is_dir() else temp).rename(target)
        shutil.rmtree(temp, ignore_errors=True)
        archive.unlink(missing_ok=True)

    # --- écoute ---

    async def start(self) -> bool:
        await self.prepare()
        if self._model is None:
            return False
        self.stop()
        self._loop = asyncio.get_running_loop()
        self._queue = queue.Queue(maxsize=200)
        self._thread = threading.Thread(target=self._run, args=(self._queue,), name="peeko-voice", daemon=True)
        self._thread.start()
        self.state = "listening"
        return True

    def stop(self) -> None:
        if self._queue is not None:
            self._queue.put(None)
        self._queue = None
        self._thread = None
        if self.state == "listening":
            self.state = "ready"

    def feed(self, pcm_base64: str, end_time: float) -> None:
        if self._queue is None:
            return
        try:
            self._queue.put_nowait((base64.b64decode(pcm_base64), end_time))
        except (queue.Full, ValueError):
            pass  # processeur saturé ou morceau abîmé : on saute ce quart de seconde

    def _run(self, chunks: queue.Queue) -> None:
        recognizer = vosk.KaldiRecognizer(self._model, SAMPLE_RATE, json.dumps(GRAMMAR, ensure_ascii=False))
        recognizer.SetWords(True)
        clock = AudioClock()
        while True:
            item = chunks.get()
            if item is None:
                return
            pcm, end_time = item
            clock.add(len(pcm), end_time)
            if not recognizer.AcceptWaveform(pcm):
                continue
            result = json.loads(recognizer.Result())
            for start in find_commands(result.get("result") or []):
                at = clock.to_time(start)
                if self._loop is not None:
                    self._loop.call_soon_threadsafe(self._command, at)

    def _command(self, at: float) -> None:
        if at - self._last_command < COOLDOWN:
            return
        self._last_command = at
        self.detections += 1
        log.info("commande vocale « Peeko clip » reconnue")
        self._on_command(at)
