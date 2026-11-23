"""Reconnaître la caméra et le jeu parmi les sources d'une scène OBS."""

from __future__ import annotations

import re

# Identifiants de types de sources OBS (obs_source_get_id).
CAMERA_TYPES = {"dshow_input", "av_capture_input", "macos-avcapture", "v4l2_input"}
GAME_TYPES = ["game_capture", "window_capture", "monitor_capture", "screen_capture", "xcomposite_input"]

CAMERA_NAME_RE = re.compile(r"cam|webcam|cam[ée]ra|facecam", re.IGNORECASE)
GAME_NAME_RE = re.compile(r"jeu|game|gameplay|capture", re.IGNORECASE)


def _area(item: dict) -> float:
    rect = item.get("rect") or {}
    return float(rect.get("w", 0)) * float(rect.get("h", 0))


def _usable(item: dict) -> bool:
    return bool(item.get("visible")) and bool(item.get("rect"))


def suggest_sources(items: list[dict]) -> dict:
    """Devine la source caméra et la source jeu d'une scène. Renvoie leurs noms (ou None)."""
    usable = [item for item in items if _usable(item)]

    camera = next((i for i in usable if i.get("type") in CAMERA_TYPES), None)
    if camera is None:
        camera = next((i for i in usable if CAMERA_NAME_RE.search(i.get("name", ""))), None)

    candidates = [i for i in usable if i is not camera]
    by_type = [i for i in candidates if i.get("type") in GAME_TYPES]
    if by_type:
        # Type le plus probable d'abord (capture de jeu > fenêtre > écran), puis la plus grande.
        game = min(by_type, key=lambda i: (GAME_TYPES.index(i["type"]), -_area(i)))
    else:
        game = next((i for i in candidates if GAME_NAME_RE.search(i.get("name", ""))), None)

    return {"camera": camera["name"] if camera else None, "game": game["name"] if game else None}
