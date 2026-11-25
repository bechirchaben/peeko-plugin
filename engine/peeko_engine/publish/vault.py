"""Coffre des comptes connectés (jetons YouTube, Instagram, TikTok).

Les jetons restent sur le PC du streamer, chiffrés avec DPAPI (Windows) : seul ce compte Windows peut les
relire. Rien n'est envoyé ailleurs qu'aux plateformes elles-mêmes (et au mini-serveur de connexion, le temps
d'échanger un code contre un jeton : voir relay/).
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger(__name__)

ENTROPY = b"peeko-accounts-v1"  # sel propre à Peeko : un autre logiciel du même utilisateur ne déchiffre pas par hasard


class VaultError(RuntimeError):
    pass


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> _Blob:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    source, entropy, out = _blob(data), _blob(ENTROPY), _Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x01, ctypes.byref(out))  # UI_FORBIDDEN
    if not ok:
        raise VaultError(f"DPAPI : erreur {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(data: bytes) -> bytes:
    if sys.platform != "win32":  # pragma: no cover - Peeko est Windows uniquement ; utile pour les tests ailleurs
        return data
    return _dpapi(data, True)


def unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":  # pragma: no cover
        return data
    return _dpapi(data, False)


class Vault:
    """Dictionnaire {plateforme: données du compte} chiffré dans un seul fichier."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict[str, dict]:
        with self._lock:
            if not self.path.is_file():
                return {}
            try:
                data = json.loads(unprotect(self.path.read_bytes()).decode("utf-8"))
            except (OSError, ValueError, VaultError):
                log.exception("coffre des comptes illisible : comptes à reconnecter")
                return {}
            return data if isinstance(data, dict) else {}

    def save(self, accounts: dict[str, dict]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_bytes(protect(json.dumps(accounts, ensure_ascii=False).encode("utf-8")))
            os.replace(temp, self.path)

    def get(self, platform: str) -> dict | None:
        return self.load().get(platform)

    def put(self, platform: str, account: dict) -> None:
        accounts = self.load()
        accounts[platform] = account
        self.save(accounts)

    def remove(self, platform: str) -> None:
        accounts = self.load()
        if accounts.pop(platform, None) is not None:
            self.save(accounts)
