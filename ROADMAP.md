# Peeko — Roadmap

Plugin OBS (Windows) qui détecte les moments forts d'un live Kick, les monte en vidéos verticales
(Shorts / Reels / TikTok) après le live, et les publie après validation du streamer.
Usage privé (moi + amis), 100 % gratuit, 100 % local.

## Décisions validées

| Sujet | Décision |
|---|---|
| Forme | Vrai plugin OBS (`.dll`) avec son onglet (dock) dans OBS |
| Enregistrement | **Replay Buffer** d'OBS : rien n'est écrit sur le disque, sauf les moments détectés (pas d'enregistrement des 4 h) |
| Durée avant le pic | 15 s avant le pic |
| Disposition | Jeu : caméra en haut, jeu en bas. « Just Chatting » : tout l'écran |
| Sous-titres | Oui, incrustés. Derja / arabe → traduits en anglais, sinon langue d'origine (FR / EN) |
| Habillage | Nom de la chaîne du streamer sur la vidéo |
| Déclencheurs | Rires et pics dans le chat + pics audio + clips Kick des viewers + raccourci clavier |
| Plateformes de live | Kick d'abord, Twitch / YouTube Live plus tard |
| Montage | Après la fin du live |
| Validation | Liste des clips après le live : Oui (programmer) / Non (supprimer) |
| Titres / hashtags | Générés par IA locale gratuite, modifiables |
| Publication | Sur toutes les plateformes connectées, **programmée** |
| OS | Windows uniquement |
| Budget | 0 € : aucun service payant, aucun serveur |

## Architecture

```
┌──────────────────────── OBS Studio ─────────────────────────┐
│  peeko.dll  (plugin C++)                                     │
│   - onglet Peeko (dock navigateur → UI web locale)           │
│   - début / fin du live, scène active                        │
│   - Replay Buffer : activation auto + sauvegarde à la demande│
│   - raccourci clavier « Clip ! »                             │
│   - niveau audio du micro (en temps réel)                    │
│   - lance / arrête le moteur                                 │
└───────────────┬──────────────────────────────────────────────┘
                │ WebSocket localhost
┌───────────────▼──────────────────────────────────────────────┐
│  peeko-engine.exe  (Python packagé, livré avec le plugin)    │
│   - chat Kick + clips Kick → score « moment fort »           │
│   - montage ffmpeg 9:16                                      │
│   - sous-titres (faster-whisper) + traduction                │
│   - titres / hashtags (LLM local via Ollama)                 │
│   - UI web de l'onglet (réglages, liste de validation)       │
│   - file de publication programmée                           │
└──────────────────────────────────────────────────────────────┘
```

Pourquoi deux morceaux : l'intégration OBS (hotkey, Replay Buffer, audio, onglet) se fait en C++,
mais la vidéo, l'IA et les API web se font beaucoup plus simplement en Python. L'installeur
livre les deux : pour l'utilisateur, c'est un seul plugin.

### Fonctionnement de la capture (Replay Buffer)

- OBS garde en permanence les **3 dernières minutes** en mémoire vive (~150 Mo de RAM à 6 Mb/s).
- Quand un moment fort est détecté, Peeko attend ~30 s (pour avoir la suite), puis demande à
  OBS d'écrire ce buffer sur le disque → un fichier de ~3 min (~150 Mo).
- La marge de 3 min couvre aussi les clips Kick, qui arrivent avec du retard (latence du stream).
- Après le montage et la validation, les fichiers bruts sont supprimés.
- Un live de 4 h avec 15 moments = ~2 Go temporaires, et pas ~10 Go+ pour tout le live.

## Sprints

Chaque sprint dure environ 1 à 2 semaines et se termine par quelque chose de testable.

### Sprint 0 — Fondations et tests de faisabilité
- Environnement de build Windows (Visual Studio 2022, CMake, obs-plugintemplate).
- Plugin « hello world » chargé dans OBS, avec un onglet vide.
- **Test critique 1** : faster-whisper sur 3 ou 4 extraits réels en derja → qualité de la transcription et de la traduction ?
- **Test critique 2** : connexion au chat Kick en lecture.
- **Test critique 3** : étude des options de publication (voir sprint 8).
- ✅ Fini quand : l'onglet s'affiche dans OBS et on a un verdict sur chaque test critique.

#### Bilan du Sprint 0 (23/11/2026)

| Point | Statut | Détail |
|---|---|---|
| Build du plugin | ✅ | `plugin/` (obs-plugintemplate, SDK OBS 31.1.1), compilé sans avertissement avec VS 2022. Installation : `plugin\install-dev.ps1` |
| Onglet dans OBS | ✅ | Testé dans OBS 32.2.2. Nouvel emplacement OBS (pas « Legacy ») : `C:\ProgramData\obs-studio\plugins\peeko\peeko.dll` + `data\` |
| Interface web dans l'onglet | ✅ | `obs-browser` affiche `plugin/data/ui/index.html` dans l'onglet, JavaScript actif. Toute l'interface de Peeko pourra être faite en HTML |
| Chat Kick | ✅ | `spikes/kick_chat.py` : 60 messages en 45 s sur un vrai live, sans compte. Infos de chaîne, catégorie et clips récupérés |
| Whisper derja | ⚠️ faisable, qualité moyenne | Testé avec `large-v3`, sur processeur, sur 2 clips Kick de la chaîne (`spikes/fetch_kick_audio.py`). Détail ci-dessous |
| Publication | ✅ étude faite | Voir « Sprint 8 », mis à jour ci-dessous |

Ce qu'on a appris sur Kick :
- **Chat** : WebSocket Pusher non officiel (`chatrooms.<id>.v2`), lisible sans compte. Kick a changé la clé en octobre 2026 et migre vers Centrifugo, donc il faudra récupérer la clé de façon dynamique et prévoir un client Centrifugo.
- **API officielle** : les événements n'arrivent que par webhook, ce qui demande un serveur public. Elle n'est donc pas utilisable telle quelle.
- **Clips des viewers** : aucun événement en direct, seulement un polling de `/api/v2/channels/<slug>/clips` toutes les ~30 s. L'heure de début du clip n'est pas fournie. Il faut l'estimer : début ≈ `created_at - duration`.
- **Rires** : les emotes arrivent sous la forme `[emote:id:NOM]`. Les emotes KEKW personnalisées sont bien détectées. Un faux positif à corriger au Sprint 3 : `h{3,}` dans un nom d'emote (« …uhhhhh »).

Ce qu'on a appris sur Whisper et la derja tunisienne (faster-whisper 1.2.1, `large-v3`, Ryzen 7 5800H sans GPU) :
- **Transcription** : Whisper « réécrit » souvent la derja en arabe standard (`لقد ذهب`…). Il invente parfois sur la musique ou le chant.
- **Traduction directe en anglais** (`task=translate`) : le sens général passe sur les phrases courtes du jeu (« we'll catch him », « he's dead »). Elle est approximative ailleurs.
- **Vitesse sur processeur** : 1,2× à 8,6× la durée de l'audio. Environ 15 min pour 2 clips (108 s), traduction comprise. C'est trop lent pour 15 clips par live sur un PC sans GPU NVIDIA. Avec une carte NVIDIA, on attend 10 à 20× plus vite.
- **Pistes pour le Sprint 6** :
  - Transcrire, puis traduire avec un LLM local (meilleur contexte).
  - Tester `large-v3-turbo` (rapide, mais pas fait pour traduire).
  - Chercher des modèles affinés sur la derja.
  - Prévoir un mode « sans sous-titres » pour les PC sans GPU.
- PyAV doit rester `<16` avec faster-whisper 1.2.1 (`spikes/requirements.txt`).

### Sprint 1 — Onglet Peeko et moteur
- Le plugin lance `peeko-engine` et affiche son UI dans l'onglet.
- Réglages : chaîne Kick, raccourci clavier, dossier des clips.
- Définir les zones **caméra** et **jeu** en dessinant des rectangles sur une capture de l'écran OBS.
- Associer chaque scène OBS à une disposition (jeu ou plein écran).
- ✅ Fini quand : les réglages sont sauvegardés et rechargés au redémarrage d'OBS.

### Sprint 2 — Capture
- Replay Buffer activé automatiquement au lancement du live et coupé à la fin.
- Raccourci clavier « Clip ! » → sauvegarde le buffer + un fichier d'infos (heure du pic, raison, scène).
- Un dossier par live.
- ✅ Fini quand : pendant un live test, le raccourci produit des fichiers exploitables.

### Sprint 3 — Détection par le chat Kick
- Lecture du chat en direct.
- Score « rire » : `hhhh`, `ههههه`, `mdr`, `ptdr`, `lol`, `KEKW`, 😂 🤣 💀… (liste modifiable).
- Score « pic » : messages par seconde comparés à la moyenne des 2 dernières minutes.
- Détection des clips créés par les viewers sur Kick.
- Anti-doublon : deux pics proches = un seul moment.
- Enregistrement du chat de chaque live, pour pouvoir **rejouer** un live et régler les seuils sans streamer.
- ✅ Fini quand : sur un vrai live, les moments détectés correspondent aux vrais moments drôles.

### Sprint 4 — Détection audio
- Niveau sonore du micro (le streamer crie ou rit fort) → score audio.
- Score final = chat + audio + clips Kick + raccourci, avec un seuil réglable dans l'onglet.
- ✅ Fini quand : le score combiné détecte plus de bons moments et moins de faux positifs que le chat seul.

### Sprint 5 — Montage automatique 9:16 ⭐ premier jalon utilisable
- Coupe : 15 s avant le pic, fin réglable (durée cible 30 à 45 s).
- Disposition jeu : caméra en haut, jeu en bas (selon les zones du sprint 1). Just Chatting : plein écran recadré.
- Nom de la chaîne en surimpression.
- Export 1080×1920 avec ffmpeg (encodeur GPU si disponible).
- ✅ Fini quand : à la fin du live, un dossier contient des clips verticaux prêts à poster à la main.

### Sprint 6 — Sous-titres
- Transcription mot par mot (faster-whisper, en local).
- Derja / arabe → traduction en anglais. FR / EN → sous-titres dans la langue d'origine.
- Style « shorts » : gros texte, mot surligné, incrusté dans la vidéo.
- ✅ Fini quand : les sous-titres sont lisibles et à peu près justes sur des clips réels.

### Sprint 7 — Liste de validation et IA
- Après le live : liste des clips avec aperçu vidéo, raison de la détection et score.
- Boutons Oui / Non ; titre, description et hashtags modifiables.
- Titres et hashtags générés par un LLM local (Ollama), à partir des sous-titres.
- ✅ Fini quand : le streamer trie ses clips en quelques minutes.

### Sprint 8 — Publication programmée
Résultats de l'étude du Sprint 0. Ce sont des sources web à confirmer par un vrai test au début du sprint.

| Plateforme | Option retenue (0 €) | Pourquoi |
|---|---|---|
| YouTube Shorts | **API officielle**, un projet Google Cloud, app passée « In production » sans vérification | D'après le journal de l'API (02/11/2026), les uploads des projets non vérifiés ne sont plus forcés en privé. Environ 100 uploads par jour. `publishAt` permet une programmation native. Le mode « Testing » fait expirer la connexion au bout de 7 jours |
| TikTok | **Zernio** (ex-Late, gratuit pour 2 comptes connectés, API, upload local, programmation) | L'API TikTok sans audit ne publie qu'en privé, et TikTok refuse d'auditer les apps « à usage privé » |
| Instagram Reels | **Zernio** (2e compte gratuit) | L'API Meta avec Instagram Login demande une URL publique pour la vidéo |

- **Plan B TikTok** : upload dans les brouillons (scope `video.upload`), le streamer publie depuis l'app. À tester sans audit.
- **Plan B Instagram** : app Meta personnelle en mode développement, avec les streamers comme testeurs, et Facebook Login for Business pour l'upload resumable.
- **Programmation** : Peeko garde une file locale et publie à l'heure prévue, PC allumé. YouTube et Zernio savent aussi programmer eux-mêmes.
- **Risque** : l'offre gratuite de Zernio est récente et peut changer. Il faut garder une architecture « un connecteur par plateforme » pour pouvoir changer de service.
- ✅ Fini quand : un clip validé est publié (ou programmé) sur au moins une plateforme sans manip manuelle.

### Sprint 9 — Installeur et partage avec les amis
- Installeur Windows : plugin + moteur + ffmpeg + téléchargement des modèles IA au premier lancement.
- Guide de connexion des comptes.
- Logs et bouton « envoyer un rapport de bug ».
- ✅ Fini quand : un ami installe Peeko seul et fait un live avec.

## Plus tard
- Twitch et YouTube Live comme sources.
- Détection du rire par un modèle audio (pas seulement le volume).
- Deuxième sortie verticale native (meilleure qualité pour la caméra qu'un recadrage).

## Réponses aux questions ouvertes
- Langue : **derja tunisienne** pour l'instant.
- Matériel : la plupart des streamers ont une carte **NVIDIA**. Le PC de dev n'en a pas (Ryzen 7 5800H), donc il faut prévoir un mode processeur, plus lent.
- PC allumé pour les publications programmées : **accepté**.
