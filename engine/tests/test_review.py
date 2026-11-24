import asyncio
import json
import os

import pytest

from peeko_engine.config import Settings, SettingsError, TitleSettings
from peeko_engine.editor import MontageManager
from peeko_engine.review import ClipReview, ReviewError, keep_user_fields, read_index, write_index
from peeko_engine.titles import ClipText, build_messages, chat_prompt, parse_answer
from tests.test_montage import FakeCapture, info, make_video


def make_session(root, name="2026-11-24 21h00 live", files=("01 - 21h00 - rires du chat.mp4",)):
    folder = root / name / "montés"
    folder.mkdir(parents=True)
    clips = []
    for file in files:
        (folder / file).write_bytes(b"video")
        (folder / file).with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,000\ndead\n", encoding="utf-8")
        clips.append({"file": file, "duration": 25.0, "reasons": ["chat_laugh"],
                      "subtitles": {"text": "he's dead, we got him", "language": "ar", "task": "translate"}})
    write_index(folder, clips)
    return folder


class FakeWriter:
    available = True
    state = "idle"

    def __init__(self, fail=False):
        self.calls = []
        self.unloaded = 0
        self.fail = fail

    def write(self, transcript, reasons, channel, platform, languages):
        self.calls.append((transcript, reasons, channel, platform, languages))
        if self.fail:
            raise ValueError("réponse de l'IA illisible")
        return ClipText({lang: f"title {lang}" for lang in languages}, {"en": "watch this"}, ["#gaming", "#clutch"])

    def unload(self):
        self.unloaded += 1


def review_for(tmp_path, writer=None, **settings):
    capture = FakeCapture(tmp_path)
    capture.active = False
    config = Settings(clips_dir=str(tmp_path), kick_slug="heyitsbach", **settings)
    return ClipReview(capture, lambda: config, writer or FakeWriter())


# --- réponses de l'IA ---


def test_parse_answer_cleans_texts_and_hashtags():
    answer = 'Voilà : {"title": {"en": "He is DEAD 💀", "fr": "  Il est mort  "}, "description": {"en": "Watch."},'
    answer += ' "hashtags": ["#Gaming", "fun moment", "#gaming", "#لعب"]} merci'
    text = parse_answer(answer, ("en", "fr"))
    assert text.titles == {"en": "He is DEAD 💀", "fr": "Il est mort"}
    assert text.descriptions == {"en": "Watch."}
    assert text.hashtags == ["#gaming", "#funmoment", "#لعب"]


def test_parse_answer_rejects_broken_json():
    with pytest.raises(ValueError):
        parse_answer("je ne sais pas", ("en",))
    with pytest.raises(ValueError):
        parse_answer('{"title": {"fr": "x"}}', ("en", "fr"))  # titre principal manquant


def test_prompt_describes_the_clip_not_the_button():
    prompt = chat_prompt(build_messages("he's dead", ["button", "chat_laugh"], "heyitsbach", "kick", ("en", "ar")))
    assert prompt.startswith("<|im_start|>system") and prompt.endswith("<|im_start|>assistant\n")
    assert "he's dead" in prompt and "Arabic" in prompt and "#heyitsbach" in prompt
    assert "button" not in prompt.split("Mood:")[1].split("\n")[0]  # le bouton ne dit rien du contenu


def test_title_settings():
    assert Settings.from_dict({}).titles == TitleSettings()
    assert Settings.from_dict({"titles": {"languages": ["fr", "en", "fr"]}}).titles.languages == ("fr", "en")
    with pytest.raises(SettingsError):
        Settings.from_dict({"titles": {"languages": []}})
    with pytest.raises(SettingsError):
        Settings.from_dict({"titles": {"languages": ["de"]}})


# --- liste de validation ---


def test_sessions_and_update(tmp_path):
    make_session(tmp_path, "2026-11-23 20h00 live")
    make_session(tmp_path, "2026-11-24 21h00 live", files=("a.mp4", "b.mp4"))
    review = review_for(tmp_path)
    sessions = review.sessions()
    assert [s["name"] for s in sessions] == ["2026-11-24 21h00 live", "2026-11-23 20h00 live"]
    assert sessions[0]["clips"] == 2
    clip = review.update("2026-11-24 21h00 live", "a.mp4", {
        "titles": {"en": " Clutch! ", "ar": "لقطة"}, "hashtags": "#Gaming, fps #gaming",
    })
    assert clip["titles"] == {"en": "Clutch!", "ar": "لقطة"}
    assert clip["hashtags"] == ["#gaming", "#fps"]
    assert review.video("2026-11-24 21h00 live", "a.mp4").name == "a.mp4"


def test_review_refuses_paths_outside_the_clips_folder(tmp_path):
    make_session(tmp_path)
    review = review_for(tmp_path)
    for session in ("..", "../x", "C:\\Windows", ""):
        with pytest.raises(ReviewError):
            review.clips(session)
    with pytest.raises(ReviewError):
        review.video("2026-11-24 21h00 live", "..\\..\\secret.mp4")
    with pytest.raises(ReviewError):
        review.update("2026-11-24 21h00 live", "01 - 21h00 - rires du chat.mp4", {"titles": {"de": "x"}})


def test_montage_keeps_texts_and_forgets_sorted_clips(tmp_path):
    folder = make_session(tmp_path)
    clips = read_index(folder)
    clips[0].update(titles={"en": "mine"})
    write_index(folder, clips, removed=["sorted.mp4"])
    fresh = [{"file": clips[0]["file"], "duration": 30.0}, {"file": "new.mp4"}, {"file": "sorted.mp4"}]
    merged = keep_user_fields(folder, fresh)
    assert [c["file"] for c in merged] == [clips[0]["file"], "new.mp4"]  # un clip trié ne revient pas
    assert merged[0]["titles"] == {"en": "mine"} and merged[0]["duration"] == 30.0


def test_keep_moves_the_clip_to_validated(tmp_path):
    make_session(tmp_path, files=("a.mp4", "b.mp4"))
    review = review_for(tmp_path)
    session = "2026-11-24 21h00 live"
    review.update(session, "a.mp4", {"titles": {"en": "Clutch!"}, "hashtags": ["#fps"]})
    target = review.keep(session, review.take(session, "a.mp4"))
    review.forget(session, "a.mp4")
    assert target == tmp_path / "Validés" / f"{session} - a.mp4"
    assert target.read_bytes() == b"video" and target.with_suffix(".srt").is_file()
    assert not (tmp_path / session / "montés" / "a.mp4").exists()
    details = json.loads(target.with_suffix(".json").read_text(encoding="utf-8"))
    assert details["titles"] == {"en": "Clutch!"} and details["hashtags"] == ["#fps"]
    assert details["session"] == session and details["subtitles"]["text"] == "he's dead, we got him"
    assert [c["file"] for c in review.clips(session)] == ["b.mp4"]
    with pytest.raises(ReviewError):
        review.take(session, "a.mp4")  # déjà trié
    # même nom de clip dans un autre live le même jour : pas d'écrasement
    folder = tmp_path / session / "montés"
    (folder / "a.mp4").write_bytes(b"again")
    write_index(folder, [{"file": "a.mp4"}, *read_index(folder)])
    second = review.keep(session, review.take(session, "a.mp4"))
    assert second.name == f"{session} - a (2).mp4" and target.read_bytes() == b"video"


def test_discard_deletes_the_clip(tmp_path):
    make_session(tmp_path, files=("a.mp4", "b.mp4"))
    review = review_for(tmp_path)
    session = "2026-11-24 21h00 live"
    review.discard(session, review.take(session, "a.mp4"))
    review.forget(session, "a.mp4")
    folder = tmp_path / session / "montés"
    assert not (folder / "a.mp4").exists() and not (folder / "a.srt").exists()
    assert (folder / "b.mp4").exists()
    assert [c["file"] for c in review.clips(session)] == ["b.mp4"]
    review.discard(session, review.take(session, "b.mp4"))
    review.forget(session, "b.mp4")
    assert review.sessions() == []  # session entièrement triée : elle sort de la liste


def test_sorting_waits_for_a_file_still_open(tmp_path, monkeypatch):
    make_session(tmp_path)
    review = review_for(tmp_path)
    session = "2026-11-24 21h00 live"
    clip = review.take(session, "01 - 21h00 - rires du chat.mp4")
    real_replace, calls = os.replace, []

    def busy_then_free(src, dst):
        calls.append(src)
        if len(calls) < 3:
            raise PermissionError("fichier ouvert")
        real_replace(src, dst)

    monkeypatch.setattr("peeko_engine.review.os.replace", busy_then_free)
    monkeypatch.setattr("peeko_engine.review.time.sleep", lambda _: None)
    assert review.keep(session, clip).is_file() and len(calls) >= 3


def test_cannot_sort_a_clip_while_the_ai_writes_it(tmp_path):
    make_session(tmp_path)
    review = review_for(tmp_path)
    review.current = {"session": "2026-11-24 21h00 live", "file": "01 - 21h00 - rires du chat.mp4"}
    with pytest.raises(ReviewError):
        review.take("2026-11-24 21h00 live", "01 - 21h00 - rires du chat.mp4")


async def test_writer_queue_fills_texts_then_frees_memory(tmp_path):
    make_session(tmp_path, files=("a.mp4", "b.mp4"))
    writer = FakeWriter()
    review = review_for(tmp_path, writer)
    assert review.enqueue("2026-11-24 21h00 live") == 2
    assert review.enqueue("2026-11-24 21h00 live") == 0  # déjà en file
    await review._task
    clips = review.clips("2026-11-24 21h00 live")
    assert [c["titles"]["en"] for c in clips] == ["title en", "title en"]
    assert clips[0]["texts"]["state"] == "done" and clips[0]["hashtags"] == ["#gaming", "#clutch"]
    assert writer.calls[0][:3] == ("he's dead, we got him", ["chat_laugh"], "heyitsbach")
    assert writer.calls[0][4] == ("en", "fr", "es", "ar")
    assert writer.unloaded == 1
    assert review.enqueue("2026-11-24 21h00 live") == 0  # textes déjà là
    assert review.enqueue("2026-11-24 21h00 live", ["a.mp4"], force=True) == 1  # « Réécrire »
    await review._task


async def test_writer_errors_are_shown_on_the_clip(tmp_path):
    make_session(tmp_path)
    review = review_for(tmp_path, FakeWriter(fail=True))
    review.enqueue("2026-11-24 21h00 live")
    await review._task
    clip = review.clips("2026-11-24 21h00 live")[0]
    assert clip["texts"]["state"] == "error" and "illisible" in clip["texts"]["error"]
    assert review.status()["error"]


async def test_writer_waits_for_the_end_of_the_live(tmp_path, monkeypatch):
    make_session(tmp_path)
    review = review_for(tmp_path)
    review._capture.active = True
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        review._capture.active = False

    monkeypatch.setattr("peeko_engine.review.asyncio.sleep", fake_sleep)
    review.enqueue("2026-11-24 21h00 live")
    assert review.status()["state"] == "waiting"
    await review._task
    assert sleeps and review.clips("2026-11-24 21h00 live")[0]["texts"]["state"] == "done"


async def test_montage_triggers_the_writer(tmp_path):
    source = tmp_path / "2026-11-24 21h00 live" / "Peeko 2026-11-24 21-00-00.mp4"
    source.parent.mkdir()
    make_video(source, 30)
    source.with_suffix(".json").write_text(json.dumps(info(("chat_laugh", 10))), encoding="utf-8")
    settings = Settings(clips_dir=str(tmp_path))
    settings = Settings.from_dict({**settings.to_dict(), "subtitles": {"enabled": False}})
    writer = FakeWriter()
    capture = FakeCapture(tmp_path)
    review = ClipReview(capture, lambda: settings, writer)

    def fake_render(video, target, start, end, name, **_):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"clip")
        return {"duration": end - start}

    manager = MontageManager(capture, http=lambda: None, settings=lambda: settings, render=fake_render,
                             on_done=review.montage_done)
    await manager.run(source.parent)
    await asyncio.wait_for(review._task, 5)
    clip = review.clips("2026-11-24 21h00 live")[0]
    assert clip["titles"]["en"] == "title en"
