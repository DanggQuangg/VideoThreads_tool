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
const memeTheme = get("meme-theme");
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
    get("meme-status").textContent = "Chọn cả thư mục ảnh và thư mục âm thanh.";
  } else if (memeImagesFolder.value.trim() || memeSoundsFolder.value.trim()) {
    get("meme-status").textContent = "Ô để trống sẽ dùng thư mục của chủ đề.";
  } else {
    get("meme-status").textContent = counts?.images && counts?.sounds
      ? counts.images + " ảnh · " + counts.sounds + " tệp âm thanh"
      : "Chọn thư mục riêng hoặc thêm tệp vào images/" + theme + "/ và musics/" + theme + "/.";
  }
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

function saveDraft() {
  if (!project || !source) return;
  storage(draftKey(project.id), JSON.stringify({text: postText.value, comments, dirty,
    voice: voice.value, voiceFallback: voiceFallback.checked, silentOnError: silentOnError.checked, rate: rate.value,
    background: chosenBackground(), backgroundFolder: backgroundFolder.value,
    photoSoundsFolder: photoSoundsFolder.value, meme: memeTheme.value,
    memeImages: memeImagesFolder.value, memeSounds: memeSoundsFolder.value}));
}

function markDirty() {
  if (source) {
    dirty = true;
    saveDraft();
    showPreview();
    showStep("edit");
  }
}

function renderComments() {
  const nodes = comments.map((item, index) => {
    const entry = source.comments[index];
    const author = authorName(entry);
    const box = document.createElement("article");
    box.className = "comment";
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
    check.addEventListener("change", () => {
      item.selected = check.checked;
      field.disabled = !item.selected;
      updateSummary();
      markDirty();
    });
    field.addEventListener("input", () => {
      item.text = field.value;
      markDirty();
    });
    box.append(header, field);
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
    return {text: typeof saved?.text === "string" ? saved.text : entry.text || "", selected: saved?.selected !== false};
  });
  if (Array.from(voice.options).some((option) => option.value === draft.voice)) voice.value = draft.voice;
  if (typeof draft.voiceFallback === "boolean") voiceFallback.checked = draft.voiceFallback;
  if (typeof draft.silentOnError === "boolean") silentOnError.checked = draft.silentOnError;
  if (typeof draft.memeImages === "string") memeImagesFolder.value = draft.memeImages;
  if (typeof draft.memeSounds === "string") memeSoundsFolder.value = draft.memeSounds;
  if (Array.from(memeTheme.options).some((option) => option.value === draft.meme)) {
    memeTheme.value = draft.meme;
    updateMemeStatus();
  }
  if (typeof draft.rate === "string" && /^-?\d+$/.test(draft.rate)) {
    rate.value = draft.rate;
    formatRate();
  }
  if (typeof draft.backgroundFolder === "string") backgroundFolder.value = draft.backgroundFolder;
  if (typeof draft.photoSoundsFolder === "string") photoSoundsFolder.value = draft.photoSoundsFolder;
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
    status.textContent = field.value.trim() ? "Studio sẽ dùng hiệu ứng từ thư mục này khi ảnh xuất hiện."
      : "Để trống nếu muốn ảnh xuất hiện trong im lặng.";
  } else {
    status.textContent = field.value.trim() ? "Đang dùng thư mục này."
      : memeTheme.value === "custom" ? "Chọn thư mục hoặc dán đường dẫn." : "Để trống để dùng thư mục chủ đề.";
  }
}

function folderChanged(field) {
  if (field === backgroundFolder) {
    if (field.value.trim()) get("folder-option").checked = true;
    else if (chosenBackground() === "folder") {
      document.querySelector('input[name="background"][value="sample"]').checked = true;
    }
    updateBackground();
  } else if (field === photoSoundsFolder) {
    updateFolderHint(field);
  } else {
    updateMemeStatus();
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
    folderChanged(field);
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
    item.selected ? [{index, text: item.text}] : [])};
}

function downloadJSON() {
  if (!source) return;
  const edit = currentEdits();
  const documentToSave = {...source, post: {...source.post, text: edit.text},
    comments: edit.comments.map(({index, text}) => ({...source.comments[index], text}))};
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
  payload.set("voice", voice.value);
  if (voiceFallback.checked) payload.set("voice_fallback", "1");
  if (silentOnError.checked) payload.set("silent_on_error", "1");
  payload.set("rate", rate.value);
  payload.set("meme_theme", memeTheme.value);
  payload.set("meme_images_folder", memeImagesFolder.value.trim());
  payload.set("meme_sounds_folder", memeSoundsFolder.value.trim());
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

async function setup() {
  try {
    const options = await api("/api/options");
    uploadLimit = options.max_upload_mb;
    memeCounts = options.memes || {};
    updateMemeStatus();
    get("connection").hidden = false;
    get("library-option").disabled = !options.library_count;
    get("library-count").textContent = options.library_count
      ? numbers.format(options.library_count) + " video trong backgrounds/" : "Chưa có video";
    get("use-session").disabled = !options.has_session;
    if (options.has_session) get("session-hint").textContent = "Đã tìm thấy phiên Threads trên máy.";
  } catch {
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
memeTheme.addEventListener("change", () => { updateMemeStatus(); markDirty(); });
for (const field of [backgroundFolder, photoSoundsFolder, memeImagesFolder, memeSoundsFolder]) {
  const button = get("choose-" + field.id);
  button.addEventListener("click", () => chooseFolder(field, button));
  field.addEventListener("input", () => folderChanged(field));
}
reducedMotion.addEventListener("change", () => {
  if (reducedMotion.matches) backgroundPreview.pause();
  else showPreview();
});
formatRate();
setup();
