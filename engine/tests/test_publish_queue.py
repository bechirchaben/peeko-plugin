import json
from datetime import datetime, timedelta

import pytest

from peeko_engine.publish.queue import PublishError, PublishQueue, next_slot, read_details
from peeko_engine.publish.vault import Vault


def validated(folder, name="2026-11-24 21h00 live - 01.mp4"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"video")
    (folder / name).with_suffix(".json").write_text(json.dumps({
        "file": name, "titles": {"en": "Clutch!"}, "descriptions": {"en": "watch"}, "hashtags": ["#fps"],
    }), encoding="utf-8")
    return name


class FakeConnector:
    def __init__(self, name, fail=None, connected=True):
        self.name = name
        self.fail = fail
        self._connected = connected
        self.calls = []

    def connected(self):
        return self._connected

    async def publish(self, video, details, options, progress):
        self.calls.append((video.name, details["titles"]["en"], options))
        progress("upload", 0.5)
        if self.fail:
            raise self.fail
        return {"id": "123", "url": f"https://{self.name}.example/123"}


def test_vault_is_encrypted(tmp_path):
    vault = Vault(tmp_path / "accounts.bin")
    vault.put("youtube", {"refresh_token": "secret-token", "name": "Chaîne"})
    assert b"secret-token" not in (tmp_path / "accounts.bin").read_bytes()
    assert Vault(tmp_path / "accounts.bin").get("youtube")["name"] == "Chaîne"
    vault.remove("youtube")
    assert vault.load() == {}


def test_next_slot_skips_taken_slots():
    after = datetime(2026, 11, 25, 17, 0).astimezone()
    first = next_slot(["18:00", "12:00"], [], after)
    assert (first.hour, first.day) == (18, 25)
    second = next_slot(["18:00", "12:00"], [first], after)
    assert (second.hour, second.day) == (12, 26)


async def test_publishes_due_jobs_and_records_links(tmp_path):
    name = validated(tmp_path)
    youtube, tiktok = FakeConnector("youtube"), FakeConnector("tiktok")
    queue = PublishQueue(lambda: tmp_path, {"youtube": youtube, "tiktok": tiktok})
    past = datetime.now().astimezone() - timedelta(minutes=1)
    queue.schedule(name, {"youtube": {"privacy": "public"}, "tiktok": {"privacy_level": "PUBLIC_TO_EVERYONE"}}, past)
    for file, platform in queue.due():
        await queue.run_one(file, platform)
    published = read_details(tmp_path / name.replace(".mp4", ".json"))["published"]
    assert published["youtube"]["state"] == "published" and published["youtube"]["url"].endswith("/123")
    assert published["tiktok"]["state"] == "published"
    assert youtube.calls[0] == (name, "Clutch!", {"privacy": "public"})
    assert queue.due() == []
    queue.schedule(name, {"youtube": {}}, None)  # déjà publié : pas de doublon
    assert read_details(tmp_path / name.replace(".mp4", ".json"))["published"]["youtube"]["state"] == "published"


async def test_errors_are_retried_then_given_up(tmp_path):
    name = validated(tmp_path)
    queue = PublishQueue(lambda: tmp_path, {"youtube": FakeConnector("youtube", fail=PublishError("réseau"))})
    queue.schedule(name, {"youtube": {}}, None)
    await queue.run_one(name, "youtube")
    job = read_details(tmp_path / name.replace(".mp4", ".json"))["published"]["youtube"]
    assert job["state"] == "error" and job["retry_at"] and job["attempts"] == 1
    later = datetime.now().astimezone() + timedelta(hours=2)
    assert queue.due(later) == [(name, "youtube")]
    queue.connectors["youtube"].fail = PublishError("refusé", retry=False)
    await queue.run_one(name, "youtube")
    job = read_details(tmp_path / name.replace(".mp4", ".json"))["published"]["youtube"]
    assert job["retry_at"] is None and queue.due(later) == []  # erreur définitive : relance manuelle


async def test_disconnected_account_is_an_error(tmp_path):
    name = validated(tmp_path)
    queue = PublishQueue(lambda: tmp_path, {"instagram": FakeConnector("instagram", connected=False)})
    queue.schedule(name, {"instagram": {}}, None)
    await queue.run_one(name, "instagram")
    job = read_details(tmp_path / name.replace(".mp4", ".json"))["published"]["instagram"]
    assert job["state"] == "error" and "connecté" in job["error"]


def test_cancel_and_interrupted_upload_recovery(tmp_path):
    name = validated(tmp_path)
    queue = PublishQueue(lambda: tmp_path, {})
    queue.schedule(name, {"youtube": {}, "tiktok": {}}, datetime.now().astimezone() + timedelta(days=1))
    queue.cancel(name, "tiktok")
    path = tmp_path / name.replace(".mp4", ".json")
    details = read_details(path)
    assert details["published"]["tiktok"]["state"] == "canceled"
    details["published"]["youtube"]["state"] = "uploading"  # OBS fermé pendant l'envoi
    path.write_text(json.dumps(details), encoding="utf-8")
    queue.recover()
    assert read_details(path)["published"]["youtube"]["state"] == "scheduled"
    with pytest.raises(PublishError):
        queue.schedule("../x.mp4", {"youtube": {}}, None)
