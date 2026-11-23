"""Score combiné : décide si un moment fort mérite un clip (sans réseau ni horloge : testable et rejouable).

Chaque détecteur propose des « candidats » (rires du chat, pic du chat, micro, clip Kick) avec un score
(1 = son propre seuil atteint). Les candidats proches dans le temps sont regroupés : le chat réagit quelques
secondes après le micro, on attend donc `decide_delay` secondes avant de juger un groupe.

score combiné = somme, pour chaque signal présent, de poids × score (un signal compte au plus 3 fois son poids).
Le groupe devient un clip si le score combiné atteint le seuil réglé dans l'onglet.
Les clips Kick (choisis par des viewers) passent toujours.
"""

from __future__ import annotations

from dataclasses import dataclass, field

WEIGHTS = {"chat_laugh": 1.0, "chat_peak": 0.7, "audio": 0.6, "kick_clip": 1.0}
ALWAYS = {"kick_clip"}
MAX_SIGNAL_SCORE = 3.0
GROUP_SPAN = 20.0
DECIDE_DELAY = 20.0


@dataclass
class Candidate:
    reason: str
    time: float  # heure estimée du moment
    detected_at: float
    score: float
    details: dict = field(default_factory=dict)


@dataclass
class Decision:
    time: float
    reason: str  # le signal qui pèse le plus
    combined: float
    accepted: bool
    signals: dict[str, float]  # raison → score
    candidates: list[Candidate]

    def details(self) -> dict:
        return {
            "combined": self.combined,
            "signals": self.signals,
            **{c.reason: c.details for c in self.candidates if c.details},
        }


@dataclass
class _Group:
    first_time: float
    deadline: float
    candidates: list[Candidate] = field(default_factory=list)


class Judge:
    def __init__(self, threshold: float, weights: dict[str, float] | None = None, decide_delay: float = DECIDE_DELAY):
        self.threshold = threshold
        self.weights = weights or WEIGHTS
        self.decide_delay = decide_delay
        self._groups: list[_Group] = []

    @property
    def next_deadline(self) -> float | None:
        return min((g.deadline for g in self._groups), default=None)

    def submit(self, candidate: Candidate) -> None:
        for group in self._groups:
            if abs(candidate.time - group.first_time) <= GROUP_SPAN:
                group.candidates.append(candidate)
                return
        self._groups.append(
            _Group(first_time=candidate.time, deadline=candidate.detected_at + self.decide_delay, candidates=[candidate])
        )

    def due(self, now: float) -> list[Decision]:
        ready = [g for g in self._groups if g.deadline <= now]
        self._groups = [g for g in self._groups if g.deadline > now]
        return [self._decide(g) for g in ready]

    def flush(self) -> list[Decision]:
        groups, self._groups = self._groups, []
        return [self._decide(g) for g in groups]

    def _decide(self, group: _Group) -> Decision:
        signals: dict[str, float] = {}
        for candidate in group.candidates:
            signals[candidate.reason] = max(signals.get(candidate.reason, 0.0), candidate.score)
        weighted = {r: self.weights.get(r, 0.5) * min(s, MAX_SIGNAL_SCORE) for r, s in signals.items()}
        combined = round(sum(weighted.values()), 2)
        main = max(weighted, key=weighted.get)
        accepted = combined >= self.threshold or any(r in ALWAYS for r in signals)
        return Decision(
            time=min(c.time for c in group.candidates),
            reason=main,
            combined=combined,
            accepted=accepted,
            signals={r: round(s, 2) for r, s in signals.items()},
            candidates=group.candidates,
        )
