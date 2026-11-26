# Nouveautés de Peeko

Une section par version, la plus récente en haut. `community/announce.py` poste la section de la version en
cours sur Discord : écris-la ici avant de lancer l'annonce.

Format : `## <version>` (avec la date si tu veux), des puces en français, puis une sous-section
`### English` facultative avec les mêmes puces en anglais.

## 0.1.3 — 26/11/2026

- Correction : le téléchargement du pack NVIDIA échouait (« Erreur ») depuis que la dernière version de cuBLAS
  n'existe plus que pour Linux. Peeko prend maintenant la bonne version pour Windows.
- Quand un modèle d'IA ne se télécharge pas, la raison s'affiche sous la ligne (avant, il fallait survoler
  « Erreur »).

### English

- Fix: the NVIDIA pack download failed (“Error”) since the latest cuBLAS release is Linux-only. Peeko now picks
  the right Windows version.
- When an AI model fails to download, the reason now shows under the row (before, you had to hover over
  “Error”).

## 0.1.2 — 26/11/2026

- Nouveau : un lien vers le Discord de Peeko en bas du dock, pour demander de l'aide, proposer des idées et
  suivre les nouvelles versions.
- « Signaler un bug » indique maintenant où envoyer le rapport : dans #bugs sur le Discord.

### English

- New: a link to the Peeko Discord at the bottom of the dock, to get help, suggest ideas and follow new
  releases.
- “Report a bug” now tells you where to send the report: #bugs on the Discord.

## 0.1.1 — 26/11/2026

- Correction : après une mise à jour, le dock Peeko pouvait s'afficher cassé (mauvaises couleurs, mise en page
  sans style, textes à moitié traduits, liste des modèles d'IA vide). OBS gardait les anciens fichiers en
  mémoire ; ça ne peut plus arriver.
- L'auto-test du moteur vérifie aussi les modèles d'IA.

### English

- Fix: after an update, the Peeko dock could look broken (wrong colours, unstyled layout, half-translated text,
  empty AI model list). OBS kept the old files in memory; this can no longer happen.
- The engine self-test now also checks the AI models.

## 0.1.0 — 26/11/2026

- Première version de test.
- Capture des moments forts en vertical 9:16 pendant le live : bouton, raccourci, mot-clé à la voix, ou
  détection automatique par le chat Kick et le micro.
- Mode « dernières secondes » : le clip contient les X dernières secondes, enregistrées tout de suite.
- Montage automatique avec le badge de ta chaîne et des sous-titres (désactivables).
- Liste « À trier » : garde ou jette chaque clip.
- Titres et hashtags proposés par une IA locale, en anglais, français, espagnol et arabe.
- Publication manuelle sur YouTube, Instagram et TikTok (la publication automatique arrive bientôt).
- Assistant de premier lancement, téléchargement des modèles d'IA avec barre de progression, pack NVIDIA.
- Interface en français et en anglais, alerte de mise à jour, bouton « Signaler un bug ».

### English

- First test version.
- Captures highlights in vertical 9:16 during your stream: button, hotkey, voice keyword, or automatic detection
  from Kick chat and your mic.
- “Last seconds” mode: the clip holds the last X seconds, saved right away.
- Automatic editing with your channel badge and subtitles (can be turned off).
- “To sort” list: keep or discard each clip.
- Titles and hashtags suggested by a local AI, in English, French, Spanish and Arabic.
- Manual publishing to YouTube, Instagram and TikTok (automatic publishing coming soon).
- First-launch wizard, AI model downloads with a progress bar, NVIDIA pack.
- French and English interface, update notice, “Report a bug” button.
