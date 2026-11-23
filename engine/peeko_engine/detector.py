"""Détection des moments forts dans le chat (sans réseau : testable et rejouable).

Deux signaux, mesurés sur les 10 dernières secondes :
  - « rires » : assez de messages qui rient (hhhh, ههه, 😂, mdr, KEKW…), envoyés par plusieurs viewers ;
  - « pic »   : beaucoup plus de messages que d'habitude (moyenne des 2 minutes précédentes).

Le chat réagit après coup (retard du stream + temps de réaction) : l'heure du moment est estimée
`chat_delay` secondes avant le premier message de la vague. Après une détection, le chat est ignoré
pendant `cooldown` secondes pour ne pas compter deux fois la même vague.
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

# Emotes Kick dans le texte : [emote:123456:KEKW]
EMOTE_RE = re.compile(r"\[emote:\d+:([^\]]+)\]")
BUILTIN_LAUGH = (
    r"\bh{3,}|(?:ha){2,}|(?:he){2,}|(?:ah){2,}|ه{3,}|(?:ها){2,}|x+d+\b|\bmdr+\b|\bptdr+\b|\blo+l+\b|"
    r"\blmao+\b|\blmfao+\b|\brofl\b|kekw|omegalul|\blul\b|icant|😂|🤣|💀|😭|😆|😹"
)


def readable(text: str) -> str:
    """Texte du chat lisible : « [emote:37226:KEKW] » devient « KEKW »."""
    return EMOTE_RE.sub(lambda m: m.group(1), text).strip()


def laugh_matcher(extra_words: Iterable[str] = ()) -> Callable[[str], bool]:
    """Renvoie une fonction « ce message rit-il ? ». Les mots ajoutés sont cherchés tels quels."""
    extra = "|".join(re.escape(word) for word in extra_words if word)
    pattern = re.compile(BUILTIN_LAUGH + (f"|{extra}" if extra else ""), re.IGNORECASE)

    def is_laugh(text: str) -> bool:
        plain = EMOTE_RE.sub(lambda m: f" {m.group(1)} ", text)
        return bool(pattern.search(plain))

    return is_laugh


@dataclass(frozen=True)
class Thresholds:
    laugh_min: int  # messages qui rient dans la fenêtre
    laugh_users: int  # … envoyés par au moins ce nombre de viewers différents
    peak_factor: float  # pic = fenêtre ≥ facteur × débit habituel
    peak_min: int  # … et au moins ce nombre de messages
    peak_users: int = 2
    window: float = 10.0
    baseline: float = 120.0
    min_history: float = 30.0  # en dessous, pas assez d'historique pour un débit habituel fiable
    cooldown: float = 45.0
    chat_delay: float = 8.0


SENSITIVITY = {
    "low": Thresholds(laugh_min=5, laugh_users=3, peak_factor=4.0, peak_min=10, peak_users=3),
    "normal": Thresholds(laugh_min=3, laugh_users=2, peak_factor=3.0, peak_min=6),
    "high": Thresholds(laugh_min=2, laugh_users=1, peak_factor=2.0, peak_min=4),
}


@dataclass(frozen=True)
class ChatMessage:
    time: float
    user: str
    text: str
    laugh: bool


@dataclass
class Detection:
    time: float  # heure estimée du moment (avant la réaction du chat)
    detected_at: float
    reason: str  # "chat_laugh" ou "chat_peak"
    score: float  # ≥ 1 : seuil atteint ; 2 = deux fois le seuil
    details: dict = field(default_factory=dict)


class ChatDetector:
    def __init__(self, thresholds: Thresholds, is_laugh: Callable[[str], bool] | None = None):
        self.thresholds = thresholds
        self.is_laugh = is_laugh or laugh_matcher()
        self.messages: deque[ChatMessage] = deque()
        self.first_time: float | None = None
        self.last_detection = -math.inf
        self.total = 0
        self.laughs = 0

    def add(self, time: float, user: str, text: str) -> tuple[ChatMessage, Detection | None]:
        message = ChatMessage(time=time, user=user, text=text, laugh=self.is_laugh(text))
        self.total += 1
        self.laughs += message.laugh
        if self.first_time is None:
            self.first_time = time
        self.messages.append(message)
        horizon = time - self.thresholds.baseline - self.thresholds.window
        while self.messages and self.messages[0].time < horizon:
            self.messages.popleft()
        return message, self._check(time)

    def rate_per_minute(self, now: float) -> float:
        recent = sum(1 for m in self.messages if m.time > now - 60)
        return float(recent)

    def _check(self, now: float) -> Detection | None:
        t = self.thresholds
        if now - self.last_detection < t.cooldown:
            return None
        recent = [m for m in self.messages if m.time > now - t.window]
        older = [m for m in self.messages if m.time <= now - t.window]
        history = min(t.baseline, now - t.window - (self.first_time or now))
        # Pas de pic tant qu'on ne connaît pas le débit habituel (début de session) : seulement les rires.
        base_rate = len(older) / history if history >= t.min_history else None
        peak_threshold = (
            max(float(t.peak_min), t.peak_factor * base_rate * t.window) if base_rate is not None else math.inf
        )

        laughs = [m for m in recent if m.laugh]
        laugh_users = {m.user for m in laughs}
        users = {m.user for m in recent}
        details = {
            "messages": len(recent),
            "laughs": len(laughs),
            "users": len(users),
            "usual_per_10s": round(base_rate * t.window, 2) if base_rate is not None else None,
            "sample": [readable(m.text)[:80] for m in (laughs or recent)[-3:]],
        }
        if len(laughs) >= t.laugh_min and len(laugh_users) >= t.laugh_users:
            reason, score, start = "chat_laugh", len(laughs) / t.laugh_min, laughs[0].time
        elif len(recent) >= peak_threshold and len(users) >= t.peak_users:
            reason, score, start = "chat_peak", len(recent) / peak_threshold, recent[0].time
        else:
            return None
        self.last_detection = now
        return Detection(
            time=start - t.chat_delay, detected_at=now, reason=reason, score=round(score, 2), details=details
        )
