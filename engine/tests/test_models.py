import hashlib
import io
import json
import time
import zipfile

import pytest

from peeko_engine import models
from peeko_engine.models import ModelMissing, ModelStore


def wait_for(store, name, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = (store._jobs.get(name) or {}).get("state")
        if state in ("done", "error"):
            return state
        time.sleep(0.02)
    raise AssertionError("téléchargement trop long")


def test_status_lists_only_useful_models(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "whisper_cached", lambda size: size == "medium")
    monkeypatch.setattr(models, "hf_cached", lambda repo: False)
    monkeypatch.setattr(models, "nvidia_gpu_present", lambda: False)
    status = ModelStore(tmp_path).status("medium")
    assert set(status) == {"medium", "titles"}  # pas de pack NVIDIA sans carte NVIDIA
    assert status["medium"]["state"] == "ready" and status["titles"]["state"] == "missing"
    assert status["titles"]["size_mb"] == 4040
    monkeypatch.setattr(models, "nvidia_gpu_present", lambda: True)
    assert "nvidia" in ModelStore(tmp_path).status("large-v3")


def test_download_only_when_asked(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(models, "hf_cached", lambda repo: False)

    def fake_snapshot(repo, allow_patterns=None):
        calls.append((repo, allow_patterns))
        return str(tmp_path)

    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot)
    monkeypatch.setattr(huggingface_hub, "HfApi", lambda: (_ for _ in ()).throw(OSError("hors ligne")))
    store = ModelStore(tmp_path)
    assert calls == []  # rien n'est téléchargé à la création
    store.start("titles")
    assert wait_for(store, "titles") == "done"
    assert calls == [(models.TITLES_REPO, None)] and store.ready("titles")
    store.start("medium")
    assert wait_for(store, "medium") == "done"
    assert calls[-1] == ("Systran/faster-whisper-medium", models.WHISPER_FILES)
    with pytest.raises(ValueError):
        store.start("../../evil")


def fake_wheel(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_nvidia_pack_extracts_cublas(tmp_path, monkeypatch):
    wheel = fake_wheel({
        "nvidia/cublas/bin/cublas64_12.dll": b"cublas",
        "nvidia/cublas/bin/cublasLt64_12.dll": b"cublaslt",
        "nvidia/cublas/include/cublas.h": b"header",
    })
    meta = {"urls": [{"filename": "nvidia_cublas_cu12-12.9-py3-none-win_amd64.whl",
                      "url": "https://files.pythonhosted.org/packages/x/nvidia.whl", "size": len(wheel),
                      "digests": {"sha256": hashlib.sha256(wheel).hexdigest()}}]}

    def urlopen(url, timeout=0):
        return FakeResponse(json.dumps(meta).encode() if url.startswith("https://pypi.org/") else wheel)

    monkeypatch.setattr(models.urllib.request, "urlopen", urlopen)
    store = ModelStore(tmp_path)
    store.start("nvidia")
    assert wait_for(store, "nvidia") == "done"
    assert sorted(p.name for p in (tmp_path / "nvidia").iterdir()) == ["cublas64_12.dll", "cublasLt64_12.dll"]
    assert models.nvidia_pack_installed()

    meta["urls"][0]["digests"]["sha256"] = "0" * 64  # fichier abîmé : refusé
    other = ModelStore(tmp_path / "autre")
    other.start("nvidia")
    assert wait_for(other, "nvidia") == "error" and "SHA-256" in other._jobs["nvidia"]["error"]


def test_nvidia_wheel_uses_pinned_windows_version(monkeypatch):
    win = {"filename": "nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl",
           "url": "https://files.pythonhosted.org/packages/w/win.whl"}
    seen = []

    def urlopen(url, timeout=0):
        seen.append(url)
        return FakeResponse(json.dumps({"urls": [win]}).encode())

    monkeypatch.setattr(models.urllib.request, "urlopen", urlopen)
    assert models.nvidia_wheel() == win
    assert seen == [f"https://pypi.org/pypi/nvidia-cublas-cu12/{models.NVIDIA_VERSION}/json"]


def test_nvidia_wheel_falls_back_to_newest_windows_release(monkeypatch):
    def wheel(version, platform, **extra):
        return {"filename": f"nvidia_cublas_cu12-{version}-py3-none-{platform}.whl",
                "url": f"https://files.pythonhosted.org/packages/{version}/{platform}.whl", **extra}

    releases = {
        "12.10.0.1": [wheel("12.10.0.1", "manylinux_2_27_x86_64")],  # la plus récente : Linux seulement
        "12.9.9.0": [wheel("12.9.9.0", "win_amd64", yanked=True)],  # retirée
        "12.9.5.0rc1": [wheel("12.9.5.0rc1", "win_amd64")],  # pré-version
        "12.9.4.0": [wheel("12.9.4.0", "win_amd64")],
        "12.4.5.8": [wheel("12.4.5.8", "win_amd64")],
    }

    def urlopen(url, timeout=0):
        if url.endswith(f"/{models.NVIDIA_VERSION}/json"):
            raise models.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return FakeResponse(json.dumps({"urls": releases.get("12.10.0.1", []), "releases": releases}).encode())

    monkeypatch.setattr(models.urllib.request, "urlopen", urlopen)
    assert models.nvidia_wheel()["filename"].startswith("nvidia_cublas_cu12-12.9.4.0-")

    releases.clear()
    with pytest.raises(RuntimeError, match="introuvable"):
        models.nvidia_wheel()


def test_nvidia_offline_error_is_readable(tmp_path, monkeypatch):
    def urlopen(url, timeout=0):
        raise models.urllib.error.URLError("getaddrinfo failed")

    monkeypatch.setattr(models.urllib.request, "urlopen", urlopen)
    store = ModelStore(tmp_path)
    store.start("nvidia")
    assert wait_for(store, "nvidia") == "error"
    assert store._jobs["nvidia"]["error"].startswith("Téléchargement interrompu : vérifie ta connexion internet")


def test_whisper_never_downloads_by_itself(monkeypatch):
    from peeko_engine.subtitles import Transcriber

    monkeypatch.setattr(models, "whisper_cached", lambda size: False)
    import numpy as np

    with pytest.raises(ModelMissing):
        Transcriber().transcribe(np.zeros(16000 * 2, dtype=np.float32), "auto", "fast")
