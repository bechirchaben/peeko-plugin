"""Modèles d'IA : rien n'est téléchargé sans l'accord du streamer, avec une barre de progression.

- Sous-titres : Whisper (faster-whisper, cache Hugging Face), de 0,5 à 3 Go selon la qualité.
- Titres : Qwen3 4B (cache Hugging Face), 4 Go.
- Pack NVIDIA : cuBLAS (roue officielle `nvidia-cublas-cu12` de PyPI), ~550 Mo, extrait dans
  plugin_config/peeko/models/nvidia. Proposé seulement si une carte NVIDIA est présente ; sans lui, Whisper et
  l'IA des titres restent sur le processeur.
La commande vocale (42 Mo) se télécharge toute seule, comme avant (voice.py).
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)

WHISPER_REPOS = {
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
}
TITLES_REPO = "jncraton/Qwen3-4B-Instruct-2507-ct2-int8"
NVIDIA_PACKAGE = "nvidia-cublas-cu12"
# Version figée : la dernière version de PyPI n'a pas toujours de roue Windows (12.9.3.13 : Linux seulement).
# Si celle-ci disparaît, on prend la plus récente qui a une roue Windows.
NVIDIA_VERSION = "12.9.2.10"
NVIDIA_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll")
# Tailles approximatives (affichées avant le téléchargement ; la vraie taille est relue en ligne)
SIZES_MB = {"small": 480, "medium": 1530, "large-v3": 3090, "titles": 4040, "nvidia": 550}

_nvidia_dir: Path | None = None


class ModelMissing(RuntimeError):
    """Le modèle n'est pas encore téléchargé : on n'en télécharge jamais un sans l'accord du streamer."""


def set_nvidia_dir(path: Path) -> None:
    """Rend les DLL du pack NVIDIA trouvables par CTranslate2 (avant tout calcul sur la carte)."""
    global _nvidia_dir
    _nvidia_dir = path
    if (path / NVIDIA_DLLS[0]).is_file():
        os.environ["PATH"] = f"{path}{os.pathsep}{os.environ.get('PATH', '')}"
        try:
            os.add_dll_directory(str(path))
        except (AttributeError, OSError):  # pragma: no cover - hors Windows
            pass


def nvidia_pack_installed() -> bool:
    return _nvidia_dir is not None and all((_nvidia_dir / name).is_file() for name in NVIDIA_DLLS)


def nvidia_gpu_present() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def hf_cached(repo: str) -> bool:
    from huggingface_hub import snapshot_download

    try:
        snapshot_download(repo, local_files_only=True)
        return True
    except Exception:
        return False


# faster-whisper ne télécharge qu'une partie du dépôt : huggingface_hub verrait un instantané « incomplet »
WHISPER_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]


def whisper_cached(size: str) -> bool:
    from faster_whisper.utils import download_model

    try:
        download_model(size, local_files_only=True)
        return True
    except Exception:
        return False


def hf_cache_folder(repo: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def _windows_wheel(files: list[dict]) -> dict | None:
    return next((f for f in files if f["filename"].endswith("win_amd64.whl") and not f.get("yanked")), None)


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return ()  # pré-version (12.9.0rc1…) : jamais choisie


def nvidia_wheel() -> dict:
    """La roue Windows de cuBLAS : la version figée, sinon la plus récente qui en a une."""
    def fetch(path: str) -> dict:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{NVIDIA_PACKAGE}/{path}json", timeout=30) as resp:
            return json.load(resp)

    wheel = None
    try:
        wheel = _windows_wheel(fetch(f"{NVIDIA_VERSION}/")["urls"])
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
    if wheel is None:
        releases = fetch("").get("releases", {})
        for version in sorted(releases, key=_version_key, reverse=True):
            if _version_key(version) and (wheel := _windows_wheel(releases[version])):
                break
    if wheel is None:
        raise RuntimeError("Pack NVIDIA introuvable sur PyPI pour Windows. Signale-le sur le Discord de Peeko.")
    if not wheel["url"].startswith("https://files.pythonhosted.org/"):
        raise RuntimeError("adresse de téléchargement inattendue")
    return wheel


def folder_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


class ModelStore:
    def __init__(self, models_dir: Path):
        self.models_dir = models_dir
        self.nvidia_dir = models_dir / "nvidia"
        set_nvidia_dir(self.nvidia_dir)
        self._jobs: dict[str, dict] = {}
        self._ready: set[str] = set()
        self._lock = threading.Lock()
        self._gpu: bool | None = None

    # --- état ---

    def gpu(self) -> bool:
        if self._gpu is None:
            self._gpu = nvidia_gpu_present()
        return self._gpu

    def ready(self, name: str) -> bool:
        if name in self._ready:
            return True
        if name == "nvidia":
            ok = nvidia_pack_installed()
        elif name == "titles":
            ok = hf_cached(TITLES_REPO)
        else:
            ok = whisper_cached(name)
        if ok:
            self._ready.add(name)
        return ok

    def status(self, whisper_size: str) -> dict:
        """Modèles utiles avec les réglages actuels, pour l'interface."""
        names = [whisper_size, "titles"] + (["nvidia"] if self.gpu() else [])
        result = {}
        for name in names:
            job = self._jobs.get(name) or {}
            state = job.get("state") or ("ready" if self.ready(name) else "missing")
            if state == "done":
                state = "ready"
            result[name] = {"state": state, "progress": job.get("progress"), "error": job.get("error"),
                            "size_mb": SIZES_MB.get(name)}
        return result

    # --- téléchargement (dans un fil, l'interface suit la progression) ---

    def start(self, name: str) -> None:
        if name not in SIZES_MB:
            raise ValueError("Modèle inconnu")
        with self._lock:
            if (self._jobs.get(name) or {}).get("state") == "downloading" or self.ready(name):
                return
            self._jobs[name] = {"state": "downloading", "progress": 0.0, "error": None}
        threading.Thread(target=self._run, args=(name,), name=f"peeko-model-{name}", daemon=True).start()

    def _run(self, name: str) -> None:
        job = self._jobs[name]
        try:
            if name == "nvidia":
                self._download_nvidia(job)
            elif name == "titles":
                self._download_hf(TITLES_REPO, job)
            else:
                self._download_hf(WHISPER_REPOS[name], job, WHISPER_FILES)
            job.update(state="done", progress=1.0)
            self._ready.add(name)
            if name == "nvidia":
                set_nvidia_dir(self.nvidia_dir)
            log.info("modèle %s téléchargé", name)
        except Exception as exc:  # réseau, disque plein… : affiché dans l'interface, on pourra réessayer
            log.exception("téléchargement du modèle %s", name)
            job.update(state="error", error=str(exc)[:300])

    def _download_hf(self, repo: str, job: dict, patterns: list[str] | None = None) -> None:
        from fnmatch import fnmatch

        from huggingface_hub import HfApi, snapshot_download

        try:
            info = HfApi().model_info(repo, files_metadata=True)
            total = sum(s.size or 0 for s in info.siblings
                        if patterns is None or any(fnmatch(s.rfilename, p) for p in patterns)) or 1
        except Exception:
            total = 0
        folder = hf_cache_folder(repo)
        done = threading.Event()

        def watch() -> None:  # la progression : taille du dossier de cache / taille annoncée
            while not done.wait(1.0):
                if total:
                    job["progress"] = round(min(0.99, folder_size(folder) / total), 3)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            snapshot_download(repo, allow_patterns=patterns)
        finally:
            done.set()

    def _download_nvidia(self, job: dict) -> None:
        try:
            wheel = nvidia_wheel()
            total = int(wheel.get("size") or 0)
            buffer = io.BytesIO()
            with urllib.request.urlopen(wheel["url"], timeout=60) as resp:
                while chunk := resp.read(1024 * 1024):
                    buffer.write(chunk)
                    if total:
                        job["progress"] = round(min(0.99, buffer.tell() / total), 3)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise RuntimeError(f"Téléchargement interrompu : vérifie ta connexion internet, puis réessaie. ({exc})") from exc
        expected = (wheel.get("digests") or {}).get("sha256")
        if expected:
            import hashlib

            if hashlib.sha256(buffer.getvalue()).hexdigest() != expected:
                raise RuntimeError("fichier abîmé (empreinte SHA-256 différente)")
        temp = self.nvidia_dir.with_suffix(".tmp")
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True)
        with zipfile.ZipFile(buffer) as archive:
            for member in archive.namelist():
                if Path(member).name in NVIDIA_DLLS and Path(member).suffix == ".dll":
                    (temp / Path(member).name).write_bytes(archive.read(member))
        if not all((temp / name).is_file() for name in NVIDIA_DLLS):
            raise RuntimeError("DLL cuBLAS absentes de la roue")
        shutil.rmtree(self.nvidia_dir, ignore_errors=True)
        temp.rename(self.nvidia_dir)
        time.sleep(0)  # rien d'autre à faire : les DLL sont prêtes
