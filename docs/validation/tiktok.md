# TikTok : app, Login Kit for Desktop, Content Posting API (Direct Post) et audit

Sources : TikTok for Developers (Login Kit for Desktop, Content Posting API, Content Sharing Guidelines, App
review guidelines), consultées le 25/11/2026.

## 1. Créer l'app
1. <https://developers.tiktok.com> › Manage apps › Connect an app (compte développeur à ton nom ou à celui de ta
   structure).
2. **Basic information**
   - App name : `Peeko` (ne doit pas contenir « TikTok ») ;
   - Icon : 1024×1024 ;
   - Category : *Video editing* (ou *Productivity*) ;
   - Description (visible par les streamers sur l'écran de connexion) :
     > Peeko turns highlights of your live stream into vertical clips and lets you publish them to your TikTok
     > account after you review them.
   - Terms of Service URL : `https://<ton-site>/terms.html` ;
   - Privacy Policy URL : `https://<ton-site>/privacy.html` ;
   - Platforms : **Desktop**, avec Website URL `https://<ton-site>/` (vérifié : TikTok te donne un fichier de
     signature à mettre dans `site/` ou un enregistrement DNS).
3. **Products** : *Login Kit* et *Content Posting API* (activer **Direct Post**).
   - Login Kit › Desktop › Redirect URI : `http://127.0.0.1:*/oauth/tiktok/callback` (le port `*` est autorisé et
     conseillé par TikTok ; Peeko utilise un port entre 48620 et 48629, ou un port libre).
4. **Scopes** : `user.info.basic` et `video.publish` (rien d'autre : un scope inutile bloque l'audit).
5. Copie le **Client key** dans `apps.json` → `"tiktok": {"client_key": …}`. Le **Client secret** va
   uniquement dans le mini-serveur (voir [relay.md](relay.md)).

Avant l'audit : publications en « Moi uniquement », comptes privés seulement, 5 utilisateurs par jour.
Utilise l'environnement **Sandbox** pour tes essais et pour filmer la démo.

## 2. Ce que Peeko fait déjà pour respecter les « Content Sharing Guidelines »
| Exigence TikTok | Dans Peeko |
|---|---|
| Lire `creator_info` à l'ouverture de l'écran de publication et afficher le pseudo | Fait à chaque ouverture de l'écran (« TikTok · pseudo ») |
| Refuser si la vidéo dépasse `max_video_post_duration_sec` | Message d'alerte, bouton bloqué |
| Légende modifiable avant l'envoi | Champ « Légende » pré-rempli et modifiable |
| Confidentialité en liste déroulante **sans valeur par défaut**, options venant de `privacy_level_options` | « Choisir… » obligatoire |
| Commentaires / Duo / Collage **décochés par défaut**, grisés si le créateur les a désactivés | Oui |
| Contenu commercial : interrupteur désactivé par défaut ; « Ta marque » / « Contenu de marque » ; libellé « Contenu promotionnel » / « Partenariat rémunéré » ; partenariat jamais privé | Oui |
| Texte « By posting, you agree to TikTok's Music Usage Confirmation » (+ Branded Content Policy) avant le bouton | Oui, avec les liens |
| Aperçu de la vidéo | Lecteur vidéo à côté de l'écran |
| Envoi seulement après l'accord explicite | Clic « Publier » / « Programmer » par clip |
| Prévenir que le traitement peut prendre quelques minutes, suivre le statut | Message + suivi `status/fetch` |
| Pas de filigrane ni de texte promotionnel de l'app | Rien n'est ajouté |
| Programmation | Le contenu et les réglages validés sont envoyés tels quels à l'heure choisie ; `creator_info` est relu juste avant, et si la confidentialité choisie n'est plus possible, Peeko n'envoie rien et prévient |

## 3. Demande d'audit (Content Posting API › Direct Post › Apply for audit)
**Explication du produit** (à coller) :
> Peeko is a free desktop plugin for OBS Studio (Windows) used by live streamers. During a stream it keeps a
> vertical 9:16 capture of the streamer's own scene, detects highlights, and after the stream edits them into
> short clips with subtitles. The streamer reviews each clip in Peeko and, for each one, opens the posting
> screen: it shows the creator's TikTok nickname, an editable caption, the privacy dropdown built from
> creator_info (no default), the interaction toggles (off by default, disabled when the creator disabled them),
> the commercial content disclosure, the Music Usage Confirmation notice and a video preview. Nothing is sent
> until the streamer clicks "Publish" (now) or "Schedule" (at a time they choose; the exact reviewed content
> and settings are posted at that time, after re-checking creator_info). Videos are uploaded from the
> streamer's PC with FILE_UPLOAD. Peeko only posts the streamer's own content and adds no watermark or
> promotional text.

**Scopes** :
- `user.info.basic` : afficher le compte connecté (avatar, pseudo) dans Peeko.
- `video.publish` : publier en direct les clips validés par le streamer, et suivre leur statut.

**Estimation d'usage** : nombre de streamers attendus (sois réaliste, ex. 50 la première année),
2 à 5 publications par streamer et par live.

**Vidéo de démo** (en Sandbox, de bout en bout, une seule prise si possible) :
1. Peeko dans OBS › Publishing › **Connect** à côté de TikTok › page TikTok d'autorisation › Authorize › page
   « Account connected » › retour dans OBS, le compte s'affiche.
2. **Publish my clips** › **Publish…** : montrer le pseudo, la légende modifiée à la main, la liste de
   confidentialité vide puis le choix, les interrupteurs décochés (et un grisé), le contenu commercial
   (activer, cocher « Your brand », montrer le libellé, puis désactiver), le texte Music Usage Confirmation.
3. Cliquer **Publish** › suivi « sending… » puis « online » › ouvrir la vidéo dans l'app TikTok.
4. Montrer **Schedule** (prochain créneau) puis la publication à l'heure prévue.
5. **Disconnect** (révocation).

Astuce : décoche le badge « Kick : chaîne » (carte Montage) pour les clips de la démo TikTok, pour éviter
tout doute sur un logo d'une autre plateforme.
