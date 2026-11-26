"""Prépare le serveur Discord de la communauté Peeko : rôles, catégories, salons, forums, messages d'accueil.

Utilisation (Python 3.10+, aucune dépendance) :
    python community/discord_setup.py                 # crée ce qui manque
    python community/discord_setup.py --dry-run       # montre ce qui serait fait, sans rien changer
    python community/discord_setup.py --download-url https://… --site-url https://…

Le jeton du bot est lu dans la variable d'environnement DISCORD_BOT_TOKEN, sinon demandé (saisie masquée).
Il n'est jamais affiché ni écrit sur le disque.

On peut relancer le script autant de fois qu'on veut : ce qui existe déjà (même nom) est réutilisé et mis à
jour, jamais dupliqué. Un salon existant du même nom (par ex. le « général » créé par Discord) est déplacé
dans la bonne catégorie. Le script ne supprime jamais rien.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("PEEKO_DISCORD_API", "https://discord.com/api/v10")  # surchargé par les tests

BUYMEACOFFEE = "https://buymeacoffee.com/0.bach"
DOWNLOAD_FOLDER = "https://drive.google.com/drive/folders/1cwAAWtwbU1LgPNJVpAZpcuikQEuUeDTH?usp=sharing"  # dossier Google Drive public avec tous les installeurs
BAKCHICH = "https://ba9chich.com/fr/bach"

# --- permissions Discord (bits) ---
CREATE_INSTANT_INVITE = 1 << 0
KICK_MEMBERS = 1 << 1
BAN_MEMBERS = 1 << 2
ADD_REACTIONS = 1 << 6
VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
MANAGE_MESSAGES = 1 << 13
EMBED_LINKS = 1 << 14
ATTACH_FILES = 1 << 15
READ_MESSAGE_HISTORY = 1 << 16
MENTION_EVERYONE = 1 << 17
CONNECT = 1 << 20
SPEAK = 1 << 21
MUTE_MEMBERS = 1 << 22
MOVE_MEMBERS = 1 << 24
CHANGE_NICKNAME = 1 << 26
MANAGE_NICKNAMES = 1 << 27
MANAGE_THREADS = 1 << 34
CREATE_PUBLIC_THREADS = 1 << 35
CREATE_PRIVATE_THREADS = 1 << 36
SEND_MESSAGES_IN_THREADS = 1 << 38
MODERATE_MEMBERS = 1 << 40

WRITE = SEND_MESSAGES | CREATE_PUBLIC_THREADS | CREATE_PRIVATE_THREADS | SEND_MESSAGES_IN_THREADS

TEXT, CATEGORY, ANNOUNCEMENT, FORUM = 0, 4, 5, 15

# --- rôles, du plus haut au plus bas ---
ROLES = [
    {"name": "Modo", "color": 0x6FCF8E, "hoist": True, "mentionable": True,
     "permissions": KICK_MEMBERS | BAN_MEMBERS | MODERATE_MEMBERS | MANAGE_MESSAGES | MANAGE_THREADS
     | MANAGE_NICKNAMES | MUTE_MEMBERS | MOVE_MEMBERS},
    {"name": "Testeur", "color": 0x5DADE2, "hoist": True, "mentionable": True, "permissions": 0},
    {"name": "Streamer", "color": 0xB39DDB, "hoist": False, "mentionable": False, "permissions": 0},
    {"name": "Soutien", "color": 0xF5C26B, "hoist": False, "mentionable": False, "permissions": 0},
]

# Accès d'une catégorie : "public", "readonly" (lecture seule), ou la liste des rôles qui la voient.
LAYOUT = [
    ("📌 BIENVENUE", "public", [
        {"name": "règles", "type": TEXT, "access": "readonly",
         "topic": "Les règles du serveur · Server rules"},
        {"name": "annonces", "type": ANNOUNCEMENT, "access": "readonly",
         "topic": "Nouvelles versions de Peeko · New Peeko releases"},
        {"name": "commencer-ici", "type": TEXT, "access": "readonly",
         "topic": "Télécharger, installer et configurer Peeko · Download, install and set up Peeko"},
    ]),
    ("💬 COMMUNAUTÉ", "public", [
        {"name": "général", "type": TEXT, "topic": "On parle de tout · General chat"},
        {"name": "derja", "type": TEXT, "topic": "Les streamers tunisiens, ahla bikom 🇹🇳"},
        {"name": "english", "type": TEXT, "topic": "English-speaking streamers"},
        {"name": "vos-clips", "type": TEXT,
         "topic": "Montre les shorts faits avec Peeko · Show off the shorts you made with Peeko"},
    ]),
    ("🛠️ SUPPORT", "public", [
        {"name": "aide", "type": FORUM, "reaction": "👍",
         "topic": "Un post par problème. Dis ce que tu as fait, ce qui se passe, et ajoute une capture.\n"
                  "One post per problem: what you did, what happens, and a screenshot.",
         "tags": [("Installation", "📦", False), ("Modèles d'IA", "🧠", False), ("Capture", "🔴", False),
                  ("Montage", "🎬", False), ("Publication", "📤", False), ("Résolu", "✅", True)]},
        {"name": "bugs", "type": FORUM, "reaction": "🙋",
         "topic": "Clique sur « Signaler un bug » en bas de Peeko et joins le fichier zip à ton post.\n"
                  "Click “Report a bug” at the bottom of Peeko and attach the zip file to your post.",
         "tags": [("Besoin d'infos", "❓", True), ("Confirmé", "🐞", True), ("Corrigé", "✅", True)]},
        {"name": "idées", "type": FORUM, "reaction": "👍",
         "topic": "Une idée pour Peeko ? Un post par idée, vote avec 👍.\n"
                  "An idea for Peeko? One post per idea, vote with 👍.",
         "tags": [("Prévu", "📅", True), ("Fait", "✅", True), ("Pas prévu", "❌", True)]},
    ]),
    ("🧪 TESTEURS", ["Testeur", "Modo"], [
        {"name": "versions-test", "type": TEXT, "access": "readonly",
         "topic": "Versions de test à essayer avant tout le monde · Test builds"},
        {"name": "retours", "type": TEXT, "topic": "Vos retours sur les versions de test · Feedback"},
    ]),
    ("☕ SOUTIEN", "public", [
        {"name": "soutenir-peeko", "type": TEXT, "access": "readonly",
         "topic": "Peeko est gratuit · Peeko is free"},
    ]),
    ("🔒 STAFF", ["Modo"], [
        {"name": "modération", "type": TEXT,
         "topic": "Salon privé des modos (reçoit aussi les messages de Discord pour la communauté)"},
    ]),
]

COMMUNITY_ONLY = {ANNOUNCEMENT, FORUM}  # ces types exigent un serveur « Communauté »


def key(name: str) -> str:
    """Compare les noms sans emoji, espaces ni majuscules (Discord peut retoucher les noms)."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


class Discord:
    def __init__(self, token: str, dry_run: bool = False) -> None:
        self.token = token
        self.dry_run = dry_run
        self._fake_id = 0

    def call(self, method: str, path: str, body=None):
        if self.dry_run and method != "GET":
            self._fake_id += 1
            print(f"  (simulation) {method} {path}")
            return {"id": f"dry{self._fake_id}", **(body if isinstance(body, dict) else {})}
        data = json.dumps(body).encode() if body is not None else None
        for _ in range(6):
            req = urllib.request.Request(API + path, data=data, method=method, headers={
                "Authorization": f"Bot {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "DiscordBot (https://discord.com, 1.0) peeko-setup",
            })
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")
                if exc.code == 429:  # trop de requêtes : Discord dit combien attendre
                    wait = float(json.loads(text or "{}").get("retry_after", 1))
                    time.sleep(min(wait, 30) + 0.2)
                    continue
                if exc.code == 401:
                    sys.exit("Jeton refusé par Discord : recopie le jeton du bot (Bot › Reset Token).")
                raise SystemExit(f"Discord a refusé {method} {path} ({exc.code}) : {text[:400]}")
        raise SystemExit("Discord limite trop les requêtes : réessaie dans une minute.")


def overwrites(access, guild_id: str, roles: dict[str, str]) -> list[dict]:
    """Traduit l'accès d'une catégorie ou d'un salon en droits Discord."""
    rules: list[dict] = []
    if access == "readonly":
        rules.append({"id": guild_id, "type": 0, "allow": str(ADD_REACTIONS), "deny": str(WRITE)})
        if "Modo" in roles:
            rules.append({"id": roles["Modo"], "type": 0, "allow": str(WRITE), "deny": "0"})
    elif isinstance(access, list):
        rules.append({"id": guild_id, "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)})
        for name in access:
            if name in roles:
                rules.append({"id": roles[name], "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"})
    return rules


def merge(*groups: list[dict]) -> list[dict]:
    """Combine les droits de la catégorie et ceux du salon (le salon complète la catégorie)."""
    merged: dict[str, dict] = {}
    for group in groups:
        for rule in group:
            cur = merged.setdefault(rule["id"], {"id": rule["id"], "type": rule["type"], "allow": 0, "deny": 0})
            allow, deny = int(rule["allow"]), int(rule["deny"])
            cur["allow"] = (cur["allow"] & ~deny) | allow
            cur["deny"] = (cur["deny"] & ~allow) | deny
    return [{**r, "allow": str(r["allow"]), "deny": str(r["deny"])} for r in merged.values()]


class Setup:
    def __init__(self, api: Discord, guild_id: str, download_url: str, site_url: str) -> None:
        self.api = api
        self.guild_id = guild_id
        self.download_url = download_url
        self.site_url = site_url.rstrip("/")
        self.roles: dict[str, str] = {}
        self.channels: dict[str, dict] = {}  # nom du plan -> salon
        self.existing: list[dict] = []
        self.created = 0

    # --- rôles ---
    def ensure_roles(self) -> None:
        existing = {r["name"].lower(): r for r in self.api.call("GET", f"/guilds/{self.guild_id}/roles")}
        for spec in ROLES:
            role = existing.get(spec["name"].lower())
            body = {**spec, "permissions": str(spec["permissions"])}
            if role is None:
                print(f"+ rôle {spec['name']}")
                role = self.api.call("POST", f"/guilds/{self.guild_id}/roles", body)
                self.created += 1
            self.roles[spec["name"]] = role["id"]

    def order_roles(self) -> None:
        """Range Modo > Testeur > Streamer > Soutien, en échangeant seulement leurs places actuelles."""
        if self.api.dry_run:
            return
        roles = {r["id"]: r for r in self.api.call("GET", f"/guilds/{self.guild_id}/roles")}
        ours = [roles[self.roles[s["name"]]] for s in ROLES if self.roles.get(s["name"]) in roles]
        slots = sorted((r["position"] for r in ours), reverse=True)
        wanted = [{"id": r["id"], "position": pos} for r, pos in zip(ours, slots)]
        if all(roles[w["id"]]["position"] == w["position"] for w in wanted):
            return
        try:
            self.api.call("PATCH", f"/guilds/{self.guild_id}/roles", wanted)
        except SystemExit:
            print("  ! Impossible de ranger les rôles : glisse le rôle du bot tout en haut des rôles, "
                  "ou range Modo > Testeur > Streamer > Soutien à la main.")

    # --- salons ---
    def load_channels(self) -> None:
        self.existing = self.api.call("GET", f"/guilds/{self.guild_id}/channels")

    def find(self, name: str, kind: int) -> dict | None:
        if name in self.channels:
            return self.channels[name]
        return next((c for c in self.existing if c.get("type") == kind and key(c["name"]) == key(name)), None)

    def ensure_channel(self, spec: dict, parent: dict | None, rules: list[dict]) -> dict:
        body: dict = {"name": spec["name"], "type": spec["type"], "permission_overwrites": rules}
        if parent is not None:
            body["parent_id"] = parent["id"]
        if spec.get("topic"):
            body["topic"] = spec["topic"]
        if spec.get("tags"):
            body["available_tags"] = [{"name": n, "emoji_name": e, "moderated": m} for n, e, m in spec["tags"]]
        if spec.get("reaction"):
            body["default_reaction_emoji"] = {"emoji_name": spec["reaction"]}
        current = self.find(spec["name"], spec["type"])
        if current is not None:
            self.channels[spec["name"]] = current
            patch = {k: v for k, v in body.items() if k not in ("type", "available_tags")}
            if spec.get("tags"):  # garde les tags existants, ajoute seulement ceux qui manquent
                have = {t["name"] for t in current.get("available_tags") or []}
                extra = [t for t in body["available_tags"] if t["name"] not in have]
                if extra:
                    patch["available_tags"] = (current.get("available_tags") or []) + extra
            self.api.call("PATCH", f"/channels/{current['id']}", patch)
            current.update({k: v for k, v in patch.items()})
            return current
        label = {TEXT: "salon", CATEGORY: "catégorie", ANNOUNCEMENT: "salon d'annonces", FORUM: "forum"}[spec["type"]]
        print(f"+ {label} {spec['name']}")
        channel = self.api.call("POST", f"/guilds/{self.guild_id}/channels", body)
        self.channels[spec["name"]] = channel
        self.created += 1
        return channel

    def build(self, community: bool) -> None:
        """Premier passage : catégories et salons texte. Second (serveur Communauté) : forums et annonces."""
        for title, access, children in LAYOUT:
            cat_rules = overwrites(access, self.guild_id, self.roles)
            if community:
                category = self.channels[title]
            else:
                category = self.ensure_channel({"name": title, "type": CATEGORY}, None, cat_rules)
            for spec in children:
                if (spec["type"] in COMMUNITY_ONLY) != community:
                    continue
                rules = merge(cat_rules, overwrites(spec.get("access", "public"), self.guild_id, self.roles))
                self.ensure_channel(spec, category, rules)

    def order_channels(self) -> None:
        """Remet catégories et salons dans l'ordre du plan."""
        moves, cat_pos = [], 0
        for title, _access, children in LAYOUT:
            cat = self.channels.get(title)
            if cat is None:
                continue
            moves.append({"id": cat["id"], "position": cat_pos})
            cat_pos += 1
            for i, spec in enumerate(children):
                ch = self.channels.get(spec["name"])
                if ch is not None:
                    moves.append({"id": ch["id"], "position": i})  # la catégorie est déjà posée salon par salon
        ours = {m["id"] for m in moves}
        for other in self.existing:  # les catégories créées par Discord passent après les nôtres
            if other.get("type") == CATEGORY and other["id"] not in ours:
                moves.append({"id": other["id"], "position": cat_pos})
                cat_pos += 1
        if moves:
            self.api.call("PATCH", f"/guilds/{self.guild_id}/channels", moves)

    # --- serveur Communauté ---
    def enable_community(self) -> bool:
        guild = self.api.call("GET", f"/guilds/{self.guild_id}")
        if "COMMUNITY" in guild.get("features", []):
            return True
        print("+ active le mode Communauté (forums, salon d'annonces, écran d'accueil)")
        self.api.call("PATCH", f"/guilds/{self.guild_id}", {
            "features": sorted(set(guild.get("features", [])) | {"COMMUNITY"}),
            "rules_channel_id": self.channels["règles"]["id"],
            "public_updates_channel_id": self.channels["modération"]["id"],
            "verification_level": max(int(guild.get("verification_level", 0)), 1),  # e-mail vérifié
            "explicit_content_filter": 2,  # analyse les médias de tous les membres
            "default_message_notifications": 1,  # notifications : mentions seulement
            "preferred_locale": "fr",
        })
        return True

    def welcome_screen(self) -> None:
        ids = {n: self.channels[n]["id"] for n in ("commencer-ici", "aide", "vos-clips", "derja")
               if n in self.channels}
        entries = [("commencer-ici", "Installer Peeko · Install Peeko", "📥"),
                   ("aide", "Un problème ? · Need help?", "🔧"),
                   ("vos-clips", "Tes meilleurs shorts · Your best shorts", "🎬"),
                   ("derja", "Streamers tunisiens", "💬")]
        self.api.call("PATCH", f"/guilds/{self.guild_id}/welcome-screen", {
            "enabled": True,
            "description": "Peeko : les meilleurs moments de tes lives en shorts verticaux, gratuitement.",
            "welcome_channels": [{"channel_id": ids[n], "description": d, "emoji_name": e}
                                 for n, d, e in entries if n in ids],
        })

    # --- messages ---
    def ch(self, name: str) -> str:
        return f"<#{self.channels[name]['id']}>" if name in self.channels else f"#{name}"

    def messages(self) -> dict[str, list[str]]:
        dl_fr = (f"Télécharge-le ici : <{self.download_url}>" if self.download_url
                 else f"Télécharge la dernière version dans {self.ch('annonces')}.")
        dl_en = (f"Download it here: <{self.download_url}>" if self.download_url
                 else f"Get the latest version in {self.ch('annonces')}.")
        guide_fr = f"\n📖 Guide complet : <{self.site_url}/guide-fr.html>" if self.site_url else ""
        guide_en = f"\n📖 Full guide: <{self.site_url}/guide.html>" if self.site_url else ""
        return {
            "règles": [
                "## 📜 Règles du serveur\n"
                "1. **Respect.** Pas d'insultes, de harcèlement, de racisme ni de discours haineux.\n"
                f"2. **Pas de spam ni de pub.** Tes clips vont dans {self.ch('vos-clips')} ; pas de pub en boucle "
                "pour ta chaîne, pas de MP non sollicités.\n"
                "3. **Pas de contenu NSFW, choquant ou piraté** (cracks, comptes volés…).\n"
                "4. **Pas de données perso.** Ne poste ni mot de passe, ni jeton, ni info privée, les tiennes "
                "comme celles des autres.\n"
                f"5. **Une question ?** Ouvre un post dans {self.ch('aide')} plutôt que d'écrire aux modos en MP.\n"
                "6. **Les modos ont le dernier mot.** Un souci ? Signale le message (clic droit › Applications › "
                "Signaler) ou mentionne un modo.\n\n"
                "Peeko est gratuit et fait par un streamer sur son temps libre : merci pour ta patience 🙏",
                "## 📜 Server rules\n"
                "1. **Be respectful.** No insults, harassment, racism or hate speech.\n"
                f"2. **No spam or self-promo.** Clips go in {self.ch('vos-clips')}; no repeated channel ads, "
                "no unsolicited DMs.\n"
                "3. **No NSFW, shocking or pirated content** (cracks, stolen accounts…).\n"
                "4. **No personal data.** Never post passwords, tokens or private info, yours or anyone else's.\n"
                f"5. **Got a question?** Open a post in {self.ch('aide')} instead of DMing the mods.\n"
                "6. **Mods have the final say.** Problem? Report the message (right-click › Apps › Report) "
                "or mention a mod.\n\n"
                "Peeko is free and made by a streamer in their spare time: thanks for your patience 🙏",
            ],
            "commencer-ici": [
                "## 👋 Bienvenue !\n"
                "**Peeko** est un plugin OBS gratuit qui transforme les meilleurs moments de tes lives en shorts "
                "verticaux 9:16 : capture, montage avec sous-titres, titres proposés par une IA. "
                "Tout tourne sur ton PC, rien n'est envoyé dans le cloud.\n\n"
                "**Il te faut** : Windows 10 ou 11 (64 bits) et OBS Studio 31 ou plus récent.\n\n"
                "**Installer**\n"
                f"1. {dl_fr}\n"
                "2. Ferme OBS, puis lance `Peeko-Setup.exe`. Si Windows affiche « Windows a protégé votre "
                "ordinateur » : *Informations complémentaires* › *Exécuter quand même* (Peeko n'est pas encore "
                "signé, c'est normal).\n"
                "3. Ouvre OBS › menu **Docks** › **Peeko**. Un assistant te guide au premier lancement.\n"
                "4. Dans **Réglages › Modèles d'IA**, télécharge les modèles (environ 1,5 Go pour les "
                "sous-titres, 4 Go pour les titres). Ça ne se fait qu'une fois."
                f"{guide_fr}\n\n"
                f"**Un problème ?** Ouvre un post dans {self.ch('aide')}.\n"
                f"**Un bug ?** Clique sur « Signaler un bug » en bas de Peeko et joins le zip dans {self.ch('bugs')}.\n"
                f"**Une idée ?** Propose-la dans {self.ch('idées')}.",
                "## 👋 Welcome!\n"
                "**Peeko** is a free OBS plugin that turns the best moments of your streams into vertical 9:16 "
                "shorts: capture, editing with subtitles, titles suggested by an AI. Everything runs on your PC, "
                "nothing is sent to the cloud.\n\n"
                "**You need** Windows 10 or 11 (64-bit) and OBS Studio 31 or later.\n\n"
                "**Install**\n"
                f"1. {dl_en}\n"
                "2. Close OBS, then run `Peeko-Setup.exe`. If Windows says “Windows protected your PC”: "
                "*More info* › *Run anyway* (Peeko isn't code-signed yet, that's expected).\n"
                "3. Open OBS › **Docks** menu › **Peeko**. A wizard guides you on first launch.\n"
                "4. In **Settings › AI models**, download the models (about 1.5 GB for subtitles, 4 GB for "
                "titles). You only do this once."
                f"{guide_en}\n\n"
                f"**Problem?** Open a post in {self.ch('aide')}.\n"
                f"**Bug?** Click “Report a bug” at the bottom of Peeko and attach the zip in {self.ch('bugs')}.\n"
                f"**Idea?** Share it in {self.ch('idées')}.",
            ],
            "soutenir-peeko": [
                "## ☕ Soutenir Peeko · Support Peeko\n"
                "Peeko est gratuit et fait par un streamer, sur son temps libre. S'il t'aide à sortir de bons "
                "clips, un petit soutien l'aide à continuer ♥\n"
                "Peeko is free and made by a streamer in their spare time. If it helps you make great clips, "
                "a small tip helps keep it going ♥\n\n"
                f"☕ Buy Me a Coffee : <{BUYMEACOFFEE}>\n"
                f"🇹🇳 Bakchich : <{BAKCHICH}>\n\n"
                "Après un don, envoie une capture à un modo pour recevoir le rôle **Soutien** 💛\n"
                "After a tip, send a screenshot to a mod to get the **Soutien** role 💛",
            ],
        }

    def post_messages(self, bot_id: str) -> None:
        for name, texts in self.messages().items():
            channel = self.channels.get(name)
            if channel is None:
                continue
            if not str(channel["id"]).startswith("dry"):
                history = self.api.call("GET", f"/channels/{channel['id']}/messages?limit=50") or []
                if any(m.get("author", {}).get("id") == bot_id for m in history):
                    continue  # déjà posté lors d'un passage précédent
            print(f"+ message d'accueil dans #{name}")
            for text in texts:
                assert len(text) <= 2000, (name, len(text))
                self.api.call("POST", f"/channels/{channel['id']}/messages",
                              {"content": text, "allowed_mentions": {"parse": []}, "flags": 1 << 2})


def pick_guild(api: Discord, wanted: str | None, app_id: str) -> str:
    guilds = api.call("GET", "/users/@me/guilds")
    invite = (f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot&permissions=8")
    if wanted:
        if not any(g["id"] == wanted for g in guilds):
            sys.exit(f"Le bot n'est pas sur ce serveur. Invite-le d'abord :\n  {invite}")
        return wanted
    if not guilds:
        sys.exit(f"Le bot n'est sur aucun serveur. Ouvre ce lien, choisis ton serveur, puis relance :\n  {invite}")
    if len(guilds) > 1:
        names = "\n".join(f"  {g['id']}  {g['name']}" for g in guilds)
        sys.exit(f"Le bot est sur plusieurs serveurs, précise lequel avec --guild :\n{names}")
    return guilds[0]["id"]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # la console Windows ne sait pas toujours afficher les emoji
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Prépare le serveur Discord de la communauté Peeko.")
    parser.add_argument("--guild", help="identifiant du serveur (seulement si le bot est sur plusieurs serveurs)")
    parser.add_argument("--download-url", default=DOWNLOAD_FOLDER, help="lien de téléchargement de l'installeur (https://…)")
    parser.add_argument("--site-url", default="", help="adresse du site de Peeko, pour le lien du guide")
    parser.add_argument("--dry-run", action="store_true", help="montre ce qui serait fait, sans rien changer")
    args = parser.parse_args(argv)
    for url in (args.download_url, args.site_url):
        if url and not url.startswith("https://"):
            parser.error(f"le lien doit commencer par https:// : {url}")

    token = os.environ.get("DISCORD_BOT_TOKEN") or getpass.getpass("Jeton du bot (invisible pendant la saisie) : ")
    token = token.strip()
    if not token:
        sys.exit("Aucun jeton.")
    api = Discord(token, dry_run=args.dry_run)
    me = api.call("GET", "/users/@me")
    app = api.call("GET", "/oauth2/applications/@me")
    guild_id = pick_guild(api, args.guild, app["id"])
    guild = api.call("GET", f"/guilds/{guild_id}")
    print(f"Serveur : {guild['name']}{'  (simulation, rien ne sera changé)' if args.dry_run else ''}")

    setup = Setup(api, guild_id, args.download_url, args.site_url)
    setup.ensure_roles()
    setup.load_channels()
    setup.build(community=False)
    setup.enable_community()
    setup.build(community=True)  # forums et salon d'annonces, permis seulement en mode Communauté
    setup.order_channels()
    setup.order_roles()
    setup.welcome_screen()
    setup.post_messages(me["id"])

    print(f"\nTerminé : {setup.created} élément(s) créé(s)." if setup.created else "\nTout était déjà en place.")
    if not args.dry_run:
        print("Tu peux maintenant retirer le bot du serveur (clic droit sur lui › Expulser) : il ne sert plus.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
