import json

from peeko_engine.chat_monitor import ChatMonitor
from peeko_engine.config import ChatSettings, Settings
from peeko_engine.kick_chat import parse_chat_event, parse_clip


class FakeCapture:
    def __init__(self):
        self.listeners = []

    def add_listener(self, listener):
        self.listeners.append(listener)


class FakeJudge:
    def __init__(self):
        self.submits: list[tuple[str, float, float, dict]] = []

    def submit(self, reason, at, score, details=None):
        self.submits.append((reason, at, score, details or {}))


def make_monitor(settings: Settings):
    judge = FakeJudge()
    monitor = ChatMonitor(FakeCapture(), judge, http=lambda: None, settings=lambda: settings)
    return monitor, judge


def pusher_message(user: str, text: str) -> str:
    data = json.dumps({"content": text, "sender": {"username": user}})
    return json.dumps({"event": "App\\Events\\ChatMessageEvent", "data": data, "channel": "chatrooms.1.v2"})


def test_parse_chat_event():
    assert parse_chat_event(pusher_message("bach", "hhhh")) == ("bach", "hhhh")
    assert parse_chat_event(json.dumps({"event": "pusher:pong", "data": {}})) is None
    assert parse_chat_event("pas du json") is None


def test_parse_clip_estimates_the_moment():
    clip = parse_clip({"id": 7, "title": "lol", "duration": 30, "created_at": "2026-11-23T20:00:00Z",
                       "creator": {"username": "fan"}})
    assert clip and clip.creator == "fan"
    assert clip.moment_time == clip.created_at - 5 - 15
    assert parse_clip({"id": 1}) is None


async def test_monitor_stays_off_without_channel_or_when_disabled(tmp_path):
    monitor, _ = make_monitor(Settings(clips_dir=str(tmp_path)))
    await monitor.session_started(tmp_path, "test")
    assert monitor.status()["state"] == "no_channel"
    monitor, _ = make_monitor(Settings(clips_dir=str(tmp_path), kick_slug="bach", chat=ChatSettings(enabled=False)))
    await monitor.session_started(tmp_path, "test")
    assert monitor.status()["state"] == "disabled"


async def test_chat_wave_is_submitted_and_recorded(tmp_path):
    monitor, judge = make_monitor(Settings(clips_dir=str(tmp_path), kick_slug="bach"))
    await monitor.session_started(tmp_path, "live")
    monitor._task.cancel()  # pas de réseau : on envoie les messages à la main
    for i, text in enumerate(["salut", "hhhhh", "😂😂", "ههههه"]):
        monitor.on_message(1_800_000_000 + i, f"viewer{i}", text)
    monitor.session_stopped()

    assert [s[0] for s in judge.submits] == ["chat_laugh"]
    reason, at, score, details = judge.submits[0]
    assert at == 1_800_000_001 - 8
    assert details["laughs"] == 3 and score >= 1
    lines = (tmp_path / "chat.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    assert json.loads(lines[1]) == {"t": 1_800_000_001, "user": "viewer1", "text": "hhhhh", "laugh": True}
    status = monitor.status()
    assert status["messages"] == 4 and status["laughs"] == 3


async def test_kick_clip_is_submitted(tmp_path):
    monitor, judge = make_monitor(Settings(clips_dir=str(tmp_path), kick_slug="bach"))
    clip = parse_clip({"id": 9, "title": "énorme", "duration": 20, "created_at": "2026-11-23T20:00:00Z",
                       "creator": {"username": "fan"}})
    monitor._on_clip(clip)
    reason, at, score, details = judge.submits[0]
    assert reason == "kick_clip" and at == clip.moment_time and details["creator"] == "fan"


async def test_custom_laugh_words_and_sensitivity(tmp_path):
    chat = ChatSettings(sensitivity="high", laugh_words=("ya3tik",))
    monitor, judge = make_monitor(Settings(clips_dir=str(tmp_path), kick_slug="bach", chat=chat))
    await monitor.session_started(tmp_path, "live")
    monitor._task.cancel()
    monitor.on_message(1_800_000_000, "a", "ya3tik sa7a")
    monitor.on_message(1_800_000_001, "a", "YA3TIK")
    monitor.session_stopped()
    assert [s[0] for s in judge.submits] == ["chat_laugh"]


def test_chat_settings_validation():
    chat = Settings.from_dict({"chat": {"laugh_words": "Ya3tik, mort de rire ,,ya3tik"}}).chat
    assert chat.laugh_words == ("ya3tik", "mort de rire")
    assert Settings.from_dict({}).chat == ChatSettings()
    import pytest

    from peeko_engine.config import SettingsError

    with pytest.raises(SettingsError):
        Settings.from_dict({"chat": {"sensitivity": "extrême"}})
    with pytest.raises(SettingsError):
        Settings.from_dict({"chat": {"laugh_words": ["x" * 80]}})


async def test_chat_waits_for_twitch_support(tmp_path):
    monitor, _ = make_monitor(Settings(clips_dir=str(tmp_path), kick_slug="bach", platform="twitch"))
    await monitor.session_started(tmp_path, "live")
    assert monitor.status()["state"] == "unsupported"
