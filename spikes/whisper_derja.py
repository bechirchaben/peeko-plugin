"""Sprint 0 — test critique 1 : Whisper sait-il transcrire et traduire la derja tunisienne ?

Usage :
    spikes\\.venv\\Scripts\\python.exe spikes\\whisper_derja.py               # tous les fichiers de spikes/samples
    spikes\\.venv\\Scripts\\python.exe spikes\\whisper_derja.py --model medium  # modèle plus rapide

Pour chaque extrait (mp4, mkv, mp3, wav, m4a…), le script :
  1. transcrit en arabe (ce que Whisper « entend ») ;
  2. traduit directement en anglais (task="translate") ;
  3. mesure la vitesse (facteur temps réel : 0.5 = deux fois plus rapide que la vidéo).
Les résultats sont aussi écrits dans spikes/results/<fichier>.<modele>.txt pour les comparer.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from faster_whisper import WhisperModel

ROOT = Path(__file__).resolve().parent
SAMPLES_DIR = ROOT / "samples"
RESULTS_DIR = ROOT / "results"
MEDIA_EXTENSIONS = {".mp4", ".mkv", ".mov", ".flv", ".mp3", ".wav", ".m4a", ".ogg", ".webm"}


def format_segments(segments) -> tuple[list[str], float]:
    lines: list[str] = []
    end = 0.0
    for seg in segments:
        lines.append(f"[{seg.start:6.1f} → {seg.end:6.1f}] {seg.text.strip()}")
        end = seg.end
    return lines, end


def run_task(model: WhisperModel, path: Path, task: str) -> tuple[list[str], float, float]:
    started = time.perf_counter()
    segments, info = model.transcribe(
        str(path),
        language="ar",
        task=task,
        beam_size=5,
        vad_filter=True,
    )
    lines, _ = format_segments(segments)  # la transcription est paresseuse : elle s'exécute ici
    elapsed = time.perf_counter() - started
    return lines, elapsed, info.duration


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path, help="fichiers à tester (défaut : spikes/samples/*)")
    parser.add_argument("--model", default="large-v3", help="tiny, base, small, medium, large-v3…")
    parser.add_argument("--device", default="auto", help="auto, cpu ou cuda")
    args = parser.parse_args()

    files = args.files or sorted(p for p in SAMPLES_DIR.iterdir() if p.suffix.lower() in MEDIA_EXTENSIONS)
    if not files:
        raise SystemExit(f"Aucun extrait trouvé. Mets 3 ou 4 extraits de live (30 à 60 s) dans {SAMPLES_DIR}")

    compute_type = "int8" if args.device == "cpu" else "default"
    print(f"Chargement du modèle {args.model} (premier lancement : téléchargement)…")
    model = WhisperModel(args.model, device=args.device, compute_type=compute_type)
    RESULTS_DIR.mkdir(exist_ok=True)

    for path in files:
        print(f"\n=== {path.name} ===")
        report: list[str] = [f"Fichier : {path.name}", f"Modèle : {args.model}", ""]
        for task, label in (("transcribe", "Transcription (arabe)"), ("translate", "Traduction (anglais)")):
            lines, elapsed, duration = run_task(model, path, task)
            rtf = elapsed / duration if duration else 0.0
            header = f"--- {label} — {elapsed:.1f} s pour {duration:.1f} s d'audio (facteur {rtf:.2f})"
            print(header)
            print("\n".join(lines) or "(rien détecté)")
            report += [header, *lines, ""]
        out = RESULTS_DIR / f"{path.stem}.{args.model}.txt"
        out.write_text("\n".join(report), encoding="utf-8")
        print(f"→ résultat écrit dans {out}")


if __name__ == "__main__":
    main()
