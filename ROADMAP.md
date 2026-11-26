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
| Déclencheurs | Rires et pics dans le chat + pics audio + clips Kick des viewers + raccourci clavier + commande vocale « Peeko clip » |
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

#### Avancement du Sprint 3 (code écrit, à valider sur un de tes lives)
- **Moteur** :
  - `kick_chat.py` lit le chat (Pusher, sans compte), avec reconnexion automatique. La clé publique peut être changée sans recompiler avec `PEEKO_KICK_PUSHER_KEY`.
  - `detector.py` calcule deux signaux sur les 10 dernières secondes. **Rires** : messages qui rient, envoyés par plusieurs viewers. **Pic** : plus de messages que d'habitude (comparés aux 2 minutes précédentes). Pas de pic dans les 30 premières secondes, le temps de connaître le débit habituel.
  - Le moment est placé 8 s avant le premier message de la vague (retard du stream et temps de réaction). Une même vague n'est comptée qu'une fois (pause de 45 s).
  - `chat_monitor.py` démarre avec la capture. Il enregistre `chat.jsonl` dans le dossier du live et surveille toutes les 30 s les clips Kick créés pendant la session. Un clip est placé au milieu de sa durée, 5 s avant sa création. Chaque moment détecté passe par la capture : même fichier si les moments sont proches. Score, messages et viewers sont dans le `.json` du clip.
  - La capture refuse les moments plus anciens que le buffer ou antérieurs au début de la capture. Ces refus sont listés comme « non capturé ».
- **Réglages** : détection activée ou non, sensibilité (basse, normale, haute), mots de rire en plus, clips Kick activés ou non.
- **Rejeu** : `engine\tools\replay_live.py "<dossier du live>" --chat high` affiche les moments qu'on aurait détectés (voir le Sprint 4).
- **Testé** : 90 tests. Avec le faux OBS branché sur le chat d'une vraie chaîne en direct, un pic réel a été détecté, le clip a été écrit, et le rejeu de `chat.jsonl` donne le même moment. Le format réel des clips Kick a été vérifié sur heyitsbach.
- **Reste à faire** : un vrai live de heyitsbach pour régler la sensibilité sur un chat en derja.

### Sprint 4 — Détection audio
- Niveau sonore du micro (le streamer crie ou rit fort) → score audio.
- Score final = chat + audio + clips Kick + raccourci, avec un seuil réglable dans l'onglet.
- ✅ Fini quand : le score combiné détecte plus de bons moments et moins de faux positifs que le chat seul.

#### Avancement du Sprint 4 (code écrit, à valider sur un de tes lives)
- **Plugin** : `audio-meter` mesure le niveau d'une source audio d'OBS 4 fois par seconde (RMS et crête en dBFS), sans filtre sur la source. Nouvelles méthodes : `getAudioSources` et `setAudioMeter`.
- **Moteur** :
  - `audio_detector.py` : le niveau habituel est la médiane de la parole sur 2 min (le silence ne compte pas). Un moment, c'est au moins 10 dB de plus (en sensibilité normale) pendant au moins 0,5 s. Il faut 10 s de parole avant de pouvoir juger. Un claquement bref est ignoré, et un long cri ne compte qu'une fois.
  - `judge.py` : regroupe les signaux proches (±20 s) et attend 20 s que le chat réagisse. Score combiné = Σ poids × score : rires du chat 1,0, pic du chat 0,7, micro 0,6, clip Kick 1,0. Chaque signal est plafonné à 3. Un moment est gardé si le score atteint le seuil (1,0 par défaut, réglable de 0,5 à 3). Les clips Kick, le raccourci et le bouton passent toujours.
  - Avec le seuil 1,0 : des rires dans le chat suffisent. Un pic de messages seul ou un cri seul doivent être forts, ou bien confirmés par l'autre signal.
  - `audio_monitor.py` : le micro est choisi dans l'onglet, ou trouvé automatiquement (capture audio d'entrée). Il est mesuré seulement pendant la capture et enregistré dans `audio.jsonl`.
  - Le nouveau seuil s'applique aussi aux moments en attente. À l'arrêt de la capture, les moments en attente sont jugés tout de suite.
- **Interface** :
  - carte « Moments forts » : seuil, et liste des moments retenus ou écartés avec leur score ;
  - carte « Micro » : état, niveau actuel et habituel, choix de la source, sensibilité.
- **Rejeu** : `engine\tools\replay_live.py "<dossier du live>" [--chat high] [--audio normal] [--threshold 1.0]` compare « chat seul » et « chat + micro » sur un live enregistré.
- **Testé** : 104 tests ; faux OBS avec un micro simulé (un cri toutes les 40 s). Le cri est écarté avec le seuil 1,0, puis capturé avec le seuil 0,8.
- **Ajout : commande vocale « Peeko clip »** (demandée pendant le sprint) :
  - Le plugin peut joindre le son du micro en 16 kHz mono à chaque mesure (`setAudioMeter {source, pcm: true}`).
  - Reconnaissance locale avec **Vosk** et le modèle `vosk-model-small-fr-0.22` (~42 Mo). Le modèle est téléchargé une fois dans `plugin_config/peeko/models`, puis tout fonctionne sans Internet.
  - Vosk ne cherche que quelques mots : « Peeko » n'est pas dans son vocabulaire, mais « pico » se prononce pareil. La commande compte seulement si « pico » est immédiatement suivi de « clip », à moins de 0,8 s.
  - L'heure du moment est celle du début de « pico ». Comme le raccourci, la commande passe toujours, et deux détections à moins de 5 s d'écart ne comptent qu'une fois.
  - Testé avec des phrases lues par la voix française de Windows : « Ah c'est trop drôle. Pico clip ! » est reconnue au bon moment. Deux phrases qui contiennent « clip » ou « pic » seuls ne déclenchent rien.
  - À vérifier avec ta vraie voix et ton accent (faux déclenchements, distance au micro).
- **Reste à faire** : installer le plugin (il a changé), puis un vrai live pour comparer « chat seul » et « chat + micro », et essayer « Peeko clip ».

### Sprint 5 — Montage automatique 9:16 ⭐ premier jalon utilisable
- Coupe dans le fichier vertical du Sprint 2 : 15 s avant le pic, fin réglable (durée cible 30 à 45 s).
  La disposition est déjà faite pendant le live par le canevas vertical.
- Nom de la chaîne en surimpression.
- Export 1080×1920 avec ffmpeg (encodeur GPU si disponible).
- ✅ Fini quand : à la fin du live, un dossier contient des clips verticaux prêts à poster à la main.

#### Avancement du Sprint 5 (code écrit, à valider après un de tes lives)
- **Outil** : **PyAV** (paquet Python qui contient les bibliothèques de ffmpeg) plutôt que ffmpeg.exe. Pas d'exécutable externe à télécharger. Les encodeurs NVENC, AMF, Quick Sync et x264 sont disponibles. Le texte est dessiné avec Pillow et mélangé directement dans l'image (PyAV n'a pas le filtre `drawtext`).
- **Découpe** (`montage.py`, `plan_clips`) :
  - moment automatique (chat, micro, clip Kick) : 15 s avant et 20 s après (réglable de 5 à 40 s) ;
  - raccourci et bouton : 10 s de plus avant, et fin 3 s après l'appui ;
  - commande vocale : 10 s de plus avant, et fin 0,3 s avant « Peeko clip » ;
  - les fenêtres qui se chevauchent sont fusionnées (60 s au maximum). Un moment avec moins de 6 s de vidéo autour est ignoré.
- **Rendu** (`render_clip`) : découpe à l'image près, nom de la chaîne (« kick.com/<chaîne> », ou texte libre) à la même place que dans l'aperçu de l'onglet, H.264 + AAC 160 kb/s. L'encodeur est le premier qui fonctionne parmi NVENC, AMF, Quick Sync et x264.
- **Automatique** (`editor.py`) : le montage se lance à la fin de chaque capture qui a des clips, ou avec le bouton « Monter la dernière capture ». Il se met en pause si une nouvelle capture démarre. Les clips vont dans `<dossier du live>\montés\` avec `montage.json` (statut `pending` pour la liste de validation du Sprint 7).
- **Piège Windows** : numpy, PyAV et Vosk doivent être chargés au démarrage du moteur (fil principal). Leur premier chargement depuis un fil secondaire bloquait le moteur.
- **Testé** : 120 tests, dont un vrai rendu sur une petite vidéo de synthèse. Sur ta vraie vidéo de test, 18 s de clip sont montées en 8,4 s avec AMD AMF. De bout en bout avec le faux OBS : capture, Clip !, arrêt, puis clip monté automatiquement.
- **Pour le Sprint 6** : faster-whisper 1.2.1 ne fonctionne pas avec PyAV ≥ 16 pour lire les fichiers. Il faudra lui passer l'audio déjà décodé (tableau numpy), ce qui évite le problème.
- **Retour du 24/11/2026** : le nom de la chaîne était en bas de l'image, sur un fond chargé, et dans la zone que TikTok, Reels et Shorts couvrent avec leurs boutons et la légende. Ensuite, à la demande du streamer : **badge « logo Kick + Kick : nom » juste sous la webcam**.
  - Pilule sombre avec le logo « K » officiel de Kick (forme de `static.kick.com/kick-logo-k.svg`, redessinée en polygone, donc nette à toutes les tailles), « Kick : » en vert et le nom en blanc.
  - Haut du badge à 1,2 % sous la webcam (d'après la part de la caméra de la scène du moment). En plein écran, à 9 % du haut.
  - Le champ « Nom » remplace le pseudo Kick ; s'il est vide, c'est le pseudo de la chaîne. L'aperçu 9:16 de l'onglet montre le même badge, à la même place.
- **Plateforme Kick ou Twitch** (réglage « Plateforme » de la carte Chaîne, champ `platform` + `twitch_login`) :
  - Twitch : badge violet Twitch (#9146FF), logo « Glitch » officiel en blanc (polygones de `Twitch_Glitch_Logo_Purple.svg`), texte « Twitch : nom » en blanc. Kick : badge sombre, logo et « Kick : » en vert.
  - Le chat Twitch n'est pas encore lu (état « Pas encore pour Twitch »). Le micro, la voix et le raccourci fonctionnent ; la lecture du chat Twitch reste dans « Plus tard ».
  - Retour du 24/11 (« l'option Twitch marche mal ») : le champ « Nom » du montage (« heyitsbach ») passait avant le nom Twitch, et les réglages du chat Kick restaient affichés en mode Twitch.
    - Le champ « Nom » est supprimé : le badge affiche toujours la chaîne écrite dans la carte Chaîne (pseudo Kick ou nom Twitch).
    - En mode Twitch, les réglages du chat Kick sont cachés. La chaîne Twitch s'enregistre avec un bouton et un « ✓ twitch.tv/nom ». La carte Montage annonce le badge exact.
- **Retour du 24/11/2026 (« le montage ne marche pas »)** : ✂ Clip ! pressé 1 s après le début d'un test de 18 s. Il n'y avait pas les 25 s avant prévues, donc le moment était ignoré, avec seulement un « Aucun moment » dans l'onglet.
  - Correction : s'il manque de la vidéo avant le moment, Peeko en prend plus après, et inversement. Le clip garde sa durée prévue tant que le fichier est assez long.
  - Un moment n'est ignoré que si le fichier a moins de 6 s de vidéo. L'onglet le dit alors clairement (« moment ignoré : moins de 6 s de vidéo »).
- **Reste à faire** : regarder les clips montés après un vrai live (découpe, son).

### Sprint 6 — Sous-titres
- Transcription mot par mot (faster-whisper, en local).
- Derja / arabe → traduction en anglais. FR / EN → sous-titres dans la langue d'origine.
- Style « shorts » : gros texte, mot surligné, incrusté dans la vidéo.
- ✅ Fini quand : les sous-titres sont lisibles et à peu près justes sur des clips réels.

#### Avancement du Sprint 6 (code écrit, à valider sur tes clips)
- **Mesures** sur le clip derja `clip_ouh_ye_layem` (37 s), traduction en anglais avec les mots horodatés, Ryzen 7 5800H sans GPU, int8 :

  | Modèle | Temps | × durée | Qualité |
  |---|---|---|---|
  | small | 16 s | 0,44 | invente (« I'll kill you ») |
  | **medium** | 40 s | 1,1 | proche de large-v3 (« he's dead », « we're going to chase him ») |
  | large-v3 | 251 s (+30 s de chargement) | 6,7 | la meilleure, trop lente sans carte NVIDIA |

  → réglage « auto » : **medium** sur processeur, **large-v3** avec une carte NVIDIA (float16).
- **Moteur** (`subtitles.py`) :
  - le son du clip est extrait avec PyAV (16 kHz mono), puis donné à faster-whisper sous forme de tableau numpy ;
  - la langue est détectée. En mode « auto », le français et l'anglais sont gardés, le reste (derja, arabe) est traduit en anglais ;
  - filtre VAD, et les segments « sans parole » sont ignorés.
- **Rendu** : groupes de 3 mots ou 18 caractères maximum, en majuscules (Segoe UI Black, contour noir), centrés à 66 % de la hauteur. Le mot prononcé est en vert Kick, ou violet clair pour Twitch. Chaque image de sous-titre est préparée une seule fois puis mélangée en YUV, comme le badge.
- **Fichiers** : un `.srt` à côté de chaque clip monté, et la transcription (langue, tâche, mots) dans `montage.json`. Elle servira aux titres du Sprint 7.
- **Réglages** (carte Montage) : sous-titres activés ou non, langue (auto / toujours anglais ; « langue parlée » retiré le 24/11), qualité (auto / rapide / équilibrée / maximale).
- **Testé** : 138 tests, et un rendu réel de 30 s de derja traduite (37,6 s de transcription avec medium).
- **Retour du 24/11/2026** :
  - en mode « langue parlée », la derja transcrite en arabe s'affichait en carrés : Segoe UI Black n'a pas l'alphabet arabe, et Pillow sans libraqm ne lie pas les lettres. Corrigé : `arabic-reshaper` + `python-bidi` (lettres liées, mots de droite à gauche, premier mot à droite) et police Tahoma Bold pour l'arabe ;
  - les sous-titres au milieu cachaient le jeu : nouveau réglage **Position**, par défaut **sous la webcam** (juste sous le badge de la chaîne, en haut de la zone de jeu), sinon bas de l'écran ou milieu.
- **Essai « derja écrite » (24/11/2026)** : la derja mélangée de français et d'anglais sort mal en mode « langue parlée ».
  - Whisper de base (medium), réglages testés sur un vrai clip : arabe forcé (arabe classique inventé), arabe + exemple de phrase mixte (mots chinois et polonais, boucles), français forcé (phrase française inventée), français + exemple en arabizi (charabia).
  - Modèles entraînés sur le tunisien, testés sur 2 clips : LinTO (`linagora/linto-asr-ar-tn-0.1`, Vosk, 4 fois plus rapide que la durée du clip) et Whisper small tunisien (`TheBiggyBang/whisper-small-tunisian-derja-ct2`, environ 2 fois plus lent que la durée du clip sur processeur). Vidéos de comparaison regardées puis supprimées.
  - **Décision** : aucun des deux n'est assez bon. Le mode « langue parlée » est **retiré**. La derja est toujours traduite en anglais ; le français et l'anglais restent tels quels. Un ancien réglage « original » repasse en « auto ». Le rendu de l'arabe (lettres liées, police Tahoma) reste dans le code, mais il n'est plus utilisé.
  - À revoir si un meilleur modèle tunisien sort, par exemple `oddadmix/Whisperv3-tunisian-codeswitch` (large-v3, meilleur score annoncé, licence non indiquée, seulement réaliste avec une carte NVIDIA).
- **Reste à faire** : regarder des clips réels avec ta voix (justesse de la traduction, timing des mots).

### Sprint 7 — Liste de validation et IA
- Après le live : liste des clips avec aperçu vidéo, raison de la détection et score.
- Boutons Oui / Non ; titre, description et hashtags modifiables.
- Titres et hashtags générés par un LLM local (Ollama), à partir des sous-titres.
- ✅ Fini quand : le streamer trie ses clips en quelques minutes.

#### Avancement du Sprint 7 (code écrit, essayé sur une copie de tes clips de test)
- **Choix de l'IA (24/11/2026)** : pas d'Ollama, qui demandait une installation à part sur chaque PC. Peeko utilise **Qwen3 4B Instruct 2507** (licence Apache-2.0), converti pour CTranslate2 (`jncraton/Qwen3-4B-Instruct-2507-ct2-int8`). C'est le moteur déjà utilisé par Whisper : rien à installer. Le modèle (4 Go) se télécharge une fois dans le cache Hugging Face, puis tout marche sans Internet.
- **Vitesse mesurée sur ton Ryzen 7 5800H** : environ 2,4 mots-jetons par seconde, soit **1 min 40 s par clip** pour 4 langues. Elle est la même avec 8 ou 16 cœurs. Avec une carte NVIDIA, ce sera quelques secondes.
- **Langues** (ton choix) : anglais, français, espagnol et arabe, à cocher dans la carte « Clips à valider ». Pour chaque langue, un titre et une description ; les hashtags sont communs. Le titre principal est dans la première langue cochée.
- **Prompt** : l'IA écrit à partir des sous-titres du clip, avec l'ambiance (rires du chat, cri au micro…). Elle ne doit parler ni du bouton, ni du chat, ni du nom de la chaîne, et ne pas inventer le nom du jeu. Le hashtag de la chaîne est ajouté. La réponse est lue en JSON ; si elle est cassée, il y a un second essai, plus sage.
- **File d'attente** (`review.py`) :
  - à la fin du montage, les textes des nouveaux clips sont écrits automatiquement (option) ;
  - l'écriture attend la fin du live et libère la mémoire (environ 4 Go) une fois finie ;
  - « ✨ Réécrire » relance un seul clip, « Écrire les textes manquants » relance toute la session.
- **Liste de validation** (bouton « Ouvrir la liste ») :
  - choix du live ;
  - pour chaque clip : aperçu vidéo, durée, raison de la détection, ce qui est dit, onglets EN / FR / ES / AR (l'arabe s'écrit de droite à gauche), titre, description et hashtags modifiables ;
  - **✓ Garder** (ta demande du 24/11) : la vidéo, ses sous-titres et un `.json` de ses textes vont dans le dossier **`Validés`**, à la racine du dossier des clips. Le nom commence par celui du live, et un nom déjà pris n'est jamais écrasé. Le clip quitte la liste. Le Sprint 8 publiera ce qui est dans `Validés` ;
  - **✗ Jeter** : il faut un deuxième clic (« Supprimer définitivement ? », 4 s pour confirmer). La vidéo et ses sous-titres sont supprimés pour de bon et le clip quitte la liste ;
  - le lecteur vidéo est fermé avant le tri, et Windows a quelques secondes pour libérer un fichier encore ouvert ;
  - on ne peut pas trier un clip pendant que l'IA écrit ses textes ;
  - un live entièrement trié disparaît de la liste.
- **Stockage** : les clips à trier sont dans `montés/montage.json` (`titles`, `descriptions`, `hashtags`, `texts`) ; les clips déjà triés sont listés dans `removed`. Si le montage repasse sur la session, il garde les textes et ne remet pas les clips déjà triés.
- **Sécurité** : la vidéo d'aperçu est servie par `/api/clips/video`, avec le jeton dans l'adresse (une balise `<video>` ne peut pas envoyer d'en-tête). Les noms de session et de fichier sont vérifiés et ne peuvent pas sortir du dossier des clips.
- **Testé** : 155 tests, et un vrai essai dans le navigateur. Garder a marché pendant que la vidéo jouait ; Jeter a marché avec la double confirmation. Exemple sur ton clip « bouton » : « Testing base features, walking through levels 🎮 », traduit en FR / ES / AR, avec 8 hashtags.
- **Reste à faire** : essayer dans OBS après un vrai live ; juger la qualité des titres ; décider si 1 min 40 s par clip sans carte NVIDIA est acceptable.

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

#### Recherche d'outils open source (24/11/2026, sources web pas encore testées)
| Outil | Ce que c'est | Verdict pour Peeko |
|---|---|---|
| **Postiz** (AGPL-3.0, très actif) | Planificateur multi-réseaux auto-hébergé, avec une API publique (upload d'un fichier local + programmation) | ❌ 9 conteneurs Docker (Postgres, Redis, Temporal, Elasticsearch…). Il passe par les mêmes API officielles : il faut ses propres apps développeur, TikTok reste privé sans audit, et une URL HTTPS publique est nécessaire pour TikTok |
| **Mixpost** (MIT, PHP) | Planificateur auto-hébergé | ❌ La version gratuite ne gère ni YouTube, ni TikTok, ni Instagram (version Pro payante) |
| **tiktok-uploader** (MIT, Python + Playwright) | Robot qui publie avec le cookie de session TikTok du streamer | ⚠️ Public et programmable jusqu'à 10 jours, mais contraire aux conditions de TikTok (risque de bannissement) et casse quand le site change |
| **social-auto-upload** (MIT, 16,9k ⭐) | Robot navigateur multi-plateformes | ⚠️ Mêmes risques. Pensé pour les plateformes chinoises ; pas de programmation YouTube ni Instagram |
| **instagrapi** (MIT) | API privée non officielle d'Instagram | ⚠️ Risque élevé de blocage du compte, et le README lui-même dit que c'est fragile |
| **API officielles** intégrées directement dans le moteur Python | — | ✅ Recommandé (voir ci-dessous) |

Ce qui ressort de la recherche :
- **YouTube** : l'API officielle (`google-api-python-client`) publie en public et se programme avec `publishAt`.
- **TikTok** : l'API officielle en mode « Upload » envoie le fichier local dans les **brouillons** de l'app TikTok. Le streamer touche la notification pour publier, en **public**. D'après la doc, ce mode ne demande pas l'audit (à confirmer par un test). Il n'y a pas de programmation : Peeko envoie à l'heure prévue.
- **Instagram** : l'API officielle fait un upload « resumable » du fichier local, sans URL publique, avec Facebook Login for Business. Le compte doit être professionnel et lié à une page Facebook. Peeko programme lui-même. Une app Meta en mode développement, avec les streamers comme testeurs, devrait suffire.
- **Zernio**, retenu au Sprint 0, reste une option hébergée gratuite pour 2 comptes. Ce n'est pas de l'open source, et son offre peut changer.

#### Avancement du Sprint 8 (25/11/2026) : publication façon CrossPost Pro, prête pour une sortie publique
- **Décision** : Peeko sera publié pour tout le monde. On utilise les API officielles, sans Zernio ni robot.
  Le streamer connecte ses comptes, puis publie chaque clip validé sur les 3 réseaux en un clic, tout de suite
  ou programmé.
- **Ce que les plateformes imposent** (recherches du 25/11, sources dans `docs/validation/`) :
  - TikTok et YouTube exigent l'**accord explicite pour chaque clip** et un choix de confidentialité visible.
    Il n'y a donc pas de « tout publier automatiquement » : c'est un écran par clip, pré-rempli, et un clic ;
  - TikTok impose un écran précis : pseudo, confidentialité sans valeur par défaut, interactions décochées,
    contenu commercial, Music Usage Confirmation, aperçu ;
  - TikTok exige le secret de l'app pour les jetons, d'où le mini-serveur `relay/` (Cloudflare Workers,
    gratuit, ne stocke rien) ;
  - Instagram : seul « Facebook Login for Business » permet d'envoyer le fichier depuis le PC. Il faut un
    compte pro relié à une page Facebook, une page relais HTTPS sur le site, et une vérification d'entreprise
    chez Meta pour le public ;
  - YouTube : **100 envois par jour pour tout le projet** (compteur à part depuis le 01/06/2026). Une demande
    d'augmentation (audit) sera nécessaire si Peeko a du succès.
- **Code** (`engine/peeko_engine/publish/`) :
  - `vault.py` : jetons chiffrés avec DPAPI ;
  - `oauth.py` : PKCE, `state`, identifiants publics des apps dans `apps.json` ;
  - `queue.py` : file de publication dans le `.json` de chaque clip validé, nouveaux essais, pause pendant le
    live, reprise après un arrêt brutal ;
  - `youtube.py`, `tiktok.py`, `instagram.py` : les trois connecteurs ;
  - `manager.py` : règles de validation communes ;
  - `mock.py` : faux connecteurs pour développer l'interface (`PEEKO_PUBLISH_MOCK=1`).
- **Programmation** : YouTube programme lui-même (`publishAt`, envoi immédiat, le PC peut être éteint ensuite).
  TikTok et Instagram sont envoyés par Peeko à l'heure prévue, PC allumé. Créneaux quotidiens réglables
  (« 18:00, 21:30 »).
- **Interface** :
  - carte « Publication » : les 3 comptes avec Connecter / Déconnecter, les créneaux ;
  - écran « Publier mes clips » : aperçu, état par plateforme (programmé, en ligne avec le lien, erreur avec
    Réessayer, Annuler), et l'écran « Publier… » par clip.
- **Site public** (`site/`) : accueil, confidentialité (avec les mentions exigées par Google, YouTube, TikTok
  et Meta), conditions, suppression des données, page relais Instagram.
- **Dossiers de validation** (`docs/validation/`) : ordre des démarches, champs à remplir, textes en anglais à
  coller, scénarios des vidéos de démo, quotas.
- **Testé** : 168 tests, dont les 3 connecteurs contre de faux serveurs qui imitent les API (connexion PKCE,
  envoi par morceaux, statut, programmation, refus quand la confidentialité n'est plus permise). L'écran a été
  essayé dans le navigateur avec les faux connecteurs. **Rien n'a encore été essayé sur les vraies API** : il
  faut d'abord créer les apps.
- **Reste à faire** :
  - toi : créer les apps, mettre le site et le mini-serveur en ligne, remplir `apps.json`, puis un premier
    vrai essai par plateforme (YouTube et Instagram en mode test, TikTok en Sandbox) ;
  - ~~moi : traduire l'interface en anglais~~ **fait le 25/11** (voir plus bas) ;
  - avant la sortie publique : passer la lecture du chat Kick à l'API officielle, mettre le plugin sous licence
    GPL, et faire l'installeur (Sprint 9).

- **Interface en anglais (25/11/2026)** : un sélecteur Auto / Français / English en haut à droite ; Auto suit
  la langue de Windows. L'interface reste écrite en français : `ui/i18n.js` traduit chaque texte affiché, avec
  un dictionnaire et des modèles pour les textes qui contiennent des nombres. Les textes du streamer (titres,
  légendes, noms de clips, transcriptions) ne sont jamais traduits. Les pages de connexion du moteur
  (« Account connected ») suivent le réglage, ou la langue du navigateur en mode Auto. Vérifié dans le
  navigateur : toutes les cartes, la liste de validation et l'écran de publication (règles TikTok comprises).
  Les messages d'erreur du moteur restent en français, sauf ceux des pages de connexion.

- **Publication automatique « bientôt disponible » (25/11/2026, ta demande)** : tant que Google, Meta et TikTok
  n'ont pas validé l'app, rien n'est publié automatiquement et tout reste sur le PC.
  - La carte « Publication » affiche « Bientôt disponible » ; les boutons de connexion et les créneaux sont
    cachés. Le moteur refuse la connexion et la programmation, et la file d'envoi ne démarre pas.
  - **Mode manuel** dans « Publier mes clips » : pour chaque clip validé, un aperçu, la légende pré-remplie
    (modifiable), « 📂 Afficher le fichier » (ouvre l'explorateur sur la vidéo, à glisser dans
    YouTube, TikTok ou Instagram), « 📋 Copier le titre », « 📋 Copier la légende », et des cases « Publié sur :
    YouTube / TikTok / Instagram » que tu coches une fois le clip en ligne (enregistrées dans le `.json` du clip).
  - **Activer la publication automatique** une fois les apps validées : `"auto_publish": true` dans
    `apps.json`, ou la variable `PEEKO_AUTO_PUBLISH=1` pour les essais.

### Sprint 9 — Installeur et partage avec les amis
- Installeur Windows : plugin + moteur + ffmpeg + téléchargement des modèles IA au premier lancement.
- Guide de connexion des comptes.
- Logs et bouton « envoyer un rapport de bug ».
- ✅ Fini quand : un ami installe Peeko seul et fait un live avec.

#### Avancement du Sprint 9 (25/11/2026)
- **Moteur figé** (`engine/packaging/peeko-engine.spec`, PyInstaller) : `peeko-engine.exe` + `_internal\`, environ
  325 Mo, sans Python à installer. Le plugin le cherchait déjà dans `plugins\peeko\engine\` quand il n'y a pas
  de `dev.json`. Pièges réglés :
  - le Python d'Anaconda range `ffi`, `ssl`… dans `Libraryin`, d'où le PATH ajouté pendant la construction ;
  - les modèles d'IA ne sont pas inclus : ils sont téléchargés au premier usage, comme avant.
- **Auto-test** `peeko-engine.exe --self-test` : charge numpy, PyAV, Vosk, Whisper, CTranslate2, Pillow, et
  détecte l'encodeur H.264. Il passe avec un PATH minimal, comme chez un ami sans Python (encodeur `h264_amf`
  sur ton PC).
- **Carte NVIDIA** : cuBLAS (environ 500 Mo) n'est pas livré. Sans lui, Peeko reste sur le processeur au lieu de
  planter, grâce à une vérification de `cublas64_12.dll` avant d'utiliser la carte. Un « pack NVIDIA »
  téléchargeable reste à faire, pour que les amis équipés profitent de leur carte.
- **Installeur** (`installer/peeko.iss`, Inno Setup 6, gratuit, en français et en anglais) :
  - installe dans `C:\ProgramData\obs-studio\plugins\peeko\` (plugin, `data\`, `engine\`) ;
  - demande de fermer OBS et prévient s'il n'est pas installé ;
  - repart d'un moteur propre à chaque mise à jour ;
  - la désinstallation garde les réglages et les clips du streamer.
- **Construction en une commande** : `installer/build.ps1` fait le plugin, le moteur, l'auto-test puis
  l'installeur, et produit `dist/Peeko-Setup-<version>.exe`.
- **Journaux** : `plugin_config/peeko/logs/engine.log`, 3 fichiers de 2 Mo au plus, jetons masqués. Ça a été
  vérifié : l'adresse avec le jeton apparaît en `token=***`.
- **Rapport de bug** (carte « Aide ») : un .zip dans `<dossier des clips>/Rapports`, avec les journaux de Peeko et
  d'OBS, les réglages, les versions et le matériel. Il ne contient jamais les comptes, les clips ni le chat.
  Rien n'est envoyé : le streamer le transmet lui-même.
- **Guide d'utilisation** : `site/guide-fr.html` et `site/guide.html` (installation, premiers réglages, live,
  tri, publication manuelle, dépannage, désinstallation). Le lien « Guide d'utilisation » de la carte Aide
  apparaît dès que `site_url` est renseigné.
- **Testé le 25/11** :
  - installeur construit avec Inno Setup 6.7.4 (`dist/Peeko-Setup-0.1.0.exe`, 82,7 Mo) ;
  - installé sur ton PC avec `dev.json` mis de côté : OBS a lancé le moteur installé (`"frozen": true` dans le
    rapport de bug), connecté à OBS, commande vocale prête, rapport de bug créé depuis le dock ;
  - `dev.json` remis ensuite.
- **Reste à faire** :
  - essayer une capture et un montage complets avec la version installée, puis sur le PC d'un ami ;
  - le pack NVIDIA ;
  - signer l'exécutable (sinon Windows SmartScreen affiche « éditeur inconnu »).

#### Améliorations avant les tests entre amis (26/11/2026, tes demandes)
- **Interface épurée** : 4 onglets.
  - Live : capture, gros bouton ✂ Clip !, détecteurs sur une ligne chacun, seuil.
  - Clips : montage, clips à valider (badge avec le nombre de clips à trier), publication.
  - Réglages : sections repliables.
  - Aide.
  Les longs textes d'aide sont devenus des icônes ⓘ, avec une infobulle.
- **Thème orange** : fond #121212, cartes #1C1C1C, accent #FF7A1A ; le vert reste pour les états « OK ».
  Il y a un emplacement pour ton logo (`ui/logo.png`, en haut à gauche et dans l'assistant ; il est caché tant
  que le fichier manque).
- **Sous-titres** : un interrupteur bien visible, « Ajouter des sous-titres aux clips ». Les options se cachent
  quand il est coupé.
- **« Quand tu appuies sur Clip »** : au choix « Les dernières secondes » (15 à 90 s, écrit tout de suite, sans
  attendre la suite du live) ou « Avant et après » (comme avant). Ça vaut pour le raccourci, le bouton et
  « Peeko clip » ; les moments détectés automatiquement gardent leurs secondes avant et après.
- **Dons** : boutons PayPal et Bakchich dans l'onglet Aide, affichés seulement quand les liens sont dans
  `apps.json` → `"donate"`.
- **Modèles d'IA** : plus aucun téléchargement automatique.
  - Réglages › Modèles d'IA : taille, bouton « Télécharger », barre de progression. Une bannière dans l'onglet
    Clips prévient si les sous-titres ou les titres sont activés sans modèle.
  - Sans modèle, le clip est monté sans sous-titres et une notification l'explique.
  - Piège corrigé : huggingface_hub 2.4 croit « incomplets » les modèles Whisper partiels de faster-whisper. On
    vérifie donc avec faster-whisper lui-même.
- **Pack NVIDIA** : `nvidia-cublas-cu12`, roue officielle de PyPI, environ 550 Mo, empreinte SHA-256 vérifiée.
  Seules les deux DLL sont extraites dans `plugin_config/peeko/models/nvidia`. Il est proposé seulement si une
  carte NVIDIA est présente.
- **Premier lancement guidé** : bienvenue et langue, chaîne, mode de clip, sous-titres et titres avec les
  téléchargements, puis ouverture de Réglages › Scènes. Le réglage `onboarded` se met à vrai à la fin. Les
  installations déjà configurées ne voient pas l'assistant.
- **Mises à jour** : Peeko lit `<site>/version.json` au démarrage puis toutes les 12 h. Si la version est plus
  récente, un bandeau « Nouvelle version » s'affiche avec le lien. Le fichier modèle est dans `site/version.json`.
- **SmartScreen** : l'explication « Informations complémentaires › Exécuter quand même » est dans les guides FR
  et EN. Les téléchargements et la vérification des mises à jour sont décrits dans la politique de
  confidentialité.
- **Chat Kick officiel** (étude du 26/11, sources officielles) :
  - l'API publique ne donne le chat en temps réel que par **webhook**, vers une seule URL HTTPS publique par app ;
  - il n'existe pas de WebSocket officiel : c'est « sur la feuille de route » depuis février 2025, et de retour
    en attente depuis novembre 2025 ;
  - il n'y a pas non plus d'API officielle pour les clips.
  Passer au chat officiel demande donc un serveur central : un Cloudflare Worker reçoit les webhooks et les
  renvoie à chaque PC par WebSocket (Durable Objects). C'est gratuit jusqu'à environ 10 à 20 streamers actifs
  par jour, puis environ 5 $/mois.
  **Décision à prendre avant la sortie publique.** Pour les tests entre amis, on garde le WebSocket actuel. À
  faire en parallèle : demander par écrit à developers@kick.com si sa lecture est autorisée.
- **Testé** : 178 tests ; l'interface, l'assistant et l'anglais ont été vérifiés dans le navigateur.

- **Retour du 26/11 sur la refonte** : « couleurs moches, navigation pas bonne ».
  - **Couleurs neutres façon OBS** : gris (#1D1D1F, #262629), texte blanc cassé, bouton principal clair. L'orange
    disparaît.
  - **Une seule page, sans onglets** :
    - **Capture** : le bouton ✂ Clip !, le test, puis le chat, le micro et la voix sur une ligne chacun ;
    - **Clips** : trois lignes, Montage (Monter), À trier (avec compteur, Trier) et Publier ;
    - **Réglages** : une seule carte, avec des sections repliées par défaut (Chaîne, Scènes, Clips,
      Sous-titres, Titres par l'IA, Modèles d'IA, Micro et voix, Chat Kick, Dossier, Détection automatique) ;
    - en bas, des liens discrets : Signaler un bug, Guide, dons et version.
  - Vérifié dans un dock étroit et en grand : rien ne déborde.

- **Dons (26/11)** : ☕ Buy Me a Coffee (`buymeacoffee.com/0.bach`) et ♥ Bakchich (`ba9chich.com/fr/bach`),
  en bas de la page. Ces liens sont inclus par défaut et peuvent être changés dans `apps.json` → `"donate"`.
  Tous les liens externes (dons, guide, mise à jour, conditions des plateformes) passent par le moteur, qui les
  ouvre dans le navigateur de Windows (`/api/open-link`, HTTPS seulement), parce que le dock d'OBS n'ouvre pas
  de nouvel onglet.
- **Logo** (le chaton, `plugin-obs/peeko_logo.png`) : il est recadré en carré sur fond transparent et
  décliné en `ui/logo.png` (256 px : en-tête, assistant, onglet), `site/icon.png` (512 px) et
  `installer/peeko.ico` (16 à 256 px : installeur, désinstallation, `peeko-engine.exe`).

- **Version 0.1.1 (26/11)** : premier essai de l'installeur dans OBS, page cassée. Le dock gardait en cache
  l'ancienne feuille de style et les anciens scripts : vert, mise en page sans style, traductions à moitié,
  modèles d'IA invisibles. Correctif : l'interface est servie sous `/ui-<empreinte>/`, une adresse qui change à
  chaque version, donc un ancien cache ne peut plus servir. Ses fichiers peuvent ensuite rester en cache sans
  risque. L'auto-test vérifie aussi la liste des modèles d'IA.
  Vérifié : l'installeur ne contient aucune donnée perso. La chaîne et les réglages affichés venaient du profil
  Windows (`%APPDATA%\obs-studio\plugin_config\peeko`), partagé entre la version de développement et la version
  installée.
- **Communauté Discord (26/11)** : serveur « Peeko Plugin » préparé par `community/discord_setup.py` (rôles,
  salons, forums d'aide, de bugs et d'idées, catégorie Testeurs, messages d'accueil FR/EN). Les nouvelles
  versions s'annoncent avec `community/announce.py`, qui poste la section de `CHANGELOG.md` dans `#annonces`
  (ou `#versions-test` avec `--test`) via un webhook. Les adresses des webhooks restent dans
  `community/webhooks.local.json`, ignoré par git.
- **Version 0.1.2 (26/11)** : lien vers le Discord en bas du dock ; « Signaler un bug » renvoie vers #bugs.
  L'installeur est hébergé sur Google Drive (lien dans `site/version.json`, repris par `announce.py`).
- **Version 0.1.3 (26/11)** : pack NVIDIA réparé. La dernière version de `nvidia-cublas-cu12` sur PyPI
  (12.9.3.13) n'a plus de roue Windows ; la version est maintenant figée (`NVIDIA_VERSION` dans `models.py`),
  avec repli sur la plus récente qui en a une. L'erreur d'un téléchargement de modèle s'affiche sous la ligne.

## Plus tard
- Twitch et YouTube Live comme sources.
- Détection du rire par un modèle audio (pas seulement le volume).
- Recadrer à l'intérieur d'une source (zoomer sur le visage dans la webcam, par exemple).

## Réponses aux questions ouvertes
- Langue : **derja tunisienne** pour l'instant.
- Matériel : la plupart des streamers ont une carte **NVIDIA**. Le PC de dev n'en a pas (Ryzen 7 5800H), donc il faut prévoir un mode processeur, plus lent.
- PC allumé pour les publications programmées : **accepté**.
