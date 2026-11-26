// Interface en anglais : l'interface est écrite en français, et chaque texte affiché est traduit à la volée
// (au chargement, puis à chaque changement de la page). Les textes saisis par le streamer (titres, légendes)
// sont dans des champs de saisie : ils ne sont jamais touchés.

const EN = new Map(Object.entries({
  // barre du haut
  "Hors ligne": "Offline", "● En direct": "● Live", "Replay Buffer actif": "Replay Buffer on",
  "Replay Buffer inactif": "Replay Buffer off", "Ouvrir dans le navigateur (plus grand)": "Open in browser (larger)",
  "Connecté à OBS": "Connected to OBS", "Moteur non relié à OBS": "Engine not connected to OBS",

  // capture
  "Capture verticale": "Vertical capture", "Arrêtée": "Stopped", "Arrêté": "Stopped", "● Live": "● Live",
  "● Test": "● Test", "Elle démarre avec le live et garde les dernières minutes en mémoire.":
    "It starts with your stream and keeps the last minutes in memory.",
  "Noter un moment fort": "Mark a highlight", "✂ Clip !": "✂ Clip!", "Démarrer un test": "Start a test",
  "Arrêter": "Stop", "Ouvrir le dossier": "Open folder", "Démarrer et arrêter avec le live": "Start and stop with the stream",
  "Raccourci clavier : Paramètres d’OBS › Raccourcis › « Peeko : Clip ! ».":
    "Hotkey: OBS Settings › Hotkeys › “Peeko: Clip!”.",
  "écriture du clip…": "writing clip…", "Capture verticale arrêtée": "Vertical capture stopped",
  "Capture verticale lancée": "Vertical capture started", "Capture manuelle seulement": "Manual capture only",
  "La capture suivra le live": "Capture will follow the stream",

  // clips à valider
  "Clips à valider": "Clips to review",
  "Après le montage : regarde chaque clip, corrige le titre proposé par l'IA, puis garde-le (rangé dans « Validés ») ou jette-le (supprimé).":
    "After editing: watch each clip, fix the AI-suggested title, then keep it (moved to “Validés”) or discard it (deleted).",
  "Ouvrir la liste": "Open the list", "Titres, descriptions et hashtags (IA)": "Titles, descriptions and hashtags (AI)",
  "Les écrire automatiquement après le montage": "Write them automatically after editing", "Langues": "Languages",
  "Anglais": "English", "Français": "French", "Espagnol": "Spanish", "Arabe": "Arabic",
  "IA locale (Qwen3 4B) : rien ne quitte ton PC. Premier usage : téléchargement d'environ 4 Go. Sans carte NVIDIA, compte 1 à 2 minutes par clip. Le titre principal est dans la première langue cochée.":
    "Local AI (Qwen3 4B): nothing leaves your PC. First use downloads about 4 GB. Without an NVIDIA GPU, allow 1 to 2 minutes per clip. The main title uses the first checked language.",
  "✨ Écrire les textes manquants": "✨ Write missing texts", "Ouvrir les clips validés": "Open kept clips",
  "Dossier du live": "Stream folder", "En attente de la fin du live": "Waiting for the stream to end",
  "Téléchargement de l'IA…": "Downloading the AI…", "Chargement de l'IA…": "Loading the AI…", "✨ Écriture…": "✨ Writing…",
  "Pas encore de texte": "No text yet", "En file d'attente…": "Queued…", "✨ L'IA écrit…": "✨ AI is writing…",
  "Erreur de l'IA": "AI error", "L'IA écrit": "AI is writing",
  "L'IA des titres n'est pas installée dans ce moteur.": "The title AI is not installed in this engine.",
  "Garde au moins une langue": "Keep at least one language", "Titres enregistrés": "Titles saved",
  "Aucun clip monté pour l'instant.": "No edited clips yet.", "Fichier déplacé ou supprimé": "File moved or deleted",
  "Ce qui est dit (sous-titres)": "What is said (subtitles)", "Langue du titre principal": "Main title language",
  "Range le clip et ses textes dans le dossier Validés": "Moves the clip and its texts to the Validés folder",
  "Supprime définitivement la vidéo": "Permanently deletes the video", "✓ Garder": "✓ Keep", "✗ Jeter": "✗ Discard",
  "✨ Réécrire": "✨ Rewrite", "✨ Écrire": "✨ Write", "Supprimer définitivement ?": "Delete permanently?",
  "Clip supprimé": "Clip deleted", "Tous les clips ont déjà leurs textes": "All clips already have texts",
  "Titre": "Title", "Description": "Description", "#hashtags": "#hashtags",

  // publication
  "Publication": "Publishing",
  "Connecte tes comptes, puis publie tes clips validés sur les trois réseaux en un clic.":
    "Connect your accounts, then publish your kept clips to all three networks in one click.",
  "Publier mes clips": "Publish my clips", "Créneaux": "Time slots",
  "« Prochain créneau » programme le clip à la première de ces heures encore libre. Le PC doit être allumé à l'heure prévue pour TikTok et Instagram ; YouTube publie lui-même à l'heure choisie.":
    "“Next slot” schedules the clip at the first of these times that is still free. Your PC must be on at that time for TikTok and Instagram; YouTube publishes by itself at the chosen time.",
  "Connecter": "Connect", "Déconnecter": "Disconnect", "Non connecté": "Not connected", "Connecté": "Connected",
  "Pas encore disponible dans cette version": "Not available in this version yet",
  "En pause pendant le live": "Paused during the stream", "Publier…": "Publish…", "Publier": "Publish",
  "Programmer": "Schedule", "Maintenant": "Now", "Le": "On", "Visibilité": "Visibility", "Public": "Public",
  "Non répertoriée": "Unlisted", "Privée": "Private", "Choisir…": "Select…", "Tout le monde": "Everyone",
  "Amis": "Friends", "Abonnés": "Followers", "Moi uniquement": "Only me",
  "Déjà programmé ou publié.": "Already scheduled or published.",
  "Compte non connecté (carte Publication).": "Account not connected (Publishing card).",
  "Désactivé dans les paramètres de ton compte TikTok": "Disabled in your TikTok account settings",
  "Autoriser les commentaires": "Allow comments", "Autoriser les duos": "Allow Duet", "Autoriser les collages": "Allow Stitch",
  "Contenu commercial (promotion d'une marque, d'un produit ou d'un service)":
    "Disclose commercial content (promoting a brand, product or service)",
  "Ta marque : tu fais la promotion de toi-même ou de ton activité": "Your brand: you are promoting yourself or your own business",
  "Contenu de marque : partenariat rémunéré avec une autre marque": "Branded content: paid partnership with another brand",
  "Ta vidéo sera marquée « Partenariat rémunéré »": "Your video will be labeled “Paid partnership”",
  "Ta vidéo sera marquée « Contenu promotionnel »": "Your video will be labeled “Promotional content”",
  "Légende (hashtags compris)": "Caption (including hashtags)", "Légende (30 hashtags max)": "Caption (30 hashtags max)",
  "Qui peut voir cette vidéo": "Who can view this video",
  "Après l'envoi, TikTok peut mettre quelques minutes à traiter la vidéo avant qu'elle apparaisse sur ton profil.":
    "After uploading, TikTok may take a few minutes to process the video before it appears on your profile.",
  "Afficher aussi dans le fil": "Also share to Feed",
  "En publiant sur TikTok, tu acceptes la ": "By posting, you agree to TikTok's ", " et la ": " and ", " de TikTok. ": ". ",
  "En publiant sur YouTube, tu acceptes les ": "By publishing to YouTube, you agree to the ",
  "Conditions d'utilisation de YouTube": "YouTube Terms of Service", "Publication lancée": "Publishing started",
  "Clip programmé": "Clip scheduled", "Nouvel essai lancé": "Retrying", "Publication annulée": "Publishing canceled",
  "Créneaux enregistrés": "Time slots saved", "Réessayer": "Retry", "Annuler": "Cancel", "voir": "view",
  "programmé": "scheduled", "envoi…": "uploading…", "traitement…": "processing…", "en ligne": "live",
  "erreur": "error", "annulé": "canceled",
  "Bientôt disponible": "Coming soon",
  "Télécharger": "Download",
  "Capture": "Capture", "Monter": "Edit", "Dossier": "Folder", "À trier": "To review", "Trier": "Review",
  "Bientôt en un clic. En attendant, Peeko te prépare la vidéo et la légende.":
    "One click, coming soon. Meanwhile Peeko prepares the video and the caption.",
  "Détection automatique": "Automatic detection", "Signaler un bug": "Report a bug", "Guide": "Guide",
  "Peeko est gratuit et fait par un streamer, sur son temps libre. S'il t'aide à sortir de bons clips, un petit soutien l'aide à continuer ♥":
    "Peeko is free, made by a streamer in their spare time. If it helps you get great clips, a little support keeps it going ♥",
  "Bienvenue sur Peeko": "Welcome to Peeko", "Ta chaîne": "Your channel", "Passer": "Skip", "Suivant": "Next",
  "Retour": "Back", "Sous-titres et titres": "Subtitles and titles", "Configurer mes scènes": "Set up my scenes",
  "Dernière étape : tes scènes": "Last step: your scenes", "C'est prêt !": "All set!", "Chaîne enregistrée": "Channel saved",
  "nom de ta chaîne": "your channel name",
  "Peeko garde tes meilleurs moments de live en clips verticaux, prêts pour TikTok, Shorts et Reels. Quelques réglages et c'est parti.":
    "Peeko keeps your best stream moments as vertical clips, ready for TikTok, Shorts and Reels. A few settings and you're good to go.",
  "Elle apparaît dans le badge des clips. Sur Kick, Peeko lit aussi le chat pour repérer les moments drôles.":
    "It appears in the clip badge. On Kick, Peeko also reads the chat to spot funny moments.",
  "Pour noter un moment : le bouton ✂ Clip !, un raccourci clavier (Paramètres d’OBS › Raccourcis) ou dire « Peeko clip ».":
    "To mark a moment: the ✂ Clip! button, a hotkey (OBS Settings › Hotkeys) or say “Peeko clip”.",
  "L'IA propose un titre et des hashtags": "The AI suggests a title and hashtags",
  "Tout se fait sur ton PC. Il faut d'abord télécharger les modèles d'IA :": "Everything runs on your PC. First download the AI models:",
  "Pour chaque scène d'OBS, indique où sont ta webcam et ton jeu. Peeko les place en haut et en bas du clip vertical.":
    "For each OBS scene, tell Peeko where your webcam and your game are. Peeko puts them at the top and bottom of the vertical clip.",
  "Tu pourras tout changer plus tard dans Réglages.": "You can change everything later in Settings.",
  "Modèles d'IA": "AI models", "Voir": "View", "✓ Prêt": "✓ Ready", "Prêts": "Ready",
  "Téléchargés une seule fois, seulement si tu le demandes. Ensuite, tout marche sans Internet.":
    "Downloaded once, only when you ask. After that, everything works offline.",
  "Sous-titres (rapide)": "Subtitles (fast)", "Sous-titres (maximale)": "Subtitles (best)",
  "Pack NVIDIA": "NVIDIA pack", "cuBLAS : sous-titres et titres sur ta carte graphique, bien plus rapides":
    "cuBLAS: subtitles and titles on your graphics card, much faster",
  "Téléchargement lancé": "Download started",
  "Télécharge les modèles d'IA pour les sous-titres et les titres.": "Download the AI models for subtitles and titles.",
  "Télécharge le modèle d'IA des sous-titres.": "Download the subtitles AI model.",
  "Télécharge le modèle d'IA des titres.": "Download the titles AI model.",
  "Sous-titres : télécharge d'abord le modèle (Réglages › Modèles d'IA)": "Subtitles: download the model first (Settings › AI models)",
  "Réglages": "Settings", "Détection": "Detection", "Chat": "Chat", "Voix": "Voice", "Clips": "Clips",
  "Regarde, corrige le titre, puis garde ou jette.": "Watch, fix the title, then keep or discard.",
  "Bientôt : publication en un clic sur YouTube, TikTok et Instagram. En attendant, Peeko te prépare la vidéo et la légende.":
    "Coming soon: one-click publishing to YouTube, TikTok and Instagram. Meanwhile, Peeko prepares the video and the caption.",
  "Quand tu appuies sur Clip": "When you press Clip", "Les dernières secondes": "The last seconds",
  "Avant et après": "Before and after", "Durée": "Length",
  "Le clip est écrit tout de suite, sans attendre la suite du live.": "The clip is saved right away, without waiting for what comes next.",
  "Moments détectés : secondes avant": "Detected moments: seconds before",
  "Badge de la chaîne sous la webcam": "Channel badge under the webcam",
  "Ajouter des sous-titres aux clips": "Add subtitles to clips", "Activés": "On", "Désactivés": "Off",
  "Titres par l'IA": "AI titles", "Micro et voix": "Microphone and voice", "Chat Kick": "Kick chat",
  "Besoin d'aide ?": "Need help?", "Soutenir Peeko": "Support Peeko",
  "Peeko est gratuit. Si ça t'aide, un petit don fait plaisir ♥": "Peeko is free. If it helps you, a small donation is appreciated ♥",
  "Un fichier .zip sur ton PC avec les journaux de Peeko et d'OBS, tes réglages et tes versions (sans tes comptes, tes clips ni le chat). Joins-le à un post dans #bugs sur le Discord de Peeko.":
    "A .zip file on your PC with Peeko and OBS logs, your settings and versions (without your accounts, clips or chat). Attach it to a post in #bugs on the Peeko Discord.",
  "Aide, idées et nouvelles versions": "Help, ideas and new releases",
  "Un fichier .zip sur ton PC avec les journaux de Peeko et d'OBS, tes réglages et tes versions (sans tes comptes, tes clips ni le chat). Envoie-le à la personne qui t'aide.":
    "A .zip file on your PC with Peeko and OBS logs, your settings and versions (without your accounts, clips or chat). Send it to the person helping you.",
  "Aide": "Help", "Créer un rapport de bug": "Create a bug report", "Guide d'utilisation": "User guide",
  "Un problème ? Le rapport de bug rassemble les journaux de Peeko et d'OBS, tes réglages et tes versions dans un fichier .zip sur ton PC (sans tes comptes, tes clips ni le chat). Envoie-le à la personne qui t'aide.":
    "A problem? The bug report gathers Peeko and OBS logs, your settings and versions into a .zip file on your PC (without your accounts, clips or chat). Send it to the person helping you.",
  "Bientôt : Peeko publiera tes clips sur YouTube, TikTok et Instagram en un clic. En attendant, tout reste sur ton PC : tu publies toi-même, Peeko te prépare la vidéo et les textes.":
    "Coming soon: Peeko will publish your clips to YouTube, TikTok and Instagram in one click. Meanwhile everything stays on your PC: you post yourself, Peeko prepares the video and the texts.",
  "Publié sur :": "Posted on:", "📂 Afficher le fichier": "📂 Show file", "📋 Copier le titre": "📋 Copy title",
  "📋 Copier la légende": "📋 Copy caption", "Titre copié": "Title copied", "Légende copiée": "Caption copied",
  "Publication automatique bientôt disponible : publie le clip toi-même pour l'instant":
    "Automatic publishing is coming soon: post the clip yourself for now",
  "Cette plateforme est gérée par la publication automatique": "This platform is handled by automatic publishing",
  "Aucun clip validé pour l'instant : garde des clips dans « Clips à valider ».":
    "No kept clips yet: keep clips in “Clips to review”.",

  // moments forts
  "Moments forts": "Highlights",
  "Le chat et le micro donnent chacun un score. Un moment devient un clip quand leur total atteint le seuil. Le raccourci, le bouton Clip et les clips Kick passent toujours.":
    "Chat and microphone each give a score. A moment becomes a clip when their total reaches the threshold. The hotkey, the Clip button and Kick clips always pass.",
  "Seuil": "Threshold", "Bas : beaucoup de clips, à trier après le live.": "Low: many clips, to sort after the stream.",
  "Normal : des rires dans le chat suffisent ; un pic de messages ou un cri a besoin d'un autre signal.":
    "Normal: chat laughter is enough; a message peak or a shout needs another signal.",
  "Haut : il faut que le chat et le micro réagissent ensemble.": "High: chat and microphone must react together.",
  "· écarté": "· discarded", "· non capturé": "· not captured", "en cours d'apprentissage": "learning",

  // montage
  "Montage": "Editing", "À la fin du live, chaque moment devient un clip vertical prêt à poster.":
    "At the end of the stream, each moment becomes a vertical clip ready to post.",
  "Monter la dernière capture": "Edit the last capture", "Ouvrir les clips montés": "Open edited clips",
  "Monter automatiquement à la fin du live": "Edit automatically at the end of the stream",
  "Secondes avant": "Seconds before", "après": "after", "Badge sous la webcam": "Badge under the webcam",
  "Logo et nom de ta chaîne (carte Chaîne).": "Your channel logo and name (Channel card).",
  "Sous-titres": "Subtitles", "Sous-titres incrustés (mot prononcé en couleur)": "Burned-in subtitles (spoken word highlighted)",
  "Langue": "Language", "Auto : derja / arabe → anglais, français et anglais gardés":
    "Auto: derja / Arabic → English, French and English kept", "Toujours en anglais": "Always English",
  "Position": "Position", "Sous la webcam (ne cache pas le jeu)": "Under the webcam (keeps the game visible)",
  "Bas de l'écran": "Bottom of the screen", "Milieu": "Middle", "Qualité": "Quality",
  "Auto : maximale avec carte NVIDIA, sinon équilibrée": "Auto: best with an NVIDIA GPU, otherwise balanced",
  "Rapide (moins précise)": "Fast (less accurate)", "Équilibrée": "Balanced", "Maximale (lente sans carte NVIDIA)": "Best (slow without an NVIDIA GPU)",
  "Transcription sur ton PC avec Whisper, sans Internet. Sans carte NVIDIA, compte à peu près la durée du clip en plus par clip. Un fichier .srt est aussi créé à côté de chaque clip.":
    "Transcription runs on your PC with Whisper, offline. Without an NVIDIA GPU, allow roughly the clip's length per clip. An .srt file is also created next to each clip.",
  "Raccourci et « Peeko clip » : 10 s de plus avant le moment. Le clip s'arrête juste avant « Peeko clip ».":
    "Hotkey and “Peeko clip”: 10 s more before the moment. The clip stops right before “Peeko clip”.",
  "En attente": "Waiting", "● Montage…": "● Editing…", "Terminé": "Done", "Erreur": "Error", "Aucun clip.": "No clips.",
  "Le montage reprendra après la capture en cours.": "Editing will resume after the current capture.",
  "Montage enregistré": "Editing saved", "Montage lancé": "Editing started", "sous-titres…": "subtitles…",

  // micro et voix
  "Micro": "Microphone", "Il écoute pendant la capture : quand tu cries ou ris fort, c'est un indice de moment fort.":
    "It listens during capture: when you shout or laugh loudly, it hints at a highlight.",
  "Utiliser le son du micro": "Use the microphone", "Source": "Source", "Sensibilité": "Sensitivity",
  "Basse : seulement quand tu cries": "Low: only when you shout", "Normale": "Normal",
  "Haute : voix posée, petits éclats": "High: calm voice, small bursts", "Commande vocale": "Voice command",
  "Dire « Peeko clip » pour noter un moment": "Say “Peeko clip” to mark a moment",
  "Comme le raccourci : le moment devient toujours un clip. Reconnaissance sur ton PC, sans Internet.":
    "Like the hotkey: the moment always becomes a clip. Recognition runs on your PC, offline.",
  "Désactivé": "Disabled", "Désactivée": "Disabled", "Aucun micro trouvé": "No microphone found", "● Écoute": "● Listening",
  "Téléchargement…": "Downloading…", "Chargement…": "Loading…", "Prête": "Ready",
  "Micro enregistré (prochaine capture)": "Microphone saved (next capture)",
  "Commande vocale activée (prochaine capture)": "Voice command on (next capture)", "Commande vocale désactivée": "Voice command off",

  // chaîne et chat
  "Chaîne": "Channel", "Plateforme": "Platform", "kick.com/ta-chaine": "kick.com/your-channel",
  "twitch.tv/ta-chaine": "twitch.tv/your-channel", "Vérifier": "Check", "Enregistrer": "Save", "Vérification…": "Checking…",
  "La détection dans le chat Twitch arrive plus tard : en attendant, le micro, la commande vocale « Peeko clip » et le raccourci fonctionnent.":
    "Twitch chat detection is coming later: meanwhile the microphone, the “Peeko clip” voice command and the hotkey work.",
  "Détection dans le chat": "Chat detection",
  "Elle tourne pendant la capture verticale : rires, pics de messages et clips des viewers.":
    "It runs during vertical capture: laughter, message peaks and viewer clips.",
  "Détecter les moments forts dans le chat": "Detect highlights in chat",
  "Les clips Kick des viewers sont des moments forts": "Viewers' Kick clips are highlights",
  "Basse : seulement les grosses vagues": "Low: only big waves", "Haute : petit chat, 2 rires suffisent": "High: small chat, 2 laughs are enough",
  "Rires en plus": "Extra laugh words", "ex. ya3tik, mort": "e.g. ya3tik, dead",
  "Déjà reconnus : hhhh, ههههه, haha, mdr, ptdr, lol, xD, KEKW, 😂 🤣 💀…": "Already recognized: hhhh, ههههه, haha, mdr, ptdr, lol, xD, KEKW, 😂 🤣 💀…",
  "Pas encore pour Twitch": "Not yet for Twitch", "Chaîne Kick à renseigner": "Kick channel needed", "● Connectée": "● Connected",
  "Connexion…": "Connecting…", "Indique ta chaîne Twitch.": "Enter your Twitch channel.",
  "Renseigne ta chaîne (carte Chaîne) pour afficher le badge.": "Enter your channel (Channel card) to show the badge.",
  "Chaîne Kick enregistrée": "Kick channel saved", "Chaîne Twitch enregistrée": "Twitch channel saved",
  "Détection du chat enregistrée (prochaine capture)": "Chat detection saved (next capture)", "hors ligne": "offline",

  // dossier et scènes
  "Dossier des clips": "Clips folder", "Parcourir…": "Browse…",
  "Les moments forts et les clips montés seront enregistrés ici.": "Highlights and edited clips are saved here.",
  "Dossier des clips enregistré": "Clips folder saved", "Scènes": "Scenes", "Recharger la liste des scènes": "Reload scene list",
  "Pour chaque scène, choisis comment le clip vertical sera monté.": "For each scene, choose how the vertical clip is laid out.",
  "OBS n'est pas relié au moteur : ouvre Peeko depuis l'onglet d'OBS.": "OBS is not connected to the engine: open Peeko from the OBS dock.",
  "Aucune scène trouvée.": "No scenes found.", "⚠ Sources à choisir": "⚠ Sources needed", "✓ Sources OK": "✓ Sources OK",
  "Disposition du clip vertical": "Vertical clip layout", "Jeu (caméra + jeu)": "Gameplay (camera + game)",
  "Plein écran": "Full screen", "Ignorer": "Ignore", "Ignorée": "Ignored", "Aperçu…": "Preview…", "● en cours": "● current",
  "Sources…": "Sources…", "← Retour": "← Back", "Zones": "Zones", "Caméra": "Camera", "Jeu": "Game", "Mode": "Mode",
  "Image entière sur fond flouté": "Whole image on blurred background", "Recadrage au centre": "Center crop",
  "Scène dans OBS": "Scene in OBS", "↻ Nouvelle capture": "↻ New screenshot", "Capture de la scène…": "Capturing scene…",
  "Part de la caméra": "Camera share", "Aperçu 9:16": "9:16 preview", "Valider": "Confirm",
  "Choisis la source OBS de ta caméra et celle du jeu. Chaque source est filmée seule : ta webcam n'apparaîtra pas en double dans la partie jeu.":
    "Choose the OBS source of your camera and of the game. Each source is filmed alone: your webcam won't appear twice in the game area.",
  "Toute l'image de la scène sera utilisée dans le clip vertical.": "The whole scene image is used in the vertical clip.",
  "— Choisis une source —": "— Choose a source —", "Aucune source visible dans cette scène": "No visible source in this scene",
  "Chargement des sources…": "Loading sources…", "(masquée)": "(hidden)", "(hors de l'image)": "(outside the image)",
  "Choisis la source de la caméra et celle du jeu avant de valider.": "Choose the camera and game sources before confirming.",
  "Réglages enregistrés": "Settings saved", "Capture illisible": "Unreadable screenshot",
  "Langue de l'interface": "Interface language", "Automatique": "Automatic",

  // messages du moteur
  "Commande vocale « Peeko clip » : moment noté": "Voice command “Peeko clip”: moment marked",
  "« Peeko clip » entendu, mais la capture verticale n'est pas lancée.": "“Peeko clip” heard, but vertical capture is not running.",
  "Coche l'accord avant de publier": "Confirm before publishing", "Choisis au moins une plateforme": "Choose at least one platform",
  "TikTok : choisis qui peut voir la vidéo": "TikTok: choose who can view the video",
  "TikTok : précise le type de contenu commercial": "TikTok: specify the type of commercial content",
  "TikTok : un partenariat rémunéré ne peut pas être privé": "TikTok: branded content cannot be private",
  "YouTube : choisis la confidentialité": "YouTube: choose the visibility", "YouTube : le titre est vide": "YouTube: the title is empty",
  "Rien à relancer": "Nothing to retry", "Rien à annuler pour cette plateforme": "Nothing to cancel for this platform",
}));

const PATTERNS = [
  [/^Rapport créé : (.+)\. Joins-le à un post dans #bugs sur Discord\.$/, (m) => `Report created: ${m[1]}. Attach it to a post in #bugs on Discord.`],
  [/^Rapport créé : (.+)$/, (m) => `Report created: ${m[1]}`],
  [/^Nouvelle version de Peeko : (.+)$/, (m) => `New Peeko version: ${m[1]}`],
  [/^Télécharger \((.+) (Go|Mo)\)$/, (m) => `Download (${m[1].replace(",", ".")} ${m[2] === "Go" ? "GB" : "MB"})`],
  [/^(\d+) à télécharger$/, (m) => `${m[1]} to download`],
  [/^(\d+) clip\(s\) à trier\.$/, (m) => `${m[1]} clip(s) to review.`],
  [/^Clip (\d+) sur (\d+) · (.+)$/, (m) => `Clip ${m[1]} of ${m[2]} · ${tr(m[3])}`],
  [/^(\d+) clip\(s\) prêts à poster\.(.*)$/, (m) => `${m[1]} clip(s) ready to post.${m[2] ? ` ${tr(m[2].trim())}` : ""}`],
  [/^(\d+) moment\(s\) ignoré\(s\) : moins de 6 s de vidéo enregistrée \(capture arrêtée trop tôt \?\)\.$/,
    (m) => `${m[1]} moment(s) skipped: less than 6 s of recorded video (capture stopped too early?).`],
  [/^Téléchargement interrompu : vérifie ta connexion internet, puis réessaie\. (.*)$/s,
    (m) => `Download interrupted: check your internet connection, then try again. ${m[1]}`],
  [/^Pack NVIDIA introuvable sur PyPI pour Windows\. Signale-le sur le Discord de Peeko\.$/,
    () => "NVIDIA pack not found on PyPI for Windows. Please report it on the Peeko Discord."],
  [/^fichier abîmé \(empreinte SHA-256 différente\)$/, () => "Corrupted file (SHA-256 mismatch). Try again."],
  [/^DLL cuBLAS absentes de la roue$/, () => "cuBLAS DLLs missing from the package. Please report it on the Peeko Discord."],
  [/^Depuis (.+)$/, (m) => `Since ${m[1]}`],
  [/^encodeur (.+)$/, (m) => `encoder ${m[1]}`],
  [/^clip en préparation \((\d+) moments?\), écriture dans (\d+) s$/, (m) => `clip pending (${m[1]} moment${m[1] === "1" ? "" : "s"}), writing in ${m[2]} s`],
  [/^Processeur (.+)$/, (m) => `CPU ${m[1]}`],
  [/^OBS (\d+) i\/s$/, (m) => `OBS ${m[1]} fps`],
  [/^rendu (.+)$/, (m) => `render ${m[1]}`],
  [/^images sautées \(vertical\) (.+)$/, (m) => `skipped frames (vertical) ${m[1]}`],
  [/^Téléchargement du modèle vocal français \(42 Mo, une seule fois\)…(.*)$/, (m) => `Downloading the French voice model (42 MB, once)…${m[1]}`],
  [/^Dis « Peeko clip » après un moment drôle\. Entendu (\d+) fois pendant cette capture\.$/, (m) => `Say “Peeko clip” after a funny moment. Heard ${m[1]} time(s) during this capture.`],
  [/^Moment noté : le clip sera écrit dans (\d+) s$/, (m) => `Moment marked: the clip will be written in ${m[1]} s`],
  [/^Raccourci « Clip ! » : moment noté, clip écrit dans (\d+) s$/, (m) => `“Clip!” hotkey: moment marked, clip written in ${m[1]} s`],
  [/^Moment détecté : (.+) \(score (.+)\)$/, (m) => `Highlight detected: ${m[1]} (score ${m[2]})`],
  [/^Montage terminé : (\d+) clip\(s\) prêts$/, (m) => `Editing done: ${m[1]} clip(s) ready`],
  [/^Badge des clips : logo (Kick|Twitch) \+ « (.+) »\.$/, (m) => `Clip badge: ${m[1]} logo + “${m[2]}”.`],
  [/^(.+) abonnés$/, (m) => `${m[1]} followers`],
  [/^en direct(.*)$/, (m) => `live${m[1]}`],
  [/^« (.+) » : (.+)$/, (m) => `“${m[1]}”: ${tr(m[2])}`],
  [/^« (.+) » enregistrée$/, (m) => `“${m[1]}” saved`],
  [/^Source introuvable ou masquée dans la scène : (.+)$/, (m) => `Source missing or hidden in the scene: ${m[1]}`],
  [/^Choisis la source\n« (.+) »$/, (m) => `Choose the source\n“${tr(m[1])}”`],
  [/^(.+) messages dont (\d+) rires$/, (m) => `${m[1]} messages including ${m[2]} laughs`],
  [/^niveau (.+)$/, (m) => `level ${m[1]}`],
  [/^habituel (.+)$/, (m) => `usual ${m[1]}`],
  [/^(.+) clip\(s\) à trier$/, (m) => `${m[1]} clip(s) to review`],
  [/^(\d+) clip\(s\) à trier\. Corrige les textes avant de garder : « Garder » range le clip dans le dossier Validés \(il sera publié au Sprint 8\), « Jeter » le supprime définitivement\.$/,
    (m) => `${m[1]} clip(s) to review. Fix the texts before keeping: “Keep” moves the clip to the Validés folder, ready to publish; “Discard” deletes it permanently.`],
  [/^Gardé : rangé dans Validés \((.+)\)$/, (m) => `Kept: moved to Validés (${m[1]})`],
  [/^(\d+) clip\(s\) envoyé\(s\) à l'IA$/, (m) => `${m[1]} clip(s) sent to the AI`],
  [/^(\d+) en attente$/, (m) => `${m[1]} waiting`],
  [/^Envoi sur (.+)…$/, (m) => `Uploading to ${m[1]}…`],
  [/^(\d+) programmé\(s\)$/, (m) => `${m[1]} scheduled`],
  [/^(\d+) erreur\(s\)$/, (m) => `${m[1]} error(s)`],
  [/^Connexion (.+) ouverte dans ton navigateur$/, (m) => `${m[1]} sign-in opened in your browser`],
  [/^(YouTube Shorts|Instagram Reels|TikTok) déconnecté$/, (m) => `${m[1]} disconnected`],
  [/^(\d+) clip\(s\) validé\(s\), dont (\d+) pas encore publié\(s\) partout\. La publication automatique arrive bientôt : en attendant, glisse la vidéo dans YouTube, TikTok ou Instagram, colle la légende, puis coche la plateforme\.$/,
    (m) => `${m[1]} kept clip(s), ${m[2]} not posted everywhere yet. Automatic publishing is coming soon: meanwhile, drag the video into YouTube, TikTok or Instagram, paste the caption, then tick the platform.`],
  [/^(\d+) clip\(s\) validé\(s\), dont (\d+) pas encore publié\(s\)\.$/, (m) => `${m[1]} kept clip(s), ${m[2]} not published yet.`],
  [/^Ce clip dépasse la durée autorisée pour ton compte \((\d+) s\)\.$/, (m) => `This clip is longer than your account allows (${m[1]} s).`],
  [/^Prochain créneau \((.*)\)$/, (m) => `Next slot (${m[1]})`],
  [/^(YouTube Shorts|Instagram Reels|TikTok) : (.+)$/, (m) => `${m[1]}: ${tr(m[2])}`],
  [/^(YouTube Shorts|Instagram Reels|TikTok) · (.+)$/, (m) => `${m[1]} · ${m[2]}`],
  [/^Compte (.+) non connecté$/, (m) => `${m[1]} account not connected`],
  [/^(.+) \((\d+)\)$/, (m) => (EN.has(m[1]) ? `${EN.get(m[1])} (${m[2]})` : null)],
];

let language = "fr";

export function tr(text) {
  if (language !== "en" || !text) return text;
  if (EN.has(text)) return EN.get(text);
  const raw = text.trim();
  if (!raw) return text;
  const core = raw.includes("\n") && !raw.startsWith("Choisis") ? raw.replace(/\s+/g, " ") : raw;  // HTML sur plusieurs lignes
  const lead = text.slice(0, text.indexOf(raw));
  const tail = text.slice(lead.length + raw.length);
  if (EN.has(core)) return lead + EN.get(core) + tail;
  for (const [pattern, build] of PATTERNS) {
    const match = core.match(pattern);
    if (match) {
      const result = build(match);
      if (result) return lead + result + tail;
    }
  }
  if (core.includes(" · ")) {  // morceaux assemblés : « Envoi sur TikTok… · 2 programmé(s) »
    const parts = core.split(" · ").map((part) => tr(part));
    return lead + parts.join(" · ") + tail;
  }
  return text;
}

const ATTRIBUTES = ["placeholder", "title", "aria-label"];
// Textes écrits par le streamer ou l'IA (noms de clips, transcriptions, comptes) : jamais traduits
const USER_CONTENT = "[data-no-translate], .name, .transcript, .clip-name, .who span:last-child, .kick-result .name";

function translateNode(node) {
  if (node.nodeType === Node.TEXT_NODE) {
    const parent = node.parentElement;
    if (!parent || parent.closest(`script, style, textarea, ${USER_CONTENT}`)) return;
    const next = tr(node.data);
    if (next !== node.data) node.data = next;
    return;
  }
  if (node.nodeType !== Node.ELEMENT_NODE || node.closest(USER_CONTENT)) return;
  for (const name of ATTRIBUTES) {
    const value = node.getAttribute(name);
    if (value) {
      const next = tr(value);
      if (next !== value) node.setAttribute(name, next);
    }
  }
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  for (let current = walker.nextNode(); current; current = walker.nextNode()) {
    if (current.nodeType === Node.TEXT_NODE) translateNode(current);
    else for (const name of ATTRIBUTES) {
      const value = current.getAttribute(name);
      if (value) {
        const next = tr(value);
        if (next !== value) current.setAttribute(name, next);
      }
    }
  }
}

let observer = null;

export function setLanguage(lang) {
  language = lang === "en" ? "en" : "fr";
  document.documentElement.lang = language;
  if (language !== "en" || observer) return;
  translateNode(document.body);
  observer = new MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === "characterData") translateNode(mutation.target);
      else if (mutation.type === "attributes") translateNode(mutation.target);
      else for (const node of mutation.addedNodes) translateNode(node);
    }
  });
  observer.observe(document.body, {
    subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTES,
  });
}

export function currentLanguage() {
  return language;
}

export function locale() {
  return language === "en" ? "en-US" : "fr-FR";
}

// « auto » : la langue de Windows (via le navigateur d'OBS)
export function resolveLanguage(setting) {
  if (setting === "fr" || setting === "en") return setting;
  return (navigator.language || "fr").toLowerCase().startsWith("fr") ? "fr" : "en";
}
