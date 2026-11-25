"""File de publication : chaque clip validé (dossier « Validés ») a, dans son .json, une entrée par plateforme.

    "published": {
      "youtube": {"state": "scheduled", "at": "2026-11-25T18:00:00+01:00", "options": {...}},
      "tiktok":  {"state": "published", "url": "https://…", "id": "…", "done_at": "…"}
    }

États : scheduled → uploading → processing → published ; error (avec nouvel essai automatique) ; canceled.
Peeko publie lui-même à l'heure prévue (PC allumé), en pause pendant le live pour ne pas prendre de débit.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

PLATFORMS = ("youtube", "instagram", "tiktok")
TICK_SECONDS = 20
RETRY_DELAYS = (60, 300, 900, 3600)  # puis on abandonne : le streamer relance à la main
ACTIVE_STATES = ("uploading", "processing")


class PublishError(RuntimeError):
    """Erreur affichable au streamer. `retry=False` : inutile de réessayer (compte déconnecté, refus…)."""

    def __init__(self, message: str, retry: bool = True):
        super().__init__(message)
        self.retry = retry


class Connector(Protocol):
    name: str

    def connected(self) -> bool: ...

    async def publish(self, video: Path, details: dict, options: dict,
                      progress: Callable[[str, float], None]) -> dict: ...


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_time(value: str | None) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.astimezone()


def read_details(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_details(path: Path, data: dict) -> None:
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def next_slot(slots: list[str], taken: list[datetime], after: datetime) -> datetime:
    """Premier créneau quotidien (« 18:00 »…) après `after` qui n'a pas déjà un clip."""
    times = sorted({tuple(int(x) for x in slot.split(":")) for slot in slots}) or [(18, 0)]
    taken_keys = {t.astimezone().replace(second=0, microsecond=0) for t in taken}
    day = after.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    for _ in range(366):
        for hour, minute in times:
            candidate = day.replace(hour=hour, minute=minute)
            if candidate > after and candidate not in taken_keys:
                return candidate
        day += timedelta(days=1)
    return after + timedelta(minutes=5)  # pragma: no cover - un an de créneaux pleins


class PublishQueue:
    def __init__(self, folder: Callable[[], Path], connectors: dict[str, Connector],
                 live: Callable[[], bool] = lambda: False):
        self._folder = folder
        self.connectors = connectors
        self._live = live
        self._task: asyncio.Task | None = None
        self._running: set[tuple[str, str]] = set()
        self.current: dict | None = None  # {"file", "platform", "step", "progress"}
        self.paused_for_live = False

    # --- lecture ---

    def items(self) -> list[dict]:
        folder = self._folder()
        if not folder.is_dir():
            return []
        result = []
        for path in sorted(folder.glob("*.json")):
            details = read_details(path)
            if details and (folder / str(details.get("file", ""))).is_file():
                result.append({**details, "published": details.get("published") or {}})
        return result

    def _path(self, file: str) -> Path:
        folder = self._folder()
        path = folder / Path(file).with_suffix(".json").name
        if Path(file).name != file or not path.is_file() or not (folder / file).is_file():
            raise PublishError("Clip validé introuvable", retry=False)
        return path

    def taken_slots(self) -> list[datetime]:
        times = []
        for item in self.items():
            for job in item["published"].values():
                if job.get("state") == "scheduled" and (at := parse_time(job.get("at"))):
                    times.append(at)
        return times

    # --- programmation ---

    def schedule(self, file: str, platforms: dict[str, dict], at: datetime | None) -> dict:
        """`platforms` : {plateforme: options}. `at=None` : tout de suite."""
        path = self._path(file)
        details = read_details(path) or {}
        published = details.setdefault("published", {})
        when = (at or datetime.now().astimezone()).isoformat(timespec="seconds")
        for platform, options in platforms.items():
            if platform not in PLATFORMS:
                raise PublishError(f"Plateforme inconnue : {platform}", retry=False)
            job = published.get(platform) or {}
            if job.get("state") in ("published", *ACTIVE_STATES):
                continue  # déjà en ligne ou en cours d'envoi
            published[platform] = {"state": "scheduled", "at": when, "options": options or {}, "attempts": 0}
        write_details(path, details)
        self.wake()
        return details

    def cancel(self, file: str, platform: str) -> dict:
        path = self._path(file)
        details = read_details(path) or {}
        job = (details.get("published") or {}).get(platform)
        if not job or job.get("state") not in ("scheduled", "error"):
            raise PublishError("Rien à annuler pour cette plateforme", retry=False)
        job.update(state="canceled", canceled_at=now_iso())
        write_details(path, details)
        return details

    # --- envoi ---

    def wake(self) -> None:
        if self._task is None or self._task.done():
            try:
                self._task = asyncio.get_running_loop().create_task(self._loop())
            except RuntimeError:
                pass  # pas de boucle (tests synchrones) : le prochain démarrage reprendra la file

    def start(self) -> None:
        self.recover()
        self.wake()

    def recover(self) -> None:
        """Après un arrêt brutal (OBS fermé pendant un envoi) : l'envoi interrompu est reprogrammé."""
        for item in self.items():
            changed = False
            for job in item["published"].values():
                if job.get("state") in ACTIVE_STATES and not job.get("id"):
                    job.update(state="scheduled", at=now_iso())
                    changed = True
            if changed:
                write_details(self._path(item["file"]), {k: v for k, v in item.items()})

    def due(self, moment: datetime | None = None) -> list[tuple[str, str]]:
        moment = moment or datetime.now().astimezone()
        jobs = []
        for item in self.items():
            for platform, job in item["published"].items():
                at = parse_time(job.get("retry_at") if job.get("state") == "error" else job.get("at"))
                if job.get("state") in ("scheduled", "error") and at and at <= moment:
                    if job.get("state") == "error" and not job.get("retry_at"):
                        continue  # erreur définitive : relance manuelle
                    jobs.append((item["file"], platform))
        return jobs

    async def _loop(self) -> None:
        while True:
            if self._live():
                self.paused_for_live = True
                await asyncio.sleep(TICK_SECONDS)
                continue
            self.paused_for_live = False
            jobs = [job for job in self.due() if job not in self._running]
            for file, platform in jobs:
                await self.run_one(file, platform)
            if not any(j.get("state") == "scheduled"
                       for item in self.items() for j in item["published"].values()) and not self.due():
                errors_waiting = any(j.get("state") == "error" and j.get("retry_at")
                                     for item in self.items() for j in item["published"].values())
                if not errors_waiting:
                    return  # plus rien de prévu : la file se réveillera à la prochaine programmation
            await asyncio.sleep(TICK_SECONDS)

    def _update(self, file: str, platform: str, **fields) -> dict:
        path = self._path(file)
        details = read_details(path) or {}
        job = details.setdefault("published", {}).setdefault(platform, {})
        job.update(fields)
        write_details(path, details)
        return details

    async def run_one(self, file: str, platform: str) -> None:
        connector = self.connectors.get(platform)
        key = (file, platform)
        self._running.add(key)
        try:
            details = read_details(self._path(file)) or {}
            job = (details.get("published") or {}).get(platform) or {}
            if connector is None or not connector.connected():
                self._update(file, platform, state="error", error="Compte non connecté", retry_at=None)
                return
            self._update(file, platform, state="uploading", started_at=now_iso(), error=None)
            self.current = {"file": file, "platform": platform, "step": "upload", "progress": 0.0}

            def progress(step: str, fraction: float) -> None:
                self.current = {"file": file, "platform": platform, "step": step, "progress": round(fraction, 3)}

            result = await connector.publish(self._folder() / file, details, job.get("options") or {}, progress)
            self._update(file, platform, state="published", done_at=now_iso(), error=None, retry_at=None, **result)
            log.info("publié sur %s : %s", platform, file)
        except PublishError as exc:
            self._failed(file, platform, str(exc), exc.retry)
        except Exception as exc:  # réseau, réponse inattendue… : on réessaiera
            log.exception("publication %s sur %s", file, platform)
            self._failed(file, platform, f"Erreur inattendue : {exc}", True)
        finally:
            self._running.discard(key)
            self.current = None

    def _failed(self, file: str, platform: str, message: str, retry: bool) -> None:
        try:
            details = read_details(self._path(file)) or {}
        except PublishError:
            return
        attempts = int(((details.get("published") or {}).get(platform) or {}).get("attempts", 0)) + 1
        retry_at = None
        if retry and attempts <= len(RETRY_DELAYS):
            retry_at = (datetime.now().astimezone() + timedelta(seconds=RETRY_DELAYS[attempts - 1])).isoformat(
                timespec="seconds")
        log.warning("publication %s sur %s : %s (essai %d)", file, platform, message, attempts)
        self._update(file, platform, state="error", error=message[:400], attempts=attempts, retry_at=retry_at)

    def status(self) -> dict:
        counts = {"scheduled": 0, "published": 0, "error": 0}
        for item in self.items():
            for job in item["published"].values():
                if job.get("state") in counts:
                    counts[job["state"]] += 1
        return {"current": self.current, "paused_for_live": self.paused_for_live, **counts,
                "time": time.time()}
