"""Capture verticale pendant le live : sessions, moments forts et écriture des clips.

Le plugin fait le travail vidéo (canevas 1080×1920, encodeur, Replay Buffer en mémoire vive).
Le moteur décide quand démarrer, quand arrêter et quand écrire le buffer sur le disque :

  - un dossier par live (ou par test) dans le dossier des clips ;
  - un moment fort (raccourci « Clip ! », bouton, plus tard le chat et l'audio) attend `post_roll_seconds`
    pour avoir la suite, puis le buffer est écrit. Les moments proches partagent le même fichier ;
  - à côté de chaque vidéo, un fichier .json décrit les moments (heure, raison, scène, position dans la vidéo) ;
  - perf.csv mesure la charge d'OBS pendant la session.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .bridge import ObsBridge, ObsError, ObsUnavailable
from .config import Settings

log = logging.getLogger(__name__)

LAST_SECONDS_REASONS = {"hotkey", "button", "voice"}
LAST_SECONDS_FLUSH = 2.0  # laisse l'encodeur finir les dernières images avant d'écrire
PRE_ROLL_SECONDS = 15  # le montage garde 15 s avant le pic : il faut au moins ça dans le buffer
SAVE_TIMEOUT = 60.0
PERF_INTERVAL = 5.0
MAX_LISTED_CLIPS = 20
PERF_COLUMNS = (
    "time", "cpu_percent", "obs_fps", "frame_time_ms", "render_lagged", "render_total",
    "encode_skipped", "encode_total", "vertical_skipped", "vertical_total",
)


class CaptureError(RuntimeError):
    """Action impossible dans l'état actuel (message affiché tel quel)."""


@dataclass
class Moment:
    time: float  # horodatage (secondes depuis 1970)
    reason: str  # "hotkey", "button", "chat_laugh", "chat_peak", "kick_clip" (plus tard : "audio")
    scene: str | None = None
    details: dict | None = None  # score et messages du chat, infos du clip Kick…


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")


class CaptureManager:
    def __init__(
        self,
        bridge: ObsBridge,
        settings: Callable[[], Settings],
        clock: Callable[[], float] = time.time,
    ):
        self._bridge = bridge
        self._settings = settings
        self._clock = clock
        self.active = False
        self.kind: str | None = None
        self.session_dir: Path | None = None
        self.started_at: float | None = None
        self.encoder: str | None = None
        self.error: str | None = None
        self.stats: dict = {}
        self.clips: list[dict] = []
        # Dernier message pour l'interface (le raccourci est souvent pressé en jeu, onglet caché).
        self.notice: dict = {"id": 0, "kind": "ok", "message": ""}
        self.pending: list[Moment] = []
        self.save_at: float | None = None
        self._timer: asyncio.Task | None = None
        self._perf_task: asyncio.Task | None = None
        self._save_lock = asyncio.Lock()
        self._inflight: tuple[list[Moment], float, asyncio.Future] | None = None
        self._transition = asyncio.Lock()
        self._listeners: list = []
        bridge.on_event(self.handle_event)

    def add_listener(self, listener) -> None:
        """`listener` reçoit session_started(dossier, type) (async) et session_stopped() (sync)."""
        self._listeners.append(listener)

    # --- état pour l'interface ---

    def status(self) -> dict:
        settings = self._settings().capture
        return {
            "active": self.active,
            "kind": self.kind,
            "session_dir": str(self.session_dir) if self.session_dir else None,
            "started_at": self.started_at,
            "encoder": self.encoder,
            "error": self.error,
            "pending": len(self.pending),
            "save_in": max(0.0, round(self.save_at - self._clock(), 1)) if self.save_at else None,
            "saving": self._inflight is not None,
            "clips": self.clips[-MAX_LISTED_CLIPS:][::-1],
            "stats": self.stats,
            "auto_start": settings.auto_start,
            "notice": self.notice,
        }

    # --- configuration envoyée au plugin ---

    async def push_config(self) -> None:
        """Envoie les dispositions des scènes au plugin (au démarrage et à chaque sauvegarde des réglages)."""
        if not self._bridge.connected:
            return
        scenes = {name: scene.to_dict() for name, scene in self._settings().scenes.items()}
        try:
            await self._bridge.request("setVerticalConfig", {"scenes": scenes})
        except (ObsError, ObsUnavailable) as exc:
            log.warning("dispositions non envoyées au plugin : %s", exc)

    # --- démarrage / arrêt ---

    async def start(self, kind: str = "live") -> dict:
        async with self._transition:
            if self.active:
                return self.status()
            settings = self._settings()
            session_dir = self._new_session_dir(Path(settings.clips_dir), kind)
            session_dir.mkdir(parents=True, exist_ok=True)
            params = {
                "directory": str(session_dir),
                "bufferSeconds": settings.capture.buffer_seconds,
                "bitrateKbps": settings.capture.bitrate_kbps,
                "encoder": settings.capture.encoder,
            }
            await self.push_config()
            try:
                result = await self._bridge.request("startVertical", params, timeout=30)
            except ObsError as exc:
                self.error = str(exc)
                with contextlib.suppress(OSError):
                    session_dir.rmdir()  # dossier vide : rien à garder
                raise
            self.active = True
            self.kind = kind
            self.session_dir = session_dir
            self.started_at = self._clock()
            self.encoder = (result or {}).get("encoderName") or (result or {}).get("encoder")
            self.error = None
            self.clips = []
            self.stats = {"vertical": result or {}}
            self._write_session_info()
            self._perf_task = asyncio.create_task(self._perf_loop())
            for listener in self._listeners:
                try:
                    await listener.session_started(session_dir, kind)
                except Exception:  # un détecteur en panne ne doit pas empêcher la capture
                    log.exception("démarrage de %s", type(listener).__name__)
            log.info("capture verticale (%s) : %s, encodeur %s", kind, session_dir, self.encoder)
            return self.status()

    async def stop(self) -> dict:
        async with self._transition:
            if not self.active:
                return self.status()
            for listener in self._listeners:  # derniers moments en attente de jugement
                stopping = getattr(listener, "session_stopping", None)
                if stopping:
                    try:
                        await stopping()
                    except Exception:
                        log.exception("fin de session de %s", type(listener).__name__)
            if self.pending:
                await self.save_now()  # les moments en attente ne doivent pas être perdus
            async with self._save_lock:  # attend la fin d'une écriture en cours
                pass
            try:
                await self._bridge.request("stopVertical")
            except (ObsError, ObsUnavailable) as exc:
                log.warning("arrêt de la capture verticale : %s", exc)
            self._finish()
            return self.status()

    def _finish(self, error: str | None = None) -> None:
        self.active = False
        self.error = error
        self._cancel_timer()
        if self._inflight and not self._inflight[2].done():
            self._inflight[2].set_result(None)  # plus d'écriture à attendre
        if self._perf_task:
            self._perf_task.cancel()
            self._perf_task = None
        if self.pending:
            log.warning("%d moment(s) perdu(s) : la capture s'est arrêtée avant l'écriture", len(self.pending))
            self.pending = []
        for listener in self._listeners:
            try:
                listener.session_stopped()
            except Exception:
                log.exception("arrêt de %s", type(listener).__name__)
        self._write_session_info(ended=True)
        log.info("capture verticale terminée (%d clip(s))", len(self.clips))

    @staticmethod
    def _new_session_dir(clips_dir: Path, kind: str) -> Path:
        label = "live" if kind == "live" else "test"
        base = clips_dir / f"{datetime.now():%Y-%m-%d %Hh%M} {label}"
        candidate, number = base, 2
        while candidate.exists():
            candidate = base.with_name(f"{base.name} ({number})")
            number += 1
        return candidate

    def _write_session_info(self, ended: bool = False) -> None:
        if not self.session_dir:
            return
        settings = self._settings()
        info = {
            "kind": self.kind,
            "started_at": _iso(self.started_at) if self.started_at else None,
            "ended_at": _iso(self._clock()) if ended else None,
            "encoder": self.encoder,
            "kick_slug": settings.kick_slug,
            "buffer_seconds": settings.capture.buffer_seconds,
            "bitrate_kbps": settings.capture.bitrate_kbps,
            "clips": [clip["file"] for clip in self.clips],
        }
        try:
            (self.session_dir / "session.json").write_text(
                json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            log.exception("session.json non écrit")

    # --- moments forts ---

    def mark(self, reason: str, at: float | None = None, details: dict | None = None) -> Moment:
        """Note un moment fort. Le buffer sera écrit `post_roll_seconds` après le moment.

        `at` peut être dans le passé (le chat et les clips Kick réagissent avec du retard).
        """
        if not self.active:
            raise CaptureError("La capture verticale n'est pas lancée")
        now = self._clock()
        capture = self._settings().capture
        moment_time = min(at or now, now)
        if self.started_at and moment_time < self.started_at:
            raise CaptureError("Moment antérieur au début de la capture")
        if now - moment_time > capture.buffer_seconds - PRE_ROLL_SECONDS:
            raise CaptureError("Moment trop ancien : il n'est plus dans le buffer")
        moment = Moment(
            time=moment_time, reason=reason, scene=self._bridge.state.get("currentScene"), details=details
        )
        montage = self._settings().montage
        if montage.manual_mode == "last" and reason in LAST_SECONDS_REASONS:
            target = moment.time + LAST_SECONDS_FLUSH  # « dernières secondes » : rien à attendre après le moment
        else:
            target = moment.time + capture.post_roll_seconds
        if self.pending:
            first = min(m.time for m in [*self.pending, moment])
            if max(target, self.save_at or target) - first <= capture.buffer_seconds - PRE_ROLL_SECONDS:
                # assez proche : même fichier, écrit un peu plus tard pour avoir la suite du nouveau moment
                self.pending.append(moment)
                self._schedule(max(target, self.save_at or target))
                log.info("moment « %s » ajouté au clip en préparation", reason)
                return moment
            # trop loin du premier : on écrit le clip en cours tout de suite et on en commence un autre
            asyncio.create_task(self._save_batch(self._take_pending()))
        self.pending = [moment]
        self._schedule(target)
        log.info("moment « %s » : écriture dans %d s", reason, round(target - now))
        return moment

    def _schedule(self, when: float) -> None:
        self._cancel_timer()
        self.save_at = when
        self._timer = asyncio.create_task(self._save_later(when))

    def _cancel_timer(self) -> None:
        if self._timer and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = None
        self.save_at = None

    async def _save_later(self, when: float) -> None:
        await asyncio.sleep(max(0.0, when - self._clock()))
        self._timer = None  # c'est nous : ne pas nous annuler
        await self.save_now()

    def _take_pending(self) -> list[Moment]:
        moments, self.pending = self.pending, []
        self._cancel_timer()
        return moments

    async def save_now(self) -> dict | None:
        return await self._save_batch(self._take_pending())

    async def _save_batch(self, moments: list[Moment]) -> dict | None:
        """Écrit le buffer sur le disque. Une écriture à la fois : OBS ignore un « save » pendant une écriture."""
        if not moments:
            return None
        async with self._save_lock:
            if not self.active:
                log.warning("%d moment(s) perdu(s) : capture arrêtée", len(moments))
                return None
            future = asyncio.get_running_loop().create_future()
            self._inflight = (moments, self._clock(), future)
            try:
                await self._bridge.request("saveVertical")
                return await asyncio.wait_for(future, SAVE_TIMEOUT)
            except (ObsError, ObsUnavailable, asyncio.TimeoutError) as exc:
                self.error = f"Clip non enregistré : {exc or 'OBS ne répond pas'}"
                log.error("%s", self.error)
                return None
            finally:
                self._inflight = None

    def _on_saved(self, path: str) -> None:
        if self._inflight is None:
            log.warning("fichier vertical écrit sans demande de Peeko : %s", path)
            return
        moments, end_time, future = self._inflight
        video = Path(path)
        clip = {
            "file": video.name,
            "path": str(video),
            "saved_at": _iso(self._clock()),
            "end_time": end_time,
            "buffer_seconds": self._settings().capture.buffer_seconds,
            "moments": [
                {**asdict(m), "at": _iso(m.time), "seconds_before_end": round(end_time - m.time, 2)} for m in moments
            ],
        }
        try:
            video.with_suffix(".json").write_text(json.dumps(clip, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            log.exception("infos du clip non écrites")
        self.clips.append(clip)
        self._write_session_info()
        log.info("clip vertical écrit : %s (%d moment(s))", video.name, len(moments))
        if not future.done():
            future.set_result(clip)

    # --- événements du plugin ---

    async def handle_event(self, name: str, data: dict) -> None:
        try:
            if name == "verticalSaved":
                self._on_saved(str(data.get("path") or ""))
            elif name == "verticalStopped":
                if self.active:
                    message = data.get("error") or f"code {data.get('code')}"
                    log.error("OBS a arrêté la capture verticale : %s", message)
                    self._finish(error=f"Capture verticale arrêtée par OBS : {message}")
            elif name == "clipHotkey":
                if self.active:
                    self.mark("hotkey", data.get("time"))
                    wait = round(max(0.0, (self.save_at or self._clock()) - self._clock()))
                    self.notify(f"Raccourci « Clip ! » : moment noté, clip écrit dans {wait} s")
                else:
                    log.info("raccourci « Clip ! » ignoré : la capture verticale n'est pas lancée")
                    self.notify(
                        "Raccourci « Clip ! » reçu, mais la capture verticale n'est pas lancée : "
                        "lance ton live ou clique sur « Démarrer un test ».",
                        "error",
                    )
            elif name == "streamingStarted":
                if self._settings().capture.auto_start:
                    await self.start("live")
            elif name == "streamingStopped":
                if self.active and self.kind == "live":
                    await self.stop()
        except (ObsError, ObsUnavailable, CaptureError, OSError) as exc:
            self.error = str(exc)
            log.error("capture verticale (%s) : %s", name, exc)

    def notify(self, message: str, kind: str = "ok") -> None:
        """Message affiché une fois dans l'interface (toast)."""
        self.notice = {"id": self.notice["id"] + 1, "kind": kind, "message": message}

    # --- mesure des performances ---

    async def _perf_loop(self) -> None:
        path = self.session_dir / "perf.csv" if self.session_dir else None
        try:
            if path and not path.exists():
                path.write_text(",".join(PERF_COLUMNS) + "\n", encoding="utf-8")
            while self.active:
                await asyncio.sleep(PERF_INTERVAL)
                try:
                    status = await self._bridge.request("getStatus")
                except (ObsError, ObsUnavailable):
                    continue
                self.stats = {"perf": status.get("perf") or {}, "vertical": status.get("vertical") or {}}
                if path:
                    with path.open("a", encoding="utf-8") as file:
                        file.write(self._perf_row(self.stats) + "\n")
        except asyncio.CancelledError:
            pass
        except OSError:
            log.exception("perf.csv non écrit")

    def _perf_row(self, stats: dict[str, Any]) -> str:
        perf, vertical = stats.get("perf", {}), stats.get("vertical", {})
        values = [
            datetime.fromtimestamp(self._clock()).strftime("%H:%M:%S"),
            round(perf.get("cpu", 0.0), 1),
            round(perf.get("fps", 0.0), 2),
            round(perf.get("frameTimeMs", 0.0), 2),
            perf.get("renderLagged", ""),
            perf.get("renderTotal", ""),
            perf.get("encodeSkipped", ""),
            perf.get("encodeTotal", ""),
            vertical.get("skippedFrames", ""),
            vertical.get("totalFrames", ""),
        ]
        return ",".join(str(v) for v in values)
