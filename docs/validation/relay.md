# Mini-serveur de connexion (Cloudflare Workers, offre gratuite)

TikTok exige le **secret de l'app** pour trois opérations : échanger le code de connexion, renouveler le jeton
et le révoquer. Ce secret ne doit jamais être dans Peeko (n'importe qui pourrait l'extraire). Le mini-serveur
`relay/worker.js` fait ces trois appels à la place de Peeko :
- il ne stocke rien et ne journalise aucun jeton ;
- il n'accepte que les adresses de retour de Peeko (`http://127.0.0.1:<port>/oauth/tiktok/callback`) ;
- les vidéos ne passent jamais par lui.

YouTube n'en a pas besoin (Google considère que le secret d'une app de bureau n'est pas confidentiel).
Instagram non plus (le jeton revient directement dans le navigateur).

## Déploiement
1. Crée un compte gratuit sur <https://dash.cloudflare.com>.
2. Installe Node.js, puis dans le dossier `relay/` :
   ```powershell
   npx wrangler login
   ```
   ```powershell
   npx wrangler secret put TIKTOK_CLIENT_KEY
   ```
   ```powershell
   npx wrangler secret put TIKTOK_CLIENT_SECRET
   ```
   ```powershell
   npx wrangler deploy
   ```
3. Wrangler affiche l'adresse, par ex. `https://peeko-relay.ton-pseudo.workers.dev`. Vérifie-la avec
   `https://…/health` (réponse `{"ok":true}`).
4. Mets cette adresse dans `apps.json` → `"relay_url"`.

Optionnel : domaine personnalisé (`relay.peeko.app`) dans Cloudflare › Workers › Triggers.
L'offre gratuite autorise 100 000 requêtes par jour : largement assez (une connexion = 1 requête,
un renouvellement de jeton toutes les 2 heures d'utilisation).
