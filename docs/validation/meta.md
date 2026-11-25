# Meta / Instagram : app, Facebook Login for Business, App Review et vérification d'entreprise

Sources : Instagram Platform (Facebook Login for Business, Content Publishing, Resumable uploads, App Review),
App modes, Business Verification, Data deletion, consultées le 25/11/2026.

## Pourquoi « Facebook Login for Business »
C'est le seul parcours qui permet d'envoyer la vidéo **depuis le PC** (envoi « resumable ») sans l'héberger
sur un serveur. Conséquence pour les streamers : un compte Instagram **professionnel** (Créateur ou
Entreprise, gratuit) **relié à une page Facebook**. Le jeton revient directement dans le navigateur
(`response_type=token`), sans secret ni serveur.

## 1. Créer l'app
1. <https://developers.facebook.com/apps> › Create app › type **Business** › nom `Peeko`, e-mail de contact,
   relier à ton **portefeuille Business** (Business Manager).
2. Ajoute le produit **Facebook Login for Business**, puis **Instagram** › « API setup with Facebook login ».
3. Facebook Login for Business › Settings :
   - Valid OAuth Redirect URIs : `https://<ton-site>/oauth/instagram.html` (exactement) ;
   - Client OAuth login : Oui ; Web OAuth login : Oui ; Enforce HTTPS : Oui ; Strict mode : Oui.
4. App settings › Basic :
   - App icon 1024×1024, Category : *Business and pages* ;
   - Privacy Policy URL : `https://<ton-site>/privacy.html` ;
   - Terms of Service URL : `https://<ton-site>/terms.html` ;
   - User data deletion › **Data deletion instructions URL** : `https://<ton-site>/data-deletion.html` ;
   - App domains : ton domaine.
5. Copie l'**App ID** dans `apps.json` → `"meta": {"app_id": …}` et l'adresse du site dans `"site_url"`.
   L'App Secret ne sert à rien dans Peeko : ne le mets nulle part.

En mode **Development**, seules les personnes ajoutées dans App roles › Roles (testeurs) peuvent connecter
Instagram : c'est parfait pour toi et tes amis pendant l'attente.

## 2. Vérification d'entreprise (obligatoire pour ouvrir au public)
Business settings › Security center › **Start verification**. Meta demande un document officiel de la
structure (extrait d'immatriculation, avis SIRENE, facture à son nom…), un site au nom de la structure et un
moyen de contact. Sans structure vérifiée, l'app ne peut pas passer en mode **Live** pour tout le monde.

## 3. App Review (accès « Advanced »)
Permissions à demander (rien d'autre) :
| Permission | Usage à décrire |
|---|---|
| `instagram_basic` | Read the connected Instagram professional account ID, username and profile picture to show which account is connected and to publish to it. |
| `instagram_content_publish` | Publish a Reel to the user's own Instagram account when the user clicks Publish or Schedule for a clip they reviewed in Peeko. |
| `pages_show_list` | List the user's Facebook Pages to find the Instagram professional account linked to their Page. |
| `pages_read_engagement` | Required by Meta to read the Page's linked Instagram business account and Page access token used for publishing. |
| `business_management` | Required when the user's Page is managed through Business Manager, so that Peeko can access the linked Instagram account. |

**Notes pour les vérificateurs** (à coller, en adaptant) :
> Peeko is a free desktop plugin for OBS Studio (Windows) for live streamers. It turns highlights of the
> streamer's own live stream into vertical clips. The user connects Instagram with Facebook Login for Business
> (button "Connect" in the Publishing card), then, for each clip they reviewed, opens the posting screen,
> edits the caption and clicks "Publish" or "Schedule". Peeko creates a REELS container with
> upload_type=resumable, uploads the local file to rupload.facebook.com, waits for status FINISHED and calls
> media_publish at the chosen time. Tokens are stored only on the user's PC, encrypted with Windows DPAPI.
> Test steps: install Peeko from <download link>, open OBS › Peeko tab, follow the screencast. A test
> Instagram professional account linked to a test Page is available: <identifiants de test>.

**Screencast** (en anglais ou sous-titré, un par permission ou un seul complet) :
1. OBS › Peeko › Publishing › **Connect** à côté d'Instagram.
2. Fenêtre Facebook Login for Business : choix de la page et du compte Instagram, permissions accordées.
3. Page « Account connected » › retour dans OBS, `@compte` affiché.
4. **Publish my clips** › **Publish…** › légende modifiée › **Publish** › état « online » › ouvrir le lien du
   Reel sur Instagram.
5. **Schedule** sur un autre clip, puis publication à l'heure prévue.
6. **Disconnect**.

Il faut au moins **un appel réussi** à chaque permission avant de soumettre (fais une vraie publication de
test avec ton compte en mode Development).

## 4. Limites à connaître
- 100 publications par compte Instagram sur 24 h glissantes.
- Reels : 3 s à 15 min, 300 Mo maximum, 1920 px de large maximum (les clips Peeko font 1080×1920).
- Pas de programmation côté Meta : Peeko publie à l'heure choisie, PC allumé.
