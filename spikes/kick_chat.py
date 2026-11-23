"""Sprint 0 — test critique 2 : lire le chat Kick en direct, sans compte.

Usage :
    spikes\\.venv\\Scripts\\python.exe spikes\\kick_chat.py <slug_de_la_chaine> [--duration 60]

Ce que fait le test :
  - récupère les infos de la chaîne (id du chat, live ou non, catégorie) ;
  - se connecte au chat (WebSocket Pusher non officiel, comme le site kick.com) ;
  - affiche les messages, repère les rires (hhhh, ههه, 😂, mdr, KEKW…) ;
  - affiche chaque seconde le débit (messages/s) et le nombre de rires ;
  - vérifie toutes les 30 s les nouveaux clips créés par les viewers.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from collections import deque
from dataclasses import dataclass, field

import httpx
import websockets

# Clé publique utilisée par le site kick.com (relevée le 23/11/2026). Kick la change parfois.
PUSHER_URL = "wss://ws-us2.pusher.com/app/34bf7a0ff419a2a775b9?protocol=7&client=js&version=8.4.0&flash=false"
CHANNEL_API = "https://kick.com/api/v2/channels/{slug}"
CLIPS_API = "https://kick.com/api/v2/channels/{slug}/clips?sort=date&time=day"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Peeko/0.1", "Accept": "application/json"}

# Emotes Kick dans le texte : [emote:123456:KEKW]
EMOTE_RE = re.compile(r"\[emote:\d+:([^\]]+)\]")
LAUGH_RE = re.compile(
    r"(h{3,}|(?:ha){2,}|(?:he){2,}|ه{3,}|x+d+\b|\bmdr+\b|\bptdr+\b|\blo+l+\b|\blmao+\b|"
    r"kekw|omegalul|\blul\b|😂|🤣|💀|😭)",
    re.IGNORECASE,
)


@dataclass
class Stats:
    total: int = 0
    laughs: int = 0
    window: deque = field(default_factory=deque)  # (timestamp, est_un_rire)

    def add(self, is_laugh: bool) -> None:
        now = time.monotonic()
        self.total += 1
        self.laughs += is_laugh
        self.window.append((now, is_laugh))

    def last_seconds(self, seconds: float) -> tuple[int, int]:
        cutoff = time.monotonic() - seconds
        while self.window and self.window[0][0] < cutoff:
            self.window.popleft()
        return len(self.window), sum(1 for _, laugh in self.window if laugh)


def is_laugh(text: str) -> bool:
    plain = EMOTE_RE.sub(lambda m: f" {m.group(1)} ", text)
    return bool(LAUGH_RE.search(plain))


async def fetch_channel(client: httpx.AsyncClient, slug: str) -> dict:
    resp = await client.get(CHANNEL_API.format(slug=slug))
    resp.raise_for_status()
    return resp.json()


async def watch_clips(client: httpx.AsyncClient, slug: str, stop: asyncio.Event) -> None:
    seen: set = set()
    first = True
    while not stop.is_set():
        try:
            resp = await client.get(CLIPS_API.format(slug=slug))
            resp.raise_for_status()
            clips = resp.json().get("clips", [])
            for clip in clips:
                if clip["id"] in seen:
                    continue
                seen.add(clip["id"])
                if not first:
                    print(f"\n🎬 NOUVEAU CLIP : « {clip.get('title')} » par {clip.get('creator', {}).get('username')}"
                          f" — {clip.get('duration')} s, créé à {clip.get('created_at')}\n")
            if first:
                print(f"[clips] {len(clips)} clips déjà existants aujourd'hui (ignorés), surveillance active")
                first = False
        except httpx.HTTPError as exc:
            print(f"[clips] erreur : {exc}")
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
        except asyncio.TimeoutError:
            pass


async def read_chat(chatroom_id: int, channel_id: int, stats: Stats, stop: asyncio.Event) -> None:
    async with websockets.connect(PUSHER_URL) as ws:
        for name in (f"chatrooms.{chatroom_id}.v2", f"channel.{channel_id}"):
            await ws.send(json.dumps({"event": "pusher:subscribe", "data": {"auth": "", "channel": name}}))
        while not stop.is_set():
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=1)
            except asyncio.TimeoutError:
                continue
            msg = json.loads(raw)
            event = msg.get("event", "")
            if event == "pusher_internal:subscription_succeeded":
                print(f"[chat] abonné à {msg.get('channel')}")
            elif event == "pusher:ping":
                await ws.send(json.dumps({"event": "pusher:pong", "data": {}}))
            elif event.endswith("ChatMessageEvent"):
                data = json.loads(msg["data"])
                text = data.get("content", "")
                laugh = is_laugh(text)
                stats.add(laugh)
                user = data.get("sender", {}).get("username", "?")
                print(f"{'😂' if laugh else '  '} {user}: {text}")
            elif event in ("App\\Events\\StreamerIsLive", "App\\Events\\StopStreamBroadcast"):
                print(f"\n📡 ÉVÉNEMENT LIVE : {event}\n")


async def report(stats: Stats, stop: asyncio.Event) -> None:
    while not stop.is_set():
        await asyncio.sleep(10)
        msgs, laughs = stats.last_seconds(10)
        print(f"--- 10 dernières s : {msgs / 10:.1f} msg/s, {laughs} rires | total {stats.total} msgs, {stats.laughs} rires")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("slug", help="nom de la chaîne dans l'URL kick.com/<slug>")
    parser.add_argument("--duration", type=int, default=60, help="durée du test en secondes")
    args = parser.parse_args()

    async with httpx.AsyncClient(headers=HEADERS, timeout=15) as client:
        channel = await fetch_channel(client, args.slug)
        live = channel.get("livestream")
        print(f"Chaîne : {channel['user']['username']} — chatroom {channel['chatroom']['id']}, channel {channel['id']}")
        if live:
            cats = ", ".join(c["name"] for c in live.get("categories", []))
            print(f"EN DIRECT depuis {live.get('start_time')} — catégorie : {cats} — « {live.get('session_title')} »")
        else:
            print("Hors ligne (le chat peut quand même être calme ou vide).")

        stats = Stats()
        stop = asyncio.Event()
        tasks = [
            asyncio.create_task(read_chat(channel["chatroom"]["id"], channel["id"], stats, stop)),
            asyncio.create_task(watch_clips(client, args.slug, stop)),
            asyncio.create_task(report(stats, stop)),
        ]
        await asyncio.sleep(args.duration)
        stop.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        print(f"\nBilan : {stats.total} messages en {args.duration} s, dont {stats.laughs} rires détectés.")


if __name__ == "__main__":
    asyncio.run(main())
