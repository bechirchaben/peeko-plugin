"""Canal privé avec le plugin OBS : une ligne JSON par message.

Le plugin lance le moteur et branche ses entrées / sorties standard :
  - moteur → plugin (stdout) : {"type": "ready", "url": …}, {"id": 3, "method": "getScenes", "params": {…}}
  - plugin → moteur (stdin)  : {"id": 3, "result": …} / {"id": 3, "error": "…"}, {"event": "sceneChanged", "data": {…}}

stdout est réservé à ce protocole : les logs du moteur vont sur stderr (le plugin les copie dans le log d'OBS).
Quand OBS se ferme, stdin est fermé : le moteur s'arrête.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import sys
import threading
from collections.abc import Awaitable, Callable
from typing import IO, Any

log = logging.getLogger(__name__)

EventHandler = Callable[[str, dict], Awaitable[None] | None]


class ObsUnavailable(RuntimeError):
    """OBS n'est pas joignable (moteur lancé seul, ou plugin arrêté)."""


class ObsError(RuntimeError):
    """Le plugin a répondu par une erreur."""


class ObsBridge:
    """Client du plugin. Garde aussi l'état d'OBS connu grâce aux événements."""

    def __init__(self, reader: IO[bytes] | None, writer: IO[bytes] | None, request_timeout: float = 10.0):
        self._reader = reader
        self._writer = writer
        self._timeout = request_timeout
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._handlers: list[EventHandler] = []
        self._write_lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.closed = asyncio.Event()
        self.state: dict[str, Any] = {}

    @classmethod
    def from_stdio(cls) -> ObsBridge:
        return cls(sys.stdin.buffer, sys.stdout.buffer)

    @classmethod
    def disconnected(cls) -> ObsBridge:
        bridge = cls(None, None)
        bridge.closed.set()
        return bridge

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self.closed.is_set()

    def on_event(self, handler: EventHandler) -> None:
        self._handlers.append(handler)

    def start(self) -> None:
        if self._reader is None:
            return
        self._loop = asyncio.get_running_loop()
        threading.Thread(target=self._read_loop, name="obs-bridge-reader", daemon=True).start()

    def send(self, message: dict) -> None:
        if self._writer is None:
            return
        line = json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n"
        with self._write_lock:
            self._writer.write(line)
            self._writer.flush()

    async def request(self, method: str, params: dict | None = None, timeout: float | None = None) -> Any:
        if not self.connected:
            raise ObsUnavailable("OBS n'est pas connecté au moteur Peeko")
        request_id = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            self.send({"id": request_id, "method": method, "params": params or {}})
            return await asyncio.wait_for(future, timeout or self._timeout)
        except asyncio.TimeoutError as exc:
            raise ObsError(f"OBS n'a pas répondu à « {method} »") from exc
        finally:
            self._pending.pop(request_id, None)

    # --- réception (thread de lecture → boucle asyncio) ---

    def _read_loop(self) -> None:
        assert self._reader is not None and self._loop is not None
        try:
            for raw in self._reader:
                line = raw.strip()
                if line:
                    self._loop.call_soon_threadsafe(self._dispatch, line)
        except (OSError, ValueError):
            log.exception("lecture du canal OBS interrompue")
        finally:
            self._loop.call_soon_threadsafe(self._on_closed)

    def _on_closed(self) -> None:
        log.info("canal OBS fermé")
        self.closed.set()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(ObsUnavailable("OBS s'est déconnecté"))

    def _dispatch(self, line: bytes) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            log.warning("message OBS illisible : %r", line[:200])
            return
        if "id" in message:
            future = self._pending.get(message["id"])
            if future is None or future.done():
                return
            if "error" in message:
                future.set_exception(ObsError(str(message["error"])))
            else:
                future.set_result(message.get("result"))
        elif "event" in message:
            self._handle_event(str(message["event"]), message.get("data") or {})

    def _handle_event(self, name: str, data: dict) -> None:
        self.apply_event(name, data)
        for handler in self._handlers:
            result = handler(name, data)
            if asyncio.iscoroutine(result):
                asyncio.ensure_future(result)

    def apply_event(self, name: str, data: dict) -> None:
        """Met à jour l'état connu d'OBS à partir d'un événement du plugin."""
        if name == "status":
            self.state.update(data)
        elif name in ("streamingStarted", "streamingStopped"):
            self.state["streaming"] = name == "streamingStarted"
        elif name in ("replayBufferStarted", "replayBufferStopped"):
            self.state["replayBuffer"] = name == "replayBufferStarted"
        elif name in ("recordingStarted", "recordingStopped"):
            self.state["recording"] = name == "recordingStarted"
        elif name == "sceneChanged":
            self.state["currentScene"] = data.get("name")
