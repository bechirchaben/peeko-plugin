import asyncio
import json
import os
import threading

import pytest

from peeko_engine.bridge import ObsBridge, ObsError, ObsUnavailable


class FakePlugin:
    """Simule le plugin OBS de l'autre côté des tubes."""

    def __init__(self):
        to_engine_r, self._to_engine_w = os.pipe()
        self._from_engine_r, from_engine_w = os.pipe()
        self.engine_in = os.fdopen(to_engine_r, "rb")
        self.engine_out = os.fdopen(from_engine_w, "wb")
        self._writer = os.fdopen(self._to_engine_w, "wb")
        self._reader = os.fdopen(self._from_engine_r, "rb")
        self.received: list[dict] = []

    def serve(self, responder):
        def run():
            for raw in self._reader:
                message = json.loads(raw)
                self.received.append(message)
                reply = responder(message)
                if reply is not None:
                    self.send(reply)

        threading.Thread(target=run, daemon=True).start()

    def send(self, message: dict):
        self._writer.write(json.dumps(message).encode() + b"\n")
        self._writer.flush()

    def close(self):
        self._writer.close()


async def test_request_gets_result_and_errors():
    plugin = FakePlugin()

    def responder(msg):
        if msg["method"] == "getScenes":
            return {"id": msg["id"], "result": {"scenes": [{"name": "Jeu"}], "current": "Jeu"}}
        return {"id": msg["id"], "error": "méthode inconnue"}

    plugin.serve(responder)
    bridge = ObsBridge(plugin.engine_in, plugin.engine_out)
    bridge.start()

    assert await bridge.request("getScenes") == {"scenes": [{"name": "Jeu"}], "current": "Jeu"}
    with pytest.raises(ObsError, match="méthode inconnue"):
        await bridge.request("nope")
    assert plugin.received[0]["params"] == {}
    plugin.close()


async def test_events_update_state_and_notify_handlers():
    plugin = FakePlugin()
    bridge = ObsBridge(plugin.engine_in, plugin.engine_out)
    seen = []
    bridge.on_event(lambda name, data: seen.append(name))
    bridge.start()

    plugin.send({"event": "status", "data": {"streaming": False, "currentScene": "Chat"}})
    plugin.send({"event": "streamingStarted", "data": {}})
    plugin.send({"event": "sceneChanged", "data": {"name": "Jeu"}})
    for _ in range(50):
        if len(seen) == 3:
            break
        await asyncio.sleep(0.01)

    assert seen == ["status", "streamingStarted", "sceneChanged"]
    assert bridge.state == {"streaming": True, "currentScene": "Jeu"}
    plugin.close()


async def test_closing_stdin_fails_pending_requests_and_sets_closed():
    plugin = FakePlugin()
    plugin.serve(lambda msg: None)  # ne répond jamais
    bridge = ObsBridge(plugin.engine_in, plugin.engine_out)
    bridge.start()

    pending = asyncio.ensure_future(bridge.request("getScenes"))
    await asyncio.sleep(0.05)
    plugin.close()

    with pytest.raises(ObsUnavailable):
        await pending
    await asyncio.wait_for(bridge.closed.wait(), 1)
    assert not bridge.connected


async def test_disconnected_bridge_refuses_requests():
    bridge = ObsBridge.disconnected()
    with pytest.raises(ObsUnavailable):
        await bridge.request("getScenes")
