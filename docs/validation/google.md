# Google / YouTube : projet, écran de consentement, vérification, quota

Sources : Google OAuth for native apps, Sensitive scope verification, YouTube API revision history (2025-12-04,
2026-06-01, 2026-11-02), YouTube Developer Policies. À reconfirmer sur place, les écrans changent souvent.

## 1. Créer le projet (une seule fois, un seul projet : c'est une règle de YouTube)
1. <https://console.cloud.google.com> › New project › « Peeko ».
2. APIs & Services › Library › **YouTube Data API v3** › Enable.
3. Google Auth Platform › Branding :
   - App name : `Peeko` (jamais « YouTube » ni « YT » dans le nom) ;
   - User support email : ton adresse de contact ;
   - Logo : ton icône 120×120 ;
   - Application home page : `https://<ton-site>/` ;
   - Privacy policy : `https://<ton-site>/privacy.html` ;
   - Terms of service : `https://<ton-site>/terms.html` ;
   - Authorized domains : ton domaine (vérifié dans Search Console).
4. Audience › User type **External**. Publishing status : **In production** (en « Testing », la connexion
   expire au bout de 7 jours).
5. Data access › Add scopes : `.../auth/youtube.upload`, `openid`, `.../auth/userinfo.profile`.
6. Clients › Create client › **Desktop app** › « Peeko desktop ». Copie le Client ID et le Client secret dans
   `apps.json` → `"google"` (pour une app de bureau, Google indique que ce secret n'est pas confidentiel).

Tant que la vérification n'est pas finie : écran « Google n'a pas validé cette application » (cliquer
« Paramètres avancés › Accéder à Peeko »), et 100 utilisateurs maximum sur toute la vie du projet.

## 2. Vérification (scope sensible `youtube.upload`, pas d'audit de sécurité CASA)
Branding › « Verify branding » (2 à 3 jours ouvrés), puis Data access › « Submit for verification »
(environ 10 jours ouvrés).

**Justification du scope `youtube.upload`** (à coller) :
> Peeko is a desktop plugin for OBS Studio that turns highlights of the user's own live stream into vertical
> clips. After the stream, the user reviews each clip and clicks "Publish" or "Schedule" to upload it to their
> own YouTube channel as a Short, with the title, description, tags and privacy setting they chose in Peeko.
> youtube.upload is the narrowest scope that allows videos.insert. Peeko does not read, modify or delete any
> other video or channel data. openid and profile are only used to display which Google account is connected.

**Vidéo de démo** (YouTube, « Non répertoriée », en anglais ou sous-titrée en anglais, 2 à 4 min) :
1. Montrer Peeko dans OBS, carte **Publishing** › **Connect** à côté de YouTube.
2. Le navigateur s'ouvre : on doit voir **l'adresse avec le `client_id`** dans la barre d'adresse, le nom
   « Peeko » et l'autorisation « Manage your YouTube videos ». Cliquer Allow, puis la page « Account
   connected ».
3. Retour dans OBS : le nom de la chaîne apparaît.
4. **Publish my clips** › **Publish…** sur un clip : montrer le titre, la description et le choix
   **Visibility** (Public / Unlisted / Private), la mention « you agree to the YouTube Terms of Service ».
5. Cliquer **Publish**, attendre « online », ouvrir le lien : la vidéo est sur la chaîne, en Short.
6. Montrer **Schedule** (prochain créneau) et la vidéo programmée dans YouTube Studio.
7. Montrer **Disconnect** (l'accès disparaît de <https://myaccount.google.com/permissions>).

## 3. Quota (important pour une sortie publique)
- Depuis le 1er juin 2026, `videos.insert` a son propre compteur : **100 envois par jour pour tout le
  projet**, tous les utilisateurs de Peeko ensemble. Le reste de l'API a 10 000 unités par jour.
- Au-delà, il faut demander une augmentation avec le formulaire **YouTube API Services Audit and Quota
  Extension** : <https://support.google.com/youtube/contact/yt_api_form>. Il déclenche un audit de conformité
  aux règles des développeurs YouTube (Peeko les respecte déjà : accord par clip, choix de confidentialité,
  lien vers les Conditions YouTube, révocation, aucune donnée gardée).
- Le quota se remet à zéro à minuit, heure du Pacifique. Quand il est épuisé, Peeko affiche « limite
  d'envois du jour atteinte » et réessaie automatiquement plus tard.

## 4. Règles déjà respectées dans Peeko (à citer si on te le demande)
- Accord explicite par vidéo (III.E.3.d, III.I.2) : clic « Publish » / « Schedule » sur l'écran du clip.
- Choix de confidentialité visible (III.E.3.f).
- Lien vers les Conditions d'utilisation de YouTube dans l'écran et sur le site (III.A.1).
- Politique de confidentialité avec les liens Google Privacy Policy et révocation (III.A.2.c, III.A.2.h).
- Déconnexion = révocation du jeton chez Google et suppression locale immédiate (III.D.2.c).
- Aucune donnée YouTube stockée en dehors du jeton chiffré et du nom/de l'image de la chaîne.
