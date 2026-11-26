"""Sous-titres des clips (Sprint 6) : transcription locale avec faster-whisper, puis rendu style « shorts ».

- La langue est détectée sur le son du clip. En mode « auto » : français et anglais restent dans leur langue,
  le reste (derja, arabe…) est traduit en anglais par Whisper (`task="translate"`).
- Chaque mot a son heure : les sous-titres s'affichent par petits groupes (3 mots max), en gros, et le mot
  prononcé est surligné à la couleur de la plateforme.
- Aucun service en ligne : les modèles Whisper sont téléchargés une fois (cache Hugging Face) puis tout tourne
  sur le PC (carte NVIDIA si présente, sinon processeur).
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path

# Chargés ici, dans le fil principal (voir montage.py : DLL chargées depuis un fil secondaire = blocage).
import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import arabic_reshaper
from bidi.algorithm import get_display

try:
    import ctranslate2
    from faster_whisper import WhisperModel
except ImportError:  # pragma: no cover - installation incomplète : montage sans sous-titres
    ctranslate2 = None
    WhisperModel = None

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
KEEP_LANGUAGES = {"fr", "en"}
QUALITY_MODELS = {"fast": "small", "balanced": "medium", "best": "large-v3"}
MAX_WORDS = 3
MAX_CHARS = 18
MAX_GAP = 0.6
MIN_CAPTION = 0.35
CAPTION_POSITIONS = ("under_camera", "bottom", "middle")
CAPTION_BOTTOM_CENTER = 0.80  # bas de l'image (peut passer sous la légende de TikTok)
CAPTION_MIDDLE_CENTER = 0.66
SUPERSAMPLE = 2


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Caption:
    start: float
    end: float
    words: list[Word] = field(default_factory=list)


@dataclass
class Transcript:
    language: str
    task: str  # "transcribe" ou "translate"
    model: str
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words).strip()

    def to_dict(self) -> dict:
        return {"language": self.language, "task": self.task, "model": self.model, "text": self.text,
                "words": [asdict(w) for w in self.words]}


# --- audio ---


def extract_audio(video: Path, start: float, end: float) -> np.ndarray:
    """Son de [start, end] en 16 kHz mono float32 (ce que Whisper attend)."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    chunks: list[np.ndarray] = []
    with av.open(str(video)) as container:
        if not container.streams.audio:
            return np.zeros(0, dtype=np.float32)
        stream = container.streams.audio[0]
        container.seek(int(max(0.0, start - 1.0) / stream.time_base), stream=stream, backward=True)
        first: float | None = None
        for frame in container.decode(stream):
            if frame.time is None:
                continue
            if frame.time >= end:
                break
            if frame.time + frame.samples / frame.sample_rate < start:
                continue
            if first is None:
                first = frame.time
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks or first is None:
        return np.zeros(0, dtype=np.float32)
    audio = np.concatenate(chunks).astype(np.float32) / 32768.0
    skip = max(0, int(round((start - first) * SAMPLE_RATE)))
    return audio[skip:skip + int(round((end - start) * SAMPLE_RATE))]


# --- transcription ---


def choose_task(language: str, mode: str) -> str:
    if mode == "english":
        return "transcribe" if language == "en" else "translate"
    return "transcribe" if language in KEEP_LANGUAGES else "translate"  # auto


def gpu_available() -> bool:
    """Carte NVIDIA utilisable : pilote présent ET bibliothèque cuBLAS trouvée.

    cuBLAS (~500 Mo) n'est pas livré avec Peeko : sans lui, CTranslate2 voit la carte mais plante au premier
    calcul. On reste alors sur le processeur (plus lent, mais ça marche).
    """
    try:
        if ctranslate2 is None or ctranslate2.get_cuda_device_count() <= 0:
            return False
        import ctypes

        ctypes.WinDLL("cublas64_12.dll")
        return True
    except Exception:  # pilote CUDA absent ou cassé, cuBLAS introuvable
        return False


def model_for(quality: str) -> str:
    if quality in QUALITY_MODELS:
        return QUALITY_MODELS[quality]
    return "large-v3" if gpu_available() else "medium"  # auto


class Transcriber:
    """Garde un modèle Whisper chargé entre les clips (le chargement prend plusieurs secondes)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model = None
        self._size: str | None = None

    @property
    def available(self) -> bool:
        return WhisperModel is not None

    def _load(self, size: str):
        if self._model is not None and self._size == size:
            return self._model
        from .models import ModelMissing, whisper_cached

        if not whisper_cached(size):
            raise ModelMissing(f"modèle de sous-titres « {size} » pas encore téléchargé")
        gpu = gpu_available()
        log.info("chargement de Whisper %s (%s)", size, "carte NVIDIA" if gpu else "processeur")
        self._model = WhisperModel(
            size, device="cuda" if gpu else "cpu", compute_type="float16" if gpu else "int8", cpu_threads=0,
            local_files_only=True,  # jamais de téléchargement sans l'accord du streamer (voir models.py)
        )
        self._size = size
        return self._model

    def transcribe(self, audio: np.ndarray, mode: str = "auto", quality: str = "auto") -> Transcript:
        """Bloquant (plusieurs secondes à minutes) : à lancer hors de la boucle asyncio."""
        size = model_for(quality)
        if audio.size < SAMPLE_RATE // 2:
            return Transcript(language="", task="transcribe", model=size, words=[])
        with self._lock:
            model = self._load(size)
            language, probability, _ = model.detect_language(audio)
            task = choose_task(language, mode)
            segments, _info = model.transcribe(
                audio,
                task=task,
                language=language,
                word_timestamps=True,
                vad_filter=True,  # pas de texte inventé sur la musique ou le silence
                beam_size=5,
                condition_on_previous_text=False,
            )
            words: list[Word] = []
            for segment in segments:
                if segment.no_speech_prob > 0.6 and segment.avg_logprob < -1.0:
                    continue
                for w in segment.words or []:
                    text = w.word.strip()
                    if text and w.probability >= 0.15:
                        words.append(Word(round(w.start, 2), round(w.end, 2), text))
        log.info("sous-titres : langue %s (%.2f), %s, %d mots", language, probability, task, len(words))
        return Transcript(language=language, task=task, model=size, words=words)


# --- découpage en sous-titres ---


def group_captions(words: list[Word]) -> list[Caption]:
    """Petits groupes lisibles d'un coup d'œil : 3 mots / 18 caractères max, coupure aux pauses et aux phrases."""
    captions: list[Caption] = []
    for word in words:
        last = captions[-1] if captions else None
        if last is not None:
            text = " ".join(w.text for w in last.words + [word])
            ends_sentence = last.words[-1].text[-1:] in ".?!"
            if (
                len(last.words) < MAX_WORDS
                and len(text) <= MAX_CHARS
                and word.start - last.words[-1].end <= MAX_GAP
                and not ends_sentence
            ):
                last.words.append(word)
                last.end = word.end
                continue
        captions.append(Caption(word.start, word.end, [word]))
    for current, following in zip(captions, captions[1:]):  # pas de clignotement entre deux groupes proches
        if following.start - current.end < 0.3:
            current.end = following.start
    for caption in captions:
        caption.end = max(caption.end, caption.start + MIN_CAPTION)
    return captions


def shift(words: list[Word], offset: float) -> list[Word]:
    return [Word(round(w.start - offset, 2), round(w.end - offset, 2), w.text) for w in words]


def to_srt(captions: list[Caption]) -> str:
    def stamp(seconds: float) -> str:
        ms = max(0, int(round(seconds * 1000)))
        return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    blocks = []
    for index, caption in enumerate(captions, start=1):
        text = " ".join(w.text for w in caption.words)
        blocks.append(f"{index}\n{stamp(caption.start)} --> {stamp(caption.end)}\n{text}\n")
    return "\n".join(blocks)


# --- rendu ---


ARABIC_RE = re.compile("[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def is_rtl(text: str) -> bool:
    return bool(ARABIC_RE.search(text))


def load_font(paths: tuple[str, ...], size: int):
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def load_caption_font(size: int):
    return load_font(("C:/Windows/Fonts/seguibl.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"), size)


def load_arabic_font(size: int):
    # Segoe UI Black n'a pas les lettres arabes ; Tahoma et Segoe UI Bold les ont.
    return load_font(("C:/Windows/Fonts/tahomabd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"), size)


def display_word(text: str) -> tuple[str, bool]:
    """Texte prêt à dessiner : lettres arabes liées et remises de droite à gauche ; latin en majuscules."""
    if is_rtl(text):
        return get_display(arabic_reshaper.reshape(text)), True
    return text.upper(), False


def caption_image(caption: Caption, highlight: int, width: int, accent: tuple[int, int, int]) -> Image.Image:
    """Image RGBA du groupe de mots (contour noir), le mot `highlight` en couleur d'accent.

    Le latin est en majuscules (Segoe UI Black). L'arabe (derja transcrite) s'écrit de droite à gauche,
    lettres liées, avec une police qui a l'alphabet arabe.
    """
    scale = SUPERSAMPLE
    size = round(width * 74 / 1080) * scale
    latin_font, arabic_font = load_caption_font(size), load_arabic_font(size)
    stroke = round(size * 0.12)
    shown = [display_word(w.text) for w in caption.words]
    fonts = [arabic_font if rtl else latin_font for _, rtl in shown]
    rtl_caption = sum(rtl for _, rtl in shown) * 2 > len(shown)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    space = probe.textlength(" ", font=latin_font)
    widths = [probe.textlength(text, font=font) for (text, _), font in zip(shown, fonts)]
    max_line = width * 0.9 * scale
    lines: list[list[int]] = [[]]
    line_width = 0.0
    for index, word_width in enumerate(widths):  # retour à la ligne si le groupe est trop large
        extra = word_width + (space if lines[-1] else 0)
        if lines[-1] and line_width + extra > max_line:
            lines.append([])
            line_width, extra = 0.0, word_width
        lines[-1].append(index)
        line_width += extra
    line_h = max(sum(font.getmetrics()) for font in fonts)
    pad = stroke * 2
    line_widths = [sum(widths[i] for i in line) + space * (len(line) - 1) for line in lines]
    w = int(min(max_line, max(line_widths))) + 2 * pad
    h = line_h * len(lines) + 2 * pad
    image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(lines):
        x = pad + (w - 2 * pad - line_widths[row]) / 2
        y = pad + row * line_h
        for index in (reversed(line) if rtl_caption else line):  # en arabe, le premier mot est à droite
            color = (*accent, 255) if index == highlight else (255, 255, 255, 255)
            text, _ = shown[index]
            draw.text((x, y), text, font=fonts[index], fill=color, stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += widths[index] + space
    final = image.resize((max(2, w // scale), max(2, h // scale)), Image.LANCZOS)
    fw, fh = final.size
    return final.crop((0, 0, fw - fw % 2, fh - fh % 2))


class CaptionTrack:
    """Donne, pour chaque instant du clip, l'image (déjà convertie en YUV) du sous-titre à afficher."""

    def __init__(self, captions: list[Caption], width: int, height: int, accent: tuple[int, int, int], place):
        """`place(image)` convertit l'image d'un sous-titre en calque positionné (voir montage.py)."""
        self.captions = captions
        self.width, self.height, self.accent = width, height, accent
        self._place = place
        self._cache: dict[tuple[int, int], object] = {}

    def at(self, t: float):
        for index, caption in enumerate(self.captions):
            if caption.start <= t < caption.end:
                highlight = max(i for i, w in enumerate(caption.words) if w.start <= t or i == 0)
                key = (index, highlight)
                if key not in self._cache:
                    image = caption_image(caption, highlight, self.width, self.accent)
                    self._cache[key] = self._place(image)
                return self._cache[key]
        return None
