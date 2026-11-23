"""Rejoue un live enregistré (chat + micro) pour régler la détection, sans streamer.

Usage :
    engine\\.venv\\Scripts\\python.exe engine\\tools\\replay_live.py "<dossier du live>"
        [--chat normal] [--audio normal] [--threshold 1.0] [--laugh-words "ya3tik,wsh"]

Lit chat.jsonl et audio.jsonl du dossier, refait la détection avec ces réglages et affiche :
  - les moments retenus avec le chat seul ;
  - les moments retenus avec le score combiné (chat + micro), et ceux qui ont été écartés.
Comparer ces listes avec les vrais moments drôles du live permet de choisir les réglages.
"""

from __future__ import annotations

import argparse
import heapq
import json
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from peeko_engine.audio_detector import AUDIO_SENSITIVITY, AudioDetector  # noqa: E402
from peeko_engine.detector import SENSITIVITY, ChatDetector, laugh_matcher  # noqa: E402
from peeko_engine.judge import Candidate, Decision, Judge  # noqa: E402
from peeko_engine.moments import describe  # noqa: E402


def read_jsonl(path: Path, kind: str) -> Iterator[tuple[float, str, dict]]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as file:
        for line in file:
            try:
                entry = json.loads(line)
                yield float(entry["t"]), kind, entry
            except (ValueError, KeyError, TypeError):
                continue


def replay(folder: Path, chat_level: str, audio_level: str, threshold: float, words: list[str], use_audio: bool):
    chat = ChatDetector(SENSITIVITY[chat_level], laugh_matcher(words))
    audio = AudioDetector(AUDIO_SENSITIVITY[audio_level])
    judge = Judge(threshold)
    decisions: list[Decision] = []
    counts = {"chat": 0, "audio": 0}
    events = heapq.merge(read_jsonl(folder / "chat.jsonl", "chat"), read_jsonl(folder / "audio.jsonl", "audio"))
    for at, kind, entry in events:
        counts[kind] += 1
        decisions += judge.due(at)
        if kind == "chat":
            _, detection = chat.add(at, str(entry.get("user", "?")), str(entry.get("text", "")))
        elif use_audio:
            detection = audio.add(at, float(entry.get("rms", -100)))
        else:
            detection = None
        if detection:
            judge.submit(Candidate(detection.reason, detection.time, at, detection.score, detection.details))
    decisions += judge.flush()
    return decisions, counts


def show(title: str, decisions: list[Decision]) -> None:
    kept = [d for d in decisions if d.accepted]
    print(f"\n{title} : {len(kept)} moment(s) retenu(s), {len(decisions) - len(kept)} écarté(s)")
    for d in decisions:
        at = datetime.fromtimestamp(d.time).strftime("%H:%M:%S")
        mark = "✓" if d.accepted else "·"
        signals = ", ".join(f"{r} {s}" for r, s in d.signals.items())
        print(f"  {mark} {at}  score {d.combined:4.2f}  {describe(d.signals):45}  ({signals})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="dossier d'un live (ou son chat.jsonl)")
    parser.add_argument("--chat", choices=sorted(SENSITIVITY), default="normal", help="sensibilité du chat")
    parser.add_argument("--audio", choices=sorted(AUDIO_SENSITIVITY), default="normal", help="sensibilité du micro")
    parser.add_argument("--threshold", type=float, default=1.0, help="seuil du score combiné")
    parser.add_argument("--laugh-words", default="", help="mots de rire en plus, séparés par des virgules")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # emojis et arabe dans la console Windows

    folder = args.folder.parent if args.folder.is_file() else args.folder
    words = [w.strip().lower() for w in args.laugh_words.split(",") if w.strip()]
    chat_only, counts = replay(folder, args.chat, args.audio, args.threshold, words, use_audio=False)
    combined, _ = replay(folder, args.chat, args.audio, args.threshold, words, use_audio=True)
    print(f"{folder.name} : {counts['chat']} messages, {counts['audio'] / 4 / 60:.0f} min de micro — "
          f"chat « {args.chat} », micro « {args.audio} », seuil {args.threshold}")
    show("Chat seul", chat_only)
    if counts["audio"]:
        show("Chat + micro", combined)
    else:
        print("\n(pas d'audio.jsonl : enregistré à partir du Sprint 4)")


if __name__ == "__main__":
    main()
