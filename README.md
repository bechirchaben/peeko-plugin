# Peeko

Plugin OBS Studio pour Windows qui repère tout seul les moments forts d'un live Kick et les transforme en
vidéos verticales prêtes pour YouTube Shorts, Instagram Reels et TikTok.

100 % gratuit, 100 % local : la détection, le montage, les sous-titres et l'IA tournent sur le PC du
streamer. Aucun service payant. Les vidéos partent directement du PC vers les plateformes que le streamer
connecte lui-même.

## Télécharger

L'installeur (plus de 8 Mo) est sur Google Drive :
**[dossier des installeurs Peeko](https://drive.google.com/drive/folders/1cwAAWtwbU1LgPNJVpAZpcuikQEuUeDTH?usp=sharing)**

Prérequis : Windows 10 ou 11, OBS Studio 31 ou plus récent. Une carte NVIDIA accélère beaucoup les
sous-titres, mais elle n'est pas obligatoire.

Aide, idées et nouvelles versions : [Discord de Peeko](https://discord.gg/ZXZQdCDD3h).

## Ce que fait Peeko

1. **Pendant le live**, Peeko enregistre en mémoire vive les 3 dernières minutes sur son propre canevas
   vertical 1080×1920. Il n'écrit sur le disque que les moments forts, jamais les heures de live.
2. **Un moment fort est détecté** par :
   - les rires et les pics de messages dans le chat Kick (`hhhh`, `ههههه`, `mdr`, `KEKW`, 😂…) ;
   - les pics de volume du micro (le streamer crie ou rit fort) ;
   - les clips créés par les viewers sur Kick ;
   - un raccourci clavier, un bouton dans le dock, ou la commande vocale « Peeko clip ».

   Ces signaux sont combinés en un score, avec un seuil réglable.
3. **Après le live**, chaque moment est monté en vidéo 9:16 :
   - scène de jeu : caméra en haut, jeu en bas, chaque source rendue seule (pas de webcam en double) ;
   - scène « Just Chatting » : plein écran ;
   - sous-titres incrustés (derja et arabe traduits en anglais, sinon langue d'origine) et nom de la chaîne.
4. **Le streamer trie** les clips dans le dock : garder ou jeter.
5. **Une IA locale** propose un titre et des hashtags (modifiables), puis le clip est publié sur les
   plateformes connectées.

## Architecture

```
┌──────────────────────── OBS Studio ──────────────────────────┐
│  peeko.dll  (plugin C++)                                      │
│   - dock Peeko (navigateur OBS → interface web locale)        │
│   - canevas vertical 9:16 + son propre Replay Buffer          │
│   - raccourci « Clip ! », niveau du micro, scène active        │
│   - lance et surveille le moteur                              │
└───────────────┬───────────────────────────────────────────────┘
                │ stdin / stdout (une ligne JSON par message)
┌───────────────▼───────────────────────────────────────────────┐
│  peeko-engine.exe  (Python, livré avec le plugin)             │
│   - chat et clips Kick → score « moment fort »                │
│   - montage ffmpeg 9:16                                       │
│   - sous-titres (faster-whisper) + traduction                 │
│   - titres et hashtags (LLM local)                            │
│   - interface du dock, file de publication                    │
└───────────────────────────────────────────────────────────────┘
```

L'intégration OBS (canevas, encodeur, Replay Buffer, raccourcis, audio) est en C++. La vidéo, l'IA et les
API web sont en Python, beaucoup plus simple pour ça. L'installeur livre les deux : pour l'utilisateur, c'est
un seul plugin.

## Structure du dépôt

| Dossier | Contenu |
|---|---|
| `plugin/` | Plugin OBS en C++ (basé sur obs-plugintemplate), interface du dock dans `plugin/data/` |
| `engine/` | Moteur Python : détection, montage, sous-titres, IA, publication, tests |
| `installer/` | Script de build et installeur Inno Setup |
| `site/` | Site public : guide, confidentialité, conditions, version disponible |
| `relay/` | Mini-serveur gratuit (Cloudflare Worker) qui garde le secret de l'app TikTok pour la connexion. Il ne stocke rien et ne voit jamais les vidéos |
| `community/` | Scripts du serveur Discord (annonce des nouvelles versions) |
| `spikes/` | Tests de faisabilité du Sprint 0 |
| `docs/` | Étapes de validation de l'app auprès de YouTube, TikTok et Instagram |

## Développement

Prérequis : Visual Studio 2022 (C++), CMake, Python 3.12+, Inno Setup 6 (pour l'installeur).

Moteur et tests :

```powershell
cd engine
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

Travailler sur l'interface sans OBS : `engine\tools\fake_obs.py` simule OBS.
Rejouer un live enregistré pour régler les seuils : `engine\tools\replay_live.py "<dossier du live>"`.

Installer le plugin de dev dans OBS (il lance alors le moteur du dépôt) :

```powershell
powershell -ExecutionPolicy Bypass -File plugin\install-dev.ps1
```

Construire l'installeur complet (résultat dans `dist\Peeko-Setup-<version>.exe`) :

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1
```

## Suivi

- [ROADMAP.md](ROADMAP.md) : décisions, architecture détaillée, avancement sprint par sprint.
- [CHANGELOG.md](CHANGELOG.md) : nouveautés de chaque version.

## Licence

GPL v2, comme OBS Studio et le modèle de plugin dont Peeko est parti (voir [plugin/LICENSE](plugin/LICENSE)).
