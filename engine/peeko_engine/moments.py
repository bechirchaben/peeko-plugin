"""Reçoit les candidats des détecteurs (chat, micro, clips Kick), les juge avec le score combiné
et transmet à la capture ceux qui méritent un clip. Garde la liste des décisions pour l'interface."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .capture import CaptureError, CaptureManager
from .config import Settings
from .judge import Candidate, Decision, Judge

log = logging.getLogger(__name__)

MAX_LISTED = 15
REASON_TEXT = {
    "chat_laugh": "rires dans le chat",
    "chat_peak": "pic de messages",
    "audio": "voix forte au micro",
    "kick_clip": "clip Kick",
}


def describe(signals: dict) -> str:
    return " + ".join(REASON_TEXT.get(reason, reason) for reason in signals)


class MomentJudge:
    def __init__(self, capture: CaptureManager, settings: Callable[[], Settings], clock: Callable[[], float] = time.time):
        self._capture = capture
        self._settings = settings
        self._clock = clock
        self._judge = Judge(settings().threshold)
        self._timer: asyncio.Task | None = None
        self.decisions: list[dict] = []
        capture.add_listener(self)

    def status(self) -> dict:
        return {
            "threshold": self._settings().threshold,
            "pending": self._judge.next_deadline is not None,
            "decisions": self.decisions[-MAX_LISTED:][::-1],
        }

    # --- cycle de vie (appelé par la capture) ---

    async def session_started(self, session_dir: Path, kind: str) -> None:
        self._judge = Judge(self._settings().threshold)
        self.decisions = []

    async def session_stopping(self) -> None:
        """Juste avant l'arrêt de la capture : les groupes en attente sont jugés tout de suite."""
        self._judge.threshold = self._settings().threshold
        self._apply(self._judge.flush())

    def session_stopped(self) -> None:
        if self._timer:
            self._timer.cancel()
            self._timer = None
        self._judge.flush()  # trop tard pour capturer

    # --- candidats ---

    def submit(self, reason: str, at: float, score: float, details: dict | None = None) -> None:
        if not self._capture.active:
            return
        self._judge.submit(
            Candidate(reason=reason, time=at, detected_at=self._clock(), score=score, details=details or {})
        )
        log.info("candidat « %s » (score %.2f) à %s", reason, score, datetime.fromtimestamp(at).strftime("%H:%M:%S"))
        self._arm()

    def _arm(self) -> None:
        deadline = self._judge.next_deadline
        if deadline is None:
            return
        if self._timer:
            self._timer.cancel()
        self._timer = asyncio.create_task(self._wait(deadline))

    async def _wait(self, deadline: float) -> None:
        await asyncio.sleep(max(0.0, deadline - self._clock()))
        self._timer = None
        self._judge.threshold = self._settings().threshold  # le seuil peut changer pendant le live
        self._apply(self._judge.due(self._clock()))
        self._arm()

    def _apply(self, decisions: list[Decision]) -> None:
        for decision in decisions:
            entry = {
                "time": decision.time,
                "reason": decision.reason,
                "signals": decision.signals,
                "combined": decision.combined,
                "accepted": decision.accepted,
                "captured": False,
                "details": decision.details(),
            }
            text = describe(decision.signals)
            if decision.accepted:
                try:
                    self._capture.mark(decision.reason, decision.time, decision.details())
                    entry["captured"] = True
                    self._capture.notify(f"Moment détecté : {text} (score {decision.combined})")
                except CaptureError as exc:
                    entry["error"] = str(exc)
                    log.warning("moment « %s » non capturé : %s", text, exc)
            else:
                log.info("moment ignoré : %s, score %.2f sous le seuil %.2f", text, decision.combined,
                         self._judge.threshold)
            self.decisions.append(entry)
