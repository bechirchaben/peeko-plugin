"""Détection des moments forts au son du micro (sans réseau : testable et rejouable).

Le plugin envoie le niveau du micro 4 fois par seconde (en dBFS). Un moment fort, c'est quand le
streamer parle nettement plus fort que d'habitude (il crie, il rit fort) pendant au moins une demi-seconde :
  - « d'habitude » = niveau médian quand il parle, sur les 2 dernières minutes (le silence n'est pas compté) ;
  - « plus fort » = au moins `rise_db` décibels au-dessus (10 dB ≈ deux fois plus fort à l'oreille).
Le son est en direct : l'heure du moment est le début du passage fort.
"""

from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass

from .detector import Detection


@dataclass(frozen=True)
class AudioThresholds:
    rise_db: float  # écart avec le niveau habituel
    floor_db: float = -35.0  # en dessous, jamais un moment fort (micro presque silencieux)
    active_db: float = -55.0  # au-dessus : le streamer parle (sert au niveau habituel)
    window: float = 1.0  # niveau « court » : moyenne sur 1 s
    baseline: float = 120.0
    min_active: int = 40  # 10 s de parole avant de pouvoir juger
    sustain: int = 2  # mesures consécutives au-dessus du seuil (0,5 s)
    cooldown: float = 20.0


AUDIO_SENSITIVITY = {
    "low": AudioThresholds(rise_db=14.0),
    "normal": AudioThresholds(rise_db=10.0),
    "high": AudioThresholds(rise_db=7.0),
}


def power_mean_db(values: list[float]) -> float:
    """Moyenne de niveaux en dB faite sur l'énergie (et pas sur les dB)."""
    if not values:
        return -100.0
    return 10.0 * math.log10(sum(10 ** (v / 10.0) for v in values) / len(values))


class AudioDetector:
    def __init__(self, thresholds: AudioThresholds):
        self.thresholds = thresholds
        self.levels: deque[tuple[float, float]] = deque()
        self.loud_run = 0
        self.loud_start: float | None = None
        self.last_detection = -math.inf
        self.level_db = -100.0
        self.baseline_db: float | None = None

    def add(self, time: float, rms_db: float) -> Detection | None:
        t = self.thresholds
        self.levels.append((time, rms_db))
        while self.levels and self.levels[0][0] < time - t.baseline - t.window:
            self.levels.popleft()

        short = [db for at, db in self.levels if at > time - t.window]
        older = [db for at, db in self.levels if at <= time - t.window and db > t.active_db]
        self.level_db = power_mean_db(short)
        self.baseline_db = statistics.median(older) if len(older) >= t.min_active else None
        if self.baseline_db is None:
            self.loud_run, self.loud_start = 0, None
            return None

        threshold = max(self.baseline_db + t.rise_db, t.floor_db)
        # La mesure en cours doit aussi être forte : un claquement bref ne gonfle pas la moyenne pendant 1 s.
        if self.level_db < threshold or rms_db < threshold - 3.0:
            self.loud_run, self.loud_start = 0, None
            return None
        self.loud_run += 1
        if self.loud_start is None:
            self.loud_start = time - t.window
        if self.loud_run < t.sustain or time - self.last_detection < t.cooldown:
            return None
        self.last_detection = time
        return Detection(
            time=self.loud_start,
            detected_at=time,
            reason="audio",
            score=round((self.level_db - self.baseline_db) / t.rise_db, 2),
            details={"level_db": round(self.level_db, 1), "usual_db": round(self.baseline_db, 1)},
        )
