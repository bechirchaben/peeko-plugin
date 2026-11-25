# Mettre Peeko en ligne pour tout le monde : validations YouTube, TikTok et Instagram

Peeko publie comme CrossPost Pro, avec les API officielles. Pour que **n'importe qui** puisse connecter ses
comptes, chaque plateforme doit valider l'app « Peeko ». Ce dossier contient tout ce qu'il faut : les étapes,
et les textes en anglais à copier-coller dans les formulaires.

Le code est prêt : connexions, écran de publication conforme aux règles, mini-serveur, site. Il reste ce
que **seul toi** peux faire : créer les comptes développeur, mettre le site en ligne, enregistrer les vidéos
de démonstration et envoyer les demandes.

## Ordre conseillé (≈ 3 à 6 semaines au total, surtout de l'attente)

| # | Étape | Où | Durée |
|---|---|---|---|
| 1 | Choisir l'éditeur : ton nom ou une structure (auto-entreprise…). **Meta exige une entreprise vérifiée** pour ouvrir Instagram au public | — | — |
| 2 | Acheter un nom de domaine (ex. `peeko.app`, ~10 €/an) ou utiliser GitHub Pages (`ton-pseudo.github.io/peeko`). Google demande un domaine **à toi** vérifié dans Search Console : un domaine payant est plus sûr | registrar | 1 h |
| 3 | Mettre le site en ligne : [site.md](site.md) | GitHub Pages | 1 h |
| 4 | Déployer le mini-serveur de connexion (TikTok) : [relay.md](relay.md) | Cloudflare (gratuit) | 30 min |
| 5 | Google / YouTube : [google.md](google.md) | Google Cloud | 1 h + 2 à 3 semaines |
| 6 | TikTok : [tiktok.md](tiktok.md) | TikTok for Developers | 1 h + 1 à 4 semaines |
| 7 | Meta / Instagram : [meta.md](meta.md) | Meta for Developers | 2 h + 1 à 4 semaines |
| 8 | Remplir `engine/peeko_engine/publish/apps.json` (modèle : `apps.example.json`) avec les identifiants **publics** | — | 5 min |

Les étapes 5, 6 et 7 peuvent avancer en parallèle. Pendant l'attente, Peeko marche déjà :
- **YouTube** : jusqu'à 100 utilisateurs avec l'écran « app non vérifiée » ;
- **Instagram** : pour les comptes ajoutés comme testeurs de l'app ;
- **TikTok** : en « Moi uniquement » sur des comptes privés, jusqu'à la fin de l'audit.

## À préparer une fois pour toutes
- **Icône** 1024×1024 PNG (sans logo TikTok, YouTube ou Instagram, ni rien qui y ressemble).
- **Adresse e-mail de contact** dédiée (elle apparaît sur le site et dans les formulaires).
- **Vidéos de démo** : enregistre l'écran avec OBS. **En anglais** : les vérificateurs de Meta et Google le
  demandent. Passe Peeko en anglais avec le sélecteur de langue en haut à droite (Auto / Français /
  English), et ton navigateur en anglais pour les pages de connexion. Les scénarios sont dans chaque fiche.
- **Remplacer les `{{…}}` du site** : `{{CONTACT_EMAIL}}`, `{{PUBLISHER_NAME}}`, `{{SITE_URL}}`,
  `{{UPDATED_DATE}}`, `{{DOWNLOAD_URL}}`.

## Points du produit à surveiller pendant les validations
- **Badge « logo Kick + Kick : chaîne » sur la vidéo** : TikTok interdit qu'une app ajoute une marque ou un
  filigrane *promotionnel*. Ici c'est la chaîne du créateur, mais un logo d'une autre plateforme peut faire
  tiquer. Le badge se désactive dans la carte Montage (prévoir de le décocher pour la vidéo de démo TikTok).
- **Peeko n'ajoute rien** aux légendes : pas de « posted with Peeko ». Ne pas en ajouter, c'est interdit.
- **Accord par clip** : TikTok et YouTube exigent que le streamer valide chaque publication. Peeko ne publie
  jamais sans le clic « Publier » / « Programmer » sur l'écran du clip. Ne pas créer d'option « tout publier
  automatiquement ».
- **Lecture du chat Kick** : elle utilise une clé publique non officielle. Ce n'est pas lié aux validations,
  mais avant une sortie publique il faudra passer à l'API officielle de Kick.
- **Licence** : un plugin OBS doit être sous GPL v2 ou compatible, code source publié.
