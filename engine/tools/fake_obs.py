"""Faux plugin OBS pour développer l'interface sans lancer OBS.

Usage :
    engine\\.venv\\Scripts\\python.exe engine\\tools\\fake_obs.py [--config-dir DOSSIER]

Lance le moteur comme le ferait le plugin (canal stdin/stdout), répond à ses demandes avec
des scènes et une capture de test, puis affiche l'URL de l'interface.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SCENES = ["Jeu", "Just Chatting", "Pause"]
VERTICAL: dict = {"active": False, "directory": None, "started": 0.0, "saves": 0}
METER: dict = {"source": "", "thread": None, "pcm": False}
# Fichier WAV 16 kHz mono joué comme voix du micro 20 s après le début (ex. une phrase « Pico clip »).
VOICE_WAV = os.environ.get("PEEKO_FAKE_VOICE_WAV")
# Vraie vidéo verticale copiée à chaque « sauvegarde » (pour tester le montage) ; sinon un faux fichier.
REPLAY_SOURCE = os.environ.get("PEEKO_FAKE_REPLAY_SOURCE")
AUDIO_SOURCES = [
    {"name": "Audio du bureau", "type": "wasapi_output_capture", "typeName": "Capture audio de sortie", "muted": False},
    {"name": "Mic/Aux", "type": "wasapi_input_capture", "typeName": "Capture audio d'entrée", "muted": False},
]


def meter_loop(send) -> None:
    """Imite la mesure du micro : parole normale, et un cri de 2 s toutes les 40 s."""
    import base64
    import wave

    voice = b""
    if VOICE_WAV:
        with wave.open(VOICE_WAV, "rb") as file:
            voice = file.readframes(file.getnframes())
    start = time.time()
    tick = 0
    while METER["source"]:
        now = time.time()
        shouting = (now - start) % 40 > 38
        level = (-13.0 if shouting else -31.0) + (1.5 if tick % 2 else -1.5)
        data = {"t": now, "rms": level, "peak": level + 6}
        if METER["pcm"]:
            offset = (tick - 80) * 8000  # la voix commence 20 s après le début
            chunk = voice[offset:offset + 8000] if 0 <= offset < len(voice) else b""
            data["pcm"] = base64.b64encode(chunk.ljust(8000, b"\0")).decode()
        send({"event": "audioLevel", "data": data})
        tick += 1
        time.sleep(0.25)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1920 1080">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#1b4d3e"/><stop offset="1" stop-color="#0d1b2a"/></linearGradient></defs>
  <rect width="1920" height="1080" fill="url(#g)"/>
  <text x="960" y="560" font-size="96" fill="#ffffff55" text-anchor="middle" font-family="Segoe UI">{label}</text>
  <rect x="1460" y="700" width="420" height="340" rx="16" fill="#3a2a4a" stroke="#ffffff" stroke-width="6"/>
  <circle cx="1670" cy="830" r="70" fill="#e0b090"/>
  <rect x="1580" y="910" width="180" height="130" rx="40" fill="#e0b090"/>
  <text x="1670" y="1020" font-size="36" fill="#fff" text-anchor="middle" font-family="Segoe UI">webcam</text>
</svg>"""


WEBCAM_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">
  <rect width="1280" height="720" fill="#3a2a4a"/>
  <circle cx="640" cy="300" r="150" fill="#e0b090"/>
  <rect x="440" y="470" width="400" height="300" rx="90" fill="#e0b090"/>
</svg>"""

GAME_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1920 1080">
  <rect width="1920" height="1080" fill="#1b4d3e"/>
  <text x="960" y="560" font-size="96" fill="#ffffff88" text-anchor="middle" font-family="Segoe UI">Jeu seul (sans webcam)</text>
</svg>"""


def svg_shot(svg: str) -> dict:
    data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return {"image": f"data:image/svg+xml;base64,{data}", "width": 1280, "height": 720,
            "sourceWidth": 1920, "sourceHeight": 1080}


def screenshot(name: str) -> dict | None:
    if name == "Webcam":
        return svg_shot(WEBCAM_SVG)
    if name == "Capture du jeu":
        return svg_shot(GAME_SVG)
    if name in SCENES:
        return svg_shot(SVG.format(label=f"Scène « {name} »"))
    return None


def vertical_stats() -> dict:
    if not VERTICAL["active"]:
        return {"active": False}
    frames = int((time.time() - VERTICAL["started"]) * 60)
    return {"active": True, "encoder": "h264_texture_amf", "encoderName": "AMD AMF", "width": 1080,
            "height": 1920, "bufferSeconds": 180, "directory": VERTICAL["directory"],
            "skippedFrames": frames // 500, "totalFrames": frames}


def save_vertical(send) -> None:
    """Imite le Replay Buffer : écrit un faux fichier puis envoie verticalSaved."""
    VERTICAL["saves"] += 1
    path = Path(VERTICAL["directory"]) / f"Peeko {time.strftime('%Y-%m-%d %H-%M-%S')} ({VERTICAL['saves']}).mp4"
    if REPLAY_SOURCE:
        import shutil

        shutil.copyfile(REPLAY_SOURCE, path)
    else:
        path.write_bytes(b"faux clip")
    send({"event": "verticalSaved", "data": {"path": str(path)}})


def answer(message: dict, send) -> dict:
    method = message.get("method")
    params = message.get("params") or {}
    if method == "getStatus":
        result = {"streaming": False, "replayBuffer": False, "recording": False, "currentScene": SCENES[0],
                  "canvasWidth": 1920, "canvasHeight": 1080, "vertical": vertical_stats(),
                  "perf": {"cpu": 14.2, "fps": 60.0, "frameTimeMs": 3.4, "renderLagged": 0, "renderTotal": 1000,
                           "encodeSkipped": 0, "encodeTotal": 1000}}
    elif method == "getScenes":
        result = {"scenes": [{"name": n} for n in SCENES], "current": SCENES[0]}
    elif method == "getSceneItems":
        result = {"canvasWidth": 1920, "canvasHeight": 1080, "items": [
            {"id": 3, "name": "Webcam", "type": "dshow_input", "typeName": "Périphérique de capture vidéo",
             "visible": True, "rect": {"x": 1460 / 1920, "y": 700 / 1080, "w": 420 / 1920, "h": 340 / 1080}},
            {"id": 2, "name": "Alertes", "type": "browser_source", "typeName": "Navigateur",
             "visible": False, "rect": {"x": 0.3, "y": 0.05, "w": 0.4, "h": 0.2}},
            {"id": 1, "name": "Capture du jeu", "type": "game_capture", "typeName": "Capture de jeu",
             "visible": True, "rect": {"x": 0, "y": 0, "w": 1, "h": 1}},
        ]}
    elif method == "getAudioSources":
        result = {"sources": AUDIO_SOURCES}
    elif method == "setAudioMeter":
        METER["source"] = params.get("source", "")
        METER["pcm"] = bool(params.get("pcm"))
        if METER["source"] and not (METER["thread"] and METER["thread"].is_alive()):
            METER["thread"] = threading.Thread(target=meter_loop, args=(send,), daemon=True)
            METER["thread"].start()
        result = {"source": METER["source"]}
    elif method == "setVerticalConfig":
        result = {"ok": True}
    elif method == "startVertical":
        VERTICAL.update(active=True, directory=params["directory"], started=time.time())
        Path(params["directory"]).mkdir(parents=True, exist_ok=True)
        result = vertical_stats()
    elif method == "stopVertical":
        VERTICAL["active"] = False
        result = vertical_stats()
    elif method == "saveVertical":
        if not VERTICAL["active"]:
            return {"id": message["id"], "error": "La capture verticale n'est pas lancée"}
        threading.Timer(1.0, save_vertical, args=(send,)).start()
        result = {"ok": True}
    elif method == "screenshotSource":
        name = message["params"]["name"]
        result = screenshot(name)
        if result is None:
            return {"id": message["id"], "error": f"Source introuvable : {name}"}
    else:
        return {"id": message["id"], "error": f"Méthode inconnue : {method}"}
    return {"id": message["id"], "result": result}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config-dir", default=os.path.join(tempfile.gettempdir(), "peeko-fake-obs"))
    args = parser.parse_args()

    env = {**os.environ, "PEEKO_BRIDGE": "stdio", "PEEKO_CONFIG_DIR": args.config_dir, "PYTHONUNBUFFERED": "1"}
    engine = subprocess.Popen(
        [sys.executable, "-m", "peeko_engine"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert engine.stdin and engine.stdout
    lock = threading.Lock()

    def send(message: dict) -> None:
        with lock:
            engine.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
            engine.stdin.flush()

    for raw in engine.stdout:
        message = json.loads(raw)
        if message.get("type") == "ready":
            print(f"INTERFACE : {message['url']}", flush=True)
        elif "method" in message:
            print(f"<- {message['method']} {message.get('params') or ''}", flush=True)
            send(answer(message, send))


if __name__ == "__main__":
    main()
