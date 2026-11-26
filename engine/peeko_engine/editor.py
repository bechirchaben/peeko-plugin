"""Lance le montage à la fin de chaque session de capture (ou à la demande) et suit son avancement."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import aiohttp

from .capture import CaptureManager
from .config import Settings
from .montage import REASON_LABELS, badge_label, badge_top, plan_clips, probe_duration, read_info, render_clip
from .review import keep_user_fields, write_index
from .models import ModelMissing
from .subtitles import Transcriber, Transcript, extract_audio, group_captions, model_for, shift, to_srt

log = logging.getLogger(__name__)

OUTPUT_DIR = "montés"


class MontageManager:
    def __init__(
        self,
        capture: CaptureManager,
        http: Callable[[], aiohttp.ClientSession],
        settings: Callable[[], Settings],
        render: Callable[..., dict] = render_clip,
        transcriber: Transcriber | None = None,
        on_done: Callable[[Path], None] | None = None,
    ):
        self._capture = capture
        self._http = http
        self._settings = settings
        self._render = render
        self._transcriber = transcriber if transcriber is not None else Transcriber()
        self._on_done = on_done  # liste de validation : écrire les titres des nouveaux clips
        self.step = ""  # "subtitles" ou "render" pendant le montage d'un clip
        self._model_warned = False
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self.state = "idle"  # idle, waiting, running, done, error
        self.session: Path | None = None
        self.done = 0
        self.total = 0
        self.progress = 0.0
        self.error: str | None = None
        self.outputs: list[dict] = []
        self.skipped: list[dict] = []
        capture.add_listener(self)

    def status(self) -> dict:
        return {
            "state": self.state,
            "session": str(self.session) if self.session else None,
            "done": self.done,
            "total": self.total,
            "progress": round(self.progress, 2),
            "error": self.error,
            "outputs": self.outputs,
            "skipped": len(self.skipped),
            "step": self.step,
        }

    # --- déclenchement ---

    async def session_started(self, session_dir: Path, kind: str) -> None:
        pass

    def session_stopped(self) -> None:
        session = self._capture.session_dir
        if session and self._settings().montage.auto and self._capture.clips:
            self.start(session)

    def start(self, session: Path) -> None:
        if self._task and not self._task.done():
            log.info("montage déjà en cours")
            return
        self.state, self.session, self.error = "waiting", session, None
        self._task = asyncio.create_task(self.run(session))

    def latest_session(self) -> Path | None:
        if self._capture.session_dir:
            return self._capture.session_dir
        root = Path(self._settings().clips_dir)
        sessions = sorted((p for p in root.glob("* live") if p.is_dir()), key=lambda p: p.name)
        sessions += sorted((p for p in root.glob("* test") if p.is_dir()), key=lambda p: p.name)
        return max(sessions, key=lambda p: p.stat().st_mtime, default=None)

    # --- montage ---

    def overlay_name(self) -> str:
        """Nom du badge : la chaîne telle qu'elle est écrite dans la carte Chaîne (Kick ou Twitch)."""
        settings = self._settings()
        if not settings.montage.overlay:
            return ""
        return settings.twitch_login if settings.platform == "twitch" else settings.kick_slug

    async def run(self, session: Path) -> list[dict]:
        async with self._lock:
            try:
                return await self._run(session)
            except Exception as exc:
                self.state, self.error = "error", f"Montage interrompu : {exc}"
                log.exception("montage de %s", session)
                return []

    async def _run(self, session: Path) -> list[dict]:
        settings = self._settings().montage
        loop = asyncio.get_running_loop()
        badge_name = self.overlay_name()
        platform = self._settings().platform
        jobs = []
        skipped: list[dict] = []
        for video in sorted(session.glob("Peeko *.mp4")):
            info = read_info(video)
            if not info:
                continue
            duration = await loop.run_in_executor(None, probe_duration, video)
            for number, plan in enumerate(
                plan_clips(info, duration, settings.before, settings.after, settings.max_length, skipped,
                           settings.last_seconds if settings.manual_mode == "last" else None), start=1
            ):
                jobs.append((video, number, plan))

        self.state, self.done, self.total, self.outputs, self.progress = "running", 0, len(jobs), [], 0.0
        self.skipped = skipped
        out_dir = session / OUTPUT_DIR
        results = []
        for index, (video, number, plan) in enumerate(jobs, start=1):
            while self._capture.active:  # nouveau live : on ne charge pas le PC pendant le stream
                self.state = "waiting"
                await asyncio.sleep(5)
            self.state = "running"
            label =" + ".join(REASON_LABELS.get(r, r) for r in plan.reasons)
            first = min(m.get("time", 0) for m in plan.moments) if plan.moments else time.time()
            name = f"{index:02d} - {datetime.fromtimestamp(first):%Hh%M} - {label}.mp4"
            target = out_dir / name

            def progress(fraction: float, index: int = index) -> None:
                self.progress = (index - 1 + fraction) / max(1, self.total)

            log.info("montage %d/%d : %s [%.1f → %.1f s]", index, len(jobs), video.name, plan.start, plan.end)
            overlay_top = self.badge_position(plan.moments)
            transcript = await self._subtitles(video, plan.start, plan.end)
            captions = group_captions(transcript.words) if transcript else None
            if captions:
                target.with_suffix(".srt").parent.mkdir(parents=True, exist_ok=True)
                target.with_suffix(".srt").write_text(to_srt(captions), encoding="utf-8")
            self.step = "render"
            rendered = await loop.run_in_executor(
                None,
                lambda: self._render(
                    video, target, plan.start, plan.end, badge_name,
                    overlay_top=overlay_top, overlay_platform=platform, captions=captions,
                    captions_position=self._settings().subtitles.position, progress=progress,
                ),
            )
            self.step = ""
            entry = {
                "file": name,
                "path": str(target),
                "source": video.name,
                "start": round(plan.start, 2),
                "end": round(plan.end, 2),
                "duration": rendered.get("duration", round(plan.length, 2)),
                "reasons": plan.reasons,
                "moments": plan.moments,
                "overlay": badge_label(badge_name, platform),
                "encoder": rendered.get("encoder"),
                "subtitles": transcript.to_dict() if transcript else None,
            }
            results.append(entry)
            self.outputs.append({k: entry[k] for k in ("file", "path", "duration", "reasons")})
            self.done = index
            self._write_index(out_dir, results)

        self.state, self.progress = "done", 1.0
        log.info("montage terminé : %d clip(s) dans %s", len(results), out_dir)
        if results:
            self._capture.notify(f"Montage terminé : {len(results)} clip(s) prêts")
            if self._on_done is not None:
                self._on_done(session)
        elif skipped:
            self._capture.notify(
                f"Montage : {len(skipped)} moment(s) sans assez de vidéo (moins de 6 s enregistrées)", "error"
            )
        return results

    async def _subtitles(self, video: Path, start: float, end: float) -> Transcript | None:
        """Transcrit (ou traduit) le son du clip. En cas de problème, le clip est monté sans sous-titres."""
        settings = self._settings().subtitles
        if not settings.enabled or not self._transcriber.available:
            return None
        self.step = "subtitles"
        loop = asyncio.get_running_loop()
        try:
            audio = await loop.run_in_executor(None, extract_audio, video, start, end)
            transcript = await loop.run_in_executor(
                None, self._transcriber.transcribe, audio, settings.mode, settings.quality
            )
        except ModelMissing:
            if not self._model_warned:
                self._model_warned = True
                self._capture.notify("Sous-titres : télécharge d'abord le modèle (Réglages › Modèles d'IA)", "error")
            return None
        except Exception:
            log.exception("sous-titres impossibles pour %s", video.name)
            return None
        # Les heures des mots sont relatives au début du son extrait, donc au début du clip.
        transcript.words = shift(transcript.words, 0.0)
        return transcript

    def subtitle_model(self) -> str:
        return model_for(self._settings().subtitles.quality)

    def badge_position(self, moments: list[dict]) -> float:
        """Haut du badge d'après la disposition de la scène du moment : sous la webcam, ou en haut en plein écran."""
        settings = self._settings()
        scene_name = next((m.get("scene") for m in moments if m.get("scene")), None)
        scene = settings.scene(scene_name) if scene_name else None
        if scene is None:
            return badge_top("fullscreen", 0.0)
        return badge_top(scene.layout if scene.complete else "fullscreen", scene.camera_share)

    @staticmethod
    def _write_index(out_dir: Path, clips: list[dict]) -> None:
        # Garde les choix et textes de la liste de validation (clip déjà validé, titre corrigé…)
        write_index(out_dir, keep_user_fields(out_dir, clips))
