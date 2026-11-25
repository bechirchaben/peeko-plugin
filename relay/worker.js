// Mini-serveur de connexion de Peeko (Cloudflare Worker, offre gratuite).
//
// Son seul rôle : garder le secret de l'app TikTok, que TikTok exige pour échanger un code de connexion,
// renouveler un jeton et le révoquer. Il ne stocke rien, ne journalise aucun jeton et ne voit jamais les
// vidéos (elles partent directement du PC du streamer vers TikTok).
//
// Routes (POST, JSON) :
//   /tiktok/token    {code, code_verifier, redirect_uri} → jetons TikTok
//   /tiktok/refresh  {refresh_token}                     → nouveaux jetons
//   /tiktok/revoke   {token}                             → {}
//   /health                                              → {ok: true}
//
// Variables (Cloudflare › Workers › Settings › Variables, en « Secret ») :
//   TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET

const TIKTOK_TOKEN = "https://open.tiktokapis.com/v2/oauth/token/";
const TIKTOK_REVOKE = "https://open.tiktokapis.com/v2/oauth/revoke/";
const MAX_BODY = 8 * 1024;
// Seules les adresses de retour de Peeko (moteur local) sont acceptées.
const REDIRECT_RE = /^http:\/\/127\.0\.0\.1:\d{2,5}\/oauth\/tiktok\/callback$/;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}

async function readBody(request) {
  const text = await request.text();
  if (text.length > MAX_BODY) throw new Error("body too large");
  const data = JSON.parse(text);
  if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("bad body");
  return data;
}

function field(data, name, max = 2048) {
  const value = data[name];
  if (typeof value !== "string" || !value || value.length > max) throw new Error(`missing ${name}`);
  return value;
}

async function tiktok(url, params) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", "Cache-Control": "no-cache" },
    body: new URLSearchParams(params).toString(),
  });
  const text = await resp.text();
  let data;
  try {
    data = JSON.parse(text || "{}");
  } catch {
    data = { error: "invalid_response" };
  }
  return json(data, resp.ok ? 200 : 502);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json({ ok: true });
    if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
    if (!env.TIKTOK_CLIENT_KEY || !env.TIKTOK_CLIENT_SECRET) return json({ error: "not_configured" }, 500);

    let data;
    try {
      data = await readBody(request);
    } catch {
      return json({ error: "bad_request" }, 400);
    }
    const app = { client_key: env.TIKTOK_CLIENT_KEY, client_secret: env.TIKTOK_CLIENT_SECRET };

    try {
      if (url.pathname === "/tiktok/token") {
        const redirectUri = field(data, "redirect_uri", 128);
        if (!REDIRECT_RE.test(redirectUri)) return json({ error: "bad_redirect_uri" }, 400);
        return await tiktok(TIKTOK_TOKEN, {
          ...app,
          code: field(data, "code"),
          code_verifier: field(data, "code_verifier", 128),
          grant_type: "authorization_code",
          redirect_uri: redirectUri,
        });
      }
      if (url.pathname === "/tiktok/refresh") {
        return await tiktok(TIKTOK_TOKEN, {
          ...app, grant_type: "refresh_token", refresh_token: field(data, "refresh_token"),
        });
      }
      if (url.pathname === "/tiktok/revoke") {
        return await tiktok(TIKTOK_REVOKE, { ...app, token: field(data, "token") });
      }
    } catch {
      return json({ error: "bad_request" }, 400);
    }
    return json({ error: "not_found" }, 404);
  },
};
