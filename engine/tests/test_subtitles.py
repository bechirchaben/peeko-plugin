import json
import os
from pathlib import Path

import numpy as np
import pytest

from peeko_engine.config import Settings, SettingsError, SubtitleSettings
from peeko_engine.editor import MontageManager
from peeko_engine.subtitles import (
    Caption,
    CaptionTrack,
    Transcript,
    Word,
    caption_image,
    choose_task,
    extract_audio,
    group_captions,
    model_for,
    to_srt,
)
from tests.test_montage import FakeCapture, info, make_video


def words(*items):
    return [Word(start, end, text) for start, end, text in items]


def test_language_choice():
    assert choose_task("ar", "auto") == "translate"  # derja / arabe → anglais
    assert choose_task("fr", "auto") == "transcribe"
    assert choose_task("en", "auto") == "transcribe"
    assert choose_task("fr", "english") == "translate"
    assert choose_task("en", "english") == "transcribe"
    assert model_for("fast") == "small" and model_for("best") == "large-v3"
    assert model_for("auto") in ("medium", "large-v3")


def test_captions_are_short_groups():
    captions = group_captions(words(
        (0.0, 0.3, "oh"), (0.3, 0.6, "he's"), (0.6, 0.9, "coming"), (0.9, 1.2, "now"),
        (3.0, 3.4, "we'll"), (3.4, 3.8, "catch"), (3.8, 4.2, "him!"), (4.2, 4.6, "go"),
    ))
    assert [[w.text for w in c.words] for c in captions] == [
        ["oh", "he's", "coming"], ["now"], ["we'll", "catch", "him!"], ["go"],
    ]
    assert captions[0].end == captions[1].start  # pas de clignotement entre deux groupes collés
    assert captions[1].end >= captions[1].start + 0.35


def test_long_words_respect_the_character_limit():
    captions = group_captions(words((0, 0.5, "incroyablement"), (0.5, 1.0, "impressionnant")))
    assert len(captions) == 2


def test_srt_export():
    srt = to_srt([Caption(1.0, 2.5, words((1.0, 1.5, "he's"), (1.5, 2.5, "dead")))])
    assert srt == "1\n00:00:01,000 --> 00:00:02,500\nhe's dead\n"


def test_caption_image_highlights_the_spoken_word():
    caption = Caption(0, 1, words((0, 0.5, "he's"), (0.5, 1, "dead")))
    image = np.asarray(caption_image(caption, 1, 1080, (83, 252, 24)).convert("RGB")).astype(int)
    green = (image[..., 1] > 200) & (image[..., 0] < 120)
    white = (image.min(axis=2) > 230)
    assert green.sum() > 500 and white.sum() > 500  # « DEAD » en vert, « HE'S » en blanc
    assert image.shape[1] <= 1080


def test_track_picks_caption_and_word():
    track = CaptionTrack(
        [Caption(1.0, 2.0, words((1.0, 1.4, "a"), (1.4, 2.0, "b")))], 540, 960, (255, 0, 0),
        lambda image: image.size,
    )
    assert track.at(0.5) is None
    first = track.at(1.1)
    second = track.at(1.5)
    assert first is not None and second is not None and len(track._cache) == 2
    assert track.at(2.5) is None


def test_extract_audio_window(tmp_path):
    video = tmp_path / "v.mp4"
    make_video(video, 6)
    audio = extract_audio(video, 1.0, 4.0)
    assert audio.dtype == np.float32
    assert len(audio) == pytest.approx(3 * 16000, abs=400)
    assert 0.05 < np.abs(audio).max() < 0.5  # le « la » 440 Hz à 0,2


def test_render_with_captions(tmp_path):
    import av

    from peeko_engine.montage import render_clip

    source = tmp_path / "brut.mp4"
    make_video(source, 6, width=360, height=640)
    target = tmp_path / "out.mp4"
    captions = [Caption(0.0, 2.0, words((0.0, 1.0, "he's"), (1.0, 2.0, "dead")))]
    render_clip(source, target, 1.0, 4.0, "", captions=captions, captions_position="middle")
    with av.open(str(target)) as clip:
        frame = next(clip.decode(video=0)).to_ndarray(format="rgb24").astype(int)
    band = frame[int(640 * 0.6):int(640 * 0.72)]
    assert (band.min(axis=2) > 220).sum() > 100  # texte blanc vers 66 % de la hauteur
    assert frame[:100].std() < 3


def test_captions_sit_right_under_the_badge():
    from peeko_engine.montage import caption_placer, make_overlay

    badge = make_overlay("heyitsbach", 1080, 1920, top=0.412)
    place = caption_placer("under_camera", badge, 0.412, 1080, 1920)
    caption = place(caption_image(Caption(0, 1, words((0, 1, "dead"))), 0, 1080, (83, 252, 24)))
    badge_bottom = badge.y + badge.y_plane.shape[0]
    assert badge_bottom < caption.y <= badge_bottom + 20  # juste sous le badge, pas au milieu du jeu
    bottom = caption_placer("bottom", badge, 0.412, 1080, 1920)(caption_image(Caption(0, 1, words((0, 1, "x"))), 0, 1080, (0, 0, 0)))
    assert bottom.y > 1920 * 0.7


def test_arabic_is_shaped_right_to_left():
    from peeko_engine.subtitles import display_word, is_rtl

    assert is_rtl("مانديش") and not is_rtl("dead")
    shown, rtl = display_word("لحبك")
    assert rtl and shown != "لحبك"  # lettres liées (formes de présentation) et ordre visuel inversé
    assert display_word("dead") == ("DEAD", False)
    caption = Caption(0, 1, words((0, 0.5, "مانديش"), (0.5, 1, "كرتاب")))
    image = np.asarray(caption_image(caption, 0, 1080, (83, 252, 24)).convert("RGB")).astype(int)
    green = (image[..., 1] > 200) & (image[..., 0] < 120)
    columns = np.where(green.any(axis=0))[0]
    assert columns.mean() > image.shape[1] / 2  # le 1er mot (surligné) est à droite, comme en arabe


class FakeTranscriber:
    available = True

    def __init__(self):
        self.calls = []

    def transcribe(self, audio, mode="auto", quality="auto"):
        self.calls.append((len(audio), mode, quality))
        return Transcript("ar", "translate", "medium", words((0.5, 1.0, "he's"), (1.0, 1.6, "dead")))


async def test_montage_adds_subtitles_and_srt(tmp_path):
    source = tmp_path / "Peeko 2026-11-24 21-00-00.mp4"
    make_video(source, 30)
    source.with_suffix(".json").write_text(json.dumps(info(("chat_laugh", 10))), encoding="utf-8")
    settings = Settings(clips_dir=str(tmp_path), subtitles=SubtitleSettings(mode="english", quality="fast"))
    seen = {}

    def fake_render(video, target, start, end, name, overlay_top=0.09, overlay_platform="kick", captions=None,
                    progress=None, **_):
        seen["captions"] = captions
        target.write_bytes(b"clip")
        return {"duration": end - start}

    transcriber = FakeTranscriber()
    manager = MontageManager(FakeCapture(tmp_path), http=lambda: None, settings=lambda: settings,
                             render=fake_render, transcriber=transcriber)
    await manager.run(tmp_path)
    assert transcriber.calls[0][1:] == ("english", "fast")
    assert transcriber.calls[0][0] == pytest.approx(30 * 16000, rel=0.05)  # son du clip entier (fichier de 30 s)
    assert [w.text for w in seen["captions"][0].words] == ["he's", "dead"]
    out = tmp_path / "montés"
    srt = next(out.glob("*.srt")).read_text(encoding="utf-8")
    assert "he's dead" in srt
    clip = json.loads((out / "montage.json").read_text(encoding="utf-8"))["clips"][0]
    assert clip["subtitles"]["text"] == "he's dead" and clip["subtitles"]["language"] == "ar"


def test_subtitle_settings():
    assert Settings.from_dict({}).subtitles == SubtitleSettings()
    assert Settings.from_dict({"subtitles": {"enabled": False}}).subtitles.enabled is False
    with pytest.raises(SettingsError):
        Settings.from_dict({"subtitles": {"mode": "klingon"}})
    # « Langue parlée » a été retiré : un ancien réglage repasse en traduction automatique
    assert Settings.from_dict({"subtitles": {"mode": "original"}}).subtitles.mode == "auto"
    with pytest.raises(SettingsError):
        Settings.from_dict({"subtitles": {"quality": "ultra"}})


SAMPLE = os.environ.get("PEEKO_TEST_WHISPER_SAMPLE")  # fichier audio/vidéo réel (long : désactivé par défaut)


@pytest.mark.skipif(not SAMPLE or not Path(SAMPLE).exists(), reason="pas d'échantillon Whisper")
def test_real_whisper_on_derja_sample():
    from peeko_engine.subtitles import Transcriber

    audio = extract_audio(Path(SAMPLE), 0.0, 20.0)
    transcript = Transcriber().transcribe(audio, "auto", "fast")
    assert transcript.task == "translate" and transcript.words
