"use strict";

const get = (id) => document.getElementById(id);
const sourceForm = get("source-form");
const urlInput = get("thread-url");
const postText = get("post-text");
const fileInput = get("background-file");
const backgroundFolder = get("background-folder");
const photoSoundsFolder = get("photo-sounds-folder");
const memeImagesFolder = get("meme-images-folder");
const memeSoundsFolder = get("meme-sounds-folder");
const rate = get("speech-rate");
const voice = get("voice-select");
const voiceFallback = get("voice-fallback");
const silentOnError = get("silent-on-error");
const transitionSfx = get("transition-sfx");
const bgmSelect = get("bgm-select");
const bgmPlay = get("bgm-play");
const bgmFile = get("bgm-file");
const bgmUploadBtn = get("bgm-upload-btn");
const bgmVolume = get("bgm-volume");
const bgmFolder = get("bgm-folder");
const memeTheme = get("meme-theme");
const memeImageSelect = get("meme-image-select");
const memeImageGrid = get("meme-image-grid");
const memeSoundSelect = get("meme-sound-select");
const memeSoundPlay = get("meme-sound-play");
const backgroundPreview = get("background-preview");
const video = get("final-video");
const projectKey = "threadcut-project";
const numbers = new Intl.NumberFormat("vi-VN");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let project = null;
let source = null;
let comments = [];
let backgroundFile = null;
let backgroundURL = "";
let uploadLimit = 512;
let memeCounts = {};
let librarySounds = [];
let libraryMemeImages = [];
let libraryBgm = [];
let customSounds = [];
let customMemeImages = [];
let customMemeSounds = [];
let customBgm = [];
let previewAudio = null;
let previewButton = null;
let folderTimers = {};
let working = false;
let workingKind = "";
let dirty = false;
let previewURL = "";

function storage(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    return null;
  }
}

function draftKey(id) { return "threadcut-draft-" + id; }

function readDraft(id) {
  try { return JSON.parse(storage(draftKey(id))) || {}; } catch { return {}; }
}

function message(id, text = "") {
  const node = get(id);
  if (node.textContent !== text) node.textContent = text;
  node.hidden = !text;
}

async function api(path, init) {
  const response = await fetch(path, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error || "Máy chủ trả lỗi. Hãy thử lại.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function pathFor(id) { return "/api/projects/" + id; }

function showStep(name) {
  for (const step of ["source", "edit", "export"]) {
    const el = get("step-" + step);
    if (step === name) el.setAttribute("aria-current", "step");
    else el.removeAttribute("aria-current");
  }
}

function busy(value, kind) {
  working = value;
  workingKind = value ? kind : "";
  sourceForm.setAttribute("aria-busy", String(value && kind === "collect"));
  get("fetch-post").disabled = value;
  get("use-demo").disabled = value;
  get("render-button").disabled = value;
  get("editor").inert = value;
  get("background").inert = value;
  get("photo-sound").inert = value;
  get("bgm-panel").inert = value;
  get("voice").inert = value;
  get("meme").inert = value;
  get("fetch-post").textContent = value && kind === "collect" ? "Đang lấy…" : "Lấy bài";
  get("render-button").querySelector("span").textContent =
    value && kind === "render" ? "Đang tạo video…" : project?.has_video ? "Dựng lại video" : "Tạo video";
  showPreview();
}

async function waitForProject(data, update) {
  let failures = 0;
  update(data);
  while (data.status === "collecting" || data.status === "rendering") {
    await pause(800);
    try {
      data = await api(pathFor(data.id));
      failures = 0;
      update(data);
    } catch (error) {
      if (++failures >= 4 || error.status === 404) throw error;
    }
  }
  return data;
}

function authorName(entry) {
  return entry.author?.name || entry.author?.username || "Người dùng Threads";
}

function assetURL(path) {
  if (!project || !/^source-assets\/[^/]+$/.test(path || "")) return "";
  return pathFor(project.id) + "/assets/" + encodeURIComponent(path.split("/")[1]);
}

function mockImage(image, path) {
  const url = assetURL(path);
  image.hidden = !url;
  if (url) image.src = url;
  else image.removeAttribute("src");
  return Boolean(url);
}

function updateCounter(id, value) {
  const counter = get(id);
  counter.hidden = value == null;
  counter.querySelector("span").textContent = value == null ? "" : numbers.format(value);
}

function updateMock() {
  if (!source) return;
  const post = source.post;
  const name = authorName(post).replace(/^@+/, "") || "Người dùng Threads";
  const text = postText.value.trim();
  get("mock-name").textContent = name;
  get("mock-initial").textContent = Array.from(name)[0]?.toUpperCase() || "T";
  const date = post.created_at ? new Date(post.created_at) : null;
  get("mock-time").textContent = date && !isNaN(date)
    ? new Intl.DateTimeFormat("vi-VN", {dateStyle: "short", timeZone: "Asia/Ho_Chi_Minh"}).format(date)
    : post.created_at || "";
  get("mock-initial").hidden = mockImage(get("mock-avatar"), post.author?.avatar_path);
  mockImage(get("mock-image"), post.images?.find((photo) => photo.path)?.path);
  get("mock-text").textContent = text;
  get("mock-text").hidden = !text;
  updateCounter("mock-like", post.metrics?.likes);
  updateCounter("mock-replies", post.metrics?.replies);
}

function updateMemeStatus() {
  const theme = memeTheme.value;
  const counts = memeCounts[theme];
  get("meme-folder-fields").hidden = !theme;
  for (const field of [memeImagesFolder, memeSoundsFolder]) updateFolderHint(field);
  if (!theme) {
    get("meme-status").textContent = "";
  } else if (theme === "custom") {
    get("meme-status").textContent = "Chọn cả thư mục ảnh và thư mục âm thanh, hoặc chọn trực tiếp bên dưới.";
  } else if (memeImagesFolder.value.trim() || memeSoundsFolder.value.trim()) {
    get("meme-status").textContent = "Ô để trống sẽ dùng thư mục của chủ đề.";
  } else {
    get("meme-status").textContent = counts?.images && counts?.sounds
      ? counts.images + " ảnh · " + counts.sounds + " tệp âm thanh"
      : "Chọn thư mục riêng hoặc thêm tệp vào images/" + theme + "/ và musics/" + theme + "/.";
  }
  if (theme) renderMemePickers();
}

function activeMemePool(kind) {
  const theme = memeTheme.value;
  if (kind === "image") {
    if (memeImagesFolder.value.trim()) return customMemeImages;
    if (theme === "custom") return libraryMemeImages;
    const matched = libraryMemeImages.filter((item) => item.theme === theme);
    return matched.length ? matched : libraryMemeImages;
  }
  if (memeSoundsFolder.value.trim()) return customMemeSounds;
  if (theme === "custom") return librarySounds;
  const matched = librarySounds.filter((item) => item.theme === theme);
  return matched.length ? matched : librarySounds;
}

function syncMemeSoundPlay() {
  memeSoundPlay.disabled = !memeSoundSelect.value;
}

function renderMemeGallery(pool, selected) {
  const tiles = [];
  const randomTile = document.createElement("button");
  randomTile.type = "button";
  randomTile.className = "meme-tile" + (!selected ? " is-selected" : "");
  randomTile.setAttribute("role", "option");
  randomTile.setAttribute("aria-selected", String(!selected));
  const randomBox = document.createElement("span");
  randomBox.className = "meme-tile-random";
  const spark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  spark.setAttribute("class", "icon");
  spark.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "/static/icons.svg#spark");
  spark.append(use);
  randomBox.append(spark);
  const randomLabel = document.createElement("small");
  randomLabel.textContent = "Ngẫu nhiên";
  randomTile.append(randomBox, randomLabel);
  randomTile.addEventListener("click", () => {
    memeImageSelect.value = "";
    renderMemeGallery(pool, "");
    markDirty();
  });
  tiles.push(randomTile);

  for (const item of pool) {
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "meme-tile" + (selected === item.id ? " is-selected" : "");
    tile.title = item.label;
    tile.setAttribute("role", "option");
    tile.setAttribute("aria-selected", String(selected === item.id));
    const img = document.createElement("img");
    img.src = "/api/image-preview?id=" + encodeURIComponent(item.id);
    img.alt = item.label;
    img.loading = "lazy";
    const name = document.createElement("small");
    name.textContent = item.label;
    tile.append(img, name);
    tile.addEventListener("click", () => {
      memeImageSelect.value = item.id;
      renderMemeGallery(pool, item.id);
      markDirty();
    });
    tiles.push(tile);
  }
  memeImageGrid.replaceChildren(...tiles);
}

function renderMemePickers(preferredImage, preferredSound) {
  const prevImg = preferredImage !== undefined ? preferredImage : memeImageSelect.value;
  const prevSnd = preferredSound !== undefined ? preferredSound : memeSoundSelect.value;
  const imgPool = activeMemePool("image");
  const sndPool = activeMemePool("sound");

  memeImageSelect.replaceChildren(new Option("Ngẫu nhiên trong chủ đề / thư mục", ""));
  for (const item of imgPool) memeImageSelect.add(new Option(item.label, item.id));
  if (!memeImagesFolder.value.trim() && memeTheme.value !== "custom") {
    const others = libraryMemeImages.filter((item) => item.theme !== memeTheme.value);
    if (others.length) {
      const grp = document.createElement("optgroup");
      grp.label = "Chủ đề khác";
      for (const item of others) grp.append(new Option(item.group + " · " + item.label, item.id));
      memeImageSelect.add(grp);
    }
  }
  if (prevImg && !Array.from(memeImageSelect.options).some((opt) => opt.value === prevImg)) {
    memeImageSelect.add(new Option((prevImg.split(/[\\/]/).pop() || prevImg) + " (đã lưu)", prevImg));
  }
  memeImageSelect.value = prevImg || "";
  renderMemeGallery(imgPool, memeImageSelect.value);

  memeSoundSelect.replaceChildren(new Option("Ngẫu nhiên trong chủ đề / thư mục", ""));
  for (const item of sndPool) memeSoundSelect.add(new Option(item.label, item.id));
  if (!memeSoundsFolder.value.trim() && memeTheme.value !== "custom") {
    const others = librarySounds.filter((item) => item.theme !== memeTheme.value);
    if (others.length) {
      const grp = document.createElement("optgroup");
      grp.label = "Chủ đề khác";
      for (const item of others) grp.append(new Option(item.group + " · " + item.label, item.id));
      memeSoundSelect.add(grp);
    }
  }
  if (prevSnd && !Array.from(memeSoundSelect.options).some((opt) => opt.value === prevSnd)) {
    memeSoundSelect.add(new Option((prevSnd.split(/[\\/]/).pop() || prevSnd) + " (đã lưu)", prevSnd));
  }
  memeSoundSelect.value = prevSnd || "";
  syncMemeSoundPlay();
}

function chosenBackground() {
  return document.querySelector('input[name="background"]:checked')?.value || "sample";
}

function showPreview() {
  const final = Boolean(project?.has_video && !dirty && previewURL && workingKind !== "render");
  get("mock-preview").hidden = final;
  video.hidden = !final;
  get("downloads").hidden = !final;
  get("export").classList.toggle("has-output", final);
  if (final) {
    if (video.getAttribute("src") !== previewURL) video.src = previewURL;
    backgroundPreview.pause();
    const notices = ["Video đã xuất"];
    if (project.fallback_used) {
      notices.push(project.fallback_count
        ? project.fallback_count + " thẻ dùng giọng " + project.fallback_used
        : "Giọng dự phòng " + project.fallback_used);
    }
    if (project.silent_comments?.length) {
      notices.push(project.silent_comments.length <= 3
        ? "Thiếu giọng ở " + project.silent_comments.join(", ")
        : project.silent_comments.length + " bình luận chỉ có chữ");
    }
    get("preview-mode").textContent = notices.join(" · ");
  } else {
    video.pause();
    if (workingKind === "render" && video.hasAttribute("src")) {
      video.removeAttribute("src");
      video.load();
    }
    get("preview-mode").textContent = workingKind === "render" ? "Đang dựng video" : !source ? "Bố cục mẫu" :
      ["library", "folder"].includes(chosenBackground()) ? "Nền thư mục được chọn khi dựng" : "Bố cục xem trước";
    if (!reducedMotion.matches && !backgroundPreview.hidden) backgroundPreview.play().catch(() => {});
  }
}

function updateSummary() {
  const selected = comments.filter((item) => item.selected).length;
  get("content-summary").textContent = numbers.format(selected) + " / " + numbers.format(comments.length) +
    " bình luận sẽ xuất hiện trong video.";
}

function activeBgmPool() {
  return bgmFolder.value.trim() ? customBgm : libraryBgm;
}

function formatBgmVolume() {
  get("bgm-volume-value").value = bgmVolume.value + "%";
}

function syncBgmPlay() {
  const pool = activeBgmPool();
  bgmPlay.disabled = !bgmSelect.value || (bgmSelect.value === "__random__" && !pool.length);
}

function renderBgmSelect(preferred) {
  const prev = preferred !== undefined ? preferred : bgmSelect.value;
  const pool = activeBgmPool();
  bgmSelect.replaceChildren(new Option("Không có nhạc nền", ""));
  if (pool.length) {
    bgmSelect.add(new Option("Ngẫu nhiên (" + pool.length + " bài)", "__random__"));
    for (const item of pool) bgmSelect.add(new Option(item.label, item.id));
  }
  if (prev && !Array.from(bgmSelect.options).some((opt) => opt.value === prev)) {
    bgmSelect.add(new Option((prev.split(/[\\/]/).pop() || prev) + " (đã lưu)", prev));
  }
  bgmSelect.value = prev || "";
  syncBgmPlay();
  updateFolderHint(bgmFolder);
}

function saveDraft() {
  if (!project || !source) return;
  storage(draftKey(project.id), JSON.stringify({text: postText.value, comments, dirty,
    voice: voice.value, voiceFallback: voiceFallback.checked, silentOnError: silentOnError.checked, rate: rate.value,
    background: chosenBackground(), backgroundFolder: backgroundFolder.value,
    photoSoundsFolder: photoSoundsFolder.value, transitionSfx: transitionSfx.checked,
    bgm: bgmSelect.value, bgmFolder: bgmFolder.value, bgmVolume: bgmVolume.value,
    meme: memeTheme.value,
    memeImages: memeImagesFolder.value, memeSounds: memeSoundsFolder.value,
    memeImage: memeImageSelect.value, memeSound: memeSoundSelect.value}));
}

function markDirty() {
  if (source) {
    dirty = true;
    saveDraft();
    showPreview();
    showStep("edit");
  }
}

function allAvailableSounds() {
  return [...customSounds, ...librarySounds];
}

function soundGroups() {
  const groups = new Map();
  for (const item of allAvailableSounds()) {
    const key = item.group || "Khác";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}

function stopSoundPreview() {
  if (previewAudio) {
    previewAudio.pause();
    previewAudio.currentTime = 0;
    previewAudio = null;
  }
  if (previewButton) {
    previewButton.classList.remove("is-playing");
    previewButton.setAttribute("aria-label", "Nghe thử âm thanh");
    previewButton = null;
  }
}

function resolvePreviewId(value) {
  if (!value) return "";
  if (value === "__random__") {
    const pool = allAvailableSounds();
    return pool.length ? pool[Math.floor(Math.random() * pool.length)].id : "";
  }
  if (value.startsWith("__random__:")) {
    const group = value.slice("__random__:".length);
    const pool = group === "custom" ? customSounds : librarySounds.filter((item) => item.theme === group);
    return pool.length ? pool[Math.floor(Math.random() * pool.length)].id : "";
  }
  return value;
}

function toggleAudioURL(url, button) {
  const wasSame = previewButton === button && previewAudio && !previewAudio.paused;
  stopSoundPreview();
  if (wasSame || !url) return;
  const audio = new Audio(url);
  previewAudio = audio;
  previewButton = button;
  button.classList.add("is-playing");
  button.setAttribute("aria-label", "Dừng nghe thử");
  audio.addEventListener("ended", stopSoundPreview);
  audio.addEventListener("error", stopSoundPreview);
  audio.play().catch(stopSoundPreview);
}

function toggleSoundPreview(value, button) {
  const id = resolvePreviewId(value);
  toggleAudioURL(id ? "/api/sound-preview?id=" + encodeURIComponent(id) : "", button);
}

function populateSoundSelect(select, currentValue) {
  const prev = currentValue ?? select.value ?? "";
  select.replaceChildren();
  const none = new Option("Im lặng (không âm thanh)", "");
  select.add(none);

  const available = allAvailableSounds();
  if (available.length) {
    const randomGroup = document.createElement("optgroup");
    randomGroup.label = "Chọn ngẫu nhiên (không lặp)";
    randomGroup.append(new Option("Ngẫu nhiên · Tất cả âm thanh", "__random__"));
    if (customSounds.length) {
      randomGroup.append(new Option("Ngẫu nhiên · Thư mục riêng", "__random__:custom"));
    }
    const themes = new Map();
    for (const item of librarySounds) {
      if (item.theme && !themes.has(item.theme)) themes.set(item.theme, item.group);
    }
    for (const [theme, label] of themes) {
      randomGroup.append(new Option("Ngẫu nhiên · " + label, "__random__:" + theme));
    }
    select.add(randomGroup);

    for (const [groupLabel, items] of soundGroups()) {
      const group = document.createElement("optgroup");
      group.label = groupLabel;
      for (const item of items) {
        group.append(new Option(item.label, item.id));
      }
      select.add(group);
    }
  }

  if (prev && !Array.from(select.options).some((opt) => opt.value === prev)) {
    const name = prev.split(/[\\/]/).pop() || prev;
    select.add(new Option(name + " (đã lưu)", prev));
  }
  select.value = prev;
}

function updateBulkSoundOptions() {
  const bulk = get("bulk-comment-sound");
  if (!bulk) return;
  bulk.replaceChildren();
  bulk.add(new Option("Áp dụng nhanh cho tất cả bình luận…", ""));
  if (allAvailableSounds().length) {
    bulk.add(new Option("Chia ngẫu nhiên · Tất cả âm thanh", "__distinct__"));
    if (customSounds.length) bulk.add(new Option("Chia ngẫu nhiên · Thư mục riêng", "__distinct__:custom"));
    const themes = new Map();
    for (const item of librarySounds) {
      if (item.theme && !themes.has(item.theme)) themes.set(item.theme, item.group);
    }
    for (const [theme, label] of themes) {
      bulk.add(new Option("Chia ngẫu nhiên · " + label, "__distinct__:" + theme));
    }
    bulk.add(new Option("Chế độ ngẫu nhiên (tự đổi mỗi lần dựng)", "__random__"));
  }
  bulk.add(new Option("Tắt âm thanh tất cả bình luận", "__mute__"));
  get("apply-distinct-sounds").disabled = !allAvailableSounds().length;
}

function assignDistinctSounds(mode) {
  if (!comments.length) return;
  let pool = [];
  if (mode === "__mute__") {
    for (const item of comments) item.sound = "";
    renderComments();
    markDirty();
    return;
  }
  if (mode === "__random__") {
    for (const item of comments) item.sound = "__random__";
    renderComments();
    markDirty();
    return;
  }
  if (mode === "__distinct__:custom") {
    pool = [...customSounds];
  } else if (mode.startsWith("__distinct__:")) {
    const theme = mode.slice("__distinct__:".length);
    pool = librarySounds.filter((item) => item.theme === theme);
  } else {
    pool = customSounds.length ? [...customSounds] : [...librarySounds];
  }
  if (!pool.length) pool = allAvailableSounds();
  if (!pool.length) return;

  let bag = [];
  let lastId = "";
  for (const item of comments) {
    if (!item.selected) continue;
    if (!bag.length) {
      bag = pool.map((s) => s.id);
      for (let i = bag.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [bag[i], bag[j]] = [bag[j], bag[i]];
      }
      if (bag.length > 1 && bag[bag.length - 1] === lastId) {
        [bag[0], bag[bag.length - 1]] = [bag[bag.length - 1], bag[0]];
      }
    }
    const picked = bag.pop();
    item.sound = picked;
    lastId = picked;
  }
  renderComments();
  markDirty();
}

function renderComments() {
  stopSoundPreview();
  const tools = get("comment-sound-tools");
  if (tools) tools.hidden = !comments.length;
  updateBulkSoundOptions();
  const nodes = comments.map((item, index) => {
    const entry = source.comments[index];
    const author = authorName(entry);
    const box = document.createElement("article");
    box.className = "comment" + (item.selected ? "" : " is-disabled");
    const header = document.createElement("div");
    header.className = "comment-head";
    const label = document.createElement("label");
    label.className = "checkbox";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = item.selected;
    label.append(check, document.createTextNode(author));
    const likes = document.createElement("span");
    likes.className = "comment-likes";
    const count = entry.metrics?.likes;
    likes.textContent = count == null ? "Ẩn số tim" :
      (entry.metrics_approximate?.includes("likes") ? "≈ " : "") + numbers.format(count) + " tim";
    header.append(label, likes);
    const field = document.createElement("textarea");
    field.rows = 2;
    field.maxLength = 16000;
    field.value = item.text;
    field.disabled = !item.selected;
    field.setAttribute("aria-label", "Bình luận của " + author);

    const soundRow = document.createElement("div");
    soundRow.className = "comment-sound-row";
    const soundLabel = document.createElement("span");
    soundLabel.className = "comment-sound-label";
    soundLabel.textContent = "Âm thanh";
    const selectWrap = document.createElement("div");
    selectWrap.className = "select-wrap comment-sound-select";
    const soundSelect = document.createElement("select");
    soundSelect.setAttribute("aria-label", "Hiệu ứng âm thanh cho bình luận của " + author);
    populateSoundSelect(soundSelect, item.sound || "");
    soundSelect.disabled = !item.selected;
    const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    chevron.setAttribute("class", "icon");
    chevron.setAttribute("aria-hidden", "true");
    const chevronUse = document.createElementNS("http://www.w3.org/2000/svg", "use");
    chevronUse.setAttribute("href", "/static/icons.svg#chevron");
    chevron.append(chevronUse);
    selectWrap.append(soundSelect, chevron);

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "button button-light comment-sound-play";
    playBtn.title = "Nghe thử âm thanh";
    playBtn.setAttribute("aria-label", "Nghe thử âm thanh");
    const playIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    playIcon.setAttribute("class", "icon");
    playIcon.setAttribute("aria-hidden", "true");
    const playUse = document.createElementNS("http://www.w3.org/2000/svg", "use");
    playUse.setAttribute("href", "/static/icons.svg#play");
    playIcon.append(playUse);
    playBtn.append(playIcon);
    const syncPlayDisabled = () => {
      playBtn.disabled = !item.selected || !soundSelect.value || !resolvePreviewId(soundSelect.value);
    };
    syncPlayDisabled();

    check.addEventListener("change", () => {
      item.selected = check.checked;
      box.classList.toggle("is-disabled", !item.selected);
      field.disabled = !item.selected;
      soundSelect.disabled = !item.selected;
      syncPlayDisabled();
      updateSummary();
      markDirty();
    });
    field.addEventListener("input", () => {
      item.text = field.value;
      markDirty();
    });
    soundSelect.addEventListener("change", () => {
      item.sound = soundSelect.value;
      syncPlayDisabled();
      markDirty();
    });
    playBtn.addEventListener("click", () => toggleSoundPreview(soundSelect.value, playBtn));

    soundRow.append(soundLabel, selectWrap, playBtn);
    box.append(header, field, soundRow);
    return box;
  });
  get("comments").replaceChildren(...nodes);
  updateSummary();
}

function collectionNote() {
  const seen = source.scrape?.comments_seen;
  const count = source.comments.length;
  if (!source.source_url) return "Đã nạp bài mẫu. Bạn có thể chỉnh nội dung trước khi dựng.";
  if (source.scrape?.top_requested === 0) return "Đã lấy bài chính.";
  if (count === 0) return "Đã lấy bài chính. Phiên Threads này chưa trả về bình luận.";
  if (seen == null) return "Đã lấy bài và " + numbers.format(count) + " bình luận.";
  return "Đã chọn " + numbers.format(count) + " bình luận nhiều tim trong " +
    numbers.format(seen) + " bình luận đã tải.";
}

function applyProject(data, preferDraft) {
  project = data;
  source = data.document;
  const draft = preferDraft ? readDraft(data.id) : {};
  dirty = Boolean(draft.dirty);
  source.comments ||= [];
  postText.value = typeof draft.text === "string" ? draft.text : source.post.text || "";
  comments = source.comments.map((entry, index) => {
    const saved = draft.comments?.[index];
    return {
      text: typeof saved?.text === "string" ? saved.text : entry.text || "",
      selected: saved?.selected !== false,
      sound: typeof saved?.sound === "string" ? saved.sound : (typeof entry.sound === "string" ? entry.sound : ""),
    };
  });
  if (Array.from(voice.options).some((option) => option.value === draft.voice)) voice.value = draft.voice;
  if (typeof draft.voiceFallback === "boolean") voiceFallback.checked = draft.voiceFallback;
  if (typeof draft.silentOnError === "boolean") silentOnError.checked = draft.silentOnError;
  if (typeof draft.transitionSfx === "boolean") transitionSfx.checked = draft.transitionSfx;
  if (typeof draft.memeImages === "string") memeImagesFolder.value = draft.memeImages;
  if (typeof draft.memeSounds === "string") memeSoundsFolder.value = draft.memeSounds;
  if (memeImagesFolder.value.trim()) loadCustomMediaFolder("meme_images", memeImagesFolder.value.trim(), {clearOnInvalid: true});
  else customMemeImages = [];
  if (memeSoundsFolder.value.trim()) loadCustomMediaFolder("meme_sounds", memeSoundsFolder.value.trim(), {clearOnInvalid: true});
  else customMemeSounds = [];
  if (Array.from(memeTheme.options).some((option) => option.value === draft.meme)) {
    memeTheme.value = draft.meme;
    updateMemeStatus();
  }
  if (memeTheme.value) {
    renderMemePickers(typeof draft.memeImage === "string" ? draft.memeImage : "",
                      typeof draft.memeSound === "string" ? draft.memeSound : "");
  }
  if (typeof draft.rate === "string" && /^-?\d+$/.test(draft.rate)) {
    rate.value = draft.rate;
    formatRate();
  }
  if (typeof draft.backgroundFolder === "string") backgroundFolder.value = draft.backgroundFolder;
  if (typeof draft.photoSoundsFolder === "string") photoSoundsFolder.value = draft.photoSoundsFolder;
  if (photoSoundsFolder.value.trim()) loadCustomMediaFolder("photo_sounds", photoSoundsFolder.value.trim(), {clearOnInvalid: true});
  else customSounds = [];
  if (typeof draft.bgmFolder === "string") bgmFolder.value = draft.bgmFolder;
  if (typeof draft.bgmVolume === "string" && /^\d+$/.test(draft.bgmVolume)) {
    bgmVolume.value = draft.bgmVolume;
    formatBgmVolume();
  }
  if (bgmFolder.value.trim()) loadCustomMediaFolder("bgm", bgmFolder.value.trim(), {clearOnInvalid: true});
  else customBgm = [];
  renderBgmSelect(typeof draft.bgm === "string" ? draft.bgm : "");
  if (["sample", "library", "upload", "folder"].includes(draft.background)) {
    const choice = document.querySelector('input[name="background"][value="' + draft.background + '"]');
    if (!choice.disabled) choice.checked = true;
    if (chosenBackground() === "upload" && !backgroundFile) {
      get("upload-title").textContent = "Chọn lại video nền";
    }
    updateBackground();
  }
  updateFolderHint(backgroundFolder);
  updateFolderHint(photoSoundsFolder);
  urlInput.value = source.source_url || "";
  get("editor").hidden = false;
  get("step-edit").href = "#editor";
  renderComments();
  updateMock();
  message("collection-status", collectionNote());
  message("source-error");
  showStep("edit");
  if (data.has_video) configureOutput(data);
  else {
    previewURL = "";
    video.removeAttribute("src");
    video.load();
    showPreview();
  }
}

function configureOutput(data) {
  project = data;
  const files = pathFor(data.id) + "/files/";
  previewURL = files + "video?v=" + Date.now();
  get("download-video").href = files + "video?download=1";
  get("download-srt").href = files + "srt";
  showPreview();
  if (!dirty) showStep("export");
}

async function collect(demo) {
  if (working) return;
  urlInput.removeAttribute("aria-invalid");
  message("source-error");
  message("render-error");
  if (!demo && !urlInput.value.trim()) {
    message("source-error", "Hãy dán liên kết của một bài Threads.");
    urlInput.setAttribute("aria-invalid", "true");
    urlInput.focus();
    return;
  }
  if (!get("top-comments").reportValidity()) return;
  if (!get("scroll-count").checkValidity()) {
    get("advanced").open = true;
    get("scroll-count").reportValidity();
    return;
  }
  busy(true, "collect");
  message("collection-status", demo ? "Đang nạp bài mẫu…" : "Đang mở Threads và tải bình luận…");
  try {
    const initial = await api("/api/projects", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        demo, url: urlInput.value, top: get("top-comments").valueAsNumber,
        scrolls: get("scroll-count").valueAsNumber, use_session: get("use-session").checked,
      }),
    });
    storage(projectKey, initial.id);
    const result = await waitForProject(initial, (data) => {
      if (!demo && data.status === "collecting") message("collection-status", data.phase);
    });
    if (result.status === "collection_failed") throw new Error(result.error);
    applyProject(await api(pathFor(result.id) + "?content=1"), false);
    if (demo) {
      document.querySelector('input[name="background"][value="sample"]').checked = true;
      updateBackground();
    }
  } catch (error) {
    message("collection-status", source ? collectionNote() : "");
    message("source-error", error.message);
    if (error.status === 400 && !demo) {
      urlInput.setAttribute("aria-invalid", "true");
      urlInput.focus();
    }
    storage(projectKey, project?.id || null);
  } finally {
    busy(false);
  }
}

function formatRate() {
  const amount = Number(rate.value);
  get("rate-value").value = !amount ? "Chuẩn" : (amount > 0 ? "+" : "") + amount + "%";
}

function updateBackground() {
  const active = chosenBackground() === "upload" && Boolean(backgroundURL);
  get("choose-file").classList.toggle("selected", active);
  backgroundPreview.hidden = !active;
  if (active) {
    if (backgroundPreview.getAttribute("src") !== backgroundURL) backgroundPreview.src = backgroundURL;
  } else {
    backgroundPreview.pause();
    if (backgroundPreview.hasAttribute("src")) {
      backgroundPreview.removeAttribute("src");
      backgroundPreview.load();
    }
  }
  updateFolderHint(backgroundFolder);
  showPreview();
}

function updateFolderHint(field) {
  const background = field === backgroundFolder;
  const status = get(field.id + "-status");
  if (background) {
    status.textContent = chosenBackground() !== "folder" ? "Studio chọn một video và cắt đoạn vừa đủ cho bản xuất."
      : field.value.trim() ? "Đang dùng thư mục này. Studio sẽ chọn và cắt đoạn khi dựng."
      : "Chọn thư mục hoặc dán đường dẫn.";
  } else if (field === photoSoundsFolder) {
    const libCount = librarySounds.length;
    if (field.value.trim()) {
      status.textContent = customSounds.length
        ? numbers.format(customSounds.length) + " tệp trong thư mục riêng · " + numbers.format(libCount) + " tệp trong musics/."
        : "Đang kiểm tra thư mục âm thanh…";
    } else {
      status.textContent = libCount
        ? "Đang sẵn có " + numbers.format(libCount) + " hiệu ứng trong musics/. Để trống nếu không thêm thư mục riêng."
        : "Để trống nếu muốn ảnh xuất hiện trong im lặng.";
    }
  } else if (field === bgmFolder) {
    if (field.value.trim()) {
      status.textContent = customBgm.length
        ? numbers.format(customBgm.length) + " bài nhạc nền trong thư mục đã chọn."
        : "Đang kiểm tra thư mục nhạc nền…";
    } else {
      status.textContent = libraryBgm.length
        ? "Đang sẵn có " + numbers.format(libraryBgm.length) + " bài trong bgm/. Có thể bấm Thêm nhạc ở trên."
        : "Bỏ tệp nhạc vào thư mục bgm/ hoặc bấm Thêm nhạc ở trên.";
    }
  } else {
    status.textContent = field.value.trim() ? "Đang dùng thư mục này."
      : memeTheme.value === "custom" ? "Chọn thư mục hoặc dán đường dẫn." : "Để trống để dùng thư mục chủ đề.";
  }
}

function setCustomFolderFiles(kind, files) {
  if (kind === "photo_sounds") {
    customSounds = files;
    if (source) renderComments();
  } else if (kind === "meme_images") {
    customMemeImages = files;
    if (memeTheme.value) renderMemePickers();
  } else if (kind === "meme_sounds") {
    customMemeSounds = files;
    if (memeTheme.value) renderMemePickers();
  } else if (kind === "bgm") {
    customBgm = files;
    renderBgmSelect();
  }
}

async function loadCustomMediaFolder(kind, path, {clearOnInvalid = false} = {}) {
  const fieldMap = {
    photo_sounds: photoSoundsFolder,
    meme_images: memeImagesFolder,
    meme_sounds: memeSoundsFolder,
    bgm: bgmFolder,
  };
  const field = fieldMap[kind];
  if (!path) {
    setCustomFolderFiles(kind, []);
    updateFolderHint(field);
    return;
  }
  try {
    const result = await api("/api/media-folder", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({kind, choose: false, path})
    });
    setCustomFolderFiles(kind, result.files || []);
    const status = get(field.id + "-status");
    if (kind === "photo_sounds") {
      status.textContent = result.count
        ? numbers.format(result.count) + " tệp phù hợp trong thư mục riêng · " + numbers.format(librarySounds.length) + " tệp trong musics/."
        : "Thư mục đã chọn chưa có tệp phù hợp.";
    } else {
      status.textContent = result.count
        ? numbers.format(result.count) + " tệp phù hợp trong thư mục đã chọn."
        : "Thư mục đã chọn chưa có tệp phù hợp.";
    }
  } catch (error) {
    setCustomFolderFiles(kind, []);
    if (clearOnInvalid) {
      field.value = "";
      if (kind === "meme_images" || kind === "meme_sounds") updateMemeStatus();
      else updateFolderHint(field);
      saveDraft();
    } else {
      get(field.id + "-status").textContent = error.message;
    }
  }
}

function folderChanged(field) {
  if (field === backgroundFolder) {
    if (field.value.trim()) get("folder-option").checked = true;
    else if (chosenBackground() === "folder") {
      document.querySelector('input[name="background"][value="sample"]').checked = true;
    }
    updateBackground();
  } else {
    const kind = field.id.replace(/-folder$/, "").replaceAll("-", "_");
    clearTimeout(folderTimers[kind]);
    const value = field.value.trim();
    if (!value) {
      setCustomFolderFiles(kind, []);
      if (kind === "photo_sounds") updateFolderHint(field);
      else updateMemeStatus();
    } else {
      if (kind === "photo_sounds") updateFolderHint(field);
      else updateMemeStatus();
      folderTimers[kind] = setTimeout(() => loadCustomMediaFolder(kind, value), 350);
    }
  }
  markDirty();
}

async function chooseFolder(field, button) {
  if (working) return;
  const status = get(field.id + "-status");
  status.textContent = "Đang mở hộp thoại chọn thư mục…";
  button.disabled = true;
  try {
    const kind = field.id.replace(/-folder$/, "").replaceAll("-", "_");
    const result = await api("/api/media-folder", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({kind, choose: true, path: field.value})
    });
    if (result.cancelled) {
      updateFolderHint(field);
      return;
    }
    field.value = result.path;
    if (kind in {photo_sounds: 1, meme_images: 1, meme_sounds: 1, bgm: 1}) {
      clearTimeout(folderTimers[kind]);
      setCustomFolderFiles(kind, result.files || []);
      if (kind === "meme_images" || kind === "meme_sounds") updateMemeStatus();
      markDirty();
    } else {
      folderChanged(field);
    }
    status.textContent = result.count ? numbers.format(result.count) + " tệp phù hợp trong thư mục đã chọn."
      : "Thư mục đã chọn chưa có tệp phù hợp.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function pickFile(file) {
  if (!file) return;
  message("file-error");
  if (!/\.(?:mp4|mov|mkv|webm)$/i.test(file.name)) {
    message("file-error", "Hãy chọn video có đuôi MP4, MOV, MKV hoặc WebM.");
    return;
  }
  if (!file.size || file.size >= uploadLimit * 1024 ** 2) {
    message("file-error", "Hãy chọn video có dung lượng lớn hơn 0 và nhỏ hơn " + uploadLimit + " MB.");
    return;
  }
  if (backgroundURL) URL.revokeObjectURL(backgroundURL);
  backgroundFile = file;
  backgroundURL = URL.createObjectURL(file);
  get("upload-option").checked = true;
  get("upload-title").textContent = file.name;
  get("upload-info").textContent = numbers.format(Math.max(0.1, Math.round(file.size / 1024 ** 2 * 10) / 10)) +
    " MB · Bấm để chọn video khác";
  markDirty();
  updateBackground();
}

function currentEdits() {
  return {text: postText.value, comments: comments.flatMap((item, index) =>
    item.selected ? [{index, text: item.text, sound: item.sound || ""}] : [])};
}

function downloadJSON() {
  if (!source) return;
  const edit = currentEdits();
  const documentToSave = {...source, post: {...source.post, text: edit.text},
    comments: edit.comments.map(({index, text, sound}) => {
      const next = {...source.comments[index], text};
      if (sound) next.sound = sound;
      else delete next.sound;
      return next;
    })};
  const url = URL.createObjectURL(new Blob([JSON.stringify(documentToSave, null, 2)], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "threadcut.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderProgress(data) {
  if (data.status !== "rendering") return;
  get("render-progress").hidden = false;
  if (get("render-phase").textContent !== data.phase) get("render-phase").textContent = data.phase;
  get("progress-bar").value = data.progress || 0;
  get("render-percent").textContent = data.progress == null ? "" : data.progress + "%";
}

async function render() {
  if (working) return;
  message("render-error");
  if (!source || !project) {
    message("render-error", "Hãy lấy bài Threads hoặc dùng bài mẫu trước.");
    urlInput.focus();
    return;
  }
  if (!postText.value.trim() && !source.post.images?.some((photo) => photo.path)) {
    postText.setAttribute("aria-invalid", "true");
    message("render-error", "Bài viết cần có nội dung để đọc hoặc ảnh đã tải được.");
    postText.focus();
    return;
  }
  const background = chosenBackground();
  if (background === "upload" && !backgroundFile) {
    message("render-error", "Hãy chọn lại video nền.");
    get("choose-file").focus();
    return;
  }
  if (background === "folder" && !backgroundFolder.value.trim()) {
    message("render-error", "Hãy chọn thư mục video nền hoặc nhập đường dẫn.");
    backgroundFolder.focus();
    return;
  }
  const payload = new FormData();
  payload.set("edit", JSON.stringify(currentEdits()));
  payload.set("background", background);
  if (background === "folder") payload.set("background_folder", backgroundFolder.value.trim());
  payload.set("photo_sounds_folder", photoSoundsFolder.value.trim());
  payload.set("bgm", bgmSelect.value);
  payload.set("bgm_folder", bgmFolder.value.trim());
  payload.set("bgm_volume", bgmVolume.value);
  payload.set("voice", voice.value);
  if (voiceFallback.checked) payload.set("voice_fallback", "1");
  if (silentOnError.checked) payload.set("silent_on_error", "1");
  if (transitionSfx.checked) payload.set("transition_sfx", "1");
  payload.set("rate", rate.value);
  payload.set("meme_theme", memeTheme.value);
  payload.set("meme_images_folder", memeImagesFolder.value.trim());
  payload.set("meme_sounds_folder", memeSoundsFolder.value.trim());
  payload.set("meme_image", memeImageSelect.value);
  payload.set("meme_sound", memeSoundSelect.value);
  if (background === "upload") payload.set("file", backgroundFile);
  saveDraft();
  busy(true, "render");
  showStep("export");
  renderProgress({status: "rendering", phase: background === "upload" ? "Đang gửi video nền…" : "Đang chuẩn bị…"});
  try {
    const initial = await api(pathFor(project.id) + "/render", {method: "POST", body: payload});
    const result = await waitForProject(initial, renderProgress);
    if (result.status !== "complete" || !result.has_video) throw new Error(result.error || "Video chưa xuất được.");
    dirty = false;
    saveDraft();
    configureOutput(result);
  } catch (error) {
    message("render-error", error.message);
  } finally {
    get("render-progress").hidden = true;
    busy(false);
  }
}

let lastOptionsRefresh = 0;

async function refreshOptions(force = false) {
  const now = Date.now();
  if (!force && now - lastOptionsRefresh < 2000) return;
  lastOptionsRefresh = now;
  try {
    const options = await api("/api/options");
    uploadLimit = options.max_upload_mb;
    memeCounts = options.memes || {};
    const nextSounds = options.sounds || [];
    const nextImages = options.meme_images || [];
    const nextBgm = options.bgm || [];
    const soundsChanged = JSON.stringify(nextSounds) !== JSON.stringify(librarySounds);
    const imagesChanged = JSON.stringify(nextImages) !== JSON.stringify(libraryMemeImages);
    const bgmChanged = JSON.stringify(nextBgm) !== JSON.stringify(libraryBgm);
    librarySounds = nextSounds;
    libraryMemeImages = nextImages;
    libraryBgm = nextBgm;
    if (force || soundsChanged || imagesChanged) updateMemeStatus();
    if (force || soundsChanged) {
      updateFolderHint(photoSoundsFolder);
      updateBulkSoundOptions();
      if (source) renderComments();
    }
    if (force || bgmChanged) renderBgmSelect();
    return options;
  } catch {
    return null;
  }
}

async function setup() {
  const options = await refreshOptions(true);
  if (options) {
    get("connection").hidden = false;
    get("library-option").disabled = !options.library_count;
    get("library-count").textContent = options.library_count
      ? numbers.format(options.library_count) + " video trong backgrounds/" : "Chưa có video";
    get("use-session").disabled = !options.has_session;
    if (options.has_session) get("session-hint").textContent = "Đã tìm thấy phiên Threads trên máy.";
  } else {
    get("connection").classList.add("offline");
    get("connection").lastChild.textContent = "Mất kết nối";
    get("connection").hidden = false;
  }

  const id = storage(projectKey);
  if (!/^[a-f0-9]{32}$/.test(id || "") || working) return;
  busy(true, "collect");
  try {
    let data = await api(pathFor(id) + "?content=1");
    if (data.has_content) applyProject(data, true);
    if (data.status === "collecting" || data.status === "rendering") {
      const rendering = data.status === "rendering";
      busy(true, rendering ? "render" : "collect");
      data = await waitForProject(data, rendering ? renderProgress : (status) => {
        message("collection-status", status.phase);
      });
      if (data.has_content) {
        if (rendering && data.status === "complete") {
          dirty = false;
          saveDraft();
        }
        applyProject(await api(pathFor(id) + "?content=1"), true);
      }
    }
    if (data.error) message(data.status === "render_failed" ? "render-error" : "source-error", data.error);
  } catch (error) {
    if (error.status === 404) storage(projectKey, null);
    else message("source-error", "Chưa mở lại được dự án. " + error.message);
  } finally {
    busy(false);
    get("render-progress").hidden = true;
  }
}

sourceForm.addEventListener("submit", (event) => { event.preventDefault(); collect(false); });
get("use-demo").addEventListener("click", () => collect(true));
get("render-button").addEventListener("click", render);
get("download-json").addEventListener("click", downloadJSON);
urlInput.addEventListener("input", () => {
  urlInput.removeAttribute("aria-invalid");
  message("source-error");
});
postText.addEventListener("input", () => {
  postText.removeAttribute("aria-invalid");
  updateMock();
  markDirty();
});
fileInput.addEventListener("change", () => {
  pickFile(fileInput.files[0]);
  fileInput.value = "";
});
get("choose-file").addEventListener("click", () => {
  if (backgroundFile && chosenBackground() !== "upload") {
    get("upload-option").checked = true;
    markDirty();
    updateBackground();
  } else fileInput.click();
});
for (const event of ["dragover", "dragenter"]) get("choose-file").addEventListener(event, (e) => {
  if (!e.dataTransfer.types.includes("Files")) return;
  e.preventDefault();
  get("choose-file").classList.add("dragover");
});
get("choose-file").addEventListener("dragleave", (e) => {
  if (!get("choose-file").contains(e.relatedTarget)) get("choose-file").classList.remove("dragover");
});
get("choose-file").addEventListener("drop", (e) => {
  e.preventDefault();
  get("choose-file").classList.remove("dragover");
  pickFile(e.dataTransfer.files[0]);
});
backgroundPreview.addEventListener("error", () => { backgroundPreview.hidden = true; });
for (const radio of document.querySelectorAll('input[name="background"]')) radio.addEventListener("change", () => {
  message("file-error");
  markDirty();
  updateBackground();
});
rate.addEventListener("input", () => { formatRate(); markDirty(); });
voice.addEventListener("change", markDirty);
voiceFallback.addEventListener("change", saveDraft);
silentOnError.addEventListener("change", saveDraft);
transitionSfx.addEventListener("change", markDirty);
get("transition-sfx-play").addEventListener("click", (e) => {
  toggleAudioURL("/api/transition-preview", e.currentTarget);
});
memeTheme.addEventListener("change", () => {
  if (!memeImagesFolder.value.trim()) memeImageSelect.value = "";
  if (!memeSoundsFolder.value.trim()) memeSoundSelect.value = "";
  updateMemeStatus();
  markDirty();
});
memeImageSelect.addEventListener("change", () => {
  renderMemeGallery(activeMemePool("image"), memeImageSelect.value);
  markDirty();
});
memeSoundSelect.addEventListener("change", () => {
  syncMemeSoundPlay();
  markDirty();
});
memeSoundPlay.addEventListener("click", () => toggleSoundPreview(memeSoundSelect.value, memeSoundPlay));
get("bulk-comment-sound").addEventListener("change", (event) => {
  const mode = event.target.value;
  if (!mode) return;
  assignDistinctSounds(mode);
  event.target.value = "";
});
get("apply-distinct-sounds").addEventListener("click", () => assignDistinctSounds("__distinct__"));
bgmSelect.addEventListener("change", () => { syncBgmPlay(); markDirty(); });
bgmVolume.addEventListener("input", () => { formatBgmVolume(); markDirty(); });
bgmPlay.addEventListener("click", () => {
  let id = bgmSelect.value;
  if (id === "__random__") {
    const pool = activeBgmPool();
    id = pool.length ? pool[Math.floor(Math.random() * pool.length)].id : "";
  }
  toggleAudioURL(id ? "/api/sound-preview?id=" + encodeURIComponent(id) : "", bgmPlay);
});
get("bgm-refresh").addEventListener("click", () => refreshOptions(true));
window.addEventListener("focus", () => { if (!working) refreshOptions(false); });
bgmUploadBtn.addEventListener("click", () => bgmFile.click());
bgmFile.addEventListener("change", async () => {
  const file = bgmFile.files[0];
  bgmFile.value = "";
  if (!file) return;
  const form = new FormData();
  form.set("file", file);
  bgmUploadBtn.disabled = true;
  try {
    const res = await api("/api/bgm-upload", {method: "POST", body: form});
    libraryBgm = res.files || [];
    bgmFolder.value = "";
    customBgm = [];
    renderBgmSelect(res.selected);
    markDirty();
  } catch (error) {
    get("bgm-folder-status").textContent = error.message;
  } finally {
    bgmUploadBtn.disabled = false;
  }
});
for (const field of [backgroundFolder, photoSoundsFolder, memeImagesFolder, memeSoundsFolder, bgmFolder]) {
  const button = get("choose-" + field.id);
  button.addEventListener("click", () => chooseFolder(field, button));
  field.addEventListener("input", () => folderChanged(field));
}
reducedMotion.addEventListener("change", () => {
  if (reducedMotion.matches) backgroundPreview.pause();
  else showPreview();
});
formatRate();
formatBgmVolume();
setup();
