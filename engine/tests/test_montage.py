import asyncio
import json
from fractions import Fraction
from pathlib import Path

import pytest

from peeko_engine.config import MontageSettings, Settings, SettingsError
from peeko_engine.editor import MontageManager
from peeko_engine.montage import plan_clips, probe_duration, render_clip


def info(*moments):
    return {"moments": [{"reason": r, "seconds_before_end": s, "time": 1_800_000_000 + i} for i, (r, s) in enumerate(moments)]}


# --- plan de découpe ---


def test_automatic_moment_keeps_before_and_after():
    [clip] = plan_clips(info(("chat_laugh", 60)), duration=180, before=15, after=20, max_length=60)
    assert (clip.start, clip.end) == (105, 140)
    assert clip.reasons == ["chat_laugh"] and clip.moments[0]["position"] == 120


def test_voice_clip_stops_before_the_command():
    [clip] = plan_clips(info(("voice", 30)), duration=180, before=15, after=20, max_length=60)
    assert clip.start == pytest.approx(150 - 25)
    assert clip.end == pytest.approx(150 - 0.3)


def test_hotkey_gets_more_time_before():
    [clip] = plan_clips(info(("hotkey", 30)), duration=180, before=15, after=20, max_length=60)
    assert (clip.start, clip.end) == (125, 153)


def test_close_moments_are_merged_far_ones_split():
    clips = plan_clips(info(("audio", 100), ("chat_peak", 90), ("chat_laugh", 20)), 180, 15, 20, 60)
    assert [(c.start, c.end) for c in clips] == [(65, 110), (145, 180)]
    assert clips[0].reasons == ["audio", "chat_peak"]


def test_merge_respects_max_length():
    clips = plan_clips(info(("audio", 150), ("audio", 110), ("audio", 70)), 180, 15, 20, 45)
    assert all(c.length <= 45 for c in clips)
    assert len(clips) >= 2


def test_moment_at_the_start_takes_more_video_after():
    # ✂ Clip ! une seconde après le début d'un test de 18 s (cas réel du 24/11)
    [clip] = plan_clips(info(("button", 16.7)), duration=18, before=15, after=20, max_length=60)
    assert (clip.start, clip.end) == (0.0, 18.0)
    [clip] = plan_clips(info(("chat_laugh", 170)), duration=180, before=15, after=20, max_length=60)
    assert (clip.start, clip.end) == (0.0, 35.0)  # 35 s gardées malgré le début du fichier


def test_moment_at_the_end_takes_more_video_before():
    [clip] = plan_clips(info(("chat_laugh", 5)), duration=180, before=15, after=20, max_length=60)
    assert (clip.start, clip.end) == (145.0, 180.0)


def test_too_short_file_is_reported():
    skipped = []
    assert plan_clips(info(("voice", 3)), duration=4, before=15, after=20, max_length=60, skipped=skipped) == []
    assert skipped[0]["reason"] == "voice" and skipped[0]["available"] == 4.0


def test_montage_settings_validation():
    assert Settings.from_dict({}).montage == MontageSettings()
    assert Settings.from_dict({"montage": {"after": 30, "overlay_text": "ancien réglage ignoré"}}).montage.after == 30
    with pytest.raises(SettingsError):
        Settings.from_dict({"montage": {"before": 100}})


# --- rendu réel sur une petite vidéo de synthèse ---


def make_video(path: Path, seconds: float, width=180, height=320, fps=30):
    import av
    import numpy as np

    with av.open(str(path), "w") as out:
        video = out.add_stream("libx264", rate=fps)
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        audio = out.add_stream("aac", rate=48000, layout="stereo")
        for i in range(int(seconds * fps)):
            image = np.full((height, width, 3), (i * 3) % 255, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(image, format="rgb24")
            frame.pts = i
            frame.time_base = Fraction(1, fps)
            for packet in video.encode(frame):
                out.mux(packet)
        samples = 1024
        t = 0
        while t < seconds * 48000:
            tone = (0.2 * np.sin(2 * np.pi * 440 * (np.arange(samples) + t) / 48000)).astype(np.float32)
            frame = av.AudioFrame.from_ndarray(np.stack([tone, tone]), format="fltp", layout="stereo")
            frame.sample_rate, frame.pts = 48000, t
            for packet in audio.encode(frame):
                out.mux(packet)
            t += samples
        for stream in (video, audio):
            for packet in stream.encode(None):
                out.mux(packet)


def test_render_cuts_and_overlays(tmp_path):
    import av

    source = tmp_path / "Peeko brut.mp4"
    make_video(source, 12)
    assert probe_duration(source) == pytest.approx(12, abs=0.2)
    target = tmp_path / "montés" / "01.mp4"
    result = render_clip(source, target, 3.0, 9.0, "test", overlay_top=0.45)
    assert target.exists() and not target.with_suffix(".part.mp4").exists()
    assert result["frames"] == pytest.approx(180, abs=2)
    with av.open(str(target)) as clip:
        assert clip.duration / 1e6 == pytest.approx(6.0, abs=0.3)
        assert clip.streams.video[0].width == 180
        assert clip.streams.audio[0].codec_context.name == "aac"
        first = next(clip.decode(video=0))
        array = first.to_ndarray(format="rgb24").astype(int)
        # badge sombre avec logo et « Kick : » en vert vers le milieu ; le haut et le bas restent unis
        band = array[140:175]
        green = (band[..., 1] > 180) & (band[..., 0] < 160) & (band[..., 2] < 120)
        assert green.sum() >= 10
        assert array[:100].std() < 3 and array[-100:].std() < 3


def test_badge_sits_right_under_the_webcam():
    from peeko_engine.montage import badge_label, badge_top, make_overlay

    assert badge_top("gameplay", 0.4) == pytest.approx(0.412)
    assert badge_top("fullscreen", 0.4) == 0.09
    assert badge_label("heyitsbach") == "Kick : heyitsbach"
    overlay = make_overlay("heyitsbach", 1080, 1920, badge_top("gameplay", 0.4))
    assert 768 < overlay.y <= 768 + 26  # juste sous la webcam (40 % de 1920 = 768)
    assert overlay.x % 2 == 0 and overlay.y % 2 == 0
    wide = make_overlay("x" * 200, 540, 960)
    assert wide.y_plane.shape[1] <= 540


# --- montage d'une session ---


class NoSubtitles:
    available = False


NO_SUBTITLES = NoSubtitles()


class FakeCapture:
    def __init__(self, session: Path):
        self.session_dir = session
        self.clips = [{"file": "x"}]
        self.active = False
        self.notices: list[str] = []
        self.listeners = []

    def add_listener(self, listener):
        self.listeners.append(listener)

    def notify(self, message, kind="ok"):
        self.notices.append(message)


async def test_session_is_edited_after_capture(tmp_path):
    source = tmp_path / "Peeko 2026-11-23 21-00-00.mp4"
    make_video(source, 40)
    source.with_suffix(".json").write_text(
        json.dumps(info(("chat_laugh", 15), ("hotkey", 5))), encoding="utf-8"
    )
    settings = Settings(clips_dir=str(tmp_path), kick_slug="", montage=MontageSettings(before=5, after=5))
    capture = FakeCapture(tmp_path)
    renders = []

    def fake_render(video, target, start, end, name, overlay_top=0.09, overlay_platform="kick", captions=None, progress=None, **_):
        renders.append((video.name, round(start, 1), round(end, 1), name))
        assert overlay_top == 0.09  # pas de scène connue : en haut
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"clip")
        if progress:
            progress(1.0)
        return {"encoder": "test", "duration": end - start}

    manager = MontageManager(capture, http=lambda: None, settings=lambda: settings, render=fake_render, transcriber=NO_SUBTITLES)
    manager.session_stopped()
    await manager._task
    assert manager.status()["state"] == "done"
    assert renders == [("Peeko 2026-11-23 21-00-00.mp4", pytest.approx(20.0, abs=0.3), pytest.approx(38.0, abs=0.3), "")]
    index = json.loads((tmp_path / "montés" / "montage.json").read_text(encoding="utf-8"))
    assert index["clips"][0]["reasons"] == ["chat_laugh", "hotkey"]
    assert capture.notices == ["Montage terminé : 1 clip(s) prêts"]


async def test_no_montage_when_disabled_or_empty(tmp_path):
    capture = FakeCapture(tmp_path)
    settings = Settings(clips_dir=str(tmp_path), montage=MontageSettings(auto=False))
    manager = MontageManager(capture, http=lambda: None, settings=lambda: settings, transcriber=NO_SUBTITLES)
    manager.session_stopped()
    assert manager._task is None
    capture.clips = []
    settings = Settings(clips_dir=str(tmp_path))
    manager = MontageManager(capture, http=lambda: None, settings=lambda: settings, transcriber=NO_SUBTITLES)
    manager.session_stopped()
    assert manager._task is None
    await asyncio.sleep(0)


def test_badge_follows_the_platform():
    from peeko_engine.montage import badge_image, badge_label

    assert badge_label("heyitsbach", "twitch") == "Twitch : heyitsbach"
    assert badge_label("heyitsbach") == "Kick : heyitsbach"
    kick = badge_image("heyitsbach", 1080, "kick").convert("RGB")
    twitch = badge_image("heyitsbach", 1080, "twitch").convert("RGB")
    # fond : presque noir pour Kick, violet Twitch (#9146FF) pour Twitch
    kr, kg, kb = kick.getpixel((kick.width // 2, 3))
    tr, tg, tb = twitch.getpixel((twitch.width // 2, 3))
    assert max(kr, kg, kb) < 40
    assert tb > 200 and tr > 110 and tg < 110


def test_platform_settings():
    from peeko_engine.config import Settings, SettingsError

    settings = Settings.from_dict({"platform": "twitch", "twitch_login": "https://www.twitch.tv/HeyitsBach/"})
    assert settings.platform == "twitch" and settings.twitch_login == "HeyitsBach"
    assert Settings.from_dict({}).platform == "kick"
    with pytest.raises(SettingsError):
        Settings.from_dict({"platform": "youtube"})
    with pytest.raises(SettingsError):
        Settings.from_dict({"twitch_login": "nom avec espaces"})


async def test_twitch_name_and_platform_reach_the_render(tmp_path):
    source = tmp_path / "Peeko 2026-11-24 21-00-00.mp4"
    make_video(source, 30)
    source.with_suffix(".json").write_text(json.dumps(info(("chat_laugh", 10))), encoding="utf-8")
    settings = Settings(clips_dir=str(tmp_path), platform="twitch", twitch_login="HeyitsBach")
    seen = {}

    def fake_render(video, target, start, end, name, overlay_top=0.09, overlay_platform="kick", captions=None, progress=None, **_):
        seen.update(name=name, platform=overlay_platform)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"clip")
        return {"duration": end - start}

    manager = MontageManager(FakeCapture(tmp_path), http=lambda: None, settings=lambda: settings, render=fake_render, transcriber=NO_SUBTITLES)
    await manager.run(tmp_path)
    assert seen == {"name": "HeyitsBach", "platform": "twitch"}
    index = json.loads((tmp_path / "montés" / "montage.json").read_text(encoding="utf-8"))
    assert index["clips"][0]["overlay"] == "Twitch : HeyitsBach"



def test_badge_name_comes_from_the_channel_card(tmp_path):
    kick = Settings(clips_dir=str(tmp_path), kick_slug="heyitsbach", twitch_login="CoconutB")
    twitch = Settings(clips_dir=str(tmp_path), kick_slug="heyitsbach", platform="twitch", twitch_login="CoconutB")
    hidden = Settings(clips_dir=str(tmp_path), kick_slug="heyitsbach", montage=MontageSettings(overlay=False))
    names = [
        MontageManager(FakeCapture(tmp_path), http=lambda: None, settings=lambda s=s: s, transcriber=NO_SUBTITLES).overlay_name()
        for s in (kick, twitch, hidden)
    ]
    assert names == ["heyitsbach", "CoconutB", ""]


def test_last_seconds_mode_keeps_only_what_came_before():
    # info(("hotkey", 100)) : moment à 100 s de la fin d'un fichier de 180 s, donc à la position 80 s
    [clip] = plan_clips(info(("hotkey", 100)), duration=180, before=15, after=20, max_length=60, last_seconds=30)
    assert (clip.start, clip.end) == (pytest.approx(50.0), pytest.approx(80.0))
    [clip] = plan_clips(info(("voice", 100)), duration=180, before=15, after=20, max_length=60, last_seconds=30)
    assert clip.end == pytest.approx(79.7)  # coupé juste avant « Peeko clip »
    [clip] = plan_clips(info(("hotkey", 168)), duration=180, before=15, after=20, max_length=60, last_seconds=30)
    assert (clip.start, clip.end) == (0.0, pytest.approx(12.0))  # début de capture : plus court, rien après
    [auto] = plan_clips(info(("chat_laugh", 100)), duration=180, before=15, after=20, max_length=60, last_seconds=30)
    assert (auto.start, auto.end) == (pytest.approx(65.0), pytest.approx(100.0))  # détection auto : inchangée
