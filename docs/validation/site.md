# Mettre le site de Peeko en ligne (GitHub Pages, gratuit)

Le site est dans le dossier `site/` : accueil, `privacy.html`, `terms.html`, `data-deletion.html` et
`oauth/instagram.html` (la page relais de la connexion Instagram, obligatoire en HTTPS).

1. Remplace les `{{…}}` dans les 4 pages HTML :
   - `{{CONTACT_EMAIL}}` : ton adresse de contact ;
   - `{{PUBLISHER_NAME}}` : ton nom ou celui de ta structure ;
   - `{{SITE_URL}}` : l'adresse finale du site, sans `/` à la fin ;
   - `{{UPDATED_DATE}}` : la date du jour ;
   - `{{DOWNLOAD_URL}}` : le lien de téléchargement (page des « Releases » GitHub).
2. Ajoute `site/icon.png` (ton icône, 512×512 suffit pour le site).
3. Crée un dépôt GitHub public `peeko-site`, envoie-y le contenu du dossier `site/`.
4. GitHub › Settings › Pages › Deploy from branch › `main` / root.
5. Domaine à toi (conseillé) : Settings › Pages › Custom domain, puis l'enregistrement DNS demandé par GitHub.
   Coche « Enforce HTTPS ».
6. Vérifie le domaine dans [Google Search Console](https://search.google.com/search-console) (propriété de
   type « Domaine », enregistrement TXT). Google l'exige pour la validation.
7. Mets la même adresse dans `apps.json` → `"site_url"`.

Règles à respecter (TikTok et Google les vérifient) :
- la politique de confidentialité et les conditions sont visibles **sans ouvrir de menu** (c'est le cas : en
  haut et en bas de chaque page) ;
- la politique de confidentialité est sur **le même domaine** que l'accueil ;
- le site décrit vraiment Peeko : ce n'est pas une simple page de connexion.
