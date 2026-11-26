"""Journaux du moteur et rapport de bug (Sprint 9).

- Le moteur écrit ses journaux dans plugin_config/peeko/logs/engine.log (3 fichiers de 2 Mo au plus).
  Les jetons (adresse de l'interface, jetons OAuth) sont masqués avant l'écriture.
- « Créer un rapport de bug » fabrique un .zip sur le PC (rien n'est envoyé) : journaux du moteur et d'OBS,
  réglages, versions et matériel. Jamais : les comptes connectés (accounts.bin), les messages du chat, les clips.
  Le streamer l'envoie lui-même à qui il veut.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import platform
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from . import __version__

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
SECRET_PATTERNS = [
    (re.compile(r"(token=)[A-Za-z0-9_\-.]+"), r"\1***"),
    (re.compile(r"((?:access|refresh)_token[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+", re.I), r"\1***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9_\-.]+"), r"\1***"),
    (re.compile(r"(OAuth\s+)[A-Za-z0-9_\-.]+"), r"\1***"),
]
OBS_LOGS = 2  # derniers journaux d'OBS joints au rapport


def redact(text: str) -> str:
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(config_dir: Path) -> Path | None:
    """Journaux vers stderr (récupérés par OBS) et vers un fichier tournant, jetons masqués."""
    formatter = RedactingFormatter(LOG_FORMAT)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(RedactingFormatter("%(levelname)s %(name)s: %(message)s"))
    root.addHandler(stream)
    log_dir = config_dir / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            log_dir / "engine.log", maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
        )
    except OSError:
        return None  # dossier en lecture seule : on garde seulement stderr
    handler.setFormatter(formatter)
    root.addHandler(handler)
    return log_dir


def self_test() -> dict:
    """Vérifie que les modules lourds se chargent (paquet installé complet). Lève une exception sinon."""
    import arabic_reshaper  # noqa: F401
    import av
    import bidi  # noqa: F401
    import ctranslate2
    import faster_whisper
    import numpy
    import PIL
    import tokenizers
    import vosk

    from .montage import pick_encoder

    frame = numpy.zeros((64, 64, 3), dtype=numpy.uint8)
    av.VideoFrame.from_ndarray(frame, format="rgb24")
    return {
        "peeko": __version__,
        "numpy": numpy.__version__,
        "av": av.__version__,
        "ctranslate2": ctranslate2.__version__,
        "cuda_devices": ctranslate2.get_cuda_device_count(),
        "faster_whisper": faster_whisper.__version__,
        "tokenizers": tokenizers.__version__,
        "pillow": PIL.__version__,
        "vosk": bool(vosk.Model),
        "h264_encoder": pick_encoder(),
        "models": models_check(),
    }


def models_check() -> dict:
    """Le module des modèles d'IA marche dans la version installée (sans rien télécharger)."""
    import tempfile

    from .models import ModelStore

    with tempfile.TemporaryDirectory() as folder:
        return {name: info["state"] for name, info in ModelStore(Path(folder)).status("medium").items()}


def obs_log_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "obs-studio" / "logs"


def system_info(extra: dict | None = None) -> dict:
    info = {
        "peeko": __version__,
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
        "windows": platform.platform(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    try:
        import ctranslate2

        info["cuda_devices"] = ctranslate2.get_cuda_device_count()
    except Exception:  # pragma: no cover - module absent ou pilote cassé
        info["cuda_devices"] = None
    if extra:
        info.update(extra)
    return info


def build_report(config_dir: Path, target_dir: Path, extra: dict | None = None) -> Path:
    """Crée le .zip du rapport et renvoie son chemin."""
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"peeko-rapport-{datetime.now():%Y-%m-%d-%Hh%M}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("system.json", json.dumps(system_info(extra), ensure_ascii=False, indent=2))
        settings = config_dir / "settings.json"
        if settings.is_file():
            archive.writestr("settings.json", redact(settings.read_text(encoding="utf-8", errors="replace")))
        for log in sorted((config_dir / "logs").glob("engine.log*")):
            archive.writestr(f"logs/{log.name}", redact(log.read_text(encoding="utf-8", errors="replace")))
        obs_logs = sorted(obs_log_dir().glob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)[:OBS_LOGS]
        for log in obs_logs:
            archive.writestr(f"obs/{log.name}", redact(log.read_text(encoding="utf-8", errors="replace")))
        archive.writestr("LISEZ-MOI.txt", (
            "Rapport de bug Peeko : journaux du moteur et d'OBS, réglages, versions.\n"
            "Il ne contient ni tes comptes connectés, ni tes clips, ni les messages du chat.\n"
            "Peeko bug report: engine and OBS logs, settings, versions.\n"
            "It contains no connected accounts, no clips and no chat messages.\n"
        ))
    return target
