// Interface de l'onglet Peeko (servie par le moteur local).

import { locale, resolveLanguage, setLanguage } from "./i18n.js";

const TOKEN_KEY = "peeko-token";
const LANGUAGE_KEY = "peeko-language";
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
const REASON_LABELS = {
  hotkey: "raccourci", button: "bouton", chat_laugh: "rires du chat", chat_peak: "pic du chat", kick_clip: "clip Kick",
  audio: "micro", voice: "commande vocale",
};
const MONTAGE_STATES = {
  idle: ["", ""], waiting: ["En attente", ""], running: ["● Montage…", "ok"], done: ["Terminé", "ok"], error: ["Erreur", "bad"],
};
const VOICE_STATES = {
  off: ["", ""], disabled: ["Désactivée", ""], downloading: ["Téléchargement…", ""], loading: ["Chargement…", ""],
  ready: ["Prête", "ok"], listening: ["● Écoute", "ok"], error: ["Erreur", "bad"],
};
const AUDIO_STATES = {
  off: ["Arrêté", ""], disabled: ["Désactivé", ""], no_source: ["Aucun micro trouvé", "bad"],
  listening: ["● Écoute", "ok"], error: ["Erreur", "bad"],
};
const CHAT_STATES = {
  off: ["Arrêtée", ""], disabled: ["Désactivée", ""], unsupported: ["Pas encore pour Twitch", ""],
  no_channel: ["Chaîne Kick à renseigner", "bad"],
  connecting: ["Connexion…", ""], connected: ["● Connectée", "ok"], error: ["Erreur", "bad"],
};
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
  chat: null,
  audio: null,
  moments: null,
  voice: null,
  montage: null,
  review: null,
  reviewView: null,
  publish: null,
  publishData: null,
  publishView: null,
  audioSources: null,
  captureBusy: false,
  noticeSeen: null,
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
    platform: state.settings.platform,
    twitch_login: state.settings.twitch_login,
    clips_dir: state.settings.clips_dir,
    scenes,
    capture: state.settings.capture,
    chat: state.settings.chat,
    audio: state.settings.audio,
    threshold: state.settings.threshold,
    voice: state.settings.voice,
    montage: state.settings.montage,
    subtitles: state.settings.subtitles,
    titles: state.settings.titles,
    publish: state.settings.publish,
    language: state.settings.language,
    onboarded: state.settings.onboarded,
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
    state.chat = data.chat;
    state.audio = data.audio;
    state.moments = data.moments;
    state.voice = data.voice;
    state.montage = data.montage;
    state.review = data.review;
    state.publish = data.publish;
    showCaptureNotice(data.capture?.notice);
    if (firstLoad) {
      state.settings = data.settings;
      applyLanguage(data.settings.language || "auto");
      state.links = data.links || {};
      renderLinks(data.links, data.version);
      if (!data.settings.onboarded) openWizard();
      if (data.links?.guide) {
        const french = document.documentElement.lang === "fr" && data.links.guide_fr;
        $("guide-link").href = french ? data.links.guide_fr : data.links.guide;
        $("guide-link").hidden = false;
      }
      fillSettingsForm();
      loadPublish();
    }
    renderPills();
    renderCapture();
    renderChat();
    renderAudio();
    renderMoments();
    renderVoice();
    renderMontage();
    renderReviewCard();
    renderPublishCard();
    renderModels(data.models);
    renderUpdate(data.update);
    if (state.publishView && (data.publish?.queue?.current || data.publish?.queue?.scheduled)) loadPublish();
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
  return new Date(seconds * 1000).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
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

// --- détection dans le chat ---

function renderChat() {
  const chat = state.chat;
  if (!chat) return;
  const [label, kind] = CHAT_STATES[chat.state] || [chat.state, ""];
  const badge = $("chat-state");
  badge.textContent = label;
  badge.className = `chat-state ${kind}`;
  let detail = "";
  if (chat.state === "connected" || chat.messages) {
    detail = `${chat.messages} messages dont ${chat.laughs} rires · ${chat.per_minute} msg/min`;
  }
  if (chat.error) detail = chat.error;
  $("chat-detail").textContent = detail;
}

// --- moments forts (score combiné) ---

function thresholdHint(value) {
  if (value <= 0.8) return "Bas : beaucoup de clips, à trier après le live.";
  if (value < 1.3) return "Normal : des rires dans le chat suffisent ; un pic de messages ou un cri a besoin d'un autre signal.";
  return "Haut : il faut que le chat et le micro réagissent ensemble.";
}

function renderMoments() {
  const moments = state.moments;
  if (!moments) return;
  const slider = $("threshold");
  if (document.activeElement !== slider) slider.value = moments.threshold;
  $("threshold-value").textContent = Number(slider.value).toFixed(1);
  $("threshold-hint").textContent = thresholdHint(Number(slider.value));

  $("moments").replaceChildren(...(moments.decisions || []).slice(0, 8).map((d) => {
    const signals = Object.keys(d.signals).map((r) => REASON_LABELS[r] || r).join(" + ");
    let meta = `${formatClock(d.time)} · score ${d.combined}`;
    if (!d.accepted) meta += " · écarté";
    else if (!d.captured) meta += " · non capturé";
    const sample = d.details?.chat_laugh?.sample || d.details?.chat_peak?.sample || [];
    return el("li", { className: d.accepted && d.captured ? "" : "missed", title: d.error || sample.join(" | ") }, [
      el("span", { className: "clip-name", textContent: `${d.accepted ? "✓" : "·"} ${signals}` }),
      el("span", { className: "clip-meta", textContent: meta }),
    ]);
  }));
}

// --- micro ---

function renderAudio() {
  const audio = state.audio;
  if (!audio) return;
  const [label, kind] = AUDIO_STATES[audio.state] || [audio.state, ""];
  $("audio-state").textContent = label;
  $("audio-state").className = `chat-state ${kind}`;
  let detail = "";
  if (audio.state === "listening") {
    const usual = audio.usual_db === null ? "en cours d'apprentissage" : `${audio.usual_db} dB`;
    detail = `${audio.source} · niveau ${audio.level_db} dB · habituel ${usual}`;
  }
  if (audio.error) detail = audio.error;
  $("audio-detail").textContent = detail;
}

function renderVoice() {
  const voice = state.voice;
  if (!voice) return;
  const enabled = state.settings?.voice?.enabled !== false;
  const [label, kind] = enabled ? (VOICE_STATES[voice.state] || [voice.state, ""]) : VOICE_STATES.disabled;
  $("voice-state").textContent = label;
  $("voice-state").className = `chat-state ${kind}`;
  let detail = "« Peeko clip »";
  if (enabled && voice.state === "downloading") {
    const percent = voice.progress === null ? "" : ` ${Math.round(voice.progress * 100)} %`;
    detail = `Téléchargement du modèle vocal français (42 Mo, une seule fois)…${percent}`;
  } else if (enabled && voice.state === "listening") {
    detail = `Dis « Peeko clip » après un moment drôle. Entendu ${voice.detections} fois pendant cette capture.`;
  } else if (enabled && voice.error) {
    detail = voice.error;
  }
  $("voice-detail").textContent = detail;
}

// --- montage ---

function renderMontage() {
  const montage = state.montage;
  if (!montage) return;
  const [label, kind] = MONTAGE_STATES[montage.state] || [montage.state, ""];
  $("montage-state").textContent = label;
  $("montage-state").className = `chat-state ${kind}`;
  let detail = "À la fin du live, chaque moment devient un clip vertical prêt à poster.";
  if (montage.state === "running") {
    const step = montage.step === "subtitles" ? "sous-titres…" : `${Math.round(montage.progress * 100)} %`;
    detail = `Clip ${Math.min(montage.done + 1, montage.total)} sur ${montage.total} · ${step}`;
  } else if (montage.state === "waiting") {
    detail = "Le montage reprendra après la capture en cours.";
  } else if (montage.state === "done") {
    detail = montage.total ? `${montage.total} clip(s) prêts à poster.` : "Aucun clip.";
    if (montage.skipped) {
      detail += ` ${montage.skipped} moment(s) ignoré(s) : moins de 6 s de vidéo enregistrée (capture arrêtée trop tôt ?).`;
    }
  } else if (montage.error) {
    detail = montage.error;
  }
  $("montage-detail").textContent = detail;
  $("montage-run").disabled = montage.state === "running" || Boolean(state.capture?.active);
  $("montage-open").hidden = !(montage.outputs || []).length;
  $("montage-outputs").replaceChildren(...(montage.outputs || []).slice(-6).reverse().map((clip) => el("li", {}, [
    el("span", { className: "clip-name", textContent: clip.file, title: clip.path }),
    el("span", { className: "clip-meta", textContent: `${Math.round(clip.duration)} s` }),
  ])));
}

function montageSettingsFromForm() {
  return {
    ...state.settings.montage,
    auto: $("montage-auto").checked,
    before: Number($("montage-before").value),
    after: Number($("montage-after").value),
    overlay: $("montage-overlay").checked,
    manual_mode: document.querySelector('input[name="clip-mode"]:checked')?.value || "around",
    last_seconds: Number($("clip-last-seconds").value),
  };
}

function renderClipMode() {
  const mode = document.querySelector('input[name="clip-mode"]:checked')?.value || "around";
  $("clip-last-row").hidden = mode !== "last";
}

function renderSubtitlesSwitch() {
  const on = $("subtitles-enabled").checked;
  $("subtitles-options").hidden = !on;
  $("subtitles-summary").textContent = on ? "Activés" : "Désactivés";
  $("subtitles-summary").className = `chat-state ${on ? "ok" : ""}`;
}

// --- modèles d'IA ---

const MODEL_INFO = {
  small: ["Sous-titres (rapide)", "Whisper small"],
  medium: ["Sous-titres", "Whisper medium"],
  "large-v3": ["Sous-titres (maximale)", "Whisper large-v3"],
  titles: ["Titres par l'IA", "Qwen3 4B"],
  nvidia: ["Pack NVIDIA", "cuBLAS : sous-titres et titres sur ta carte graphique, bien plus rapides"],
};

function formatSize(mb) {
  return mb >= 1000 ? `${(mb / 1000).toFixed(1).replace(".", ",")} Go` : `${mb} Mo`;
}

function renderModels(models) {
  if (!models) return;
  state.models = models;
  renderWizardModels(models);
  $("models-list").replaceChildren(...modelRows(models));
  renderModelsSummary(models);
}

function modelRows(models) {
  return Object.entries(models).map(([name, info]) => {
    const [label, detail] = MODEL_INFO[name] || [name, ""];
    const right = [];
    if (info.state === "ready") right.push(el("span", { className: "state ok", textContent: "✓ Prêt" }));
    else if (info.state === "downloading") right.push(el("span", { className: "state", textContent: `${Math.round((info.progress || 0) * 100)} %` }));
    else {
      if (info.state === "error") right.push(el("span", { className: "state bad", textContent: "Erreur", title: info.error || "" }));
      right.push(el("button", {
        type: "button", className: "primary", textContent: `Télécharger (${formatSize(info.size_mb)})`,
        onclick: () => downloadModel(name),
      }));
    }
    const children = [
      el("div", { className: "what" }, [el("span", { textContent: label }), el("span", { textContent: detail })]),
      el("div", { className: "row wrap end-inline" }, right),
    ];
    if (info.state === "downloading") {
      children.push(el("div", { className: "progress" }, [el("span", { style: `width: ${Math.round((info.progress || 0) * 100)}%` })]));
    }
    if (info.state === "error" && info.error) children.push(el("p", { className: "model-error", textContent: info.error }));
    return el("li", { className: "model" }, children);
  });
}

function renderModelsSummary(models) {
  const missing = Object.entries(models).filter(([, i]) => i.state !== "ready");
  $("models-summary").textContent = missing.length ? `${missing.length} à télécharger` : "Prêts";
  $("models-summary").className = `chat-state ${missing.length ? "" : "ok"}`;
  // Bannière (onglet Clips) : les sous-titres ou les titres sont activés mais leur modèle manque
  const whisper = Object.keys(models).find((n) => ["small", "medium", "large-v3"].includes(n));
  const needs = [];
  if (state.settings?.subtitles?.enabled !== false && whisper && models[whisper].state !== "ready") needs.push("les sous-titres");
  if (state.settings?.titles?.auto !== false && models.titles && models.titles.state !== "ready") needs.push("les titres");
  $("models-banner").hidden = !needs.length;
  if (needs.length) {
    $("models-banner-text").textContent = needs.length === 2
      ? "Télécharge les modèles d'IA pour les sous-titres et les titres."
      : needs[0] === "les sous-titres" ? "Télécharge le modèle d'IA des sous-titres." : "Télécharge le modèle d'IA des titres.";
  }
}

async function downloadModel(name) {
  try {
    const { models } = await api(`/api/models/${name}/download`, { method: "POST" });
    renderModels(models);
    toast("Téléchargement lancé");
  } catch (err) {
    toast(err.message, "error");
  }
}

// --- premier lancement guidé ---

const WIZARD_STEPS = 5;
let wizardStep = 0;

function openWizard() {
  const s = state.settings;
  for (const radio of document.querySelectorAll('input[name="wizard-language"]')) {
    radio.checked = radio.value === (document.documentElement.lang === "en" ? "en" : "fr");
  }
  const platform = s.platform || "kick";
  for (const radio of document.querySelectorAll('input[name="wizard-platform"]')) radio.checked = radio.value === platform;
  $("wizard-channel").value = (platform === "twitch" ? s.twitch_login : s.kick_slug) || "";
  const mode = s.montage?.manual_mode || "last";
  for (const radio of document.querySelectorAll('input[name="wizard-clip-mode"]')) radio.checked = radio.value === mode;
  $("wizard-last-seconds").value = String(s.montage?.last_seconds || 30);
  $("wizard-subtitles").checked = s.subtitles?.enabled !== false;
  $("wizard-titles").checked = s.titles?.auto !== false;
  wizardStep = 0;
  $("wizard").hidden = false;
  renderWizard();
}

function renderWizard() {
  for (const step of document.querySelectorAll(".wizard-step")) step.hidden = Number(step.dataset.step) !== wizardStep;
  $("wizard-dots").replaceChildren(...Array.from({ length: WIZARD_STEPS }, (_, i) => el("span", { className: i <= wizardStep ? "on" : "" })));
  $("wizard-back").hidden = wizardStep === 0;
  $("wizard-next").textContent = wizardStep === WIZARD_STEPS - 1 ? "Configurer mes scènes" : "Suivant";
  $("wizard-last-row").hidden = document.querySelector('input[name="wizard-clip-mode"]:checked')?.value !== "last";
  if (wizardStep === 3) renderWizardModels(state.models);
}

function renderWizardModels(models) {
  if (!models || $("wizard").hidden) return;
  $("wizard-models").replaceChildren(...modelRows(models));
}

async function wizardSave() {
  const s = state.settings;
  if (wizardStep === 1) {
    const platform = document.querySelector('input[name="wizard-platform"]:checked')?.value || "kick";
    const name = $("wizard-channel").value.trim();
    const changes = platform === "twitch" ? { platform, twitch_login: name } : { platform, kick_slug: name };
    if (await saveSettings(changes, "Chaîne enregistrée")) {
      $("kick-slug").value = state.settings.kick_slug || "";
      $("twitch-login").value = state.settings.twitch_login || "";
      renderPlatform();
    }
  } else if (wizardStep === 2) {
    const manualMode = document.querySelector('input[name="wizard-clip-mode"]:checked')?.value || "around";
    await saveSettings({ montage: { ...s.montage, manual_mode: manualMode, last_seconds: Number($("wizard-last-seconds").value) } }, "Réglages enregistrés");
  } else if (wizardStep === 3) {
    await saveSettings({
      subtitles: { ...s.subtitles, enabled: $("wizard-subtitles").checked },
      titles: { ...s.titles, auto: $("wizard-titles").checked },
    }, "Réglages enregistrés");
  }
}

async function finishWizard(openScenes) {
  await saveSettings({ onboarded: true }, "C'est prêt !");
  $("wizard").hidden = true;
  fillSettingsForm();
  if (openScenes) openSection($("scenes").closest("details"));
}

function bindWizard() {
  $("wizard-next").addEventListener("click", async () => {
    await wizardSave();
    if (wizardStep === WIZARD_STEPS - 1) return finishWizard(true);
    wizardStep += 1;
    renderWizard();
  });
  $("wizard-back").addEventListener("click", () => { wizardStep = Math.max(0, wizardStep - 1); renderWizard(); });
  $("wizard-skip").addEventListener("click", () => finishWizard(false));
  for (const radio of document.querySelectorAll('input[name="wizard-clip-mode"]')) radio.addEventListener("change", renderWizard);
  for (const radio of document.querySelectorAll('input[name="wizard-language"]')) {
    radio.addEventListener("change", async () => {
      if (await saveSettings({ language: radio.value }, "Réglages enregistrés")) applyLanguage(radio.value);
    });
  }
}

// --- mise à jour ---

function renderUpdate(update) {
  $("update-banner").hidden = !update;
  if (!update) return;
  $("update-text").textContent = `Nouvelle version de Peeko : ${update.version}`;
  $("update-text").title = update.notes || "";
  $("update-link").href = update.url;
}

// --- onglets ---

function openSection(details) {
  // une seule page : on déplie la section voulue et on la fait défiler jusqu'à l'écran
  if (!details) return;
  details.open = true;
  details.scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderLinks(links, version) {
  $("app-version").textContent = version ? `Peeko ${version}` : "";
  const donate = links?.donate || {};
  for (const name of ["buymeacoffee", "bakchich"]) {
    $(`donate-${name}`).hidden = !donate[name];
    if (donate[name]) $(`donate-${name}`).href = donate[name];
  }
  $("donate-card").hidden = !donate.buymeacoffee && !donate.bakchich;
  $("discord-link").hidden = !links?.discord;
  if (links?.discord) $("discord-link").href = links.discord;
}

async function loadAudioSources() {
  try {
    state.audioSources = await api("/api/obs/audio-sources");
  } catch {
    state.audioSources = state.audioSources || { sources: [], suggested: null };
  }
  renderAudioSources();
}

function renderAudioSources() {
  const select = $("audio-source");
  const current = state.settings?.audio?.source || "";
  const list = state.audioSources?.sources || [];
  const suggested = state.audioSources?.suggested;
  const options = [el("option", { value: "", textContent: `Automatique${suggested ? ` (${suggested})` : ""}` })];
  for (const source of list) {
    options.push(el("option", { value: source.name, textContent: `${source.name} · ${source.typeName}` }));
  }
  if (current && !list.some((s) => s.name === current)) {
    options.push(el("option", { value: current, textContent: `${current} (introuvable)` }));
  }
  select.replaceChildren(...options);
  select.value = current;
}

function audioSettingsFromForm() {
  return {
    enabled: $("audio-enabled").checked,
    source: $("audio-source").value,
    sensitivity: $("audio-sensitivity").value,
  };
}

function chatSettingsFromForm() {
  return {
    enabled: $("chat-enabled").checked,
    kick_clips: $("chat-clips").checked,
    sensitivity: $("chat-sensitivity").value,
    laugh_words: $("chat-words").value.split(",").map((w) => w.trim()).filter(Boolean),
  };
}

async function saveChatSettings() {
  const ok = await saveSettings({ chat: chatSettingsFromForm() }, "Détection du chat enregistrée (prochaine capture)");
  if (ok) $("chat-words").value = (state.settings.chat?.laugh_words || []).join(", ");
}

// Messages du moteur (raccourci « Clip ! » pressé en jeu) : affichés une seule fois.
function showCaptureNotice(notice) {
  if (!notice) return;
  if (state.noticeSeen !== null && notice.id > state.noticeSeen && notice.message) {
    toast(notice.message, notice.kind);
  }
  state.noticeSeen = notice.id;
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

function renderPlatform() {
  const platform = state.settings?.platform || "kick";
  $("platform").value = platform;
  $("kick-fields").hidden = platform !== "kick";
  $("twitch-fields").hidden = platform !== "twitch";
  $("chat-section").hidden = platform !== "kick"; // réglages du chat Kick seulement
  const login = state.settings?.twitch_login;
  $("twitch-result").textContent = login ? `✓ twitch.tv/${login}` : "Indique ta chaîne Twitch.";
  const label = badgeLabel();
  $("montage-badge").textContent = label
    ? `Badge des clips : logo ${platform === "twitch" ? "Twitch" : "Kick"} + « ${label} ».`
    : "Renseigne ta chaîne (carte Chaîne) pour afficher le badge.";
}

function fillSettingsForm() {
  $("kick-slug").value = state.settings.kick_slug || "";
  $("twitch-login").value = state.settings.twitch_login || "";
  renderPlatform();
  $("clips-dir").value = state.settings.clips_dir || "";
  const chat = state.settings.chat || {};
  $("chat-enabled").checked = chat.enabled !== false;
  $("chat-clips").checked = chat.kick_clips !== false;
  $("chat-sensitivity").value = chat.sensitivity || "normal";
  $("chat-words").value = (chat.laugh_words || []).join(", ");
  const audio = state.settings.audio || {};
  $("audio-enabled").checked = audio.enabled !== false;
  $("audio-sensitivity").value = audio.sensitivity || "normal";
  $("voice-enabled").checked = state.settings.voice?.enabled !== false;
  const montage = state.settings.montage || {};
  $("montage-auto").checked = montage.auto !== false;
  $("montage-before").value = montage.before ?? 15;
  $("montage-after").value = montage.after ?? 20;
  $("montage-overlay").checked = montage.overlay !== false;
  const mode = montage.manual_mode || "around";
  for (const radio of document.querySelectorAll('input[name="clip-mode"]')) radio.checked = radio.value === mode;
  $("clip-last-seconds").value = String(montage.last_seconds ?? 30);
  if (!$("clip-last-seconds").value) $("clip-last-seconds").value = "30";
  renderClipMode();
  const subtitles = state.settings.subtitles || {};
  $("subtitles-enabled").checked = subtitles.enabled !== false;
  renderSubtitlesSwitch();
  $("subtitles-mode").value = subtitles.mode || "auto";
  $("subtitles-quality").value = subtitles.quality || "auto";
  $("subtitles-position").value = subtitles.position || "under_camera";
  fillTitleSettings();
  loadAudioSources();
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
      channel.followers !== null ? `${channel.followers.toLocaleString(locale())} abonnés` : null,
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
      renderPlatform();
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
  // Même place que dans les clips montés : juste sous la webcam, sinon en haut (hors des boutons des applis).
  drawChannelName(ctx, draft.layout === "gameplay" ? draft.camera_share + 0.012 : 0.09);
}

// Logo « K » officiel de Kick (boîte 26 × 26), comme dans les clips montés.
const KICK_LOGO = [
  [1, 0], [9.76711, 0], [9.76711, 5.79452], [12.589, 5.79452], [12.589, 2.82193], [15.5616, 2.82193],
  [15.5616, 0], [24.1781, 0], [24.1781, 8.61645], [21.3561, 8.61645], [21.3561, 11.589], [18.3836, 11.589],
  [18.3836, 14.411], [21.3561, 14.411], [21.3561, 17.3836], [24.1781, 17.3836], [24.1781, 26], [15.5616, 26],
  [15.5616, 23.1781], [12.589, 23.1781], [12.589, 20.2055], [9.76711, 20.2055], [9.76711, 26], [1, 26],
];

// Même nom que dans les clips montés : la chaîne telle qu'elle est écrite dans la carte Chaîne.
function badgeName() {
  const settings = state.settings || {};
  if (settings.montage?.overlay === false) return "";
  return (settings.platform === "twitch" ? settings.twitch_login : settings.kick_slug) || "";
}

function badgeLabel() {
  const name = badgeName();
  const platform = state.settings?.platform === "twitch" ? "Twitch" : "Kick";
  return name ? `${platform} : ${name}` : "";
}

// Logo « Glitch » officiel de Twitch (boîte 2400 × 2800), comme dans les clips montés.
const TWITCH_OUTER = [[500, 0], [0, 500], [0, 2300], [600, 2300], [600, 2800], [1100, 2300], [1500, 2300], [2400, 1400], [2400, 0]];
const TWITCH_INNER = [[2200, 1300], [1800, 1700], [1400, 1700], [1050, 2050], [1050, 1700], [600, 1700], [600, 200], [2200, 200]];
const TWITCH_EYES = [
  [[1700, 550], [1900, 550], [1900, 1150], [1700, 1150]],
  [[1150, 550], [1350, 550], [1350, 1150], [1150, 1150]],
];
const BADGE_STYLES = {
  kick: {
    label: "Kick", background: "rgb(10 10 10 / 0.8)", prefix: "#53fc18", name: "#fff", box: [1, 0, 24.1781, 26],
    shapes: [[KICK_LOGO, "#53fc18"]],
  },
  twitch: {
    label: "Twitch", background: "rgb(145 70 255 / 0.94)", prefix: "#fff", name: "#fff", box: [0, 0, 2400, 2800],
    shapes: [[TWITCH_OUTER, "#fff"], [TWITCH_INNER, "#9146ff"], ...TWITCH_EYES.map((eye) => [eye, "#fff"])],
  },
};

// Badge « logo Kick + Kick : nom », dont le haut est à `top` (0 à 1) de la hauteur.
function drawChannelName(ctx, top) {
  const name = badgeName();
  if (!name) return;
  const style = BADGE_STYLES[state.settings?.platform] || BADGE_STYLES.kick;
  const size = 22; // 44 px sur 1080, à l'échelle de l'aperçu (540)
  ctx.font = `700 ${size}px 'Segoe UI', sans-serif`;
  const prefix = `${style.label} : `;
  const prefixW = ctx.measureText(prefix).width;
  const textW = prefixW + ctx.measureText(name).width;
  const capH = size * 0.7;
  const logoH = capH * 1.25;
  const [boxLeft, boxTop, boxRight, boxBottom] = style.box;
  const logoW = logoH * ((boxRight - boxLeft) / (boxBottom - boxTop));
  const padX = size * 0.55;
  const padY = size * 0.42;
  const gap = size * 0.38;
  const h = logoH + 2 * padY;
  const w = Math.min(PREVIEW_W, padX + logoW + gap + textW + padX);
  const x = (PREVIEW_W - w) / 2;
  const y = Math.min(Math.max(0, PREVIEW_H * top), PREVIEW_H - h);
  ctx.fillStyle = style.background;
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, h / 2);
  ctx.fill();
  const scale = logoH / (boxBottom - boxTop);
  for (const [points, color] of style.shapes) {
    ctx.fillStyle = color;
    ctx.beginPath();
    points.forEach(([px, py], i) => {
      const lx = x + padX + (px - boxLeft) * scale;
      const ly = y + padY + (py - boxTop) * scale;
      if (i === 0) ctx.moveTo(lx, ly);
      else ctx.lineTo(lx, ly);
    });
    ctx.closePath();
    ctx.fill();
  }
  ctx.textBaseline = "middle";
  const textX = x + padX + logoW + gap;
  ctx.fillStyle = style.prefix;
  ctx.fillText(prefix, textX, y + h / 2 + 1);
  ctx.fillStyle = style.name;
  ctx.fillText(name, textX + prefixW, y + h / 2 + 1, w - (textX - x) - prefixW - padX);
  ctx.textBaseline = "alphabetic";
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

// --- liste de validation ---

const LANGUAGE_LABELS = { en: "EN", fr: "FR", es: "ES", ar: "AR" };
const REVIEW_STATES = {
  idle: ["", ""], waiting: ["En attente de la fin du live", ""], downloading: ["Téléchargement de l'IA…", ""],
  loading: ["Chargement de l'IA…", ""], writing: ["✨ Écriture…", "ok"],
};
const TEXT_STATES = {
  none: "Pas encore de texte", queued: "En file d'attente…", writing: "✨ L'IA écrit…", done: "", error: "Erreur de l'IA",
};

function renderReviewCard() {
  const review = state.review;
  if (!review) return;
  const toSort = review.to_sort || 0;
  $("review-count").textContent = String(toSort);
  $("review-count").className = `count ${toSort ? "on" : ""}`;
  if (!review.error && review.available) {
    $("review-detail").textContent = toSort ? `${toSort} clip(s) à trier.` : "Regarde, corrige le titre, puis garde ou jette.";
  }
  const [label, kind] = REVIEW_STATES[review.state] || [review.state, ""];
  $("review-state").textContent = review.queue && review.state !== "writing" ? `${label} (${review.queue})` : label;
  $("review-state").className = `chat-state ${kind}`;
  if (review.error) $("review-detail").textContent = review.error;
  if (!review.available) $("review-detail").textContent = "L'IA des titres n'est pas installée dans ce moteur.";
  if (state.reviewView) {
    const busy = review.state === "writing" || review.queue;
    $("review-progress").textContent = busy
      ? `${review.state === "writing" ? "L'IA écrit" : label}${review.queue ? ` · ${review.queue} en attente` : ""}`
      : "";
    $("review-progress").className = `chat-state ${busy ? "ok" : ""}`;
  }
}

function fillTitleSettings() {
  const titles = state.settings.titles || { auto: true, languages: ["en", "fr", "es", "ar"] };
  $("titles-auto").checked = titles.auto !== false;
  for (const box of $("titles-languages").querySelectorAll("input")) {
    box.checked = titles.languages.includes(box.value);
  }
}

async function saveTitleSettings() {
  const boxes = [...$("titles-languages").querySelectorAll("input")];
  const previous = state.settings.titles?.languages || [];
  // on garde l'ordre déjà choisi (la 1re langue = titre principal), les nouvelles à la fin
  const checked = boxes.filter((b) => b.checked).map((b) => b.value);
  const languages = [...previous.filter((l) => checked.includes(l)), ...checked.filter((l) => !previous.includes(l))];
  if (!languages.length) {
    toast("Garde au moins une langue", "error");
    fillTitleSettings();
    return;
  }
  await saveSettings({ titles: { auto: $("titles-auto").checked, languages } }, "Titres enregistrés");
}

function videoUrl(session, file) {
  const query = new URLSearchParams({ session, file, token });
  return `/api/clips/video?${query}`;
}

async function openReview(session) {
  state.reviewView = { session: session || "", clips: [], languages: [], tabs: {} };
  $("main-view").hidden = true;
  $("review").hidden = false;
  window.scrollTo(0, 0);
  await loadReview(true);
}

function closeReview() {
  for (const video of $("review-list").querySelectorAll("video")) video.pause();
  state.reviewView = null;
  $("review").hidden = true;
  $("main-view").hidden = false;
}

async function loadReview(full = false) {
  const view = state.reviewView;
  if (!view) return;
  try {
    const query = view.session ? `?${new URLSearchParams({ session: view.session })}` : "";
    const data = await api(`/api/clips${query}`);
    if (state.reviewView !== view) return;
    view.session = data.session;
    view.languages = data.languages;
    $("review-session").replaceChildren(...data.sessions.map((s) => el("option", {
      value: s.name, textContent: `${s.name} · ${s.clips} clip(s) à trier`,
    })));
    $("review-session").value = data.session;
    const previous = new Map(view.clips.map((c) => [c.file, c]));
    view.clips = data.clips;
    renderReviewSummary();
    if (full || data.clips.length !== previous.size) {
      $("review-list").replaceChildren(...data.clips.map(reviewItem));
      if (!data.clips.length) {
        $("review-list").replaceChildren(el("li", { className: "empty", textContent: "Aucun clip monté pour l'instant." }));
      }
      return;
    }
    // Mise à jour douce : on ne touche pas au clip en cours de modification ni aux vidéos qui jouent
    for (const clip of data.clips) {
      const old = previous.get(clip.file);
      const node = $("review-list").querySelector(`[data-file="${CSS.escape(clip.file)}"]`);
      if (!node || !old) continue;
      if (JSON.stringify(old.texts) === JSON.stringify(clip.texts)) continue;
      const editing = document.activeElement?.matches?.("input, textarea") && node.contains(document.activeElement);
      if (editing) continue;
      const video = node.querySelector("video");
      const fresh = reviewItem(clip);
      if (video) fresh.querySelector("video")?.replaceWith(video);
      node.replaceWith(fresh);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderReviewSummary() {
  const count = state.reviewView.clips.length;
  $("review-summary").textContent = count
    ? `${count} clip(s) à trier. Corrige les textes avant de garder : « Garder » range le clip dans le dossier `
      + "Validés (il sera publié au Sprint 8), « Jeter » le supprime définitivement."
    : "";
}

function reviewItem(clip) {
  const view = state.reviewView;
  const languages = view.languages.length ? view.languages : Object.keys(clip.titles);
  const tab = view.tabs[clip.file] && languages.includes(view.tabs[clip.file]) ? view.tabs[clip.file] : languages[0];
  const media = clip.exists
    ? el("video", { src: videoUrl(view.session, clip.file), controls: true, preload: "metadata", playsInline: true })
    : el("div", { className: "missing", textContent: "Fichier déplacé ou supprimé" });

  const reasons = (clip.reasons || []).map((r) => el("span", { className: "chip", textContent: REASON_LABELS[r] || r }));
  const transcript = clip.subtitles?.text
    ? el("p", { className: "transcript", textContent: clip.subtitles.text, title: "Ce qui est dit (sous-titres)", dir: "auto" })
    : null;

  const tabs = el("div", { className: "lang-tabs" }, languages.map((lang) => el("button", {
    type: "button",
    className: lang === tab ? "active" : "",
    textContent: LANGUAGE_LABELS[lang] || lang,
    title: lang === languages[0] ? "Langue du titre principal" : "",
    onclick: () => {
      view.tabs[clip.file] = lang;
      const node = $("review-list").querySelector(`[data-file="${CSS.escape(clip.file)}"]`);
      const video = node.querySelector("video");
      const fresh = reviewItem(view.clips.find((c) => c.file === clip.file) || clip);
      if (video) fresh.querySelector("video")?.replaceWith(video);
      node.replaceWith(fresh);
    },
  })));
  const rtl = tab === "ar" ? "rtl" : "ltr";
  const title = el("input", { type: "text", value: clip.titles[tab] || "", placeholder: "Titre", maxLength: 70, dir: rtl });
  const description = el("textarea", { value: clip.descriptions[tab] || "", placeholder: "Description", maxLength: 220, dir: rtl, rows: 2 });
  const hashtags = el("input", {
    type: "text", value: (clip.hashtags || []).join(" "), placeholder: "#hashtags", spellcheck: false,
  });
  title.addEventListener("change", () => saveClip(clip.file, { titles: { ...currentClip(clip.file).titles, [tab]: title.value } }));
  description.addEventListener("change", () => saveClip(clip.file, {
    descriptions: { ...currentClip(clip.file).descriptions, [tab]: description.value },
  }));
  hashtags.addEventListener("change", () => saveClip(clip.file, { hashtags: hashtags.value }));

  const textState = clip.texts?.state || "none";
  const stateLine = el("span", {
    className: `texts-state ${textState === "error" ? "bad" : ""}`,
    textContent: TEXT_STATES[textState] ?? "",
    title: clip.texts?.error || "",
  });
  const busy = textState === "queued" || textState === "writing";
  const actions = el("div", { className: "review-actions" }, [
    el("button", {
      type: "button", className: "keep", textContent: "✓ Garder", disabled: textState === "writing",
      title: "Range le clip et ses textes dans le dossier Validés",
      onclick: (event) => sortClip(clip.file, "keep", event.currentTarget),
    }),
    el("button", {
      type: "button", className: "drop", textContent: "✗ Jeter", disabled: textState === "writing",
      title: "Supprime définitivement la vidéo",
      onclick: (event) => confirmDiscard(clip.file, event.currentTarget),
    }),
    el("button", {
      type: "button", className: "ghost", disabled: busy,
      textContent: Object.keys(clip.titles).length ? "✨ Réécrire" : "✨ Écrire",
      onclick: () => writeTexts(clip.file),
    }),
    stateLine,
  ]);

  const item = el("li", { className: "review-item" }, [
    media,
    el("div", { className: "review-body" }, [
      el("div", { className: "review-head" }, [
        el("span", { className: "name", textContent: clip.file, title: clip.path }),
        el("span", { className: "chip", textContent: `${Math.round(clip.duration)} s` }),
        ...reasons,
      ]),
      transcript,
      tabs,
      title,
      description,
      hashtags,
      actions,
    ]),
  ]);
  item.dataset.file = clip.file;
  return item;
}

function currentClip(file) {
  return state.reviewView?.clips.find((c) => c.file === file) || { titles: {}, descriptions: {} };
}

async function saveClip(file, changes, rerender = false) {
  const view = state.reviewView;
  if (!view) return;
  try {
    const { clip } = await api("/api/clips/update", {
      method: "POST", body: JSON.stringify({ session: view.session, file, ...changes }),
    });
    const index = view.clips.findIndex((c) => c.file === file);
    if (index >= 0) view.clips[index] = clip;
    renderReviewSummary();
    if (rerender) {
      const node = $("review-list").querySelector(`[data-file="${CSS.escape(file)}"]`);
      const video = node?.querySelector("video");
      const fresh = reviewItem(clip);
      if (video) fresh.querySelector("video")?.replaceWith(video);
      node?.replaceWith(fresh);
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

function itemNode(file) {
  return $("review-list").querySelector(`[data-file="${CSS.escape(file)}"]`);
}

function confirmDiscard(file, button) {
  // Suppression définitive : un 2e clic dans les 4 secondes confirme
  if (button.dataset.armed) {
    sortClip(file, "discard", button);
    return;
  }
  button.dataset.armed = "1";
  button.classList.add("on");
  button.textContent = "Supprimer définitivement ?";
  setTimeout(() => {
    if (!button.isConnected) return;
    delete button.dataset.armed;
    button.classList.remove("on");
    button.textContent = "✗ Jeter";
  }, 4000);
}

async function sortClip(file, action, button) {
  const view = state.reviewView;
  if (!view) return;
  const node = itemNode(file);
  // Windows ne déplace pas un fichier ouvert : on libère d'abord le lecteur vidéo
  const video = node?.querySelector("video");
  if (video) {
    video.pause();
    video.removeAttribute("src");
    video.load();
  }
  for (const b of node?.querySelectorAll("button") || []) b.disabled = true;
  try {
    const result = await api("/api/clips/sort", {
      method: "POST", body: JSON.stringify({ session: view.session, file, action }),
    });
    view.clips = view.clips.filter((c) => c.file !== file);
    node?.remove();
    renderReviewSummary();
    if (!view.clips.length) await loadReview(true);
    toast(action === "keep" ? `Gardé : rangé dans Validés (${result.kept})` : "Clip supprimé");
  } catch (err) {
    toast(err.message, "error");
    if (state.reviewView === view) await loadReview(true);  // remet le lecteur et les boutons
  }
}

async function writeTexts(file) {
  const view = state.reviewView;
  if (!view) return;
  try {
    const data = await api("/api/clips/write", {
      method: "POST", body: JSON.stringify(file ? { session: view.session, file } : { session: view.session }),
    });
    state.review = data.review;
    renderReviewCard();
    toast(data.added ? `${data.added} clip(s) envoyé(s) à l'IA` : "Tous les clips ont déjà leurs textes");
    await loadReview();
  } catch (err) {
    toast(err.message, "error");
  }
}

// --- publication (façon CrossPost) ---

const PLATFORM_LABELS = { youtube: "YouTube Shorts", instagram: "Instagram Reels", tiktok: "TikTok" };
const JOB_LABELS = {
  scheduled: "programmé", uploading: "envoi…", processing: "traitement…", published: "en ligne",
  error: "erreur", canceled: "annulé",
};
const TIKTOK_MUSIC_URL = "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en";
const TIKTOK_BRANDED_URL = "https://www.tiktok.com/legal/page/global/bc-policy/en";
const YOUTUBE_TERMS_URL = "https://www.youtube.com/t/terms";

function avatar(account, platform) {
  if (account?.avatar) return el("img", { src: account.avatar, alt: "", referrerPolicy: "no-referrer" });
  return el("span", { className: "avatar-fallback", textContent: (PLATFORM_LABELS[platform] || "?")[0] });
}

function accountRow(platform, info) {
  const account = info.account;
  const who = el("span", { className: "who" }, [
    el("span", { textContent: PLATFORM_LABELS[platform] }),
    el("span", {
      textContent: info.connected
        ? (account?.username ? `@${account.username.replace(/^@/, "")}` : account?.name || "Connecté")
        : info.configured ? "Non connecté" : "Pas encore disponible dans cette version",
    }),
  ]);
  const button = info.connected
    ? el("button", { type: "button", className: "ghost", textContent: "Déconnecter", onclick: () => disconnectAccount(platform) })
    : el("button", { type: "button", textContent: "Connecter", disabled: !info.configured, onclick: () => connectAccount(platform) });
  return el("li", { className: "account" }, [el("span", { className: `platform-dot ${platform}` }), avatar(account, platform), who, button]);
}

function renderAccounts() {
  const accounts = state.publishData?.accounts;
  if (!accounts) return;
  const rows = () => Object.entries(accounts).map(([platform, info]) => accountRow(platform, info));
  $("accounts").replaceChildren(...rows());
  if (state.publishView) $("publish-accounts").replaceChildren(...rows());
}

function renderPublishCard() {
  const publish = state.publish;
  if (!publish) return;
  const auto = publish.enabled !== false;
  $("publish-soon").hidden = auto;
  $("publish-auto").hidden = !auto;
  $("publish-detail").hidden = !auto;
  $("publish-auto-slots").hidden = !auto;
  if (!auto) {
    $("publish-state").textContent = "Bientôt disponible";
    $("publish-state").className = "chat-state soon";
    return;
  }
  const queue = publish.queue || {};
  const parts = [];
  if (queue.current) parts.push(`Envoi sur ${PLATFORM_LABELS[queue.current.platform]}…`);
  else if (queue.paused_for_live && queue.scheduled) parts.push("En pause pendant le live");
  if (queue.scheduled) parts.push(`${queue.scheduled} programmé(s)`);
  if (queue.error) parts.push(`${queue.error} erreur(s)`);
  $("publish-state").textContent = parts.join(" · ");
  $("publish-state").className = `chat-state ${queue.error ? "bad" : queue.current ? "ok" : ""}`;
}

async function loadPublish(renderList = false) {
  try {
    state.publishData = await api("/api/publish");
    renderAccounts();
    if (document.activeElement !== $("publish-slots")) $("publish-slots").value = state.publishData.slots.join(", ");
    if (state.publishView && renderList) renderPublishList();
    else if (state.publishView) refreshJobs();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function connectAccount(platform) {
  try {
    await api(`/api/accounts/${platform}/connect`, { method: "POST" });
    toast(`Connexion ${PLATFORM_LABELS[platform]} ouverte dans ton navigateur`);
    // le retour se fait dans le navigateur : on regarde régulièrement si le compte est relié
    let tries = 0;
    const timer = setInterval(async () => {
      tries += 1;
      await loadPublish(true);
      if (state.publishData?.accounts?.[platform]?.connected || tries > 90) clearInterval(timer);
    }, 2000);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function disconnectAccount(platform) {
  try {
    await api(`/api/accounts/${platform}/disconnect`, { method: "POST" });
    toast(`${PLATFORM_LABELS[platform]} déconnecté`);
    await loadPublish(true);
  } catch (err) {
    toast(err.message, "error");
  }
}

function openPublish() {
  state.publishView = { composers: {}, creator: {} };
  $("main-view").hidden = true;
  $("publish").hidden = false;
  window.scrollTo(0, 0);
  loadPublish(true);
}

function closePublish() {
  for (const video of $("publish-list").querySelectorAll("video")) video.pause();
  state.publishView = null;
  $("publish").hidden = true;
  $("main-view").hidden = false;
}

function publishVideoUrl(file) {
  return `/api/publish/video?${new URLSearchParams({ file, token })}`;
}

function jobChip(clip, platform, job) {
  const at = job.options?.publish_at || job.at;
  const when = at ? new Date(at).toLocaleString(locale(), { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  // YouTube programme lui-même : la vidéo est déjà envoyée, en ligne à l'heure choisie
  const waitingOnPlatform = job.state === "published" && job.scheduled_by_platform && at && new Date(at) > new Date();
  const label = waitingOnPlatform ? "programmé" : JOB_LABELS[job.state] || job.state;
  const children = [el("span", { className: `platform-dot ${platform}` }), el("span", { textContent: `${PLATFORM_LABELS[platform]} : ${label}` })];
  if ((job.state === "scheduled" || waitingOnPlatform) && when) children.push(el("span", { textContent: when }));
  if (job.state === "published" && job.url) children.push(el("a", { href: job.url, target: "_blank", rel: "noopener", textContent: "voir" }));
  if (job.state === "error") {
    children.push(el("span", { textContent: job.error || "", title: job.error || "" }));
    children.push(el("button", { type: "button", textContent: "Réessayer", onclick: () => jobAction("retry", clip.file, platform) }));
  }
  if (job.state === "scheduled" || job.state === "error") {
    children.push(el("button", { type: "button", className: "ghost", textContent: "Annuler", onclick: () => jobAction("cancel", clip.file, platform) }));
  }
  return el("span", { className: `job ${job.state}` }, children);
}

function jobsLine(clip) {
  return el("div", { className: "jobs" }, Object.entries(clip.published || {}).map(([p, job]) => jobChip(clip, p, job)));
}

function renderPublishList() {
  const clips = state.publishData?.clips || [];
  $("publish-accounts").hidden = !state.publishData?.enabled;
  if (!state.publishData?.enabled) {
    const waiting = clips.filter((c) => Object.values(c.published || {}).filter((j) => j.state === "published").length < 3).length;
    $("publish-summary").textContent = clips.length
      ? `${clips.length} clip(s) validé(s), dont ${waiting} pas encore publié(s) partout. La publication automatique arrive bientôt : en attendant, glisse la vidéo dans YouTube, TikTok ou Instagram, colle la légende, puis coche la plateforme.`
      : "Aucun clip validé pour l'instant : garde des clips dans « Clips à valider ».";
    $("publish-list").replaceChildren(...clips.map(manualItem));
    return;
  }
  const waiting = clips.filter((c) => !Object.keys(c.published || {}).length).length;
  $("publish-summary").textContent = clips.length
    ? `${clips.length} clip(s) validé(s), dont ${waiting} pas encore publié(s).`
    : "Aucun clip validé pour l'instant : garde des clips dans « Clips à valider ».";
  $("publish-list").replaceChildren(...clips.map(publishItem));
}

function refreshJobs() {
  if (!state.publishData?.enabled) return;  // mode manuel : rien ne bouge tout seul
  for (const clip of state.publishData?.clips || []) {
    const node = $("publish-list").querySelector(`[data-file="${CSS.escape(clip.file)}"]`);
    node?.querySelector(".jobs")?.replaceWith(jobsLine(clip));
  }
}

function publishItem(clip) {
  const titles = clip.titles || {};
  const title = titles[Object.keys(titles)[0]] || clip.file;
  const body = el("div", { className: "review-body" }, [
    el("div", { className: "review-head" }, [
      el("span", { className: "name", textContent: title, title: clip.file }),
      el("span", { className: "chip", textContent: `${Math.round(clip.duration || 0)} s` }),
    ]),
    jobsLine(clip),
    el("div", { className: "review-actions" }, [
      el("button", { type: "button", className: "keep", textContent: "Publier…", onclick: (event) => toggleComposer(clip, event.currentTarget) }),
    ]),
  ]);
  const item = el("li", { className: "review-item" }, [
    el("video", { src: publishVideoUrl(clip.file), controls: true, preload: "metadata", playsInline: true }),
    body,
  ]);
  item.dataset.file = clip.file;
  return item;
}

async function toggleComposer(clip, button) {
  const body = button.closest(".review-body");
  const open = body.querySelector(".composer");
  if (open) {
    open.remove();
    return;
  }
  button.disabled = true;
  const accounts = state.publishData.accounts;
  const creator = {};
  // Règle TikTok : les infos du créateur sont relues à chaque ouverture de l'écran de publication
  for (const platform of ["tiktok", "youtube", "instagram"]) {
    if (!accounts[platform]?.connected) continue;
    try {
      creator[platform] = await api(`/api/publish/composer?${new URLSearchParams({ platform })}`);
    } catch (err) {
      creator[platform] = { error: err.message };
    }
  }
  button.disabled = false;
  body.append(composer(clip, creator));
}

function field(label, input) {
  return el("label", { className: "stack" }, [el("span", { className: "hint", textContent: label }), input]);
}

function composer(clip, creator) {
  const accounts = state.publishData.accounts;
  const defaults = clip.defaults || {};
  const form = { platforms: {} };
  const sections = [];
  const already = (platform) => ["published", "uploading", "processing", "scheduled"].includes(clip.published?.[platform]?.state);

  const platformBox = (platform, children) => {
    const connected = accounts[platform]?.connected && !creator[platform]?.error;
    const enabled = el("input", { type: "checkbox", checked: Boolean(connected) && !already(platform), disabled: !connected || already(platform) });
    const name = creator[platform]?.nickname || creator[platform]?.username || creator[platform]?.name || "";
    const box = el("fieldset", {}, [
      el("legend", {}, [enabled, el("span", { className: `platform-dot ${platform}` }), `${PLATFORM_LABELS[platform]}${name ? ` · ${name}` : ""}`]),
      ...(connected ? children : [el("p", { className: "hint", textContent: creator[platform]?.error || (already(platform) ? "Déjà programmé ou publié." : "Compte non connecté (carte Publication).") })]),
    ]);
    const sync = () => box.classList.toggle("off", !enabled.checked);
    enabled.addEventListener("change", () => { sync(); updateComposer(); });
    sync();
    form.platforms[platform] = { enabled };
    return box;
  };

  // YouTube
  const ytTitle = el("input", { type: "text", value: defaults.youtube?.title || "", maxLength: 100 });
  const ytDescription = el("textarea", { value: defaults.youtube?.description || "", rows: 3 });
  const ytPrivacy = el("select", {}, (creator.youtube?.privacy_options || []).map((o) => el("option", { value: o.value, textContent: o.label })));
  sections.push(platformBox("youtube", [
    field("Titre", ytTitle), field("Description", ytDescription), field("Visibilité", ytPrivacy),
  ]));
  form.platforms.youtube.fields = { title: ytTitle, description: ytDescription, privacy: ytPrivacy };

  // TikTok (règles d'audit : pas de valeur par défaut, interactions décochées, contenu commercial déclaré)
  const tk = creator.tiktok || {};
  const tkCaption = el("textarea", { value: defaults.tiktok?.caption || "", rows: 3, maxLength: 2200 });
  const tkPrivacy = el("select", {}, [
    el("option", { value: "", textContent: "Choisir…", disabled: true, selected: true }),
    ...(tk.privacy_options || []).map((o) => el("option", { value: o.value, textContent: o.label })),
  ]);
  const toggle = (label, disabled) => {
    const input = el("input", { type: "checkbox", checked: false, disabled });
    return [input, el("label", { className: `check ${disabled ? "disabled" : ""}`, title: disabled ? "Désactivé dans les paramètres de ton compte TikTok" : "" }, [input, ` ${label}`])];
  };
  const [comment, commentRow] = toggle("Autoriser les commentaires", tk.comment_disabled);
  const [duet, duetRow] = toggle("Autoriser les duos", tk.duet_disabled);
  const [stitch, stitchRow] = toggle("Autoriser les collages", tk.stitch_disabled);
  const [commercial, commercialRow] = toggle("Contenu commercial (promotion d'une marque, d'un produit ou d'un service)", false);
  const [yourBrand, yourBrandRow] = toggle("Ta marque : tu fais la promotion de toi-même ou de ton activité", false);
  const [branded, brandedRow] = toggle("Contenu de marque : partenariat rémunéré avec une autre marque", false);
  const commercialBox = el("div", { className: "stack", hidden: true }, [yourBrandRow, brandedRow]);
  const commercialLabel = el("span", { className: "commercial-label" });
  const tooLong = tk.max_duration && clip.duration > tk.max_duration
    ? el("p", { className: "warn", textContent: `Ce clip dépasse la durée autorisée pour ton compte (${tk.max_duration} s).` }) : null;
  sections.push(platformBox("tiktok", [
    field("Légende (hashtags compris)", tkCaption), field("Qui peut voir cette vidéo", tkPrivacy),
    commentRow, duetRow, stitchRow, commercialRow, commercialBox, commercialLabel, tooLong,
    el("p", { className: "hint", textContent: "Après l'envoi, TikTok peut mettre quelques minutes à traiter la vidéo avant qu'elle apparaisse sur ton profil." }),
  ]));
  form.platforms.tiktok.fields = { caption: tkCaption, privacy: tkPrivacy, comment, duet, stitch, commercial, yourBrand, branded };
  form.tiktokTooLong = Boolean(tooLong);

  // Instagram
  const igCaption = el("textarea", { value: defaults.instagram?.caption || "", rows: 3, maxLength: 2200 });
  const [feed, feedRow] = toggle("Afficher aussi dans le fil", false);
  feed.checked = true;
  sections.push(platformBox("instagram", [field("Légende (30 hashtags max)", igCaption), feedRow]));
  form.platforms.instagram.fields = { caption: igCaption, feed };

  // Quand
  const slot = state.publishData.slots?.[0] || "18:00";
  const whenNow = el("input", { type: "radio", name: `when-${clip.file}`, value: "now", checked: true });
  const whenSlot = el("input", { type: "radio", name: `when-${clip.file}`, value: "slot" });
  const whenDate = el("input", { type: "radio", name: `when-${clip.file}`, value: "date" });
  const date = el("input", { type: "datetime-local" });
  const when = el("div", { className: "when" }, [
    el("label", {}, [whenNow, " Maintenant"]),
    el("label", {}, [whenSlot, ` Prochain créneau (${state.publishData.slots.join(", ") || slot})`]),
    el("label", {}, [whenDate, " Le "]), date,
  ]);
  date.addEventListener("focus", () => { whenDate.checked = true; updateComposer(); });

  const legal = el("p", { className: "legal" });
  const submit = el("button", { type: "button", className: "primary", textContent: "Publier" });
  const panel = el("div", { className: "composer" }, [...sections, when, legal, el("div", { className: "row end" }, [submit])]);

  function updateComposer() {
    const on = (p) => form.platforms[p]?.enabled.checked;
    commercialBox.hidden = !commercial.checked;
    const label = branded.checked ? "Ta vidéo sera marquée « Partenariat rémunéré »" : yourBrand.checked ? "Ta vidéo sera marquée « Contenu promotionnel »" : "";
    commercialLabel.textContent = commercial.checked ? label : "";
    // Un partenariat rémunéré ne peut pas être privé (règle TikTok)
    for (const option of tkPrivacy.options) {
      if (option.value === "SELF_ONLY") option.disabled = branded.checked && commercial.checked;
    }
    if (tkPrivacy.value === "SELF_ONLY" && branded.checked && commercial.checked) tkPrivacy.value = "";
    const parts = [];
    if (on("tiktok")) {
      const policy = commercial.checked && branded.checked
        ? [el("a", { href: TIKTOK_BRANDED_URL, target: "_blank", rel: "noopener", textContent: "Branded Content Policy" }), " et la "]
        : [];
      parts.push("En publiant sur TikTok, tu acceptes la ", ...policy,
        el("a", { href: TIKTOK_MUSIC_URL, target: "_blank", rel: "noopener", textContent: "Music Usage Confirmation" }), " de TikTok. ");
    }
    if (on("youtube")) {
      parts.push("En publiant sur YouTube, tu acceptes les ",
        el("a", { href: YOUTUBE_TERMS_URL, target: "_blank", rel: "noopener", textContent: "Conditions d'utilisation de YouTube" }), ".");
    }
    legal.replaceChildren(...parts);
    const tiktokReady = !on("tiktok") || (tkPrivacy.value && !form.tiktokTooLong && (!commercial.checked || yourBrand.checked || branded.checked));
    const any = ["youtube", "tiktok", "instagram"].some(on);
    submit.disabled = !any || !tiktokReady || (whenDate.checked && !date.value);
    submit.textContent = whenNow.checked ? "Publier" : "Programmer";
  }
  for (const input of panel.querySelectorAll("input, select, textarea")) {
    input.addEventListener("change", updateComposer);
  }
  updateComposer();

  submit.addEventListener("click", async () => {
    const platforms = {};
    const f = form.platforms;
    if (f.youtube.enabled.checked) {
      platforms.youtube = { title: f.youtube.fields.title.value, description: f.youtube.fields.description.value, privacy: f.youtube.fields.privacy.value };
    }
    if (f.tiktok.enabled.checked) {
      const t = f.tiktok.fields;
      platforms.tiktok = {
        caption: t.caption.value, privacy_level: t.privacy.value, allow_comment: t.comment.checked,
        allow_duet: t.duet.checked, allow_stitch: t.stitch.checked, commercial: t.commercial.checked,
        your_brand: t.yourBrand.checked, branded_content: t.branded.checked,
      };
    }
    if (f.instagram.enabled.checked) {
      platforms.instagram = { caption: f.instagram.fields.caption.value, share_to_feed: f.instagram.fields.feed.checked };
    }
    const whenValue = whenNow.checked ? "now" : whenSlot.checked ? "slot" : new Date(date.value).toISOString();
    submit.disabled = true;
    try {
      // Le clic sur « Publier » / « Programmer » est l'accord explicite du streamer pour ce clip
      await api("/api/publish/schedule", {
        method: "POST", body: JSON.stringify({ file: clip.file, platforms, when: whenValue, consent: true }),
      });
      toast(whenNow.checked ? "Publication lancée" : "Clip programmé");
      panel.remove();
      await loadPublish();
    } catch (err) {
      toast(err.message, "error");
      submit.disabled = false;
    }
  });
  return panel;
}

async function copyText(text, what) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = el("textarea", { value: text });  // repli si le presse-papiers est refusé
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  toast(what);
}

function manualItem(clip) {
  const titles = clip.titles || {};
  const title = titles[Object.keys(titles)[0]] || clip.file;
  const caption = el("textarea", { className: "manual-caption", value: clip.defaults?.tiktok?.caption || title, rows: 4 });
  const done = el("div", { className: "done-row" }, [
    el("span", { className: "hint", textContent: "Publié sur :" }),
    ...["youtube", "tiktok", "instagram"].map((platform) => {
      const box = el("input", { type: "checkbox", checked: clip.published?.[platform]?.state === "published" });
      box.addEventListener("change", async () => {
        try {
          await api("/api/publish/manual", { method: "POST", body: JSON.stringify({ file: clip.file, platform, done: box.checked }) });
          await loadPublish();
        } catch (err) {
          box.checked = !box.checked;
          toast(err.message, "error");
        }
      });
      return el("label", { className: "check" }, [box, ` ${PLATFORM_LABELS[platform]}`]);
    }),
  ]);
  const body = el("div", { className: "review-body" }, [
    el("div", { className: "review-head" }, [
      el("span", { className: "name", textContent: title, title: clip.file }),
      el("span", { className: "chip", textContent: `${Math.round(clip.duration || 0)} s` }),
    ]),
    caption,
    el("div", { className: "review-actions" }, [
      el("button", { type: "button", textContent: "📂 Afficher le fichier", onclick: () => api("/api/publish/reveal", {
        method: "POST", body: JSON.stringify({ file: clip.file }),
      }).catch((err) => toast(err.message, "error")) }),
      el("button", { type: "button", textContent: "📋 Copier le titre", onclick: () => copyText(title, "Titre copié") }),
      el("button", { type: "button", textContent: "📋 Copier la légende", onclick: () => copyText(caption.value, "Légende copiée") }),
    ]),
    done,
  ]);
  const item = el("li", { className: "review-item" }, [
    el("video", { src: publishVideoUrl(clip.file), controls: true, preload: "metadata", playsInline: true }),
    body,
  ]);
  item.dataset.file = clip.file;
  return item;
}

async function jobAction(action, file, platform) {
  try {
    await api(`/api/publish/${action}`, { method: "POST", body: JSON.stringify({ file, platform }) });
    toast(action === "retry" ? "Nouvel essai lancé" : "Publication annulée");
    await loadPublish();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function savePublishSlots() {
  const slots = $("publish-slots").value.split(/[,;\s]+/).map((s) => s.trim()).filter(Boolean);
  await saveSettings({ publish: { slots } }, "Créneaux enregistrés");
  await loadPublish();
}

// --- branchements ---

function bindEvents() {
  $("kick-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const slug = $("kick-slug").value.trim();
    if (slug) verifyKick(slug, true);
  });
  $("clips-dir").addEventListener("change", (event) => saveClipsDir(event.target.value));
  $("platform").addEventListener("change", async (event) => {
    const platform = event.target.value;
    const label = platform === "twitch" ? "Twitch" : "Kick";
    if (!(await saveSettings({ platform }, `Plateforme : ${label}`))) renderPlatform();
    else renderPlatform();
  });
  $("twitch-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("twitch-login");
    await saveSettings({ twitch_login: input.value }, "Chaîne Twitch enregistrée");
    input.value = state.settings.twitch_login || "";
    renderPlatform();
  });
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
  for (const id of ["chat-enabled", "chat-clips", "chat-sensitivity", "chat-words"]) {
    $(id).addEventListener("change", saveChatSettings);
  }
  for (const id of ["audio-enabled", "audio-source", "audio-sensitivity"]) {
    $(id).addEventListener("change", () => saveSettings({ audio: audioSettingsFromForm() }, "Micro enregistré (prochaine capture)"));
  }
  $("audio-source").addEventListener("focus", loadAudioSources);
  for (const id of ["subtitles-enabled", "subtitles-mode", "subtitles-quality", "subtitles-position"]) {
    $(id).addEventListener("change", () => saveSettings({
      subtitles: {
        enabled: $("subtitles-enabled").checked,
        mode: $("subtitles-mode").value,
        quality: $("subtitles-quality").value,
        position: $("subtitles-position").value,
      },
    }, "Sous-titres enregistrés"));
  }
  for (const radio of document.querySelectorAll('input[name="clip-mode"]')) {
    radio.addEventListener("change", async () => {
      renderClipMode();
      await saveSettings({ montage: montageSettingsFromForm() }, "Montage enregistré");
    });
  }
  $("clip-last-seconds").addEventListener("change", () => saveSettings({ montage: montageSettingsFromForm() }, "Montage enregistré"));
  $("subtitles-enabled").addEventListener("change", renderSubtitlesSwitch);
  bindWizard();
  $("models-banner-go").addEventListener("click", () => openSection($("models-section")));
  for (const id of ["montage-auto", "montage-before", "montage-after", "montage-overlay"]) {
    $(id).addEventListener("change", async () => {
      await saveSettings({ montage: montageSettingsFromForm() }, "Montage enregistré");
      renderPlatform();
    });
  }
  $("montage-run").addEventListener("click", async () => {
    try {
      state.montage = await api("/api/montage/run", { method: "POST" });
      renderMontage();
      toast("Montage lancé");
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("review-open").addEventListener("click", () => openReview());
  $("publish-open").addEventListener("click", openPublish);
  $("support-report").addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      const { path } = await api("/api/support/report", { method: "POST" });
      const file = path.split("\\").pop();
      toast(state.links?.discord ? `Rapport créé : ${file}. Joins-le à un post dans #bugs sur Discord.` : `Rapport créé : ${file}`);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      $("support-report").disabled = false;
    }
  });
  $("publish-back").addEventListener("click", closePublish);
  $("publish-slots").addEventListener("change", savePublishSlots);
  $("review-back").addEventListener("click", closeReview);
  $("review-session").addEventListener("change", (event) => openReview(event.target.value));
  $("review-write-all").addEventListener("click", () => writeTexts(null));
  $("review-validated").addEventListener("click", () => api("/api/clips/open-validated", { method: "POST" }).catch((err) => toast(err.message, "error")));
  $("review-folder").addEventListener("click", () => {
    const query = new URLSearchParams({ session: state.reviewView?.session || "" });
    api(`/api/clips/open-folder?${query}`, { method: "POST" }).catch((err) => toast(err.message, "error"));
  });
  $("titles-auto").addEventListener("change", saveTitleSettings);
  for (const box of $("titles-languages").querySelectorAll("input")) box.addEventListener("change", saveTitleSettings);
  $("montage-open").addEventListener("click", () => api("/api/montage/open-folder", { method: "POST" }).catch((err) => toast(err.message, "error")));
  $("voice-enabled").addEventListener("change", (event) => {
    const enabled = event.target.checked;
    saveSettings({ voice: { enabled } }, enabled ? "Commande vocale activée (prochaine capture)" : "Commande vocale désactivée");
  });
  $("threshold").addEventListener("input", (event) => {
    $("threshold-value").textContent = Number(event.target.value).toFixed(1);
    $("threshold-hint").textContent = thresholdHint(Number(event.target.value));
  });
  $("threshold").addEventListener("change", (event) => {
    saveSettings({ threshold: Number(event.target.value) }, `Seuil : ${Number(event.target.value).toFixed(1)}`);
  });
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

// --- langue de l'interface ---

function cachedLanguage() {
  try { return localStorage.getItem(LANGUAGE_KEY); } catch { return null; }
}

function applyLanguage(setting) {
  $("ui-language").value = setting;
  const lang = resolveLanguage(setting);
  const before = cachedLanguage();
  try { localStorage.setItem(LANGUAGE_KEY, lang); } catch { /* stockage indisponible */ }
  if (before === "en" && lang === "fr") location.reload();  // retour au français : on recharge la page
  else setLanguage(lang);
}

$("ui-language").addEventListener("change", async (event) => {
  const language = event.target.value;
  if (await saveSettings({ language }, "Réglages enregistrés")) applyLanguage(language);
});

setLanguage(cachedLanguage() === "en" ? "en" : "fr");  // tout de suite, avant le premier état
// Liens externes (dons, guide, mise à jour, conditions des plateformes) : ouverts par le moteur dans le
// navigateur de Windows, car le dock d'OBS ne sait pas ouvrir de nouvel onglet.
document.addEventListener("click", (event) => {
  const link = event.target.closest?.('a[target="_blank"]');
  if (!link || !link.href.startsWith("https://")) return;
  event.preventDefault();
  api("/api/open-link", { method: "POST", body: JSON.stringify({ url: link.href }) }).catch((err) => toast(err.message, "error"));
});

bindEvents();
loadState();
setInterval(loadState, STATE_POLL_MS);
setInterval(() => { if (!state.editor) loadScenes(); }, SCENES_POLL_MS);
// Liste ouverte : on suit l'écriture des textes par l'IA (sans recharger les vidéos)
setInterval(() => { if (state.reviewView && (state.review?.state !== "idle" || state.review?.queue)) loadReview(); }, 3000);
