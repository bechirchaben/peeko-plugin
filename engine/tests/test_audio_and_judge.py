import asyncio
from pathlib import Path

import pytest

from peeko_engine.audio_detector import AUDIO_SENSITIVITY, AudioDetector, power_mean_db
from peeko_engine.audio_monitor import AudioMonitor, suggest_audio_source
from peeko_engine.capture import CaptureManager
from peeko_engine.config import AudioSettings, Settings, SettingsError
from peeko_engine.judge import Candidate, Judge
from peeko_engine.moments import MomentJudge
from tests.test_capture import CaptureBridge, make_settings

NORMAL = AUDIO_SENSITIVITY["normal"]


def speak(detector, start, seconds, level=-30.0):
    detections = []
    for i in range(int(seconds * 4)):
        detection = detector.add(start + i / 4, level + (1.5 if i % 2 else -1.5))
        if detection:
            detections.append(detection)
    return detections


# --- détecteur audio ---


def test_power_mean_is_energy_based():
    assert power_mean_db([-20.0, -20.0]) == pytest.approx(-20.0)
    assert power_mean_db([-10.0, -100.0]) == pytest.approx(-13.0, abs=0.1)


def test_shout_is_detected_at_its_start():
    detector = AudioDetector(NORMAL)
    assert not speak(detector, 1000, 30)  # parole normale : rien
    detections = speak(detector, 1030, 2, level=-14.0)  # 16 dB plus fort pendant 2 s
    assert len(detections) == 1
    assert detections[0].reason == "audio"
    assert detections[0].time == pytest.approx(1029.0, abs=0.5)
    assert detections[0].score >= 1.0
    assert detections[0].details["usual_db"] == pytest.approx(-30.0, abs=2)


def test_no_detection_before_knowing_the_usual_level():
    detector = AudioDetector(NORMAL)
    assert not speak(detector, 1000, 5, level=-10.0)


def test_short_click_is_ignored():
    detector = AudioDetector(NORMAL)
    speak(detector, 1000, 30)
    assert detector.add(1030.0, -5.0) is None  # un seul quart de seconde fort
    assert not speak(detector, 1030.25, 2)


def test_silence_does_not_lower_the_usual_level():
    detector = AudioDetector(NORMAL)
    speak(detector, 1000, 20)
    for i in range(200):
        detector.add(1020 + i / 4, -90.0)  # pause de 50 s
    assert not speak(detector, 1070, 2, level=-27.0)  # parole normale après la pause


def test_cooldown_and_sensitivity():
    detector = AudioDetector(NORMAL)
    speak(detector, 1000, 30)
    assert len(speak(detector, 1030, 10, level=-14.0)) == 1  # un long cri = un seul moment
    high = AudioDetector(AUDIO_SENSITIVITY["high"])
    speak(high, 1000, 30)
    assert speak(high, 1030, 2, level=-22.0)  # 8 dB : assez en sensibilité haute
    normal = AudioDetector(NORMAL)
    speak(normal, 1000, 30)
    assert not speak(normal, 1030, 2, level=-22.0)


# --- juge ---


def cand(reason, time, score, detected=None):
    return Candidate(reason=reason, time=time, detected_at=detected if detected is not None else time + 1, score=score)


def test_signals_close_in_time_are_combined():
    judge = Judge(threshold=1.0)
    judge.submit(cand("audio", 1000, 1.2))  # 0,72 seul : pas assez
    judge.submit(cand("chat_peak", 1006, 1.0, detected=1015))  # le chat réagit après
    assert judge.due(1010) == []
    decisions = judge.due(1021)
    assert len(decisions) == 1
    decision = decisions[0]
    assert decision.accepted and decision.combined == pytest.approx(0.72 + 0.7)
    assert decision.time == 1000 and set(decision.signals) == {"audio", "chat_peak"}


def test_weak_single_signal_is_rejected_and_strong_one_accepted():
    judge = Judge(threshold=1.0)
    judge.submit(cand("audio", 1000, 1.3))
    judge.submit(cand("chat_laugh", 2000, 1.0))
    decisions = judge.flush()
    assert [d.accepted for d in decisions] == [False, True]


def test_kick_clip_always_passes_and_scores_are_capped():
    judge = Judge(threshold=3.0)
    judge.submit(cand("kick_clip", 1000, 1.0))
    judge.submit(cand("chat_laugh", 2000, 50.0))
    clip, laugh = judge.flush()
    assert clip.accepted
    assert laugh.combined == 3.0 and laugh.accepted


def test_far_apart_signals_stay_separate():
    judge = Judge(threshold=1.0)
    judge.submit(cand("audio", 1000, 1.0))
    judge.submit(cand("audio", 1050, 1.0))
    assert len(judge.flush()) == 2


def test_threshold_setting_validation():
    assert Settings.from_dict({"threshold": 1.5}).threshold == 1.5
    assert Settings.from_dict({}).threshold == 1.0
    with pytest.raises(SettingsError):
        Settings.from_dict({"threshold": 10})
    assert Settings.from_dict({"audio": {"source": "Mic/Aux", "sensitivity": "high"}}).audio == AudioSettings(
        source="Mic/Aux", sensitivity="high"
    )


# --- micro suggéré ---


def test_suggest_audio_source():
    sources = [
        {"name": "Audio du bureau", "type": "wasapi_output_capture"},
        {"name": "Casque", "type": "wasapi_input_capture"},
        {"name": "Micro Rode", "type": "wasapi_input_capture"},
    ]
    assert suggest_audio_source(sources) == "Micro Rode"
    assert suggest_audio_source(sources[:2]) == "Casque"
    assert suggest_audio_source(sources[:1]) is None


# --- chaîne complète : micro → juge → capture ---


class AudioBridge(CaptureBridge):
    async def request(self, method, params=None, timeout=None):
        if method == "getAudioSources":
            self.calls.append((method, {}))
            return {"sources": [{"name": "Mic/Aux", "type": "wasapi_input_capture"}]}
        return await super().request(method, params, timeout)


async def test_shout_and_chat_become_one_clip(tmp_path):
    bridge = AudioBridge({})
    settings = make_settings(tmp_path, post_roll=0.05)
    now = {"t": 1_800_000_000.0}
    capture = CaptureManager(bridge, lambda: settings, clock=lambda: now["t"])
    judge = MomentJudge(capture, lambda: settings, clock=lambda: now["t"])
    audio = AudioMonitor(bridge, capture, judge, lambda: settings)
    await capture.start("test")
    assert ("setAudioMeter", {"source": "Mic/Aux", "pcm": False}) in bridge.calls
    assert audio.status()["state"] == "listening"

    for i in range(30 * 4):  # 30 s de parole normale
        now["t"] += 0.25
        audio.handle_event("audioLevel", {"t": now["t"], "rms": -30.0 + (1.5 if i % 2 else -1.5)})
    for _ in range(8):  # cri de 2 s
        now["t"] += 0.25
        audio.handle_event("audioLevel", {"t": now["t"], "rms": -14.0})
    shout = now["t"]
    judge.submit("chat_peak", shout - 1, 1.0, {"messages": 9})
    assert capture.pending == []  # le juge attend les autres signaux
    await capture.stop()  # l'arrêt juge tout de suite ce qui attend

    decision = judge.status()["decisions"][0]
    assert decision["accepted"] and decision["captured"]
    assert set(decision["signals"]) == {"audio", "chat_peak"}
    assert len(capture.clips) == 1
    moment = capture.clips[0]["moments"][0]
    assert moment["details"]["combined"] == decision["combined"]
    lines = (Path(capture.session_dir) / "audio.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 128
    await asyncio.sleep(0)
    assert ("setAudioMeter", {"source": ""}) in bridge.calls


async def test_threshold_change_applies_to_waiting_moments(tmp_path):
    bridge = AudioBridge({})
    holder = {"settings": make_settings(tmp_path, post_roll=0.05)}
    capture = CaptureManager(bridge, lambda: holder["settings"])
    judge = MomentJudge(capture, lambda: holder["settings"])
    await capture.start("test")
    judge.submit("audio", capture.started_at + 0.1, 1.5)  # 0,9 : sous le seuil de 1,0
    holder["settings"] = Settings(**{**holder["settings"].__dict__, "threshold": 0.8})
    await capture.stop()
    assert judge.status()["decisions"][0]["accepted"] is True
