# Peeko — Roadmap

Plugin OBS (Windows) qui détecte les moments forts d'un live Kick, les monte en vidéos verticales
(Shorts / Reels / TikTok) après le live, et les publie après validation du streamer.
Usage privé (moi + amis), 100 % gratuit, 100 % local.

## Décisions validées

| Sujet | Décision |
|---|---|
| Forme | Vrai plugin OBS (`.dll`) avec son onglet (dock) dans OBS |
| Enregistrement | **Canevas vertical propre à Peeko** (1080×1920) avec son propre Replay Buffer en mémoire. Rien n'est écrit sur le disque, sauf les moments détectés (pas d'enregistrement des 4 h) |
| Durée avant le pic | 15 s avant le pic |
| Disposition | Jeu : caméra en haut, jeu en bas. « Just Chatting » : tout l'écran |
| Caméra / jeu | Choisis **par source OBS** (pas de dessin à la main). Chaque source est rendue seule, donc la webcam posée sur la capture n'apparaît pas en double dans la partie jeu |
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
│   - canevas vertical 9:16 + son Replay Buffer                │
│   - raccourci clavier « Clip ! »                             │
│   - niveau audio du micro (en temps réel)                    │
│   - lance / arrête le moteur                                 │
└───────────────┬──────────────────────────────────────────────┘
                │ stdin / stdout du moteur (une ligne JSON par message,
                │ pas de réseau, rien à activer dans OBS)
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

### Fonctionnement de la capture (canevas vertical + Replay Buffer)

- Peeko crée son **propre canevas 1080×1920** (API multi-canevas d'OBS 31+). Il y suit la scène active d'OBS :
  - scène « jeu » : la source caméra seule en haut et la source jeu seule en bas, chacune recadrée pour remplir sa zone ;
  - scène « plein écran » : toute la scène, sur fond flouté ou recadrée au centre ;
  - scène « ignorée » : pas d'image.
- Ce canevas a son propre encodeur et son propre Replay Buffer, qui garde les **3 dernières minutes** en mémoire vive
  (environ 150 Mo de RAM à 6 Mb/s). Le Replay Buffer principal d'OBS n'est pas touché.
- Coût : un deuxième encodage vidéo pendant le live. Il est léger sur un GPU (NVENC chez NVIDIA, AMF chez AMD) et lourd sur le processeur.
- Quand un moment fort est détecté, Peeko attend environ 30 s (pour avoir la suite), puis écrit ce buffer sur le disque :
  un fichier vertical de 3 min environ (environ 150 Mo).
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
- Réglages : chaîne Kick et dossier des clips. Le raccourci clavier passe au Sprint 2, dans les raccourcis d'OBS.
- Choisir la source OBS **caméra** et la source **jeu** de chaque scène « jeu ». Suggestion automatique et aperçu 9:16.
- Associer chaque scène OBS à une disposition (jeu, plein écran ou ignorer).
- ✅ Fini quand : les réglages sont sauvegardés et rechargés au redémarrage d'OBS.

#### Bilan du Sprint 1
- **Plugin** (`plugin/src`) :
  - `engine-bridge` lance le moteur, sans fenêtre de console, et le relance jusqu'à 3 fois s'il plante. Il copie ses logs dans le log d'OBS.
  - `obs-api` fournit l'état d'OBS, les scènes, les sources d'une scène (position calculée par OBS) et la capture d'une scène ou d'une source seule.
- **Moteur** (`engine/`) :
  - Serveur aiohttp sur `127.0.0.1` uniquement, avec un jeton aléatoire exigé par l'API et l'en-tête Host vérifié.
  - Réglages dans `plugin_config/peeko/settings.json`. Le moteur s'arrête quand OBS ferme son entrée standard.
- **Développement** :
  - `plugin\install-dev.ps1` écrit `dev.json` pour que le plugin lance le moteur du dépôt.
  - `engine\tools\fake_obs.py` simule OBS pour travailler sur l'interface sans OBS.
  - 36 tests : `engine\.venv\Scripts\python.exe -m pytest` dans `engine/`.
- **Changement en cours de sprint** :
  - Le dessin des zones à la main est abandonné : on choisit une source OBS.
  - Raison : la webcam posée sur une capture d'écran apparaissait en double dans la partie jeu. Avec des sources rendues séparément, elle n'y est plus.

### Sprint 2 — Capture verticale
- Canevas vertical 1080×1920 de Peeko (voir « Fonctionnement de la capture »). Il suit la scène active selon les réglages du Sprint 1.
- Encodeur et Replay Buffer propres à ce canevas. Ils démarrent avec le live et s'arrêtent à la fin. Encodeur GPU si disponible.
- Raccourci clavier « Clip ! », réglable dans Paramètres > Raccourcis d'OBS. Il sauvegarde le buffer avec un fichier d'infos (heure du pic, raison, scène).
- Un dossier par live.
- ✅ Fini quand : pendant un live test, le raccourci produit des clips verticaux sans webcam en double, et l'impact sur les performances est mesuré.

#### Avancement du Sprint 2 (code écrit, à valider dans le vrai OBS)
- **Plugin** :
  - `vertical-capture` crée un canevas privé 1080×1920 (`obs_canvas_create_private`) et suit la scène active : caméra et jeu ajoutés seuls (avec le recadrage fait dans OBS), ou toute la scène en plein écran.
  - `peeko-view` est une source cachée qui affiche une scène, nette ou floutée (effet `data/effects/peeko-blur.effect`). Aucun filtre n'est ajouté aux sources du streamer.
  - Encodeur choisi dans l'ordre NVENC → AMD AMF → Quick Sync → x264 : le premier qui démarre est gardé. Replay Buffer de 3 min en MP4, audio AAC du mix principal.
  - Raccourci « Peeko : Clip ! » dans les raccourcis d'OBS, sauvegardé avec la collection de scènes.
  - `getStatus` renvoie la charge d'OBS (processeur, images en retard) et celle du canevas vertical.
- **Moteur** (`capture.py`) :
  - Démarre et arrête la capture avec le live (option), ou à la main avec « Démarrer un test ».
  - Un dossier par session : `<dossier des clips>\AAAA-MM-JJ HHhMM live\`, avec `session.json` et `perf.csv` (mesure toutes les 5 s).
  - Un moment fort attend 30 s puis écrit le buffer. Les moments proches partagent un fichier. À côté de chaque vidéo, un `.json` donne les moments et leur position (`seconds_before_end`).
  - Les moments en attente sont écrits avant l'arrêt de la capture.
- **Interface** : carte « Capture verticale » (état, encodeur, bouton ✂ Clip !, dernières vidéos, charge).
- 50 tests. Testé avec `fake_obs.py`.
- **Test dans le vrai OBS (23/11/2026, PC Ryzen 7 5800H + Radeon intégrée, hors live)** :
  - L'encodeur AMD AMF démarre sur le canevas vertical (encodage sur la carte graphique).
  - La vidéo MP4 est verticale, avec la webcam seule en haut et la capture d'écran seule en bas.
  - Le moment a été écrit 30 s après le clic, comme prévu.
  - Charge mesurée : processeur d'OBS autour de 2 %, rendu en 1 ms environ, 0 image en retard et 0 image sautée sur 1 201.
- **Reste à faire** : un live test avec le raccourci clavier, pour mesurer la charge avec deux encodages en même temps (stream + vertical).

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
- Coupe dans le fichier vertical du Sprint 2 : 15 s avant le pic, fin réglable (durée cible 30 à 45 s).
  La disposition est déjà faite pendant le live par le canevas vertical.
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
- Recadrer à l'intérieur d'une source (zoomer sur le visage dans la webcam, par exemple).

## Réponses aux questions ouvertes
- Langue : **derja tunisienne** pour l'instant.
- Matériel : la plupart des streamers ont une carte **NVIDIA**. Le PC de dev n'en a pas (Ryzen 7 5800H), donc il faut prévoir un mode processeur, plus lent.
- PC allumé pour les publications programmées : **accepté**.
