"""Sprint 0 — récupère l'audio de clips / VOD Kick pour le test Whisper.

Usage :
    python spikes/fetch_kick_audio.py clips <slug>                 # tous les clips de la chaîne
    python spikes/fetch_kick_audio.py vods <slug>                  # liste les VOD
    python spikes/fetch_kick_audio.py vod <url_m3u8> <debut_s> <duree_s> <nom>   # extrait d'une VOD

Seule la piste audio est gardée (copie sans réencodage) dans spikes/samples/<nom>.m4a.
"""

from __future__ import annotations

import sys
from pathlib import Path

import av
import httpx

SAMPLES = Path(__file__).resolve().parent / "samples"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Peeko/0.1", "Accept": "application/json"}


def extract_audio(url: str, out: Path, start: float = 0.0, duration: float | None = None) -> None:
    with av.open(url, options={"user_agent": HEADERS["User-Agent"]}) as src:
        audio_in = src.streams.audio[0]
        if start:
            src.seek(int(start / audio_in.time_base), stream=audio_in)
        with av.open(str(out), "w", format="mp4") as dst:
            audio_out = dst.add_stream_from_template(audio_in)
            first_pts = None
            for packet in src.demux(audio_in):
                if packet.dts is None:
                    continue
                t = float(packet.pts * audio_in.time_base)
                if t < start:
                    continue
                if first_pts is None:
                    first_pts = packet.pts
                if duration is not None and t > start + duration:
                    break
                packet.pts -= first_pts
                packet.dts -= first_pts
                packet.stream = audio_out
                dst.mux(packet)
    print(f"  → {out.name} ({out.stat().st_size // 1024} Ko)")


def safe_name(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text).strip("_")[:40] or "clip"


def main() -> None:
    SAMPLES.mkdir(exist_ok=True)
    cmd = sys.argv[1]
    if cmd == "clips":
        slug = sys.argv[2]
        r = httpx.get(f"https://kick.com/api/v2/channels/{slug}/clips?sort=date&time=all", headers=HEADERS, timeout=15)
        for clip in r.json().get("clips", []):
            print(f"Clip « {clip['title']} » ({clip['duration']} s)")
            extract_audio(clip.get("video_url") or clip["clip_url"], SAMPLES / f"clip_{safe_name(clip['title'])}.m4a")
    elif cmd == "vods":
        slug = sys.argv[2]
        r = httpx.get(f"https://kick.com/api/v2/channels/{slug}/videos", headers=HEADERS, timeout=15)
        for v in r.json():
            minutes = (v.get("duration") or 0) / 60000
            print(f"{v.get('created_at', '')[:16]} | {minutes:.0f} min | {v.get('session_title')} | {v.get('source')}")
    elif cmd == "vod":
        url, start, duration, name = sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), sys.argv[5]
        print(f"VOD {start:.0f} s → {start + duration:.0f} s")
        extract_audio(url, SAMPLES / f"{name}.m4a", start, duration)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
