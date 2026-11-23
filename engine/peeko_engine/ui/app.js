// Interface de l'onglet Peeko (servie par le moteur local).

const TOKEN_KEY = "peeko-token";
const STATE_POLL_MS = 2000;
const SCENES_POLL_MS = 5000;
const SCENE_SHOT_WIDTH = 1280;
const SOURCE_SHOT_WIDTH = 1080;
const MIN_ITEM_SIZE = 0.02;
const PREVIEW_W = 540;
const PREVIEW_H = 960;
const ZONES = ["camera", "game"];
const ZONE_COLORS = { camera: "#ff5c6c", game: "#4aa8ff" };
const ZONE_LABELS = { camera: "Caméra", game: "Jeu" };
const LAYOUT_LABELS = { gameplay: "Jeu (caméra + jeu)", fullscreen: "Plein écran", ignore: "Ignorer" };
const REASON_LABELS = { hotkey: "raccourci", button: "bouton" };
const DEFAULT_SCENE = {
  layout: "fullscreen", camera_source: null, game_source: null, camera_share: 0.4, fullscreen_mode: "blur_fit",
};

const $ = (id) => document.getElementById(id);
const token = readToken();

const state = {
  settings: null,
  obs: { connected: false },
  scenes: [],
  currentScene: null,
  kickChannel: null,
  editor: null,
  capture: null,
  captureBusy: false,
};

// --- utilitaires ---

function readToken() {
  const match = location.hash.match(/token=([^&]+)/);
  if (match) {
    const value = decodeURIComponent(match[1]);
    try { sessionStorage.setItem(TOKEN_KEY, value); } catch { /* stockage indisponible : on garde l'URL */ }
    history.replaceState(null, "", location.pathname);
    return value;
  }
  try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch { return ""; }
}

async function api(path, options = {}) {
  const resp = await fetch(path, {
    ...options,
    headers: { "X-Peeko-Token": token, "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || `Erreur ${resp.status}`);
  return data;
}

let toastTimer = null;
function toast(message, kind = "ok") {
  const box = $("toast");
  box.textContent = message;
  box.className = `toast ${kind}`;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, kind === "error" ? 6000 : 2500);
}

function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of [].concat(children)) {
    if (child !== null && child !== undefined) node.append(child);
  }
  return node;
}

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("Capture illisible"));
    image.src = src;
  });
}

function sceneSettings(name) {
  const saved = state.settings?.scenes?.[name] || {};
  return {
    layout: saved.layout ?? DEFAULT_SCENE.layout,
    camera_source: saved.camera_source ?? null,
    game_source: saved.game_source ?? null,
    camera_share: saved.camera_share ?? DEFAULT_SCENE.camera_share,
    fullscreen_mode: saved.fullscreen_mode ?? DEFAULT_SCENE.fullscreen_mode,
  };
}

function isComplete(scene) {
  return scene.layout !== "gameplay" || Boolean(scene.camera_source && scene.game_source);
}

// --- réglages ---

function settingsPayload(overrides = {}) {
  const scenes = {};
  for (const name of Object.keys(state.settings.scenes || {})) scenes[name] = sceneSettings(name);
  return {
    kick_slug: state.settings.kick_slug,
    clips_dir: state.settings.clips_dir,
    scenes,
    capture: state.settings.capture,
    ...overrides,
  };
}

async function saveSettings(overrides = {}, message = "Réglages enregistrés") {
  try {
    const data = await api("/api/settings", { method: "PUT", body: JSON.stringify(settingsPayload(overrides)) });
    state.settings = data.settings;
    renderScenes();
    toast(message);
    return true;
  } catch (err) {
    toast(err.message, "error");
    return false;
  }
}

async function saveScene(name, scene, message) {
  const scenes = { ...settingsPayload().scenes, [name]: scene };
  return saveSettings({ scenes }, message);
}

// --- état OBS ---

async function loadState() {
  try {
    const data = await api("/api/state");
    const firstLoad = state.settings === null;
    const wasConnected = state.obs.connected;
    state.obs = data.obs;
    state.capture = data.capture;
    if (firstLoad) {
      state.settings = data.settings;
      fillSettingsForm();
    }
    renderPills();
    renderCapture();
    if (state.obs.connected && (!wasConnected || state.obs.currentScene !== state.currentScene)) {
      loadScenes();
    }
  } catch (err) {
    state.obs = { connected: false };
    renderPills(err.message);
  }
}

function renderPills(error) {
  const obs = $("pill-obs");
  obs.textContent = state.obs.connected ? "OBS ✓" : "OBS ✗";
  obs.className = `pill ${state.obs.connected ? "ok" : "bad"}`;
  obs.title = error || (state.obs.connected ? "Connecté à OBS" : "Moteur non relié à OBS");

  const live = $("pill-live");
  live.textContent = state.obs.streaming ? "● En direct" : "Hors ligne";
  live.className = `pill ${state.obs.streaming ? "live" : ""}`;

  const replay = $("pill-replay");
  replay.textContent = state.obs.replayBuffer ? "Replay Buffer actif" : "Replay Buffer inactif";
  replay.className = `pill ${state.obs.replayBuffer ? "ok" : ""}`;
}

// --- capture verticale ---

function formatClock(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
}

function captureDetail(capture) {
  if (!capture.active) return "Elle démarre avec le live et garde les dernières minutes en mémoire.";
  const parts = [`Depuis ${formatClock(capture.started_at)}`, `encodeur ${capture.encoder || "?"}`];
  if (capture.saving) parts.push("écriture du clip…");
  else if (capture.pending) {
    const moments = capture.pending > 1 ? `${capture.pending} moments` : "1 moment";
    parts.push(`clip en préparation (${moments}), écriture dans ${Math.ceil(capture.save_in ?? 0)} s`);
  }
  return parts.join(" · ");
}

function capturePerf(stats) {
  const perf = stats?.perf;
  const vertical = stats?.vertical;
  if (!perf || perf.fps === undefined) return "";
  const parts = [
    `Processeur ${Math.round(perf.cpu ?? 0)} %`,
    `OBS ${Math.round(perf.fps)} i/s`,
    `rendu ${(perf.frameTimeMs ?? 0).toFixed(1)} ms`,
  ];
  if (vertical?.totalFrames) {
    const skipped = vertical.skippedFrames ?? 0;
    const percent = (100 * skipped / vertical.totalFrames).toFixed(1);
    parts.push(`images sautées (vertical) ${skipped} (${percent} %)`);
  }
  return parts.join(" · ");
}

function renderCapture() {
  const capture = state.capture;
  if (!capture) return;
  const label = $("capture-state");
  label.textContent = capture.active ? (capture.kind === "live" ? "● Live" : "● Test") : "Arrêtée";
  label.className = `capture-state ${capture.active ? "on" : ""}`;
  $("capture-detail").textContent = captureDetail(capture);
  $("capture-error").hidden = !capture.error;
  $("capture-error").textContent = capture.error || "";
  $("capture-clip").disabled = !capture.active || state.captureBusy;
  const toggle = $("capture-toggle");
  toggle.textContent = capture.active ? "Arrêter" : "Démarrer un test";
  toggle.disabled = state.captureBusy || !state.obs.connected;
  $("capture-open").hidden = !capture.session_dir;
  const auto = $("capture-auto");
  if (document.activeElement !== auto) auto.checked = Boolean(state.settings?.capture?.auto_start);
  const perf = capture.active ? capturePerf(capture.stats) : "";
  $("capture-perf").hidden = !perf;
  $("capture-perf").textContent = perf;

  const list = $("capture-clips");
  list.replaceChildren(...(capture.clips || []).slice(0, 5).map((clip) => {
    const reasons = clip.moments.map((m) => REASON_LABELS[m.reason] || m.reason).join(", ");
    return el("li", {}, [
      el("span", { className: "clip-name", textContent: clip.file, title: clip.path }),
      el("span", { className: "clip-meta", textContent: `${formatClock(clip.end_time)} · ${reasons}` }),
    ]);
  }));
}

async function captureAction(path, message) {
  state.captureBusy = true;
  renderCapture();
  try {
    state.capture = await api(path, { method: "POST" });
    if (message) toast(message);
  } catch (err) {
    toast(err.message, "error");
  } finally {
    state.captureBusy = false;
    renderCapture();
  }
}

function toggleCapture() {
  if (state.capture?.active) captureAction("/api/capture/stop", "Capture verticale arrêtée");
  else captureAction("/api/capture/start", "Capture verticale lancée");
}

async function markClip() {
  try {
    state.capture = await api("/api/capture/clip", { method: "POST" });
    renderCapture();
    const wait = Math.ceil(state.capture.save_in ?? 0);
    toast(`Moment noté : le clip sera écrit dans ${wait} s`);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadScenes() {
  if (!state.obs.connected) {
    state.scenes = [];
    renderScenes();
    return;
  }
  try {
    const data = await api("/api/obs/scenes");
    state.scenes = data.scenes || [];
    state.currentScene = data.current || null;
    renderScenes();
  } catch (err) {
    toast(err.message, "error");
  }
}

// --- formulaire principal ---

function fillSettingsForm() {
  $("kick-slug").value = state.settings.kick_slug || "";
  $("clips-dir").value = state.settings.clips_dir || "";
  if (state.settings.kick_slug) verifyKick(state.settings.kick_slug, false);
}

async function verifyKick(slug, save) {
  const box = $("kick-result");
  box.hidden = false;
  box.className = "kick-result";
  box.replaceChildren(el("span", { className: "meta", textContent: "Vérification…" }));
  try {
    const channel = await api(`/api/kick/channel?slug=${encodeURIComponent(slug)}`);
    state.kickChannel = channel;
    const details = [
      channel.followers !== null ? `${channel.followers.toLocaleString("fr-FR")} abonnés` : null,
      channel.is_live ? `en direct${channel.category ? ` · ${channel.category}` : ""}` : "hors ligne",
    ].filter(Boolean).join(" · ");
    box.replaceChildren(
      channel.avatar ? el("img", { src: channel.avatar, alt: "" }) : null,
      el("div", {}, [
        el("div", { className: "name", textContent: `✓ ${channel.username}` }),
        el("div", { className: "meta", textContent: details }),
      ]),
    );
    if (save && channel.slug !== state.settings.kick_slug) {
      $("kick-slug").value = channel.slug;
      await saveSettings({ kick_slug: channel.slug }, "Chaîne Kick enregistrée");
    }
  } catch (err) {
    state.kickChannel = null;
    box.className = "kick-result error";
    box.replaceChildren(el("span", { textContent: err.message }));
  }
}

async function saveClipsDir(path) {
  const value = path.trim();
  if (!value || value === state.settings.clips_dir) return;
  const ok = await saveSettings({ clips_dir: value }, "Dossier des clips enregistré");
  if (!ok) $("clips-dir").value = state.settings.clips_dir;
}

// --- liste des scènes ---

function renderScenes() {
  const list = $("scenes");
  if (!state.settings) return;
  if (!state.obs.connected) {
    list.replaceChildren(el("li", { className: "empty", textContent: "OBS n'est pas relié au moteur : ouvre Peeko depuis l'onglet d'OBS." }));
    return;
  }
  if (state.scenes.length === 0) {
    list.replaceChildren(el("li", { className: "empty", textContent: "Aucune scène trouvée." }));
    return;
  }
  list.replaceChildren(...state.scenes.map(({ name }) => renderSceneRow(name)));
}

function renderSceneRow(name) {
  const scene = sceneSettings(name);
  const status = scene.layout === "ignore"
    ? { text: "Ignorée", cls: "off" }
    : scene.layout === "fullscreen"
      ? { text: "Plein écran", cls: "ok" }
      : isComplete(scene)
        ? { text: "✓ Sources OK", cls: "ok" }
        : { text: "⚠ Sources à choisir", cls: "warn" };

  const select = el("select", { title: "Disposition du clip vertical" },
    Object.entries(LAYOUT_LABELS).map(([value, label]) => el("option", { value, textContent: label, selected: value === scene.layout })));
  select.addEventListener("change", async () => {
    const next = { ...scene, layout: select.value };
    const ok = await saveScene(name, next, `« ${name} » : ${LAYOUT_LABELS[select.value]}`);
    if (ok && next.layout === "gameplay" && !isComplete(next)) openEditor(name);
  });

  const editButton = scene.layout === "ignore" ? null : el("button", {
    type: "button",
    textContent: scene.layout === "gameplay" ? "Sources…" : "Aperçu…",
    onclick: () => openEditor(name),
  });

  return el("li", { className: "scene" }, [
    el("div", { className: "scene-name", title: name }, [
      name,
      name === state.currentScene ? el("span", { className: "current", textContent: "● en cours" }) : null,
    ]),
    el("span", { className: `scene-state ${status.cls}`, textContent: status.text }),
    el("div", { className: "scene-controls" }, [select, editButton]),
  ]);
}

// --- éditeur d'une scène ---

function openEditor(name) {
  const draft = sceneSettings(name);
  state.editor = {
    scene: name,
    draft,
    items: [],
    itemsLoaded: false,
    sceneShot: null,
    sourceShots: new Map(), // nom de source → Image | { error }
  };
  $("main-view").hidden = true;
  $("editor").hidden = false;
  $("editor-title").textContent = name;
  const gameplay = draft.layout === "gameplay";
  $("source-pickers").hidden = !gameplay;
  $("share-row").hidden = !gameplay;
  $("fullscreen-tools").hidden = gameplay;
  $("editor-hint").textContent = gameplay
    ? "Choisis la source OBS de ta caméra et celle du jeu. Chaque source est filmée seule : ta webcam n'apparaîtra pas en double dans la partie jeu."
    : "Toute l'image de la scène sera utilisée dans le clip vertical.";
  $("fullscreen-mode").value = draft.fullscreen_mode;
  $("camera-share").value = Math.round(draft.camera_share * 100);
  updateShareLabel();
  renderSourcePickers();
  window.scrollTo(0, 0);
  refreshCaptures();
  if (gameplay) loadSceneItems();
}

function closeEditor() {
  state.editor = null;
  $("editor").hidden = true;
  $("main-view").hidden = false;
  loadScenes();
}

function refreshCaptures() {
  const editor = state.editor;
  editor.sourceShots.clear();
  loadSceneShot();
  for (const zone of ZONES) loadSourceShot(editor.draft[`${zone}_source`]);
  renderEditor();
}

async function loadSceneShot() {
  const editor = state.editor;
  const status = $("shot-status");
  status.hidden = false;
  status.textContent = "Capture de la scène…";
  try {
    const data = await api(`/api/obs/screenshot?source=${encodeURIComponent(editor.scene)}&width=${SCENE_SHOT_WIDTH}`);
    const image = await loadImage(data.image);
    if (state.editor !== editor) return;
    editor.sceneShot = image;
    const canvas = $("shot-canvas");
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    $("shot-wrap").style.aspectRatio = `${image.naturalWidth} / ${image.naturalHeight}`;
    status.hidden = true;
    renderEditor();
  } catch (err) {
    if (state.editor === editor) status.textContent = err.message;
  }
}

async function loadSourceShot(name) {
  const editor = state.editor;
  if (!name || editor.sourceShots.has(name)) return;
  editor.sourceShots.set(name, null); // en cours
  try {
    const data = await api(`/api/obs/screenshot?source=${encodeURIComponent(name)}&width=${SOURCE_SHOT_WIDTH}`);
    const image = await loadImage(data.image);
    if (state.editor !== editor) return;
    editor.sourceShots.set(name, image);
  } catch (err) {
    if (state.editor !== editor) return;
    editor.sourceShots.set(name, { error: err.message });
  }
  renderPreview();
}

// --- sources OBS de la scène ---

function usableItem(item) {
  return Boolean(item?.visible && item.rect && item.rect.w >= MIN_ITEM_SIZE && item.rect.h >= MIN_ITEM_SIZE);
}

async function loadSceneItems() {
  const editor = state.editor;
  try {
    const data = await api(`/api/obs/scene-items?scene=${encodeURIComponent(editor.scene)}`);
    if (state.editor !== editor) return;
    editor.items = data.items || [];
    editor.itemsLoaded = true;
    const missing = [];
    for (const zone of ZONES) {
      const key = `${zone}_source`;
      const chosen = editor.draft[key];
      if (chosen && !usableItem(editor.items.find((i) => i.name === chosen))) {
        editor.draft[key] = null;
        missing.push(chosen);
      }
      if (!editor.draft[key] && data.suggested?.[zone]) selectSource(zone, data.suggested[zone]);
    }
    if (missing.length) toast(`Source introuvable ou masquée dans la scène : ${missing.join(", ")}`, "error");
    renderSourcePickers();
    renderEditor();
  } catch (err) {
    toast(err.message, "error");
  }
}

function selectSource(zone, name) {
  const editor = state.editor;
  const other = ZONES.find((z) => z !== zone);
  editor.draft[`${zone}_source`] = name || null;
  if (name && editor.draft[`${other}_source`] === name) editor.draft[`${other}_source`] = null;
  if (name) loadSourceShot(name);
}

function renderSourcePickers() {
  const editor = state.editor;
  for (const zone of ZONES) {
    const select = $(`${zone}-source`);
    const placeholder = editor.itemsLoaded
      ? (editor.items.some(usableItem) ? "— Choisis une source —" : "Aucune source visible dans cette scène")
      : "Chargement des sources…";
    const options = [
      el("option", { value: "", textContent: placeholder, disabled: true }),
      ...editor.items.map((item) => {
        const reason = !item.visible ? " (masquée)" : usableItem(item) ? "" : " (hors de l'image)";
        return el("option", {
          value: item.name,
          textContent: `${item.name}${item.typeName && item.typeName !== item.name ? ` · ${item.typeName}` : ""}${reason}`,
          disabled: !usableItem(item),
        });
      }),
    ];
    select.replaceChildren(...options);
    select.value = editor.draft[`${zone}_source`] || "";
  }
}

function onSourceChange(zone, value) {
  if (!state.editor) return;
  selectSource(zone, value);
  renderSourcePickers();
  renderEditor();
}

function updateShareLabel() {
  $("camera-share-value").textContent = `${$("camera-share").value} %`;
}

// --- rendu ---

function renderEditor() {
  renderSceneShot();
  renderPreview();
}

// Capture de la scène, avec le contour des sources choisies (repère visuel).
function renderSceneShot() {
  const editor = state.editor;
  const canvas = $("shot-canvas");
  const ctx = canvas.getContext("2d");
  if (!editor?.sceneShot) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    return;
  }
  ctx.drawImage(editor.sceneShot, 0, 0, canvas.width, canvas.height);
  if (editor.draft.layout !== "gameplay") return;
  const lineWidth = Math.max(2, canvas.width / 320);
  const fontSize = Math.max(14, canvas.width / 40);
  for (const zone of ["game", "camera"]) {
    const item = editor.items.find((i) => i.name === editor.draft[`${zone}_source`]);
    if (!usableItem(item)) continue;
    const { x, y, w, h } = item.rect;
    const px = { x: x * canvas.width, y: y * canvas.height, w: w * canvas.width, h: h * canvas.height };
    ctx.lineWidth = lineWidth;
    ctx.strokeStyle = ZONE_COLORS[zone];
    ctx.strokeRect(px.x + lineWidth / 2, px.y + lineWidth / 2, px.w - lineWidth, px.h - lineWidth);
    ctx.font = `600 ${fontSize}px "Segoe UI", sans-serif`;
    const pad = fontSize * 0.3;
    ctx.fillStyle = ZONE_COLORS[zone];
    ctx.fillRect(px.x, px.y, ctx.measureText(ZONE_LABELS[zone]).width + pad * 2, fontSize + pad * 2);
    ctx.fillStyle = "#fff";
    ctx.textBaseline = "top";
    ctx.fillText(ZONE_LABELS[zone], px.x + pad, px.y + pad);
  }
}

// Dessine l'image « en remplissage » : recadrage au centre pour garder les proportions.
function drawCover(ctx, image, dx, dy, dw, dh) {
  const ratio = dw / dh;
  let x = 0;
  let y = 0;
  let w = image.naturalWidth;
  let h = image.naturalHeight;
  if (w / h > ratio) {
    const newW = h * ratio;
    x = (w - newW) / 2;
    w = newW;
  } else {
    const newH = w / ratio;
    y = (h - newH) / 2;
    h = newH;
  }
  ctx.drawImage(image, x, y, w, h, dx, dy, dw, dh);
}

function drawPlaceholder(ctx, text, x, y, w, h, color) {
  ctx.fillStyle = "#15171c";
  ctx.fillRect(x, y, w, h);
  ctx.strokeStyle = color;
  ctx.setLineDash([12, 10]);
  ctx.lineWidth = 3;
  ctx.strokeRect(x + 8, y + 8, w - 16, h - 16);
  ctx.setLineDash([]);
  ctx.fillStyle = "#9a9db0";
  ctx.font = "600 26px 'Segoe UI', sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  const lines = text.split("\n");
  lines.forEach((line, i) => ctx.fillText(line, x + w / 2, y + h / 2 + (i - (lines.length - 1) / 2) * 34));
  ctx.textAlign = "start";
}

function drawSourcePart(ctx, zone, x, y, w, h) {
  const name = state.editor.draft[`${zone}_source`];
  const shot = name ? state.editor.sourceShots.get(name) : undefined;
  if (shot instanceof HTMLImageElement) drawCover(ctx, shot, x, y, w, h);
  else if (!name) drawPlaceholder(ctx, `Choisis la source\n« ${ZONE_LABELS[zone]} »`, x, y, w, h, ZONE_COLORS[zone]);
  else if (shot?.error) drawPlaceholder(ctx, `${name}\n${shot.error}`, x, y, w, h, ZONE_COLORS[zone]);
  else drawPlaceholder(ctx, `${name}\ncapture…`, x, y, w, h, ZONE_COLORS[zone]);
}

function renderPreview() {
  const editor = state.editor;
  const ctx = $("preview-canvas").getContext("2d");
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, PREVIEW_W, PREVIEW_H);
  if (!editor) return;
  const draft = editor.draft;

  if (draft.layout === "gameplay") {
    const cameraH = Math.round(PREVIEW_H * draft.camera_share);
    drawSourcePart(ctx, "camera", 0, 0, PREVIEW_W, cameraH);
    drawSourcePart(ctx, "game", 0, cameraH, PREVIEW_W, PREVIEW_H - cameraH);
  } else {
    const image = editor.sceneShot;
    if (!image) return;
    if (draft.fullscreen_mode === "center_crop") {
      drawCover(ctx, image, 0, 0, PREVIEW_W, PREVIEW_H);
    } else {
      ctx.filter = "blur(24px) brightness(0.55)";
      drawCover(ctx, image, -40, -40, PREVIEW_W + 80, PREVIEW_H + 80);
      ctx.filter = "none";
      const fitH = PREVIEW_W * (image.naturalHeight / image.naturalWidth);
      ctx.drawImage(image, 0, (PREVIEW_H - fitH) / 2, PREVIEW_W, fitH);
    }
  }
  drawChannelName(ctx);
}

function drawChannelName(ctx) {
  const name = state.kickChannel?.username || state.settings?.kick_slug;
  if (!name) return;
  ctx.font = "700 30px 'Segoe UI', sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "alphabetic";
  ctx.lineWidth = 6;
  ctx.strokeStyle = "rgb(0 0 0 / 0.8)";
  ctx.strokeText(`kick.com/${name}`, PREVIEW_W / 2, PREVIEW_H - 48);
  ctx.fillStyle = "#fff";
  ctx.fillText(`kick.com/${name}`, PREVIEW_W / 2, PREVIEW_H - 48);
  ctx.textAlign = "start";
}

async function saveEditor() {
  const { scene, draft } = state.editor;
  if (!isComplete(draft)) {
    toast("Choisis la source de la caméra et celle du jeu avant de valider.", "error");
    return;
  }
  const ok = await saveScene(scene, draft, `« ${scene} » enregistrée`);
  if (ok) closeEditor();
}

// --- branchements ---

function bindEvents() {
  $("kick-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const slug = $("kick-slug").value.trim();
    if (slug) verifyKick(slug, true);
  });
  $("clips-dir").addEventListener("change", (event) => saveClipsDir(event.target.value));
  $("browse-dir").addEventListener("click", async () => {
    try {
      const { path } = await api("/api/browse-folder", { method: "POST" });
      if (path) {
        $("clips-dir").value = path;
        await saveClipsDir(path);
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("reload-scenes").addEventListener("click", loadScenes);
  $("capture-toggle").addEventListener("click", toggleCapture);
  $("capture-clip").addEventListener("click", markClip);
  $("capture-open").addEventListener("click", () => api("/api/capture/open-folder", { method: "POST" }).catch((err) => toast(err.message, "error")));
  $("capture-auto").addEventListener("change", (event) => {
    const capture = { ...state.settings.capture, auto_start: event.target.checked };
    saveSettings({ capture }, event.target.checked ? "La capture suivra le live" : "Capture manuelle seulement");
  });
  $("open-external").addEventListener("click", () => api("/api/open-external", { method: "POST" }).catch((err) => toast(err.message, "error")));

  $("editor-back").addEventListener("click", closeEditor);
  $("editor-cancel").addEventListener("click", closeEditor);
  $("editor-save").addEventListener("click", saveEditor);
  $("refresh-shot").addEventListener("click", () => { if (state.editor) refreshCaptures(); });
  for (const zone of ZONES) {
    $(`${zone}-source`).addEventListener("change", (event) => onSourceChange(zone, event.target.value));
  }
  $("camera-share").addEventListener("input", (event) => {
    if (!state.editor) return;
    state.editor.draft.camera_share = Number(event.target.value) / 100;
    updateShareLabel();
    renderPreview();
  });
  $("fullscreen-mode").addEventListener("change", (event) => {
    if (!state.editor) return;
    state.editor.draft.fullscreen_mode = event.target.value;
    renderPreview();
  });
}

bindEvents();
loadState();
setInterval(loadState, STATE_POLL_MS);
setInterval(() => { if (!state.editor) loadScenes(); }, SCENES_POLL_MS);
