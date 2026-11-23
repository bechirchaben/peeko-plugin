import asyncio
import base64
import os
import wave
from pathlib import Path

import pytest

from peeko_engine.config import Settings, VoiceSettings
from peeko_engine.voice import MODEL_NAME, AudioClock, VoiceCommand, find_commands


def word(text, start, end):
    return {"word": text, "start": start, "end": end, "conf": 0.65}


def test_command_needs_pico_then_clip():
    assert find_commands([word("[unk]", 0.1, 1.0), word("pico", 2.1, 2.4), word("clip", 2.46, 2.8)]) == [2.1]
    assert find_commands([word("picot", 0.0, 0.3), word("clips", 0.35, 0.7)]) == [0.0]
    assert find_commands([word("clip", 0.0, 0.3), word("pico", 0.4, 0.7)]) == []  # ordre inversé
    assert find_commands([word("pico", 0.0, 0.3), word("[unk]", 0.4, 0.9), word("clip", 1.0, 1.3)]) == []
    assert find_commands([word("pico", 0.0, 0.3), word("clip", 1.5, 1.8)]) == []  # trop espacés


def test_audio_clock_maps_stream_position_to_time():
    clock = AudioClock()
    clock.add(8000, 1000.25)  # 0,25 s de son, fini à 1000,25
    clock.add(8000, 1000.50)
    assert clock.to_time(0.0) == pytest.approx(1000.0)
    assert clock.to_time(0.4) == pytest.approx(1000.40)
    assert clock.seconds == pytest.approx(0.5)


async def test_repeated_command_counts_once():
    heard: list[float] = []
    voice = VoiceCommand(Path("."), http=lambda: None, on_command=heard.append)
    voice._command(1000.0)
    voice._command(1002.0)  # écho de la même phrase
    voice._command(1010.0)
    assert heard == [1000.0, 1010.0] and voice.detections == 2


def test_voice_settings():
    assert Settings.from_dict({}).voice == VoiceSettings(enabled=True)
    assert Settings.from_dict({"voice": {"enabled": False}}).voice.enabled is False


MODEL_DIR = os.environ.get("PEEKO_TEST_VOSK_DIR")  # dossier contenant le modèle et les .wav de test


@pytest.mark.skipif(not MODEL_DIR or not (Path(MODEL_DIR) / MODEL_NAME).is_dir(), reason="modèle Vosk absent")
async def test_real_recognition_on_synthesized_voice():
    root = Path(MODEL_DIR)
    heard: list[float] = []
    voice = VoiceCommand(root, http=lambda: None, on_command=heard.append)
    assert await voice.start()

    def stream(name: str, start: float) -> None:
        with wave.open(str(root / f"{name}.wav"), "rb") as file:
            t = start
            while True:
                pcm = file.readframes(4000)  # 0,25 s
                if not pcm:
                    break
                t += len(pcm) / 32000
                voice.feed(base64.b64encode(pcm).decode(), t)
        silence = b"\0" * 8000
        for _ in range(8):  # 2 s de silence : Vosk termine la phrase
            t += 0.25
            voice.feed(base64.b64encode(silence).decode(), t)

    stream("neg1", 1000.0)
    stream("cmd1", 2000.0)
    stream("neg2", 3000.0)
    for _ in range(100):
        await asyncio.sleep(0.05)
        if heard and voice._queue is not None and voice._queue.empty():
            await asyncio.sleep(0.3)
            break
    voice.stop()
    assert len(heard) == 1
    assert heard[0] == pytest.approx(2002.1, abs=0.5)  # « pico » à 2,1 s dans cmd1


def test_model_archive_is_extracted_safely(tmp_path):
    import zipfile

    voice = VoiceCommand(tmp_path / "models", http=lambda: None, on_command=lambda at: None)
    voice.models_dir.mkdir()
    good = voice.models_dir / "good.zip.part"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr(f"{MODEL_NAME}/am/final.mdl", b"x")
        zf.writestr(f"{MODEL_NAME}/README", b"readme")
    voice._extract(good)
    assert (voice.model_dir / "am" / "final.mdl").exists() and not good.exists()

    bad = voice.models_dir / "bad.zip.part"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("../../evil.txt", b"x")
    with pytest.raises(ValueError):
        voice._extract(bad)
    assert not (tmp_path / "evil.txt").exists()


class FakeVoice:
    def __init__(self):
        self.fed: list[tuple[str, float]] = []
        self.started = 0
        self.stopped = 0

    async def start(self):
        self.started += 1
        return True

    def stop(self):
        self.stopped += 1

    def feed(self, pcm, at):
        self.fed.append((pcm, at))


async def test_mic_audio_goes_to_voice_even_without_loudness_detection(tmp_path):
    from peeko_engine.audio_monitor import AudioMonitor
    from peeko_engine.capture import CaptureManager
    from peeko_engine.config import AudioSettings
    from peeko_engine.moments import MomentJudge
    from tests.test_audio_and_judge import AudioBridge
    from tests.test_capture import make_settings

    bridge = AudioBridge({})
    settings = Settings(**{**make_settings(tmp_path).__dict__, "audio": AudioSettings(enabled=False)})
    capture = CaptureManager(bridge, lambda: settings)
    judge = MomentJudge(capture, lambda: settings)
    voice = FakeVoice()
    audio = AudioMonitor(bridge, capture, judge, lambda: settings, voice)
    await capture.start("test")
    await asyncio.sleep(0)
    assert ("setAudioMeter", {"source": "Mic/Aux", "pcm": True}) in bridge.calls
    assert voice.started == 1 and audio.detector is None
    audio.handle_event("audioLevel", {"t": 1.0, "rms": -30.0, "pcm": "AAAA"})
    assert voice.fed == [("AAAA", 1.0)]
    await capture.stop()
    assert voice.stopped >= 1
