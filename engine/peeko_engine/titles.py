"""Titres, descriptions et hashtags des clips (Sprint 7), écrits par une IA locale.

- Modèle : Qwen3 4B Instruct (licence Apache-2.0) converti pour CTranslate2, le moteur déjà utilisé par Whisper.
  Rien à installer en plus : il est téléchargé une fois (cache Hugging Face, ~4 Go) puis tout tourne sur le PC
  (carte NVIDIA si présente, sinon processeur).
- L'IA reçoit la transcription du clip (les sous-titres), la raison de la détection et le nom de la chaîne.
  Elle répond en JSON : un titre et une description par langue choisie, et des hashtags communs.
- Ce ne sont que des propositions : le streamer les corrige dans la liste de validation.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

try:  # chargés dans le fil principal (voir montage.py) ; absents = titres indisponibles
    import ctranslate2
    import tokenizers
except ImportError:  # pragma: no cover
    ctranslate2 = None
    tokenizers = None

log = logging.getLogger(__name__)

MODEL_REPO = "jncraton/Qwen3-4B-Instruct-2507-ct2-int8"
LANGUAGE_NAMES = {"en": "English", "fr": "French", "es": "Spanish", "ar": "Arabic"}
REASON_HINTS = {  # ambiance du moment ; le bouton, le raccourci et « Peeko clip » ne disent rien du contenu
    "chat_laugh": "the chat laughed a lot at this moment",
    "chat_peak": "the chat suddenly went wild",
    "kick_clip": "a viewer clipped this moment",
    "audio": "the streamer shouted or laughed loudly",
}
TITLE_MAX = 70
DESCRIPTION_MAX = 220
HASHTAGS_MAX = 8
MAX_NEW_TOKENS = 600
END_TOKENS = ["<|im_end|>", "<|endoftext|>"]

SYSTEM_PROMPT = (
    "You write metadata for short vertical gaming clips posted on TikTok, YouTube Shorts and Instagram Reels. "
    "The streamer is Tunisian and streams in Tunisian Arabic mixed with French and English. "
    "Titles are short, punchy and fun, like real gaming shorts, never misleading. "
    "Answer with JSON only."
)


@dataclass
class ClipText:
    titles: dict[str, str] = field(default_factory=dict)
    descriptions: dict[str, str] = field(default_factory=dict)
    hashtags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"titles": self.titles, "descriptions": self.descriptions, "hashtags": self.hashtags}


def build_messages(transcript: str, reasons: list[str], channel: str, platform: str,
                   languages: tuple[str, ...]) -> list[dict]:
    hints = [REASON_HINTS[r] for r in reasons if r in REASON_HINTS]
    names = ", ".join(f"{LANGUAGE_NAMES[lang]} (\"{lang}\")" for lang in languages)
    keys = ", ".join(f'"{lang}": "..."' for lang in languages)
    spoken = transcript.strip() or "(nothing understandable was said)"
    tag = f", include #{channel.lower()}" if channel else ""
    lines = [
        "What is said in the clip (automatic subtitles, may contain mistakes):",
        f'"""{spoken[:1500]}"""',
    ]
    if hints:
        lines.append(f"Mood: {'; '.join(hints)}.")
    lines += [
        "",
        f"Write in these languages: {names}.",
        f"- title: at most {TITLE_MAX - 10} characters, about what happens in the clip, may end with one emoji, "
        "no hashtags.",
        "- description: one short sentence that makes people want to watch.",
        f"- hashtags: 5 to {HASHTAGS_MAX}, lowercase, without spaces, about gaming and this moment{tag}.",
        "Never talk about the chat, the clip button, the stream or the subtitles. "
        "Do not use the channel name in the title or description. "
        "Do not invent the game name if it is not obvious from the subtitles.",
        f'Answer exactly in this JSON format: {{"title": {{{keys}}}, "description": {{{keys}}}, "hashtags": ["#..."]}}',
    ]
    user = "\n".join(lines)
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def chat_prompt(messages: list[dict]) -> str:
    """Format de conversation de Qwen (ChatML)."""
    parts = [f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages]
    return "".join(parts) + "<|im_start|>assistant\n"


def _clean(text: object, limit: int) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip().strip('"').strip()
    return value[:limit].rstrip()


def _hashtag(text: object) -> str:
    tag = re.sub(r"[\s#]+", "", str(text or "")).lower()
    tag = re.sub(r"[^\w]", "", tag)  # lettres (y compris arabes), chiffres et _
    return f"#{tag}" if tag else ""


def parse_answer(text: str, languages: tuple[str, ...]) -> ClipText:
    """Lit la réponse JSON de l'IA. Lève ValueError si elle est inutilisable."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("pas de JSON dans la réponse")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("réponse inattendue")
    raw_titles, raw_descriptions = data.get("title") or {}, data.get("description") or {}
    if isinstance(raw_titles, str):  # une seule langue demandée : l'IA répond parfois avec une simple chaîne
        raw_titles = {languages[0]: raw_titles}
    if isinstance(raw_descriptions, str):
        raw_descriptions = {languages[0]: raw_descriptions}
    result = ClipText()
    for lang in languages:
        title = _clean(raw_titles.get(lang), TITLE_MAX) if isinstance(raw_titles, dict) else ""
        description = _clean(raw_descriptions.get(lang), DESCRIPTION_MAX) if isinstance(raw_descriptions, dict) else ""
        if title:
            result.titles[lang] = title
        if description:
            result.descriptions[lang] = description
    raw_tags = data.get("hashtags") or []
    if isinstance(raw_tags, str):
        raw_tags = raw_tags.split()
    for tag in raw_tags if isinstance(raw_tags, list) else []:
        cleaned = _hashtag(tag)
        if cleaned and cleaned not in result.hashtags:
            result.hashtags.append(cleaned)
    result.hashtags = result.hashtags[:HASHTAGS_MAX]
    if languages[0] not in result.titles:
        raise ValueError("titre manquant")
    return result


class TitleWriter:
    """Garde le modèle en mémoire le temps d'une série de clips, puis le libère (`unload`)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._generator = None
        self._tokenizer = None
        self.state = "idle"  # idle, downloading, loading, ready, error
        self.error: str | None = None

    @property
    def available(self) -> bool:
        return ctranslate2 is not None and tokenizers is not None

    def _load(self) -> None:
        if self._generator is not None:
            return
        from huggingface_hub import snapshot_download  # installé avec faster-whisper

        from .models import ModelMissing

        try:  # jamais de téléchargement ici : le streamer le lance lui-même (Réglages › Modèles d'IA)
            path = Path(snapshot_download(MODEL_REPO, local_files_only=True))
        except Exception as exc:
            raise ModelMissing("modèle des titres pas encore téléchargé (Réglages › Modèles d'IA)") from exc
        self.state = "loading"
        from .subtitles import gpu_available

        cuda = gpu_available()
        self._generator = ctranslate2.Generator(
            str(path),
            device="cuda" if cuda else "cpu",
            compute_type="int8_float16" if cuda else "int8",
            intra_threads=0 if cuda else max(1, (os.cpu_count() or 4) // 2),
        )
        self._tokenizer = tokenizers.Tokenizer.from_file(str(path / "tokenizer.json"))
        self.state = "ready"
        log.info("IA des titres prête (%s, %s)", MODEL_REPO, "carte NVIDIA" if cuda else "processeur")

    def unload(self) -> None:
        with self._lock:
            self._generator = None
            self._tokenizer = None
            if self.state == "ready":
                self.state = "idle"

    def _generate(self, prompt: str, temperature: float) -> str:
        tokens = self._tokenizer.encode(prompt, add_special_tokens=False).tokens
        results = self._generator.generate_batch(
            [tokens],
            max_length=MAX_NEW_TOKENS,
            sampling_topk=20,
            sampling_topp=0.8,
            sampling_temperature=temperature,
            include_prompt_in_result=False,
            end_token=END_TOKENS,
        )
        return self._tokenizer.decode(results[0].sequences_ids[0])

    def write(self, transcript: str, reasons: list[str], channel: str, platform: str,
              languages: tuple[str, ...]) -> ClipText:
        """Bloquant (dizaines de secondes sur processeur) : à lancer hors de la boucle asyncio."""
        if not self.available:
            raise RuntimeError("module ctranslate2 absent")
        prompt = chat_prompt(build_messages(transcript, reasons, channel, platform, languages))
        with self._lock:
            try:
                self._load()
            except Exception as exc:
                self.state, self.error = "error", f"IA des titres indisponible : {exc}"
                raise
            last_error: Exception | None = None
            for temperature in (0.7, 0.3):  # deuxième essai plus sage si le JSON est cassé
                answer = self._generate(prompt, temperature)
                try:
                    return parse_answer(answer, languages)
                except (ValueError, json.JSONDecodeError) as exc:
                    log.warning("réponse de l'IA illisible (%s) : %.200s", exc, answer)
                    last_error = exc
        raise ValueError(f"réponse de l'IA illisible : {last_error}")
