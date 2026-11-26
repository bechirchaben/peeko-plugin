"""Annonce une nouvelle version de Peeko sur Discord, à partir de CHANGELOG.md.

Utilisation (Python 3.10+, aucune dépendance) :
    python community/announce.py --setup          # une seule fois : colle les adresses des webhooks
    python community/announce.py --dry-run        # montre l'annonce sans la poster
    python community/announce.py                  # poste la version en cours dans #annonces
    python community/announce.py --test           # poste dans #versions-test (testeurs seulement)
    python community/announce.py --download-url https://…/Peeko-Setup-0.2.0.exe

La version vient de engine/peeko_engine/__init__.py, les nouveautés de la section « ## <version> » de
CHANGELOG.md. Une version déjà annoncée dans un salon n'est pas reposté (sauf avec --force).

Les adresses des webhooks sont secrètes (quiconque les a peut écrire dans le salon) : elles restent dans
community/webhooks.local.json, ignoré par git, ou dans les variables d'environnement
PEEKO_DISCORD_WEBHOOK et PEEKO_DISCORD_WEBHOOK_TEST. Elles ne sont jamais affichées.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION_FILE = ROOT / "engine" / "peeko_engine" / "__init__.py"
SITE_VERSION = ROOT / "site" / "version.json"
WEBHOOKS = Path(__file__).resolve().parent / "webhooks.local.json"
ANNOUNCED = Path(__file__).resolve().parent / "announced.local.json"

# Dossier Google Drive public avec tous les installeurs : lien permanent, ajouté à chaque annonce
DOWNLOAD_FOLDER = "https://drive.google.com/drive/folders/1cwAAWtwbU1LgPNJVpAZpcuikQEuUeDTH?usp=sharing"

WEBHOOK_PREFIXES = ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/",
                    "https://canary.discord.com/api/webhooks/", "https://ptb.discord.com/api/webhooks/")
TARGETS = {
    "annonces": {"env": "PEEKO_DISCORD_WEBHOOK", "label": "#annonces", "color": 0x6FCF8E},
    "versions-test": {"env": "PEEKO_DISCORD_WEBHOOK_TEST", "label": "#versions-test", "color": 0x5DADE2},
}


def current_version() -> str:
    match = re.search(r'__version__\s*=\s*"([^"]+)"', VERSION_FILE.read_text(encoding="utf-8"))
    if not match:
        sys.exit(f"Version introuvable dans {VERSION_FILE}")
    return match.group(1)


def release_notes(version: str, text: str | None = None) -> tuple[str, str]:
    """Renvoie (français, anglais) pour la section « ## <version> » du journal."""
    text = CHANGELOG.read_text(encoding="utf-8") if text is None else text
    sections = re.split(r"^## +", text, flags=re.M)[1:]
    for section in sections:
        title, _, body = section.partition("\n")
        if (title.split() or [""])[0] != version:
            continue
        parts = re.split(r"^### +English\s*$", body, maxsplit=1, flags=re.M)
        french = parts[0]
        english = parts[1] if len(parts) > 1 else ""
        unwrap = lambda part: re.sub(r"\n[ \t]+", " ", part.strip())  # noqa: E731 - lignes coupées du journal
        return unwrap(french), unwrap(english)
    sys.exit(f"Pas de section « ## {version} » dans CHANGELOG.md : écris les nouveautés avant d'annoncer.")


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_message(version: str, french: str, english: str, download_url: str, test: bool) -> dict:
    color = TARGETS["versions-test" if test else "annonces"]["color"]
    title = f"🧪 Peeko {version} : version de test" if test else f"🚀 Peeko {version} est disponible"
    embeds = [{"title": title, "description": clip(french or "Nouvelle version.", 4000), "color": color}]
    if english:
        embeds.append({"title": f"Peeko {version}" + (" (test build)" if test else " is out"),
                       "description": clip(english, 1800), "color": color})
    if download_url:
        for embed in embeds:
            embed["url"] = download_url
    howto = ("Pour mettre à jour : ferme OBS, lance le nouvel installeur, rouvre OBS. Tes réglages et tes clips "
             "sont gardés.\nTo update: close OBS, run the new installer, reopen OBS. Your settings and clips "
             "are kept.")
    links = []
    if download_url:
        links.append(f"📥 **Télécharger · Download** : <{download_url}>")
    if DOWNLOAD_FOLDER and DOWNLOAD_FOLDER != download_url:
        links.append(f"📁 Toutes les versions · All versions : <{DOWNLOAD_FOLDER}>")
    if links:
        howto = "\n".join(links) + "\n\n" + howto
    # pas de flag SUPPRESS_EMBEDS : il masquerait aussi nos encadrés ; le lien entre <> n'a déjà pas d'aperçu
    return {"content": howto, "embeds": embeds, "allowed_mentions": {"parse": []}, "username": "Peeko"}


def valid_link(url: str) -> bool:
    """Un vrai lien https (Discord refuse l'annonce entière si le lien d'un encadré est invalide)."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    host = parts.hostname or ""
    return (parts.scheme == "https" and "." in host and ".." not in host and not host.startswith(".")
            and " " not in url and "{" not in url and len(url) <= 2000)


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def webhook_for(target: str) -> str:
    url = os.environ.get(TARGETS[target]["env"]) or load_json(WEBHOOKS).get(target, "")
    if not url:
        sys.exit(f"Pas de webhook pour {TARGETS[target]['label']} : lance d'abord « python community/announce.py --setup ».")
    if not url.startswith(WEBHOOK_PREFIXES):
        sys.exit(f"L'adresse du webhook {TARGETS[target]['label']} n'est pas une adresse de webhook Discord.")
    return url


def setup() -> None:
    saved = load_json(WEBHOOKS)
    print("Dans Discord : clic droit sur le salon › Modifier le salon › Intégrations › Webhooks › Nouveau webhook ›\n"
          "Copier l'URL du webhook. Colle-la ci-dessous (invisible pendant la saisie). Entrée vide = ne pas changer.")
    for target, info in TARGETS.items():
        url = getpass.getpass(f"Webhook de {info['label']} : ").strip()
        if not url:
            continue
        if not url.startswith(WEBHOOK_PREFIXES):
            sys.exit("Ce n'est pas une adresse de webhook Discord (elle commence par https://discord.com/api/webhooks/).")
        saved[target] = url
    WEBHOOKS.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    print(f"Enregistré dans {WEBHOOKS.name} (ignoré par git) : {', '.join(TARGETS[t]['label'] for t in saved) or 'rien'}.")


def post(url: str, message: dict) -> None:
    req = urllib.request.Request(url + "?wait=true", data=json.dumps(message).encode(), method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "DiscordBot (https://discord.com, 1.0) peeko-announce"})
    try:
        with urllib.request.urlopen(req, timeout=30):
            pass
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        if exc.code in (401, 404):
            sys.exit("Discord ne connaît pas ce webhook (supprimé ?) : recrée-le, puis relance avec --setup.")
        if '"embeds"' in detail:
            sys.exit(f"Discord a refusé le contenu de l'annonce ({detail}). Vérifie le lien de téléchargement, "
                     "puis lance avec --dry-run pour relire le message.")
        sys.exit(f"Discord a refusé l'annonce ({exc.code}) : {detail}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # emoji dans la console Windows
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Annonce une nouvelle version de Peeko sur Discord.")
    parser.add_argument("--setup", action="store_true", help="enregistre les adresses des webhooks")
    parser.add_argument("--test", action="store_true", help="poste dans #versions-test au lieu de #annonces")
    parser.add_argument("--download-url", default="", help="lien de l'installeur (sinon celui de site/version.json)")
    parser.add_argument("--dry-run", action="store_true", help="affiche l'annonce sans la poster")
    parser.add_argument("--force", action="store_true", help="reposte même si cette version a déjà été annoncée")
    args = parser.parse_args(argv)

    if args.setup:
        setup()
        return 0

    version = current_version()
    french, english = release_notes(version)
    download = args.download_url or str(load_json(SITE_VERSION).get("url", ""))
    if download and not valid_link(download):
        if args.download_url:
            parser.error(f"lien de téléchargement invalide : {download} (il faut le vrai lien complet, en https://)")
        download = ""  # {{DOWNLOAD_URL}} pas encore rempli sur le site
    target = "versions-test" if args.test else "annonces"
    message = build_message(version, french, english, download, args.test)

    print(f"Peeko {version} → {TARGETS[target]['label']}\n")
    print(message["content"] + "\n")
    for embed in message["embeds"]:
        print(f"[{embed['title']}]\n{embed['description']}\n")
    if not download:
        print("(Pas de lien de téléchargement : ajoute --download-url https://… pour en mettre un.)\n")
    if args.dry_run:
        print("Simulation : rien n'a été posté.")
        return 0

    announced = load_json(ANNOUNCED)
    if version in announced.get(target, []) and not args.force:
        print(f"Peeko {version} a déjà été annoncé dans {TARGETS[target]['label']}. Ajoute --force pour reposter.")
        return 1
    post(webhook_for(target), message)
    announced.setdefault(target, []).append(version)
    ANNOUNCED.write_text(json.dumps(announced, indent=2), encoding="utf-8")
    print(f"Annonce postée dans {TARGETS[target]['label']} ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
