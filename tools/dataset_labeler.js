/* ACF Dataset Labeler — core form, audio metadata, E2 labels. */
"use strict";

const LABELER_VERSION = "1.0";
const GENRES = ["trap", "hip-hop", "drill", "r&b", "pop", "rock", "electronic", "lo-fi"];
const MOODS = ["dark", "energetic", "calm", "happy", "sad", "aggressive", "neutral"];
// Keep in sync with app/analysis/classify.py (GENRE_ALIASES / MOOD_ALIASES).
const GENRE_ALIASES = {
  necro: "trap",
  "witch house": "electronic",
  "witch-house": "electronic",
  witchhouse: "electronic",
  "hip hop": "hip-hop",
  hiphop: "hip-hop",
  rnb: "r&b",
  "r'n'b": "r&b",
  lofi: "lo-fi",
  "lo fi": "lo-fi",
};
const MOOD_ALIASES = {
  melancholic: "sad",
  melancholy: "sad",
  dreamy: "calm",
  atmospheric: "calm",
  ambient: "calm",
  chill: "calm",
  chilled: "calm",
  melodic: "calm",
  romantic: "calm",
  epic: "energetic",
  uplifting: "happy",
  cheerful: "happy",
  bright: "happy",
  hard: "aggressive",
  "hard-hitting": "aggressive",
  angry: "aggressive",
  intense: "aggressive",
  moody: "dark",
  tense: "dark",
};
const KEY_NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const AUDIO_EXTENSIONS = [".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".aif"];

const el = (id) => document.getElementById(id);

const form = el("track-form");
const audioInput = el("audio-input");
const pickAudioBtn = el("pick-audio");
const dropZone = el("drop-zone");
const fileInfo = el("file-info");
const audioPreview = el("audio-preview");
const trackIdInput = el("track-id");
const trackTitleInput = el("track-title");
const trackArtistInput = el("track-artist");
const audioHashInput = el("audio-hash");
const durationInput = el("audio-duration");
const sampleRateInput = el("audio-sample-rate");
const channelsInput = el("audio-channels");
const detectAudioBtn = el("detect-audio");

const genreSelect = el("genre-select");
const genreCustomInput = el("genre-custom");
const moodChips = el("mood-chips");
const moodCustomInput = el("mood-custom");
const moodAddBtn = el("mood-add");
const moodClearBtn = el("mood-clear");
const moodPrimarySelect = el("mood-primary");

const categorySelect = el("category-select");
const languageSelect = el("language-select");
const vocalSelect = el("vocal-select");
const bpmInput = el("bpm");
const keyNoteSelect = el("key-note");
const keyModeSelect = el("key-mode");
const energyInput = el("energy");
const valenceInput = el("valence");
const splitSelect = el("split-select");
const sourceInput = el("source");
const licenseInput = el("license");
const labelersInput = el("labelers");
const notesTextarea = el("notes");

const lrcFileInput = el("lrc-file");
const lrcTextarea = el("lrc-text");
const lrcInfo = el("lrc-info");
const textFileInput = el("text-file");
const lyricsTextarea = el("lyrics-text");
const textInfo = el("text-info");
const lrcVerifiedInput = el("lrc-verified");
const lrcAccuracyInput = el("lrc-accuracy");

const datasetNameInput = el("dataset-name");
const datasetDescriptionInput = el("dataset-description");
const chooseDirBtn = el("choose-dir");
const resetDatasetBtn = el("reset-dataset");
const saveNote = el("save-note");
const e2Status = el("e2-status");
const e1Status = el("e1-status");
const saveBtn = el("save-btn");
const newTrackBtn = el("new-track");
const downloadJsonBtn = el("download-json");
const downloadDatasetBtn = el("download-dataset");
const downloadE2Btn = el("download-e2");
const saveLog = el("save-log");
const existingList = el("existing-list");
const existingCount = el("existing-count");
const existingCount2 = el("existing-count-2");
const previewJson = el("preview-json");
const browserStatus = el("browser-status");
const dirStatus = el("dir-status");
const toast = el("toast");

const state = {
  audioFile: null,
  audioObjectUrl: null,
  sha256: "",
  hashBusy: false,
  idTouched: false,
  autoIdValue: "",
  moods: new Set(),
  primaryMood: "",
  editingId: null,
  loadedRecord: null,
  dirHandle: null,
  dataset: null,
  datasetInvalid: false,
  saving: false,
};

let toastTimer = null;

function showToast(message, kind = "ok") {
  if (!toast) return;
  toast.textContent = message;
  toast.className = `toast ${kind}`;
  toast.hidden = false;
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toast.hidden = true;
    toastTimer = null;
  }, 5000);
}

function setStatus(node, text, kind) {
  if (!node) return;
  node.textContent = text;
  node.className = `status ${kind || ""}`.trim();
}

function formatBytes(value) {
  if (!Number.isFinite(value)) return "—";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function baseName(filename) {
  return String(filename || "")
    .replace(/\.[^.]+$/, "")
    .replace(/[_-]+/g, " ")
    .trim();
}

function extOf(filename) {
  const match = String(filename || "").match(/\.[A-Za-z0-9]+$/);
  return match ? match[0].toLowerCase() : ".bin";
}

function mimeFromExt(ext) {
  const map = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
  };
  return map[ext] || "application/octet-stream";
}

function sanitizeId(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^[-.]+|[-.]+$/g, "")
    .slice(0, 64);
}

function autoId() {
  return state.sha256 ? `t-${state.sha256.slice(0, 8)}` : `t-${Date.now().toString(36)}`;
}

function normalizeTag(value) {
  return String(value || "").trim().toLowerCase().replace(/_/g, " ").replace(/\s+/g, " ");
}

function normalizeGenre(value) {
  const key = normalizeTag(value);
  const mapped = GENRE_ALIASES[key] || key;
  return GENRES.includes(mapped) ? mapped : "";
}

function normalizeMood(value) {
  const key = normalizeTag(value);
  const mapped = MOOD_ALIASES[key] || key;
  return MOODS.includes(mapped) ? mapped : "";
}

function numOrNull(value) {
  const text = String(value ?? "").trim();
  if (!text) return null;
  const parsed = Number(text.replace(",", "."));
  return Number.isFinite(parsed) ? parsed : null;
}

function intOrNull(value) {
  const parsed = numOrNull(value);
  return parsed === null ? null : Math.trunc(parsed);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fillSelect(select, options, placeholder) {
  if (!select) return;
  select.innerHTML = "";
  if (placeholder !== null) select.add(new Option(placeholder, ""));
  for (const item of options) {
    const value = Array.isArray(item) ? item[0] : item;
    const label = Array.isArray(item) ? item[1] : item;
    select.add(new Option(label, value));
  }
}

function initSelects() {
  fillSelect(genreSelect, [...GENRES, ["__other__", "другой…"]], "— не выбрано —");
  fillSelect(
    categorySelect,
    [
      ["release", "release — готовый релиз"],
      ["first_vocal", "first_vocal — первый вокал"],
      ["beats", "beats — бит без вокала"],
      ["other", "other — другое"],
    ],
    "— не выбрано —",
  );
  fillSelect(
    languageSelect,
    [
      ["ru", "ru — русский"],
      ["en", "en — английский"],
      ["instrumental", "instrumental — без вокала"],
      ["other", "other — другой"],
      ["unknown", "unknown — неизвестно"],
    ],
    "— не выбрано —",
  );
  fillSelect(
    vocalSelect,
    [
      ["present", "present — есть вокал"],
      ["absent", "absent — нет вокала"],
      ["unknown", "unknown — не знаю"],
    ],
    "— не выбрано —",
  );
  fillSelect(splitSelect, ["unassigned", "train", "val", "test"], null);
  splitSelect.value = "unassigned";
  fillSelect(keyNoteSelect, KEY_NOTES, "—");
  fillSelect(keyModeSelect, ["major", "minor"], "—");
  fillSelect(moodPrimarySelect, [], "— выберите теги —");
}

function getGenre() {
  if (genreSelect.value === "__other__") {
    return normalizeGenre(genreCustomInput.value);
  }
  return normalizeTag(genreSelect.value);
}

function getPrimaryMood() {
  return normalizeTag(state.primaryMood || [...state.moods][0] || "");
}

function renderMoodChips() {
  if (!moodChips) return;
  moodChips.innerHTML = "";
  const all = [...MOODS];
  for (const mood of state.moods) {
    if (!all.includes(mood)) all.push(mood);
  }
  // All ticked/available moods come from the canonical MOODS list (aliases mapped on load/save).
  for (const mood of all) {
    const label = document.createElement("label");
    label.className = "chip";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = mood;
    input.checked = state.moods.has(mood);
    input.addEventListener("change", () => {
      if (input.checked) state.moods.add(mood);
      else state.moods.delete(mood);
      renderMoodChips();
      renderPrimaryOptions();
      refreshUI();
    });
    const span = document.createElement("span");
    span.textContent = mood;
    label.append(input, span);
    moodChips.append(label);
  }
}

function renderPrimaryOptions() {
  if (!moodPrimarySelect) return;
  const current = getPrimaryMood();
  moodPrimarySelect.innerHTML = "";
  moodPrimarySelect.add(new Option("— выберите теги —", ""));
  for (const mood of state.moods) moodPrimarySelect.add(new Option(mood, mood));
  if (current && state.moods.has(current)) {
    state.primaryMood = current;
    moodPrimarySelect.value = current;
  } else if (state.moods.size > 0) {
    state.primaryMood = [...state.moods][0];
    moodPrimarySelect.value = state.primaryMood;
  } else {
    state.primaryMood = "";
    moodPrimarySelect.value = "";
  }
}

function addCustomMood() {
  const raw = normalizeTag(moodCustomInput.value);
  if (!raw) return;
  const mood = normalizeMood(raw);
  if (!mood) {
    showToast(`Настроение «${raw}» вне таксономии E2: ${MOODS.join(", ")}.`, "error");
    return;
  }
  state.moods.add(mood);
  if (!state.primaryMood) state.primaryMood = mood;
  moodCustomInput.value = "";
  renderMoodChips();
  renderPrimaryOptions();
  refreshUI();
}

async function sha256File(file) {
  if (!window.crypto || !window.crypto.subtle) {
    throw new Error("Web Crypto недоступен в этом контексте");
  }
  const buffer = await file.arrayBuffer();
  const digest = await window.crypto.subtle.digest("SHA-256", buffer);
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function isAudioFile(file) {
  if (!file) return false;
  if (file.type && file.type.startsWith("audio/")) return true;
  return AUDIO_EXTENSIONS.includes(extOf(file.name));
}

async function setAudioFile(file, options = {}) {
  if (!file) return;
  if (!isAudioFile(file)) {
    showToast("Это не похоже на аудиофайл. Выберите WAV/MP3/FLAC/M4A/OGG.", "error");
    return;
  }

  state.audioFile = file;
  if (state.audioObjectUrl) URL.revokeObjectURL(state.audioObjectUrl);
  state.audioObjectUrl = URL.createObjectURL(file);
  audioPreview.hidden = false;
  audioPreview.src = state.audioObjectUrl;
  audioPreview.load();

  fileInfo.textContent = `${file.name} · ${formatBytes(file.size)} · ${file.type || "audio"}`;
  if (!options.keepTitle && !trackTitleInput.value.trim()) {
    trackTitleInput.value = baseName(file.name);
  }
  durationInput.value = options.duration != null ? String(options.duration) : "";
  sampleRateInput.value = options.sampleRate != null ? String(options.sampleRate) : "";
  channelsInput.value = options.channels != null ? String(options.channels) : "";

  state.hashBusy = true;
  audioHashInput.value = options.hash || "";
  refreshUI();

  try {
    state.sha256 = options.hash || (await sha256File(file));
    audioHashInput.value = state.sha256;
    if (!options.keepId) {
      const currentId = sanitizeId(trackIdInput.value);
      if (!currentId || currentId === state.autoIdValue) {
        const nextId = `t-${state.sha256.slice(0, 8)}`;
        trackIdInput.value = nextId;
        state.autoIdValue = nextId;
        state.idTouched = false;
      }
    }
  } catch (err) {
    state.sha256 = options.hash || "";
    audioHashInput.value = state.sha256;
    showToast(`SHA-256 не посчитан: ${err.message}. Дубли не будут проверяться.`, "warn");
  } finally {
    state.hashBusy = false;
    refreshUI();
  }
}

async function detectAudioInfo() {
  if (!state.audioFile) {
    showToast("Сначала выберите аудиофайл.", "warn");
    return;
  }
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) {
    showToast("Web Audio API недоступен: заполните поля вручную.", "warn");
    return;
  }
  showToast("Декодируем аудио, это может занять несколько секунд…", "ok");
  let ctx = null;
  try {
    const buffer = await state.audioFile.arrayBuffer();
    ctx = new AudioCtx();
    const audioBuffer = await ctx.decodeAudioData(buffer);
    durationInput.value = audioBuffer.duration.toFixed(3);
    sampleRateInput.value = String(audioBuffer.sampleRate);
    channelsInput.value = String(audioBuffer.numberOfChannels);
    refreshUI();
    showToast(
      `Готово: ${audioBuffer.duration.toFixed(2)} с · ${audioBuffer.sampleRate} Гц · ${audioBuffer.numberOfChannels} кан.`,
      "ok",
    );
  } catch (err) {
    showToast(`Не удалось декодировать аудио: ${err.message}. Заполните поля вручную.`, "error");
  } finally {
    if (ctx) await ctx.close().catch(() => {});
  }
}

function collectRecord() {
  const id = sanitizeId(trackIdInput.value) || (state.sha256 ? `t-${state.sha256.slice(0, 8)}` : "t-draft");
  const file = state.audioFile;
  const ext = file ? extOf(file.name) : ".bin";
  const audioPath = file ? `audio/${id}${ext}` : null;
  const genre = getGenre();
  const moods = [...state.moods];
  const primary = getPrimaryMood();
  const lrcText = lrcTextarea.value.trim();
  const lyricsText = lyricsTextarea.value.trim();
  const lrcPath = lrcText ? `lyrics/${id}.lrc` : null;
  const textPath = lyricsText ? `lyrics/${id}.txt` : null;
  const now = new Date().toISOString();
  const datasets = [];
  if (genre && primary) datasets.push("e2");
  if (lrcText && lrcVerifiedInput.checked) datasets.push("e1");

  return {
    schema_version: 1,
    labeler_version: LABELER_VERSION,
    id,
    status: genre && primary ? "complete" : "draft",
    datasets,
    title: trackTitleInput.value.trim() || (file ? baseName(file.name) : ""),
    artist: trackArtistInput.value.trim(),
    audio: {
      path: audioPath,
      original_name: file ? file.name : null,
      sha256: state.sha256 || null,
      size_bytes: file ? file.size : null,
      mime: file ? file.type || mimeFromExt(ext) : null,
      duration_sec: numOrNull(durationInput.value),
      sample_rate: intOrNull(sampleRateInput.value),
      channels: intOrNull(channelsInput.value),
    },
    e2: {
      genre: genre || null,
      mood: primary || null,
      moods,
      labelers: labelersInput.value.trim() || null,
    },
    e1: {
      lrc_path: lrcPath,
      text_path: textPath,
      verified: lrcVerifiedInput.checked,
      timing_accuracy_ms: numOrNull(lrcAccuracyInput.value),
      labelers: labelersInput.value.trim() || null,
    },
    future: {
      category: categorySelect.value || null,
      language: languageSelect.value || null,
      vocal: vocalSelect.value || null,
      bpm: numOrNull(bpmInput.value),
      key: {
        note: keyNoteSelect.value || null,
        mode: keyModeSelect.value || null,
      },
      energy: intOrNull(energyInput.value),
      valence: intOrNull(valenceInput.value),
      split: splitSelect.value || "unassigned",
      source: sourceInput.value.trim() || null,
      license: licenseInput.value.trim() || null,
    },
    notes: notesTextarea.value.trim() || null,
    created_at: state.loadedRecord?.created_at || now,
    updated_at: now,
  };
}

function updateReadiness() {
  const genre = getGenre();
  const primary = getPrimaryMood();
  const e2Ready = Boolean(genre && primary);
  const e1Ready = Boolean(lrcTextarea.value.trim() && lrcVerifiedInput.checked);

  setStatus(e2Status, e2Ready ? "E2: готов" : "E2: черновик", e2Ready ? "ok" : "warn");
  if (!lrcTextarea.value.trim()) {
    setStatus(e1Status, "E1: нет LRC", "warn");
  } else if (!lrcVerifiedInput.checked) {
    setStatus(e1Status, "E1: LRC не проверен", "warn");
  } else {
    setStatus(e1Status, e1Ready ? "E1: готов" : "E1: черновик", "ok");
  }

  const missing = [];
  if (!state.audioFile) missing.push("аудио");
  if (!genre) missing.push("жанр");
  if (!primary) missing.push("основное настроение");

  if (!state.audioFile) {
    saveNote.textContent = "Черновик: выберите аудиофайл — без него трек сохранить нельзя.";
    saveNote.className = "hint warn";
  } else if (!e2Ready) {
    saveNote.textContent = `Черновик: не хватает ${missing.join(", ")}. Трек сохранится, но не попадёт в dataset.e2.json.`;
    saveNote.className = "hint warn";
  } else {
    saveNote.textContent = e1Ready
      ? "E2 и E1 готовы. Трек попадёт в dataset.e2.json; LRC сохранится для E1."
      : "E2 готов. Трек попадёт в dataset.e2.json. LRC можно добавить позже.";
    saveNote.className = "hint ok";
  }

  const blocked = !state.dirHandle || !state.audioFile || state.hashBusy || state.saving || state.datasetInvalid;
  saveBtn.disabled = blocked;
  saveBtn.textContent = state.editingId ? "Обновить трек" : "Сохранить трек";
  resetDatasetBtn.hidden = !state.datasetInvalid;
  downloadDatasetBtn.disabled = !state.dataset;
}

function updatePreview() {
  if (!previewJson) return;
  try {
    previewJson.textContent = JSON.stringify(collectRecord(), null, 2);
  } catch (err) {
    previewJson.textContent = `Не удалось построить предпросмотр: ${err.message}`;
  }
}

function refreshUI() {
  updateReadiness();
  updatePreview();
}

function updateLrcInfo() {
  const text = lrcTextarea.value;
  if (!text.trim()) {
    lrcInfo.textContent = "LRC не загружен";
    return;
  }
  const lines = text.split(/\r?\n/).filter((line) => line.trim()).length;
  lrcInfo.textContent = `${lines} строк · ${text.length} символов`;
}

function updateTextInfo() {
  const text = lyricsTextarea.value;
  if (!text.trim()) {
    textInfo.textContent = "Текст не загружен";
    return;
  }
  const lines = text.split(/\r?\n/).filter((line) => line.trim()).length;
  textInfo.textContent = `${lines} строк · ${text.length} символов`;
}

function resetForm() {
  if (state.audioObjectUrl) {
    URL.revokeObjectURL(state.audioObjectUrl);
    state.audioObjectUrl = null;
  }
  state.audioFile = null;
  state.sha256 = "";
  state.hashBusy = false;
  state.idTouched = false;
  state.autoIdValue = "";
  state.moods = new Set();
  state.primaryMood = "";
  state.editingId = null;
  state.loadedRecord = null;

  form.reset();
  splitSelect.value = "unassigned";
  genreCustomInput.hidden = true;
  audioPreview.hidden = true;
  audioPreview.removeAttribute("src");
  fileInfo.textContent = "Файл не выбран";
  audioHashInput.value = "";
  lrcInfo.textContent = "LRC не загружен";
  textInfo.textContent = "Текст не загружен";
  saveLog.textContent = "";
  renderMoodChips();
  renderPrimaryOptions();
  refreshUI();
}

function initCore() {
  initSelects();

  browserStatus.textContent = window.showDirectoryPicker
    ? "Запись в папку доступна"
    : "Запись в папку недоступна — используйте Edge/Chrome";
  browserStatus.className = `pill ${window.showDirectoryPicker ? "pill-ok" : "pill-warn"}`;

  renderMoodChips();
  renderPrimaryOptions();

  pickAudioBtn.addEventListener("click", () => audioInput.click());
  audioInput.addEventListener("change", () => {
    const file = audioInput.files?.[0];
    if (file) void setAudioFile(file);
  });

  for (const eventName of ["dragenter", "dragover"]) {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.add("dragover");
    });
  }
  for (const eventName of ["dragleave", "drop"]) {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.remove("dragover");
    });
  }
  dropZone.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (file) void setAudioFile(file);
  });

  audioPreview.addEventListener("loadedmetadata", () => {
    if (!durationInput.value && Number.isFinite(audioPreview.duration)) {
      durationInput.value = audioPreview.duration.toFixed(3);
      refreshUI();
    }
  });
  audioPreview.addEventListener("error", () => {
    if (state.audioFile) {
      showToast("Браузер не смог прочитать метаданные. Заполните длительность вручную.", "warn");
    }
  });

  detectAudioBtn.addEventListener("click", () => void detectAudioInfo());

  genreSelect.addEventListener("change", () => {
    genreCustomInput.hidden = genreSelect.value !== "__other__";
    if (genreSelect.value === "__other__") genreCustomInput.focus();
    refreshUI();
  });

  moodAddBtn.addEventListener("click", addCustomMood);
  moodCustomInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      addCustomMood();
    }
  });
  moodClearBtn.addEventListener("click", () => {
    state.moods.clear();
    state.primaryMood = "";
    renderMoodChips();
    renderPrimaryOptions();
    refreshUI();
  });
  moodPrimarySelect.addEventListener("change", () => {
    state.primaryMood = normalizeTag(moodPrimarySelect.value);
    refreshUI();
  });

  trackIdInput.addEventListener("input", () => {
    state.idTouched = true;
    state.autoIdValue = "";
    refreshUI();
  });

  lrcFileInput.addEventListener("change", async () => {
    const file = lrcFileInput.files?.[0];
    if (!file) return;
    try {
      lrcTextarea.value = await file.text();
      lrcVerifiedInput.checked = false;
      updateLrcInfo();
      refreshUI();
      showToast(`Загружен ${file.name}. Подтвердите проверку LRC, если он выверен.`, "ok");
    } catch (err) {
      showToast(`Не удалось прочитать LRC: ${err.message}`, "error");
    }
  });
  lrcTextarea.addEventListener("input", () => {
    lrcVerifiedInput.checked = false;
    updateLrcInfo();
    refreshUI();
  });

  textFileInput.addEventListener("change", async () => {
    const file = textFileInput.files?.[0];
    if (!file) return;
    try {
      lyricsTextarea.value = await file.text();
      updateTextInfo();
      refreshUI();
      showToast(`Загружен ${file.name}.`, "ok");
    } catch (err) {
      showToast(`Не удалось прочитать текст: ${err.message}`, "error");
    }
  });
  lyricsTextarea.addEventListener("input", () => {
    updateTextInfo();
    refreshUI();
  });

  form.addEventListener("submit", (event) => event.preventDefault());
  form.querySelectorAll("input, select, textarea").forEach((node) => {
    if (node.type === "file") return;
    node.addEventListener("input", refreshUI);
    node.addEventListener("change", refreshUI);
  });

  refreshUI();
}

document.addEventListener("DOMContentLoaded", initCore);
