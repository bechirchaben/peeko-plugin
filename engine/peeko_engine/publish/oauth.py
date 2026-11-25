"""Connexion des comptes (OAuth 2 avec PKCE) et réglages des apps développeur de Peeko.

Déroulé : l'interface demande « Connecter TikTok » → le moteur ouvre la page de la plateforme dans le
navigateur → la plateforme renvoie vers http://127.0.0.1:<port>/oauth/<plateforme>/callback avec un code →
le moteur échange ce code contre des jetons (via le mini-serveur de connexion quand la plateforme exige le
secret de l'app) → les jetons vont dans le coffre chiffré (vault.py).

Les identifiants publics des apps (client_id, client_key, app_id) et l'adresse du mini-serveur sont dans
apps.json, à côté de ce fichier (rempli par le développeur de Peeko une fois les apps créées), ou dans les
variables d'environnement PEEKO_<CLÉ> pour les essais. Les secrets ne sont jamais dans Peeko, sauf celui de
Google, qui n'est pas confidentiel pour une app de bureau (règle de Google).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

APPS_FILE = Path(__file__).resolve().parent / "apps.json"
STATE_TTL = 15 * 60  # le streamer a 15 minutes pour se connecter dans le navigateur


def app_config() -> dict:
    """{"relay_url", "google": {"client_id", "client_secret"}, "tiktok": {"client_key"}, "meta": {"app_id"}}."""
    try:
        data = json.loads(APPS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    env = {
        ("relay_url",): "PEEKO_RELAY_URL",
        ("google", "client_id"): "PEEKO_GOOGLE_CLIENT_ID",
        ("google", "client_secret"): "PEEKO_GOOGLE_CLIENT_SECRET",
        ("tiktok", "client_key"): "PEEKO_TIKTOK_CLIENT_KEY",
        ("meta", "app_id"): "PEEKO_META_APP_ID",
    }
    for keys, name in env.items():
        if os.environ.get(name):
            target = data
            for key in keys[:-1]:
                target = target.setdefault(key, {})
            target[keys[-1]] = os.environ[name]
    return data


def verifier() -> str:
    return secrets.token_urlsafe(64)[:96]  # 43 à 128 caractères non réservés


def challenge_s256(code_verifier: str) -> str:
    """Défi PKCE standard (Google, Meta) : base64url(SHA-256), sans « = »."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def challenge_hex(code_verifier: str) -> str:
    """Défi PKCE de TikTok pour les apps de bureau : SHA-256 en hexadécimal."""
    return hashlib.sha256(code_verifier.encode("ascii")).hexdigest()


@dataclass
class Pending:
    platform: str
    verifier: str
    redirect_uri: str
    created: float = field(default_factory=time.time)


class PendingLogins:
    """Connexions en cours : le `state` OAuth protège contre une réponse qui ne vient pas de nous."""

    def __init__(self) -> None:
        self._items: dict[str, Pending] = {}

    def begin(self, platform: str, redirect_uri: str) -> tuple[str, Pending]:
        self._purge()
        state = secrets.token_urlsafe(24)
        pending = Pending(platform, verifier(), redirect_uri)
        self._items[state] = pending
        return state, pending

    def take(self, platform: str, state: str) -> Pending | None:
        self._purge()
        pending = self._items.get(state)
        if pending is None or pending.platform != platform:
            return None
        del self._items[state]
        return pending

    def _purge(self) -> None:
        limit = time.time() - STATE_TTL
        for state in [s for s, p in self._items.items() if p.created < limit]:
            del self._items[state]
