"""Liste de validation des clips montés (Sprint 7) et file d'attente des textes écrits par l'IA.

Chaque session de capture a un dossier « montés » avec un `montage.json`. On y garde, pour chaque clip,
les textes : titre et description par langue, hashtags communs. Le montage réécrit ce fichier pendant
qu'il avance : il garde ces champs (voir editor.py).

Une fois trié, un clip quitte la liste :
- « Garder » le déplace dans le dossier « Validés » (à la racine du dossier des clips), avec un .json à côté
  (textes, raisons…) que la publication (Sprint 8) lira ;
- « Jeter » supprime définitivement la vidéo et ses sous-titres.
Les clips retirés sont notés dans `removed` pour que le montage ne les remette pas dans la liste.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .capture import CaptureManager
from .config import TITLE_LANGUAGES, Settings
from .titles import DESCRIPTION_MAX, HASHTAGS_MAX, TITLE_MAX, TitleWriter, _clean, _hashtag

log = logging.getLogger(__name__)

OUTPUT_DIR = "montés"
VALIDATED_DIR = "Validés"
INDEX = "montage.json"
# Champs remplis par le streamer ou par l'IA : le montage ne doit pas les écraser
USER_FIELDS = ("titles", "descriptions", "hashtags", "texts")
FILE_RETRIES = 20  # le lecteur vidéo de l'interface peut garder le fichier ouvert un court instant


class ReviewError(ValueError):
    pass


def _read(folder: Path) -> dict:
    try:
        data = json.loads((folder / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_index(folder: Path) -> list[dict]:
    clips = _read(folder).get("clips")
    return [c for c in clips if isinstance(c, dict) and c.get("file")] if isinstance(clips, list) else []


def read_removed(folder: Path) -> list[str]:
    removed = _read(folder).get("removed")
    return [str(f) for f in removed] if isinstance(removed, list) else []


def write_index(folder: Path, clips: list[dict], removed: list[str] | None = None) -> None:
    """Écriture atomique : un fichier à moitié écrit ne doit jamais remplacer l'index."""
    folder.mkdir(parents=True, exist_ok=True)
    if removed is None:
        removed = read_removed(folder)
    temp = folder / f"{INDEX}.tmp"
    temp.write_text(json.dumps({"clips": clips, "removed": removed}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, folder / INDEX)


def keep_user_fields(folder: Path, clips: list[dict]) -> list[dict]:
    """Recopie, clip par clip (même nom de fichier), les textes déjà enregistrés, sans les clips déjà triés."""
    previous = {c["file"]: c for c in read_index(folder)}
    removed = set(read_removed(folder))
    merged = []
    for clip in clips:
        if clip["file"] in removed:
            continue
        old = previous.get(clip["file"], {})
        merged.append({**clip, **{k: old[k] for k in USER_FIELDS if k in old}})
    return merged


def _retry(action, what: str):
    """Windows refuse de déplacer ou supprimer un fichier ouvert : on réessaie quelques secondes."""
    for attempt in range(FILE_RETRIES):
        try:
            return action()
        except PermissionError:
            if attempt == FILE_RETRIES - 1:
                raise ReviewError(f"Impossible de {what} : le fichier est encore ouvert (lecteur vidéo ?)")
            time.sleep(0.25)


def free_name(folder: Path, name: str) -> Path:
    target = folder / name
    number = 2
    while target.exists() or target.with_suffix(".json").exists():
        target = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
        number += 1
    return target


def with_defaults(clip: dict) -> dict:
    return {
        **clip,
        "titles": clip.get("titles") if isinstance(clip.get("titles"), dict) else {},
        "descriptions": clip.get("descriptions") if isinstance(clip.get("descriptions"), dict) else {},
        "hashtags": clip.get("hashtags") if isinstance(clip.get("hashtags"), list) else [],
        "texts": clip.get("texts") if isinstance(clip.get("texts"), dict) else {"state": "none"},
    }


def _texts_by_language(value: object, limit: int, what: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ReviewError(f"{what} invalides")
    result = {}
    for lang, text in value.items():
        if lang not in TITLE_LANGUAGES:
            raise ReviewError(f"{what} : langue inconnue « {lang} »")
        cleaned = _clean(text, limit)
        if cleaned:
            result[lang] = cleaned
    return result


class ClipReview:
    def __init__(self, capture: CaptureManager, settings: Callable[[], Settings], writer: TitleWriter | None = None):
        self._capture = capture
        self._settings = settings
        self.writer = writer if writer is not None else TitleWriter()
        self._queue: deque[tuple[str, str]] = deque()
        self._task: asyncio.Task | None = None
        self.current: dict | None = None
        self.written = 0
        self.error: str | None = None

    # --- bibliothèque ---

    def root(self) -> Path:
        return Path(self._settings().clips_dir)

    def folder(self, session: str) -> Path:
        """Dossier « montés » d'une session, sans sortir du dossier des clips."""
        if not session or session != Path(session).name or session in (".", ".."):
            raise ReviewError("Session invalide")
        folder = self.root() / session / OUTPUT_DIR
        if not (folder / INDEX).is_file():
            raise ReviewError("Aucun clip monté pour cette session")
        return folder

    def sessions(self) -> list[dict]:
        root = self.root()
        if not root.is_dir():
            return []
        result = []
        for index in root.glob(f"*/{OUTPUT_DIR}/{INDEX}"):
            clips = [with_defaults(c) for c in read_index(index.parent)]
            if clips:
                result.append({
                    "name": index.parent.parent.name,
                    "clips": len(clips),
                })
        return sorted(result, key=lambda s: s["name"], reverse=True)  # « 2026-11-24 21h00 live » : le plus récent d'abord

    def clips(self, session: str) -> list[dict]:
        folder = self.folder(session)
        return [{**with_defaults(c), "exists": (folder / c["file"]).is_file()} for c in read_index(folder)]

    def video(self, session: str, file: str) -> Path:
        folder = self.folder(session)
        if file not in {c["file"] for c in read_index(folder)}:
            raise ReviewError("Clip inconnu")
        path = folder / file
        if not path.is_file():
            raise ReviewError("Le fichier du clip a été déplacé ou supprimé")
        return path

    def update(self, session: str, file: str, changes: dict) -> dict:
        folder = self.folder(session)
        clips = read_index(folder)
        for i, clip in enumerate(clips):
            if clip["file"] == file:
                break
        else:
            raise ReviewError("Clip inconnu")
        clip = with_defaults(clip)
        if "titles" in changes:
            clip["titles"] = _texts_by_language(changes["titles"], TITLE_MAX, "Titres")
        if "descriptions" in changes:
            clip["descriptions"] = _texts_by_language(changes["descriptions"], DESCRIPTION_MAX, "Descriptions")
        if "hashtags" in changes:
            raw = changes["hashtags"]
            if isinstance(raw, str):
                raw = raw.replace(",", " ").split()
            if not isinstance(raw, list):
                raise ReviewError("Hashtags invalides")
            tags = []
            for tag in raw:
                cleaned = _hashtag(tag)
                if cleaned and cleaned not in tags:
                    tags.append(cleaned)
            clip["hashtags"] = tags[:HASHTAGS_MAX * 2]
        clips[i] = clip
        write_index(folder, clips)
        return {**clip, "exists": (folder / file).is_file()}

    # --- tri : garder ou jeter ---

    def take(self, session: str, file: str) -> dict:
        """Clip à trier (avec ses textes). Refusé pendant que l'IA écrit ses textes."""
        clip = next((c for c in read_index(self.folder(session)) if c["file"] == file), None)
        if clip is None:
            raise ReviewError("Clip inconnu (déjà trié ?)")
        if self.current == {"session": session, "file": file}:
            raise ReviewError("L'IA écrit les textes de ce clip : attends qu'elle ait fini")
        return with_defaults(clip)

    def keep(self, session: str, clip: dict) -> Path:
        """Bloquant : déplace la vidéo (et ses sous-titres) dans « Validés », avec un .json de ses textes."""
        folder = self.folder(session)
        validated = self.root() / VALIDATED_DIR
        validated.mkdir(parents=True, exist_ok=True)
        source = folder / clip["file"]
        if not source.is_file():
            raise ReviewError("Le fichier du clip a été déplacé ou supprimé")
        target = free_name(validated, f"{session} - {clip['file']}")
        _retry(lambda: os.replace(source, target), "déplacer le clip")
        srt = source.with_suffix(".srt")
        if srt.is_file():
            _retry(lambda: os.replace(srt, target.with_suffix(".srt")), "déplacer les sous-titres")
        details = {
            "file": target.name,
            "session": session,
            "validated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            **{k: clip.get(k) for k in ("duration", "reasons", "moments", "overlay", "titles", "descriptions", "hashtags")},
            "subtitles": {k: (clip.get("subtitles") or {}).get(k) for k in ("language", "task", "text")},
            "published": {},  # Sprint 8 : plateforme → date / lien
        }
        target.with_suffix(".json").write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("clip gardé : %s", target.name)
        return target

    def discard(self, session: str, clip: dict) -> None:
        """Bloquant : supprime définitivement la vidéo et ses sous-titres."""
        source = self.folder(session) / clip["file"]
        for path in (source, source.with_suffix(".srt")):
            _retry(lambda path=path: path.unlink(missing_ok=True), "supprimer le clip")
        log.info("clip jeté : %s", clip["file"])

    def forget(self, session: str, file: str) -> None:
        """Retire le clip trié de la liste (et de la file de l'IA)."""
        folder = self.folder(session)
        clips = [c for c in read_index(folder) if c["file"] != file]
        removed = read_removed(folder)
        if file not in removed:
            removed.append(file)
        write_index(folder, clips, removed)
        try:
            self._queue.remove((session, file))
        except ValueError:
            pass

    def validated_folder(self) -> Path:
        folder = self.root() / VALIDATED_DIR
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # --- textes écrits par l'IA ---

    def status(self) -> dict:
        state = "idle"
        if self.current:
            state = self.writer.state if self.writer.state in ("downloading", "loading") else "writing"
        elif self._queue and self._capture.active:
            state = "waiting"
        try:
            to_sort = sum(s["clips"] for s in self.sessions())
        except OSError:
            to_sort = 0
        return {
            "state": state,
            "to_sort": to_sort,
            "queue": len(self._queue),
            "current": self.current,
            "written": self.written,
            "error": self.error,
            "available": self.writer.available,
        }

    def montage_done(self, session_dir: Path) -> None:
        """Appelé par le montage : écrit les textes des nouveaux clips si l'option est active."""
        if self._settings().titles.auto:
            self.enqueue(session_dir.name)

    def enqueue(self, session: str, files: list[str] | None = None, force: bool = False) -> int:
        if not self.writer.available:
            raise ReviewError("L'IA des titres n'est pas installée dans le moteur")
        folder = self.folder(session)
        clips = read_index(folder)
        added = 0
        for clip in clips:
            if files is not None and clip["file"] not in files:
                continue
            if (session, clip["file"]) in self._queue:
                continue
            if not force and with_defaults(clip)["titles"]:
                continue  # déjà écrit (ou corrigé par le streamer)
            clip["texts"] = {"state": "queued"}
            self._queue.append((session, clip["file"]))
            added += 1
        if added:
            write_index(folder, clips)
            if self._task is None or self._task.done():
                self._task = asyncio.create_task(self._work())
        return added

    def _set_texts(self, session: str, file: str, fields: dict) -> None:
        try:
            folder = self.folder(session)
        except ReviewError:
            return  # session supprimée entre-temps
        clips = read_index(folder)
        for clip in clips:
            if clip["file"] == file:
                clip.update(fields)
                write_index(folder, clips)
                return

    async def _work(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            while self._queue:
                while self._capture.active:  # pas de calcul lourd pendant le live
                    await asyncio.sleep(5)
                session, file = self._queue.popleft()
                try:
                    clip = next(c for c in read_index(self.folder(session)) if c["file"] == file)
                except (ReviewError, StopIteration):
                    continue
                settings = self._settings()
                channel = settings.twitch_login if settings.platform == "twitch" else settings.kick_slug
                transcript = ((clip.get("subtitles") or {}).get("text")) or ""
                self.current = {"session": session, "file": file}
                self._set_texts(session, file, {"texts": {"state": "writing"}})
                try:
                    text = await loop.run_in_executor(
                        None, self.writer.write, transcript, clip.get("reasons") or [], channel,
                        settings.platform, settings.titles.languages,
                    )
                except Exception as exc:  # modèle absent, réseau, réponse illisible : le clip reste sans texte
                    log.exception("textes de %s", file)
                    self.error = str(exc)
                    self._set_texts(session, file, {"texts": {"state": "error", "error": str(exc)[:300]}})
                    continue
                self.error = None
                self.written += 1
                self._set_texts(session, file, {
                    **text.to_dict(),
                    "texts": {"state": "done", "model": "qwen3-4b", "languages": list(settings.titles.languages)},
                })
        finally:
            self.current = None
            await loop.run_in_executor(None, self.writer.unload)  # libère ~4 Go de mémoire
