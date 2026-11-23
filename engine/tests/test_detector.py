import pytest

from peeko_engine.detector import SENSITIVITY, ChatDetector, laugh_matcher

NORMAL = SENSITIVITY["normal"]


@pytest.mark.parametrize(
    "text",
    ["hhhhhh", "HHHH wallah", "ههههههه", "hahaha", "ptdrrr", "mdr", "lool", "😂😂", "🤣", "xD",
     "[emote:37226:KEKW]", "OMEGALUL", "ahahah", "هاهاها", "💀"],
)
def test_laughs_are_recognised(text):
    assert laugh_matcher()(text)


@pytest.mark.parametrize("text", ["salut", "bravo khoya", "hh", "chnowa hedha", "the help", "ok", "OHHH", "wallahhhh"])
def test_normal_messages_are_not_laughs(text):
    assert not laugh_matcher()(text)


def test_extra_laugh_words():
    is_laugh = laugh_matcher(["mort de rire", "ya3tik"])
    assert is_laugh("YA3TIK SA7A")
    assert not laugh_matcher()("ya3tik sa7a")


def feed(detector, messages):
    detections = []
    for t, user, text in messages:
        _, detection = detector.add(t, user, text)
        if detection:
            detections.append(detection)
    return detections


def calm_chat(start, seconds, every=10):
    return [(start + i, f"viewer{i % 4}", "salut") for i in range(0, seconds, every)]


def test_laugh_wave_is_detected_before_the_reaction():
    detector = ChatDetector(NORMAL)
    calm = calm_chat(1000, 120)
    wave = [(1121, "a", "hhhhh"), (1122, "b", "😂😂"), (1123, "c", "ههههه")]
    detections = feed(detector, calm + wave)
    assert len(detections) == 1
    detection = detections[0]
    assert detection.reason == "chat_laugh"
    assert detection.time == pytest.approx(1121 - NORMAL.chat_delay)
    assert detection.details["laughs"] == 3 and detection.details["users"] >= 3


def test_one_viewer_spamming_is_not_enough():
    detector = ChatDetector(NORMAL)
    detections = feed(detector, [(1000 + i, "spammeur", "hhhhhh") for i in range(6)])
    assert not detections


def test_message_peak_against_usual_rate():
    detector = ChatDetector(NORMAL)
    calm = calm_chat(1000, 120)  # 1 message toutes les 10 s
    burst = [(1121 + i * 0.5, f"u{i}", "OHHH quoi") for i in range(8)]
    detections = feed(detector, calm + burst)
    assert [d.reason for d in detections] == ["chat_peak"]


def test_busy_chat_needs_a_bigger_peak():
    detector = ChatDetector(NORMAL)
    busy = [(1000 + i * 0.5, f"u{i % 20}", "gg") for i in range(240)]  # 2 msg/s pendant 2 min
    detections = feed(detector, busy + [(1120 + i * 0.5, f"v{i}", "gg") for i in range(8)])
    assert not detections


def test_cooldown_counts_one_wave_once():
    detector = ChatDetector(NORMAL)
    wave = [(1000 + i, f"u{i}", "hhhhh") for i in range(10)]
    assert len(feed(detector, wave)) == 1
    later = [(1000 + NORMAL.cooldown + 5 + i, f"w{i}", "😂") for i in range(4)]
    assert len(feed(detector, later)) == 1


def test_sensitivity_changes_thresholds():
    two_laughs = [(1000, "a", "hhhh"), (1001, "b", "hhhh")]
    assert not feed(ChatDetector(SENSITIVITY["normal"]), two_laughs)
    assert feed(ChatDetector(SENSITIVITY["high"]), two_laughs)
    assert not feed(ChatDetector(SENSITIVITY["low"]), two_laughs)


def test_samples_show_emote_names():
    detector = ChatDetector(NORMAL)
    detections = feed(detector, [(1000 + i, f"u{i}", "[emote:37226:KEKW] [emote:1:KEKW]") for i in range(3)])
    assert detections[0].details["sample"][0] == "KEKW KEKW"
