"""Montage des clips verticaux après le live (Sprint 5).

Chaque fichier brut du Replay Buffer vertical (~3 min, déjà en 1080×1920 avec caméra et jeu placés)
est accompagné d'un .json qui donne la position de ses moments forts. Le montage :
  1. calcule la fenêtre à garder autour de chaque moment (`plan_clips`, sans vidéo : testable) ;
  2. découpe, ajoute le nom de la chaîne en surimpression et réencode (`render_clip`, avec PyAV) ;
  3. écrit les clips dans `<dossier du live>/montés/`, avec `montage.json` (pour la liste de validation).

Fenêtres :
  - moment automatique (chat, micro, clip Kick) : `before` s avant, `after` s après ;
  - raccourci / bouton : le streamer réagit après coup → plus de marge avant, fin peu après l'appui ;
  - commande vocale : le clip s'arrête juste avant « Peeko clip » (la commande n'est pas dans le clip).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

# Importés ici, au démarrage du moteur (fil principal) : sous Windows, charger les DLL de numpy ou de PyAV
# pour la première fois depuis un fil secondaire peut bloquer le moteur.
import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .subtitles import CAPTION_BOTTOM_CENTER, CAPTION_MIDDLE_CENTER, Caption, CaptionTrack

log = logging.getLogger(__name__)

MANUAL = {"hotkey", "button"}
MANUAL_EXTRA_BEFORE = 10.0  # en plus de `before` pour le raccourci et la voix
HOTKEY_AFTER = 3.0
VOICE_AFTER = -0.3  # on coupe juste avant « Peeko clip »
MIN_LENGTH = 6.0
REASON_LABELS = {
    "chat_laugh": "rires",
    "chat_peak": "chat",
    "audio": "micro",
    "kick_clip": "clip Kick",
    "hotkey": "raccourci",
    "button": "bouton",
    "voice": "voix",
}


@dataclass
class ClipPlan:
    start: float
    end: float
    moments: list[dict] = field(default_factory=list)

    @property
    def length(self) -> float:
        return self.end - self.start

    @property
    def reasons(self) -> list[str]:
        seen: list[str] = []
        for moment in self.moments:
            if moment["reason"] not in seen:
                seen.append(moment["reason"])
        return seen


def moment_window(reason: str, position: float, before: float, after: float,
                  last_seconds: float | None = None) -> tuple[float, float]:
    """Fenêtre voulue autour d'un moment. `last_seconds` : clip à la main limité aux dernières secondes."""
    if last_seconds and (reason in MANUAL or reason == "voice"):
        end = position + (VOICE_AFTER if reason == "voice" else 0.0)
        return end - last_seconds, end
    if reason == "voice":
        return position - before - MANUAL_EXTRA_BEFORE, position + VOICE_AFTER
    if reason in MANUAL:
        return position - before - MANUAL_EXTRA_BEFORE, position + HOTKEY_AFTER
    return position - before, position + after


def plan_clips(
    info: dict,
    duration: float,
    before: float,
    after: float,
    max_length: float,
    skipped: list[dict] | None = None,
    last_seconds: float | None = None,
) -> list[ClipPlan]:
    """Fenêtres à garder dans un fichier brut de `duration` secondes, d'après son .json.

    S'il manque de la vidéo avant le moment (capture lancée juste avant), on en prend plus après,
    et inversement : le clip garde sa durée prévue tant que le fichier est assez long.
    Les moments impossibles à monter (fichier trop court) sont ajoutés à `skipped`.
    """
    windows: list[ClipPlan] = []
    for moment in info.get("moments") or []:
        position = duration - float(moment.get("seconds_before_end", 0.0))
        reason = str(moment.get("reason"))
        wanted_start, wanted_end = moment_window(reason, position, before, after, last_seconds)
        wanted = wanted_end - wanted_start
        start, end = max(0.0, wanted_start), min(duration, wanted_end)
        only_before = bool(last_seconds) and (reason in MANUAL or reason == "voice")
        if only_before:
            pass  # « dernières secondes » : jamais de vidéo après le moment, quitte à faire un clip plus court
        elif start == 0.0 and wanted_start < 0.0:
            end = min(duration, wanted)
        elif end == duration and wanted_end > duration:
            start = max(0.0, duration - wanted)
        if end - start >= MIN_LENGTH:
            windows.append(ClipPlan(start, end, [{**moment, "position": round(position, 2)}]))
        else:
            log.info("moment « %s » ignoré : seulement %.1f s de vidéo", moment.get("reason"), end - start)
            if skipped is not None:
                skipped.append({**moment, "available": round(end - start, 1)})

    windows.sort(key=lambda w: w.start)
    merged: list[ClipPlan] = []
    for window in windows:
        last = merged[-1] if merged else None
        if last and window.start <= last.end and max(last.end, window.end) - last.start <= max_length:
            last.end = max(last.end, window.end)
            last.moments += window.moments
        else:
            merged.append(window)
    for clip in merged:  # un seul moment très long (ne devrait pas arriver) : on coupe la fin
        clip.end = min(clip.end, clip.start + max_length)
    return merged


# --- rendu vidéo (PyAV) ---

ENCODER_ORDER = ("h264_nvenc", "h264_amf", "h264_qsv", "libx264")
_encoder_cache: dict[str, str] = {}


def pick_encoder() -> str:
    """Premier encodeur H.264 qui fonctionne vraiment sur ce PC (carte graphique d'abord)."""
    if "h264" in _encoder_cache:
        return _encoder_cache["h264"]
    for name in ENCODER_ORDER:
        if name not in av.codecs_available:
            continue
        try:
            context = av.CodecContext.create(name, "w")
            context.width, context.height, context.pix_fmt = 256, 256, "yuv420p"
            context.time_base = Fraction(1, 30)
            context.open()
            frame = av.VideoFrame(256, 256, "yuv420p")
            frame.pts = 0
            context.encode(frame)
            context.encode(None)
            _encoder_cache["h264"] = name
            log.info("encodeur du montage : %s", name)
            return name
        except Exception as exc:  # pilote absent, carte non compatible…
            log.info("encodeur %s indisponible : %s", name, exc)
    raise RuntimeError("aucun encodeur H.264 disponible")


def encoder_options(name: str, bitrate: int) -> dict[str, str]:
    if name == "libx264":
        return {"preset": "veryfast", "crf": "20"}
    if name == "h264_amf":
        return {"quality": "quality", "rc": "vbr_peak", "b": str(bitrate), "maxrate": str(bitrate * 3 // 2)}
    if name == "h264_nvenc":
        return {"preset": "p5", "rc": "vbr", "cq": "21", "b": str(bitrate)}
    return {"b": str(bitrate)}


@dataclass
class TextOverlay:
    """Texte pré-rendu, prêt à mélanger dans les plans Y, U, V d'une image yuv420p."""

    x: int
    y: int
    y_plane: object  # numpy (h, w)
    u_plane: object  # numpy (h/2, w/2)
    v_plane: object
    alpha: object  # numpy (h, w), 0..1
    alpha_half: object


BADGE_GREEN = (83, 252, 24)  # vert Kick
TWITCH_PURPLE = (145, 70, 255)  # violet Twitch (#9146FF)
WHITE = (255, 255, 255)
TOP_SAFE = 0.09  # en plein écran : haut du badge, sous l'en-tête de TikTok / Reels / Shorts
UNDER_CAMERA_GAP = 0.012  # écart entre le bas de la webcam et le badge
SUPERSAMPLE = 3

# Logo « K » officiel de Kick (https://static.kick.com/kick-logo-k.svg, boîte 26 × 26).
KICK_LOGO = (
    (1, 0), (9.76711, 0), (9.76711, 5.79452), (12.589, 5.79452), (12.589, 2.82193), (15.5616, 2.82193),
    (15.5616, 0), (24.1781, 0), (24.1781, 8.61645), (21.3561, 8.61645), (21.3561, 11.589), (18.3836, 11.589),
    (18.3836, 14.411), (21.3561, 14.411), (21.3561, 17.3836), (24.1781, 17.3836), (24.1781, 26), (15.5616, 26),
    (15.5616, 23.1781), (12.589, 23.1781), (12.589, 20.2055), (9.76711, 20.2055), (9.76711, 26), (1, 26),
)
# Logo « Glitch » officiel de Twitch (Twitch_Glitch_Logo_Purple.svg, boîte 2400 × 2800) : bulle, intérieur, deux yeux.
TWITCH_OUTER = ((500, 0), (0, 500), (0, 2300), (600, 2300), (600, 2800), (1100, 2300), (1500, 2300), (2400, 1400), (2400, 0))
TWITCH_INNER = ((2200, 1300), (1800, 1700), (1400, 1700), (1050, 2050), (1050, 1700), (600, 1700), (600, 200), (2200, 200))
TWITCH_EYES = (
    ((1700, 550), (1900, 550), (1900, 1150), (1700, 1150)),
    ((1150, 550), (1350, 550), (1350, 1150), (1150, 1150)),
)

# Chaque plateforme : nom, fond du badge, couleur de « Nom : », du pseudo, et formes du logo (polygone, couleur).
PLATFORM_STYLES = {
    "kick": {
        "label": "Kick",
        "background": (10, 10, 10, 205),
        "prefix": BADGE_GREEN,
        "name": WHITE,
        "box": (1.0, 0.0, 24.1781, 26.0),
        "shapes": ((KICK_LOGO, BADGE_GREEN),),
    },
    "twitch": {  # version blanche du logo sur fond violet, comme dans la charte de Twitch
        "label": "Twitch",
        "background": (*TWITCH_PURPLE, 240),
        "prefix": WHITE,
        "name": WHITE,
        "box": (0.0, 0.0, 2400.0, 2800.0),
        "shapes": ((TWITCH_OUTER, WHITE), (TWITCH_INNER, TWITCH_PURPLE), *((eye, WHITE) for eye in TWITCH_EYES)),
    },
}
# Couleur du mot prononcé dans les sous-titres (violet clair pour Twitch : le #9146FF est trop sombre sur la vidéo)
CAPTION_ACCENT = {"kick": BADGE_GREEN, "twitch": (191, 148, 255)}


def badge_top(layout: str, camera_share: float) -> float:
    """Hauteur (0 à 1) du haut du badge : juste sous la webcam, ou en haut en plein écran.

    Le bas de l'image (~25 %) et la droite sont couverts par les boutons et la légende des applis :
    on n'y met jamais le nom de la chaîne.
    """
    return camera_share + UNDER_CAMERA_GAP if layout == "gameplay" else TOP_SAFE


def badge_label(name: str, platform: str = "kick") -> str:
    style = PLATFORM_STYLES.get(platform, PLATFORM_STYLES["kick"])
    return f"{style['label']} : {name}" if name else ""


def load_font(size: int):
    for path in ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_logo(draw: ImageDraw.ImageDraw, style: dict, x: float, y: float, height: float) -> float:
    """Dessine le logo de la plateforme (haut gauche en x, y) et renvoie sa largeur."""
    left, top, right, bottom = style["box"]
    scale = height / (bottom - top)
    for points, color in style["shapes"]:
        draw.polygon([(x + (px - left) * scale, y + (py - top) * scale) for px, py in points], fill=(*color, 255))
    return (right - left) * scale


def badge_image(name: str, width: int, platform: str = "kick") -> Image.Image:
    """Pilule : logo, « Kick : » (ou « Twitch : ») puis le pseudo, aux couleurs de la plateforme.
    Dessinée en grand puis réduite pour des bords lisses."""
    style = PLATFORM_STYLES.get(platform, PLATFORM_STYLES["kick"])
    scale = SUPERSAMPLE
    size = round(width * 44 / 1080) * scale
    font = load_font(size)
    prefix = f"{style['label']} : "
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    p_left, _, p_right, _ = probe.textbbox((0, 0), prefix + name, font=font)
    prefix_w = probe.textlength(prefix, font=font)
    text_w = p_right - p_left
    cap = probe.textbbox((0, 0), "K", font=font)
    cap_h = cap[3] - cap[1]
    logo_h = round(cap_h * 1.25)
    left, top, right, bottom = style["box"]
    logo_w = round(logo_h * (right - left) / (bottom - top))
    pad_x, pad_y, gap = round(size * 0.55), round(size * 0.42), round(size * 0.38)
    w = pad_x + logo_w + gap + text_w + pad_x
    h = max(logo_h, cap_h) + 2 * pad_y
    image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=style["background"])
    draw_logo(draw, style, pad_x, (h - logo_h) / 2, logo_h)
    text_x = pad_x + logo_w + gap - p_left
    text_y = (h - cap_h) / 2 - cap[1]
    draw.text((text_x, text_y), prefix, font=font, fill=(*style["prefix"], 255))
    draw.text((text_x + prefix_w, text_y), name, font=font, fill=(*style["name"], 255))
    final = image.resize((max(2, w // scale), max(2, h // scale)), Image.LANCZOS)
    fw, fh = final.size
    return final.crop((0, 0, fw - fw % 2, fh - fh % 2))


def make_overlay(
    name: str, width: int, height: int, top: float = TOP_SAFE, platform: str = "kick"
) -> TextOverlay | None:
    """Badge « logo + Kick : nom » (ou Twitch) dont le haut est à `top` (0 à 1) de la hauteur de l'image."""
    if not name:
        return None
    return overlay_from_image(badge_image(name, width, platform), width, height, top=top)


def overlay_from_image(
    image: Image.Image, width: int, height: int, center_y: float | None = None, top: float | None = None
) -> TextOverlay:
    """Convertit une image RGBA en calque YUV, centré horizontalement ; placé par son centre ou son haut (0 à 1)."""
    w, h = image.size
    if w > width:  # trop large : réduit à la largeur de l'image
        image = image.resize((width - width % 2, max(2, round(h * width / w) // 2 * 2)), Image.LANCZOS)
        w, h = image.size
    rgba = np.asarray(image).astype(np.float32)
    r, g, b, a = (rgba[..., i] for i in range(4))
    # BT.709, plage limitée (comme la sortie d'OBS)
    y_plane = 16 + 0.1826 * r + 0.6142 * g + 0.0620 * b
    u_full = 128 - 0.1006 * r - 0.3386 * g + 0.4392 * b
    v_full = 128 + 0.4392 * r - 0.3989 * g - 0.0403 * b
    alpha = a / 255.0

    def half(plane):
        return plane.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))

    x = (width - w) // 2 // 2 * 2
    y = round(height * top) if top is not None else round(height * (center_y or 0.5) - h / 2)
    y = min(max(0, y), height - h) // 2 * 2
    return TextOverlay(x, y, y_plane, half(u_full), half(v_full), alpha, half(alpha))


def caption_placer(position: str, badge: TextOverlay | None, badge_top_ratio: float, width: int, height: int):
    """Où poser les sous-titres. « under_camera » (défaut) : juste sous le badge de la chaîne, donc en haut
    de la zone de jeu, sans cacher le milieu de l'action ; « bottom » : bas de l'image ; « middle » : 66 %."""
    if position == "bottom":
        return lambda image: overlay_from_image(image, width, height, center_y=CAPTION_BOTTOM_CENTER)
    if position == "middle":
        return lambda image: overlay_from_image(image, width, height, center_y=CAPTION_MIDDLE_CENTER)
    gap = round(height * 0.008)
    top_px = badge.y + badge.y_plane.shape[0] + gap if badge is not None else round(height * badge_top_ratio)
    return lambda image: overlay_from_image(image, width, height, top=top_px / height)


def blend(frame_yuv, overlay: TextOverlay, width: int, height: int):
    """Mélange le texte dans une image yuv420p (tableau numpy (h*3/2, w) de PyAV)."""
    h, w = overlay.y_plane.shape
    y0, x0 = overlay.y, overlay.x
    plane_y = frame_yuv[0:height]
    region = plane_y[y0:y0 + h, x0:x0 + w].astype(np.float32)
    plane_y[y0:y0 + h, x0:x0 + w] = (region * (1 - overlay.alpha) + overlay.y_plane * overlay.alpha).astype(np.uint8)
    # U et V : quarts de taille, rangés l'un après l'autre sous Y (deux demi-lignes par ligne du tableau)
    chroma = frame_yuv[height:].reshape(2, height // 2, width // 2)
    for index, plane in ((0, overlay.u_plane), (1, overlay.v_plane)):
        area = chroma[index, y0 // 2:y0 // 2 + h // 2, x0 // 2:x0 // 2 + w // 2].astype(np.float32)
        mixed = area * (1 - overlay.alpha_half) + plane * overlay.alpha_half
        chroma[index, y0 // 2:y0 // 2 + h // 2, x0 // 2:x0 // 2 + w // 2] = mixed.astype(np.uint8)
    return frame_yuv


def render_clip(
    source: Path,
    target: Path,
    start: float,
    end: float,
    overlay_name: str = "",
    overlay_top: float = TOP_SAFE,
    overlay_platform: str = "kick",
    captions: list[Caption] | None = None,
    captions_position: str = "under_camera",
    bitrate: int = 8_000_000,
    progress: Callable[[float], None] | None = None,
) -> dict:
    """Découpe [start, end] de `source`, ajoute le badge de la chaîne et encode en H.264 + AAC dans `target`."""
    encoder = pick_encoder()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part.mp4")
    with av.open(str(source)) as src, av.open(str(partial), "w") as dst:
        vin = src.streams.video[0]
        ain = src.streams.audio[0] if src.streams.audio else None
        width, height = vin.codec_context.width, vin.codec_context.height
        rate = vin.average_rate or Fraction(30, 1)
        vout = dst.add_stream(encoder, rate=rate, options=encoder_options(encoder, bitrate))
        vout.width, vout.height, vout.pix_fmt = width, height, "yuv420p"
        vout.codec_context.time_base = Fraction(1, 1) / rate
        aout = None
        resampler = None
        if ain is not None:
            aout = dst.add_stream("aac", rate=48000, layout="stereo")
            aout.bit_rate = 160_000
            resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
        overlay = make_overlay(overlay_name, width, height, overlay_top, overlay_platform)
        track = None
        if captions:  # sous-titres : heures relatives au début du clip
            accent = CAPTION_ACCENT.get(overlay_platform, BADGE_GREEN)
            track = CaptionTrack(
                captions, width, height, accent, caption_placer(captions_position, overlay, overlay_top, width, height)
            )

        src.seek(int(max(0.0, start - 2.0) / vin.time_base), stream=vin, backward=True)
        streams = [vin] + ([ain] if ain is not None else [])
        frame_index = 0
        audio_samples = 0
        done = False
        for packet in src.demux(*streams):
            if done:
                break
            for frame in packet.decode():
                if frame.time is None:
                    continue
                if packet.stream.type == "video":
                    if frame.time < start - 1e-3:
                        continue
                    if frame.time >= end:
                        done = True  # fin de la fenêtre atteinte
                        break
                    layers = [overlay, track.at(frame.time - start) if track else None]
                    layers = [layer for layer in layers if layer is not None]
                    if layers:
                        array = frame.to_ndarray(format="yuv420p")
                        for layer in layers:
                            array = blend(array, layer, width, height)
                        frame = av.VideoFrame.from_ndarray(array, format="yuv420p")
                    else:
                        frame = frame.reformat(format="yuv420p")
                    frame.pts = frame_index
                    frame.time_base = vout.codec_context.time_base
                    frame_index += 1
                    for out in vout.encode(frame):
                        dst.mux(out)
                    if progress and frame_index % 30 == 0:
                        progress(min(1.0, frame_index / max(1.0, (end - start) * float(rate))))
                elif aout is not None and start - 1e-3 <= frame.time < end:
                    for resampled in resampler.resample(frame):
                        resampled.pts = audio_samples
                        resampled.time_base = Fraction(1, 48000)
                        audio_samples += resampled.samples
                        for out in aout.encode(resampled):
                            dst.mux(out)
        for out in vout.encode(None):
            dst.mux(out)
        if aout is not None:
            for out in aout.encode(None):
                dst.mux(out)
    partial.replace(target)
    return {"encoder": encoder, "frames": frame_index, "duration": round(frame_index / float(rate), 2)}


def read_info(video: Path) -> dict | None:
    sidecar = video.with_suffix(".json")
    try:
        return json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def probe_duration(video: Path) -> float:
    with av.open(str(video)) as container:
        if container.duration:
            return container.duration / 1_000_000
        stream = container.streams.video[0]
        return float(stream.duration * stream.time_base) if stream.duration else 0.0
