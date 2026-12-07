const state = {
  mode: "text", first: null, last: null, sourceAudio: null, references: [],
  uploading: false, budgetInitialized: false, budgetChanged: false
};
const $ = (id) => document.getElementById(id);
const referenceKinds = {
  image: { label: "参考图片", limit: 9, unit: "张" },
  video: { label: "引导视频", limit: 16, unit: "段" },
  audio: { label: "外部音频", limit: 4, unit: "条" }
};
let toastTimer;

function toast(message) {
  const box = $("toast");
  box.textContent = message;
  box.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove("show"), 3500);
}

function studioUrl(path) {
  return new URL(path.replace(/^\//, ""), document.baseURI);
}

async function api(path, options = {}) {
  const response = await fetch(studioUrl(path), options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok || body.ok === false) {
    const error = new Error(body.error || `HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return body;
}

const apiConfig = $("apiConfig");
let connectionModels = [];
let configRequest;

function updateApiCopyButtons() {
  const canCopyKey = Boolean(connectionModels.length && $("apiAccessKey").value.trim());
  $("copyApiKey").disabled = !canCopyKey;
  $("copyApiCookies").disabled = !canCopyKey || !$("apiCookies").value.trim();
  $("regenerateApiKey").disabled = !canCopyKey;
  $("apiCopyFallback").value = "";
  $("apiCopyFallback").hidden = true;
}

$("openApiConfig").addEventListener("click", async () => {
  const controller = new AbortController();
  configRequest = controller;
  $("apiBaseUrl").textContent = studioUrl("/v1").href;
  $("apiConfigStatus").textContent = "正在读取实例配置。";
  apiConfig.showModal();
  try {
    const config = await api("/api/video-config", { signal: controller.signal });
    if (controller.signal.aborted) return;
    connectionModels = config.models;
    $("apiAccessKey").value = config.key;
    $("apiCookies").value = config.cookies || "";
    $("apiModels").replaceChildren(...config.models.map((id) => {
      const model = document.createElement("li");
      model.textContent = id;
      return model;
    }));
    $("apiConfigStatus").textContent = config.cookies
      ? ""
      : "当前网页请求没有携带 Cookie，仍可复制 Key 格式。";
    updateApiCopyButtons();
  } catch (error) {
    if (!controller.signal.aborted) $("apiConfigStatus").textContent = `读取实例配置失败：${error.message}`;
  }
});

apiConfig.addEventListener("close", () => {
  configRequest.abort();
  $("apiAccessKey").value = "";
  $("apiCookies").value = "";
  $("regenerateApiKey").disabled = true;
  $("apiModels").replaceChildren();
  connectionModels = [];
  updateApiCopyButtons();
});

async function regenerateApiKey() {
  if (!window.confirm("重新生成会立即使旧 Key 失效，继续吗？")) return;
  const signal = configRequest.signal;
  $("regenerateApiKey").disabled = true;
  $("apiConfigStatus").textContent = "正在生成新 Key。";
  try {
    const config = await api("/api/video-config", {
      method: "POST", signal, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "regenerate" })
    });
    if (signal.aborted) return;
    $("apiAccessKey").value = config.key;
    $("apiCookies").value = config.cookies || "";
    $("apiConfigStatus").textContent = "新 Key 已生效，旧 Key 已失效。";
    updateApiCopyButtons();
  } catch (error) {
    if (!signal.aborted) $("apiConfigStatus").textContent = error.message;
  } finally {
    if (!signal.aborted) $("regenerateApiKey").disabled = false;
  }
}

$("regenerateApiKey").addEventListener("click", regenerateApiKey);

async function copyApiConfig(includeCookies) {
  const signal = configRequest.signal;
  const lines = [
    `API地址：${$("apiBaseUrl").textContent}`,
    `key：${$("apiAccessKey").value.trim()}`
  ];
  if (includeCookies) lines.push(`cookies：${$("apiCookies").value.trim()}`);
  const value = [...lines, "", "模型ID列表", ...connectionModels].join("\n");
  try {
    await navigator.clipboard.writeText(value);
    if (!signal.aborted) $("apiConfigStatus").textContent = "已复制接入配置。";
  } catch {
    if (signal.aborted) return;
    const fallback = $("apiCopyFallback");
    fallback.hidden = false;
    fallback.value = value;
    fallback.select();
    $("apiConfigStatus").textContent = "剪贴板不可用，请复制已选中的文本。";
  }
}

$("apiAccessKey").addEventListener("input", updateApiCopyButtons);
$("apiCookies").addEventListener("input", updateApiCopyButtons);
$("copyApiKey").addEventListener("click", () => copyApiConfig(false));
$("copyApiCookies").addEventListener("click", () => copyApiConfig(true));

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#151413" : "#f6f3ec";
  $("themeButton").textContent = theme === "dark" ? "浅色" : "深色";
  localStorage.setItem("tela-studio-theme", theme);
}
setTheme(localStorage.getItem("tela-studio-theme") || "dark");
$("themeButton").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));

function setMode(mode) {
  state.mode = mode;
  document.querySelectorAll(".mode-tab").forEach((button) => button.setAttribute("aria-selected", String(button.dataset.mode === mode)));
  const refMode = mode === "references";
  $("imageUploadArea").hidden = mode !== "image";
  $("referenceUploadArea").hidden = !refMode;
  $("sourceAudioArea").hidden = refMode;
  const modeHints = {
    text: "用文字描述动作、镜头、环境和声音。该模式使用 FL2VA。",
    image: "可用首帧控制开场、尾帧控制结尾，或同时指定两端。该模式使用 FL2VA。",
    references: "将参考图片、引导视频和外部音频按需组合。该模式使用 Ref2VA。"
  };
  $("modeHint").textContent = modeHints[mode];
  updateAudioControls();
}
document.querySelectorAll(".mode-tab").forEach((button) => button.addEventListener("click", () => { setMode(button.dataset.mode); saveDraftEdit(); }));

const maxOutputPixels = 1920 * 1088;
let previousPresetSize = $("size").value;

function readOutputSize() {
  const size = $("size");
  if (size.value !== "custom") {
    const [width, height] = size.value.split("x").map(Number);
    return { width, height, label: size.selectedOptions[0].textContent };
  }

  const width = $("outputWidth").valueAsNumber;
  const height = $("outputHeight").valueAsNumber;
  if (![width, height].every((side) => Number.isInteger(side) && side > 0 && side % 32 === 0)) {
    return { error: "请输入宽度和高度，均需为 32 的正整数倍。" };
  }
  if (width * height > maxOutputPixels) {
    return { error: `${width}×${height} 超出 2,088,960 像素上限，请减小尺寸。` };
  }
  return { width, height, label: `自定义 · ${width}×${height}` };
}

function updateSelectionStatus() {
  const budget = $("vramBudget").value === "auto" ? "自动预算" : $("vramBudget").value.toUpperCase();
  const hasInput = state.mode !== "references" && state.sourceAudio;
  $("advancedSummary").textContent = budget + " · " + $("audio").selectedOptions[0].textContent + (hasInput ? " · 有输入音频" : "");
  const size = readOutputSize();
  if (size.error) {
    setRenderStatus(size.error, true);
    return;
  }
  setRenderStatus("");
}
$("size").addEventListener("change", () => {
  const selectedSize = $("size").value;
  const isCustom = selectedSize === "custom";
  $("customSize").hidden = !isCustom;
  if (isCustom && !$("outputWidth").value && !$("outputHeight").value) {
    const [width, height] = previousPresetSize.split("x");
    $("outputWidth").value = width;
    $("outputHeight").value = height;
  }
  if (!isCustom) previousPresetSize = selectedSize;
  updateSelectionStatus();
});
$("outputWidth").addEventListener("input", updateSelectionStatus);
$("outputHeight").addEventListener("input", updateSelectionStatus);
$("duration").addEventListener("change", updateSelectionStatus);
$("vramBudget").addEventListener("change", () => { state.budgetChanged = true; updateSelectionStatus(); });

function drawFileList(listId, files, removeFile) {
  const list = $(listId);
  list.replaceChildren();
  files.forEach((file, index) => {
    const chip = document.createElement("div");
    chip.className = "file-chip";
    const name = document.createElement("span");
    const label = file.kind ? referenceKinds[file.kind].label : "";
    const order = state.mode === "references" && listId === "referenceFiles" ? `顺序 ${index + 1} · ` : "";
    name.textContent = `${order}${label ? label + " · " : ""}${file.name}`;
    name.title = file.name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.setAttribute("aria-label", `移除${label || "素材"} ${file.name}`);
    remove.textContent = "×";
    remove.addEventListener("click", () => {
      if (state.uploading) return;
      removeFile(index);
      drawFiles();
      saveDraftEdit();
    });
    chip.append(name, remove);
    list.append(chip);
  });
}

function updateAudioControls() {
  const refMode = state.mode === "references";
  const videoCount = refMode ? state.references.filter((file) => file.kind === "video").length : 0;
  const audioCount = refMode ? state.references.filter((file) => file.kind === "audio").length : 0;
  const hasAudioSource = refMode ? audioCount > 0 || videoCount === 1 : Boolean(state.sourceAudio);
  const audio = $("audio");
  audio.querySelector('[value="forced"]').disabled = !hasAudioSource;
  if (!hasAudioSource && audio.value === "forced") audio.value = "generate";
  $("audioTrackHint").textContent = videoCount > 1 && audioCount === 0
    ? "使用多段引导视频时，上传外部音频后可选择沿用输入音轨。"
    : audioCount > 1 ? "选择沿用输入音轨时，第一条外部音频作为成片音轨。" : "";
  updateSelectionStatus();
}

function drawFiles() {
  for (const slot of ["first", "last", "sourceAudio"]) {
    drawFileList(`${slot}Files`, state[slot] ? [state[slot]] : [], () => { state[slot] = null; });
  }
  drawFileList("referenceFiles", state.references, (index) => state.references.splice(index, 1));
  $("reuseFirstFrame").hidden = !state.first || state.last?.id === state.first.id;
  updateAudioControls();
}

async function uploadOne(file) {
  if (file.size > 20 * 1024 * 1024) throw new Error(`${file.name} 超过 20 MiB。`);
  const form = new FormData();
  form.append("file", file);
  const response = await api("/api/upload", { method: "POST", body: form });
  return { id: response.file_id, name: response.filename };
}

const uploadInputs = document.querySelectorAll('input[type="file"][data-slot]');
uploadInputs.forEach((input) => {
  input.addEventListener("change", async () => {
    const selected = Array.from(input.files || []);
    input.value = "";
    if (!selected.length || state.uploading) return;
    const { slot, kind } = input.dataset;
    const config = referenceKinds[kind];
    const existing = config ? state.references.filter((file) => file.kind === kind).length : 0;
    if (config && selected.length + existing > config.limit) {
      toast(`最多上传 ${config.limit} ${config.unit}${config.label}。`);
      return;
    }
    state.uploading = true;
    uploadInputs.forEach((control) => { control.disabled = true; });
    $("reuseFirstFrame").disabled = true;
    try {
      for (const file of selected) {
        const saved = await uploadOne(file);
        if (slot !== "references") {
          state[slot] = saved;
        } else {
          saved.kind = kind;
          state.references.push(saved);
        }
        drawFiles();
        saveDraftEdit();
      }
    } catch (error) {
      toast(`上传失败：${error.message}`);
    } finally {
      state.uploading = false;
      uploadInputs.forEach((control) => { control.disabled = false; });
      $("reuseFirstFrame").disabled = false;
    }
  });
});
$("reuseFirstFrame").addEventListener("click", () => {
  if (!state.first || state.uploading) return;
  state.last = state.first;
  drawFiles();
  saveDraftEdit();
});

function setHealth(data) {
  const phase = data.state || (data.ready ? "ready" : "loading");
  const labels = {
    idle: ["页面在线 · 按需加载", "待命 · 点击生成时加载", "未加载"],
    loading: ["模型加载中", "正在按所选预算加载模型", "加载中"],
    generating: ["正在生成", "生成进行中", "已加载"],
    cancelling: ["正在停止", "正在停止当前任务", "正在卸载"],
    ready: ["推理服务在线", "已连接 · 可以生成", "已加载"]
  };
  const label = labels[phase] || labels.loading;
  $("healthDot").className = "dot online";
  $("healthLabel").textContent = label[0];
  $("runtimeState").textContent = label[1];
  $("modelState").textContent = data.vram_budget ? `${label[2]} · ${data.vram_budget}` : label[2];
  $("gpuName").textContent = data.gpu || "GPU 信息暂不可用";
  if (!state.budgetInitialized && !state.budgetChanged && data.default_vram_budget) {
    $("vramBudget").value = data.default_vram_budget;
    state.budgetInitialized = true;
    updateSelectionStatus();
  }
  if (data.data_root) $("dataPath").textContent = data.data_root;
  if (Number.isFinite(data.disk_free_gib)) $("diskFree").textContent = `${data.disk_free_gib.toFixed(1)} GiB`;
  $("renderCount").textContent = `${data.renders || 0} 次生成`;
  setResourceMeter("vram", (data.vram_total_mb - data.vram_free_mb) / 1024, data.vram_total_mb / 1024);
  const memory = data.memory;
  $("ramLabel").textContent = memory?.scope === "cgroup" ? "容器内存占用" : "系统内存占用";
  setResourceMeter("ram", memory?.used_bytes / 1024 ** 3, memory?.total_bytes / 1024 ** 3);
}

function setResourceMeter(prefix, used, total) {
  const available = Number.isFinite(used) && Number.isFinite(total) && total > 0;
  const percent = available ? Math.min(100, Math.max(0, used / total * 100)) : 0;
  $(`${prefix}Meter`).style.width = `${percent.toFixed(1)}%`;
  $(`${prefix}Percent`).textContent = available ? `${percent.toFixed(0)}%` : "—";
  $(`${prefix}Used`).textContent = available ? `${Math.max(0, used).toFixed(1)} GiB 已用` : "暂无数据";
  $(`${prefix}Total`).textContent = available ? `${total.toFixed(1)} GiB 总量` : "";
}

async function refreshHealth() {
  try { setHealth(await api("/api/health", { cache: "no-store", signal: AbortSignal.timeout(4000) })); }
  catch (_) {
    $("healthDot").className = "dot offline";
    $("healthLabel").textContent = "服务未连接";
    $("runtimeState").textContent = "等待 Tela 服务";
    setResourceMeter("vram");
    setResourceMeter("ram");
  }
}

const modeName = { text: "文生视频", image: "首尾帧图生", references: "多参考生成" };
const statusName = {
  queued: "排队中", loading: "加载模型", generating: "正在生成", cancelling: "正在停止",
  completed: "已完成", failed: "生成失败", cancelled: "已停止"
};
const liveStates = new Set(["queued", "loading", "generating", "cancelling"]);
const draftKey = "tela-studio-draft";
const submissionKey = "tela-studio-submission";
const reuseDialog = $("confirmReuse");
let draftInfo = {};
let savedDraft;
let draftEdited = false;
let submitting = false;
let view = "";
let detailId = "";
let detailRequest = 0;
let tasksScope = "active";
let latestWork;
let recentJobs = [];
let activeKey = "";
let pollBusy = false;
let searchTimer;
const taskPages = { cursors: [null], next: null, request: 0 };
const workPages = { cursors: [null], next: null, request: 0 };
const selection = new Set();

function stored(key) {
  try { return JSON.parse(sessionStorage.getItem(key)); } catch (_) { return null; }
}

function storeSession(key, value) {
  try {
    if (value == null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, JSON.stringify(value));
  } catch (_) {}
}

function node(tag, className = "", label = "") {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = label;
  return element;
}

function action(label, style, run) {
  const button = node("button", style, label);
  button.type = "button";
  button.addEventListener("click", () => run(button));
  return button;
}

function link(label, style, href) {
  const anchor = node("a", style, label);
  anchor.href = href;
  return anchor;
}

function empty(message) {
  return node("p", "empty", message);
}

function setRenderStatus(message, failed = false) {
  $("formStatus").textContent = message;
  $("formStatus").classList.toggle("warning", failed);
}

function draftFields() {
  return {
    mode: state.mode, prompt: $("prompt").value, size: $("size").value,
    width: $("outputWidth").value, height: $("outputHeight").value,
    frames: $("duration").value, seed: $("seed").value, spark: $("spark").checked,
    quality: $("quality").value, vram_budget: $("vramBudget").value, audio: $("audio").value,
    first: state.first, last: state.last, sourceAudio: state.sourceAudio, references: [...state.references]
  };
}

function showDraftNotice() {
  $("draftNotice").hidden = !draftInfo.title && !savedDraft;
  $("draftNoticeTitle").textContent = draftInfo.title || "之前的草稿已暂存";
  $("draftNoticeText").textContent = draftInfo.message || "";
  $("restoreDraft").hidden = !savedDraft;
}

function persistDraft() {
  storeSession(draftKey, { fields: draftFields(), info: draftInfo, previous: savedDraft, edited: draftEdited });
  showDraftNotice();
}

function saveDraftEdit() {
  draftEdited = true;
  persistDraft();
}

function applyFields(fields) {
  for (const key of ["first", "last", "sourceAudio", "references"]) state[key] = fields[key];
  state.budgetChanged = true;
  setMode(fields.mode);
  for (const [id, value] of Object.entries({
    prompt: fields.prompt, size: fields.size, outputWidth: fields.width, outputHeight: fields.height,
    duration: fields.frames, seed: fields.seed, quality: fields.quality, vramBudget: fields.vram_budget
  })) $(id).value = value;
  $("customSize").hidden = fields.size !== "custom";
  if (fields.size !== "custom") previousPresetSize = fields.size;
  $("spark").checked = fields.spark;
  $("audio").value = fields.audio;
  drawFiles();
}

function applyRecipe(recipe) {
  const assets = recipe.assets;
  const missing = [];
  function usable(file) {
    if (!file) return null;
    if (file.available) return file;
    missing.push(file.name);
    return null;
  }

  const size = recipe.width + "x" + recipe.height;
  const hasPreset = Array.from($("size").options).some((option) => option.value === size);
  applyFields({
    ...recipe, size: hasPreset ? size : "custom", frames: String(recipe.frames),
    first: usable(assets.first_frame), last: usable(assets.last_frame),
    sourceAudio: usable(assets.source_audio), references: (assets.references || []).map(usable).filter(Boolean)
  });
  const audioFallback = recipe.audio === "forced" && $("audio").value !== "forced";
  draftInfo = {
    title: missing.length ? "已复用可用的参数和素材" : "已载入提示词、参数和素材",
    message: missing.length
      ? "请补传已失效的素材：" + missing.join("、") + (audioFallback ? "。输出声音暂设为「生成声音」。" : "。")
      : "编辑后点击「开始生成」，结果会作为一条新作品保存。"
  };
  if (missing.length || state.sourceAudio) $("advanced").open = true;
  saveDraftEdit();
  location.hash = "create";
  if (view === "create") $("prompt").focus();
  else requestAnimationFrame(() => $("prompt").focus());
}

async function reuseJob(id, button) {
  if (state.uploading || submitting) {
    toast("请等当前上传或提交结束后再复用。");
    return;
  }
  button.disabled = true;
  try {
    const job = await api("/api/jobs/" + id);
    if (draftEdited || $("prompt").value.trim() && !stored(draftKey)) {
      reuseDialog.returnValue = "cancel";
      const choice = new Promise((resolve) => {
        reuseDialog.addEventListener("close", () => resolve(reuseDialog.returnValue), { once: true });
      });
      reuseDialog.showModal();
      if (await choice !== "reuse") return;
      savedDraft = { fields: draftFields(), info: draftInfo };
    }
    applyRecipe(job.recipe);
  } catch (error) { toast("无法复用：" + error.message); }
  finally { button.disabled = false; }
}

$("restoreDraft").addEventListener("click", () => {
  if (state.uploading || submitting) { toast("请等当前上传或提交结束后再恢复草稿。"); return; }
  const current = { fields: draftFields(), info: draftInfo };
  applyFields(savedDraft.fields);
  draftInfo = savedDraft.info;
  savedDraft = current;
  saveDraftEdit();
  $("prompt").focus();
  toast("已恢复之前的草稿。");
});

const persisted = stored(draftKey);
if (persisted?.fields) {
  applyFields(persisted.fields);
  draftInfo = persisted.info || {};
  savedDraft = persisted.previous;
  draftEdited = persisted.edited;
} else {
  drawFiles();
}
showDraftNotice();

$("renderForm").addEventListener("input", (event) => {
  if (event.target.type === "file" || event.target.tagName === "SELECT") return;
  saveDraftEdit();
});
$("renderForm").addEventListener("change", (event) => {
  if (event.target.tagName !== "SELECT") return;
  updateSelectionStatus();
  saveDraftEdit();
});

$("renderForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submitting) return;
  if (state.uploading) { setRenderStatus("请等素材上传完成。", true); return; }
  const draft = draftFields();
  if (!draft.prompt.trim()) { setRenderStatus("请输入提示词。", true); return; }
  if (draft.mode === "image" && !draft.first && !draft.last) {
    setRenderStatus("请上传首帧或尾帧图片。", true);
    return;
  }
  if (draft.mode === "references" && !draft.references.some((file) => file.kind !== "audio")) {
    setRenderStatus("请上传参考图片或引导视频。", true);
    return;
  }
  const size = readOutputSize();
  if (size.error) { setRenderStatus(size.error, true); return; }
  const first = draft.mode === "image" ? draft.first : null;
  const last = draft.mode === "image" ? draft.last : null;
  const sourceAudio = draft.mode === "references" ? null : draft.sourceAudio;
  const refs = draft.mode === "references" ? draft.references : [];
  const assets = [first, last, sourceAudio, ...refs].filter(Boolean);
  const payload = {
    mode: draft.mode, prompt: draft.prompt.trim(), width: size.width, height: size.height,
    frames: Number(draft.frames), seed: draft.seed === "" ? -1 : Number(draft.seed), spark: draft.spark,
    quality: draft.quality, vram_budget: draft.vram_budget, audio: draft.audio,
    first_frame: first?.id, last_frame: last?.id, source_audio: sourceAudio?.id,
    references: refs.map((file) => file.id), asset_names: Object.fromEntries(assets.map((file) => [file.id, file.name]))
  };
  const signature = JSON.stringify(payload);
  const pending = stored(submissionKey);
  const id = pending?.signature === signature ? pending.id : Array.from(
    crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")
  ).join("");
  storeSession(submissionKey, { id, signature });
  submitting = true;
  $("submitBtn").disabled = true;
  setRenderStatus("正在提交任务…");
  try {
    await api("/api/render", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: id, ...payload }), signal: AbortSignal.timeout(10000)
    });
    storeSession(submissionKey, null);
    if (JSON.stringify(draftFields()) === JSON.stringify(draft)) {
      draftEdited = false;
      persistDraft();
    }
    const status = $("formStatus");
    status.replaceChildren("已加入队列。", link("查看任务", "inline-link", "#tasks"));
    toast("任务已提交，可以继续创作或浏览作品。");
    pollStudio();
  } catch (error) {
    if (error.status >= 400 && error.status < 500) storeSession(submissionKey, null);
    setRenderStatus(error.status ? error.message : "未收到提交结果。用相同参数再次提交会沿用任务编号。", true);
  } finally {
    submitting = false;
    $("submitBtn").disabled = false;
  }
});

function duration(seconds) {
  return Number.isFinite(seconds) ? seconds.toFixed(2) + " 秒" : "—";
}

function clockText(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.floor(seconds));
  const minutes = String(Math.floor(total / 60)).padStart(2, "0");
  return minutes + ":" + String(total % 60).padStart(2, "0");
}

function elapsedClock(start, className, fallback) {
  const clock = node("span", className, Number.isFinite(start) ? clockText(Date.now() / 1000 - start) : fallback);
  if (Number.isFinite(start)) clock.dataset.started = start;
  return clock;
}

function updateClocks() {
  const now = Date.now() / 1000;
  document.querySelectorAll("[data-started]").forEach((clock) => {
    clock.textContent = clockText(now - Number(clock.dataset.started));
  });
}

function pathFor(job) {
  return "#work/" + job.job_id;
}

function mediaUrl(job, query = "") {
  return studioUrl(job.result.media_url + query);
}

function description(job) {
  const width = job.result?.width;
  const height = job.result?.height;
  return [job.origin, modeName[job.mode], width && height ? width + "×" + height : job.size.replace("x", "×"), duration(job.target_seconds)]
    .filter(Boolean).join(" · ");
}

function poster(job) {
  const frame = node("span", "poster");
  if (job.available) {
    const image = node("img");
    image.alt = "";
    image.loading = "lazy";
    image.src = mediaUrl(job, "?variant=thumbnail");
    image.addEventListener("error", () => { image.remove(); });
    frame.append(image);
    frame.append(node("span", "poster-tag", duration(job.target_seconds)));
  } else {
    frame.append(node("span", "missing-label", "文件已失效"));
  }
  return frame;
}

function downloadLink(job, label = "下载", style = "quiet") {
  return link(label, style, mediaUrl(job, "?download=1"));
}

function filmstrip(target, jobs, selected) {
  target.replaceChildren();
  for (const job of jobs) {
    const item = link("", "film-frame", pathFor(job));
    if (job.job_id === selected) item.setAttribute("aria-current", "page");
    item.title = job.title;
    item.append(poster(job), node("span", "film-title", job.title));
    target.append(item);
  }
}

function drawRecent() {
  const screen = $("createScreen");
  screen.replaceChildren();
  const recent = recentJobs[0];
  if (!recent) {
    const blank = node("div", "screen-empty");
    blank.append(node("span", "screen-icon", "▶"), node("strong", "", "还没有作品"),
      node("p", "", "完成首条生成后，最近的成片会显示在这里。"));
    screen.append(blank);
  } else {
    const preview = link("", "screen-preview", pathFor(recent));
    preview.append(poster(recent), node("span", "screen-play", "▶"));
    preview.setAttribute("aria-label", "查看作品：" + recent.title);
    const summary = node("div", "screen-caption");
    summary.append(link(recent.title, "clip-title", pathFor(recent)));
    if (recent.available) summary.append(downloadLink(recent));
    screen.append(preview, summary);
  }
  filmstrip($("recentWorks"), recentJobs.slice(0, 4));
  filmstrip($("detailStrip"), recentJobs.slice(0, 6), detailId);
}

async function refreshRecent() {
  try {
    const response = await api("/api/jobs?scope=works", { signal: AbortSignal.timeout(4000) });
    recentJobs = response.jobs;
    drawRecent();
  } catch (error) {
    if (!recentJobs.length) $("createScreen").replaceChildren(empty("无法读取最近作品：" + error.message));
  }
}

function drawPageControls(page, prefix) {
  $(prefix + "Prev").hidden = page.cursors.length <= 1;
  $(prefix + "Next").hidden = !page.next;
}

function changePage(page, direction, fetchPage) {
  if (direction < 0 && page.cursors.length > 1) page.cursors.pop();
  if (direction > 0 && page.next) page.cursors.push(page.next);
  fetchPage();
}

function queryFor(scope, page, extra = {}) {
  const params = new URLSearchParams({ scope, ...extra });
  const cursor = page?.cursors.at(-1);
  if (cursor) params.set("after", cursor);
  return "/api/jobs?" + params;
}

function drawSelection() {
  $("downloadBatch").disabled = !selection.size;
  $("downloadBatch").textContent = selection.size ? "下载所选（" + selection.size + "）" : "批量下载";
  $("clearSelection").hidden = !selection.size;
}

async function loadWorks() {
  clearTimeout(searchTimer);
  searchTimer = undefined;
  const token = ++workPages.request;
  const target = $("worksGrid");
  $("workPrev").disabled = true;
  $("workNext").disabled = true;
  try {
    const data = await api(queryFor("works", workPages, {
      q: $("workSearch").value.trim(), mode: $("workMode").value, order: $("workOrder").value
    }), { signal: AbortSignal.timeout(5000) });
    if (token !== workPages.request) return;
    workPages.next = data.next;
    target.replaceChildren();
    for (const job of data.jobs) {
      const card = node("article", "work-card");
      const image = link("", "work-poster", pathFor(job));
      image.append(poster(job));
      image.setAttribute("aria-label", "查看作品：" + job.title);
      const caption = node("div", "work-caption");
      const name = link(job.title, "clip-title", pathFor(job));
      name.title = job.title;
      caption.append(name, node("p", "meta", description(job)));
      card.append(image, caption);
      if (job.available) {
        const footer = node("div", "work-actions");
        const check = node("input");
        check.type = "checkbox";
        check.checked = selection.has(job.job_id);
        check.setAttribute("aria-label", "选择作品：" + job.title);
        check.addEventListener("change", () => {
          if (check.checked && selection.size === 12) {
            check.checked = false;
            toast("每次可下载最多 12 条作品。");
            return;
          }
          if (check.checked) selection.add(job.job_id);
          else selection.delete(job.job_id);
          drawSelection();
        });
        footer.append(check, downloadLink(job, "↓ 下载"), action("复用", "subtle", (button) => reuseJob(job.job_id, button)));
        card.append(footer);
      } else {
        selection.delete(job.job_id);
        const footer = node("div", "work-actions");
        footer.append(action("复用", "subtle", (button) => reuseJob(job.job_id, button)));
        card.append(footer);
      }
      target.append(card);
    }
    if (!data.jobs.length) target.append(empty("没有符合条件的作品。"));
    drawSelection();
    drawPageControls(workPages, "work");
  } catch (error) {
    if (token !== workPages.request) return;
    target.replaceChildren(empty("无法读取作品：" + error.message), action("重试", "quiet", loadWorks));
  } finally {
    if (token === workPages.request) {
      $("workPrev").disabled = false;
      $("workNext").disabled = false;
    }
  }
}

function resetWorkSearch() {
  workPages.cursors = [null];
  loadWorks();
}
$("workSearch").addEventListener("input", () => {
  clearTimeout(searchTimer);
  workPages.cursors = [null];
  workPages.next = null;
  ++workPages.request;
  drawPageControls(workPages, "work");
  searchTimer = setTimeout(resetWorkSearch, 250);
});
for (const id of ["workMode", "workOrder"]) $(id).addEventListener("change", resetWorkSearch);
$("workPrev").addEventListener("click", () => changePage(workPages, -1, loadWorks));
$("workNext").addEventListener("click", () => changePage(workPages, 1, loadWorks));
$("clearSelection").addEventListener("click", () => {
  selection.clear();
  $("worksGrid").querySelectorAll('input[type="checkbox"]').forEach((box) => { box.checked = false; });
  drawSelection();
});
$("downloadBatch").addEventListener("click", async () => {
  const button = $("downloadBatch");
  button.disabled = true;
  const params = new URLSearchParams();
  for (const id of selection) params.append("id", id);
  const url = studioUrl("/api/works/download?" + params);
  try {
    const result = await fetch(url, { method: "HEAD", signal: AbortSignal.timeout(4000) });
    if (result.status === 404) {
      toast("部分所选作品已失效，请重新选择。");
      selection.clear();
      await loadWorks();
      return;
    }
    if (!result.ok) throw new Error("HTTP " + result.status);
    const download = link("", "", url);
    download.download = "minimax-h3-works.zip";
    download.click();
  } catch (error) { toast("无法准备批量下载：" + error.message); }
  finally { drawSelection(); }
});

function recipeAssets(recipe) {
  const assets = recipe.assets;
  const groups = [[assets.source_video, "源视频"], [assets.first_frame, "首帧"], [assets.last_frame, "尾帧"], [assets.source_audio, "输入音频"]];
  for (const file of assets.references || []) {
    const label = file.prompt_label || referenceKinds[file.kind]?.label || "参考素材";
    groups.push([file, `顺序 ${file.order || "?"} · ${label}`]);
  }
  const list = node("ul", "asset-list");
  for (const [file, label] of groups) {
    if (!file) continue;
    const row = node("li");
    row.append(node("span", "meta", label), node("span", "asset-name", file.name));
    if (!file.available) row.append(node("span", "warning", "已失效"));
    list.append(row);
  }
  return list;
}

async function loadDetail(id) {
  const token = ++detailRequest;
  const target = $("workDetail");
  target.replaceChildren(empty("正在读取作品…"));
  try {
    const job = await api("/api/jobs/" + id, { signal: AbortSignal.timeout(5000) });
    if (token !== detailRequest || view !== "detail") return;
    if (job.state !== "completed") throw new Error("该任务还没有可查看的成片。");
    const recipe = job.recipe;
    const grid = node("div", "detail-grid");
    const screen = node("div", "detail-screen");
    let video;
    if (job.available) {
      video = node("video");
      video.controls = true;
      video.playsInline = true;
      video.preload = "metadata";
      video.poster = mediaUrl(job, "?variant=thumbnail");
      video.addEventListener("error", () => {
        screen.replaceChildren(empty("无法播放视频，文件可能已失效。"));
      });
      screen.append(video);
    } else screen.append(empty("原视频已从临时目录清理。"));
    const panel = node("section", "detail-info panel");
    const buttons = node("div", "detail-actions");
    if (job.available) buttons.append(downloadLink(job, "↓ 下载 MP4", "primary"));
    buttons.append(action("⧉ 复用参数和素材", "quiet", (button) => reuseJob(id, button)));
    const details = node("dl", "recipe");
    const completed = job.completed_at ? new Date(job.completed_at * 1000).toLocaleString("zh-CN") : "—";
    const genTime = Number.isFinite(job.elapsed_seconds) ? clockText(job.elapsed_seconds) : "—";
    const audio = { generate: "生成声音", forced: "沿用输入音轨", none: "静音" };
    for (const [name, value] of [
      ["来源", recipe.origin || job.origin || "Studio"], ["规格", description(job)], ["生成耗时", genTime], ["完成时间", completed],
      ["推理设置", (recipe.quality === "high" ? "8 步" : "6 步") + " · " + recipe.vram_budget.toUpperCase() + " · Spark " + (recipe.spark ? "开" : "关")],
      ["随机种子", recipe.seed === -1 ? "随机（-1）" : String(recipe.seed)], ["输出声音", audio[recipe.audio]]
    ]) {
      details.append(node("dt", "meta", name), node("dd", "", value));
    }
    if (video) {
      const spec = details.querySelector("dd");
      video.addEventListener("loadedmetadata", () => {
        spec.textContent = [modeName[job.mode], video.videoWidth + "×" + video.videoHeight, duration(video.duration)].join(" · ");
      });
      video.src = mediaUrl(job);
    }
    const inputs = recipeAssets(recipe);
    panel.append(buttons, details, node("h2", "", "提示词"), node("p", "detail-prompt", recipe.prompt));
    if (inputs.childElementCount) panel.append(node("h2", "", "生成素材"), inputs);
    panel.append(node("p", "storage-note", "作品使用临时存储。"));
    grid.append(screen, panel);
    target.replaceChildren(grid);
  } catch (error) {
    if (token !== detailRequest || view !== "detail") return;
    target.replaceChildren(empty(error.message), action("重试", "quiet", () => loadDetail(id)));
  }
}

function drawStage(active) {
  const stage = $("nowShowing");
  if (!active) {
    stage.replaceChildren(node("h2", "", "当前任务"), empty("当前没有正在执行的网页任务。"));
    return;
  }
  const head = node("div", "section-head");
  head.append(node("h2", "", statusName[active.state]), stopButton(active));
  const timing = node("div", "stage-timing");
  const bars = node("span", "stage-bars");
  bars.setAttribute("aria-hidden", "true");
  for (const height of [24, 38, 18, 49, 30, 58, 33, 48, 21, 41, 30, 18]) {
    const bar = node("i");
    bar.style.setProperty("--bar-height", height + "%");
    bars.append(bar);
  }
  timing.append(elapsedClock(active.started_at, "clock", "—"), bars);
  const phases = node("ol", "phases");
  const current = active.state === "loading" ? 1 : active.state === "generating" ? 2 : -1;
  ["排队", "加载", "生成", "完成"].forEach((name, index) => {
    const step = node("li", index === current ? "current" : index < current ? "done" : "", name);
    if (index === current) step.setAttribute("aria-current", "step");
    phases.append(step);
  });
  const note = node("p", "meta", "目标片长 " + duration(active.target_seconds) + " · 当前阶段 ");
  note.append(elapsedClock(active.phase_started_at, "", "—"));
  stage.replaceChildren(head, timing, node("p", "stage-prompt", active.title), phases, note);
}

function stopButton(job) {
  const button = action(job.state === "queued" ? "取消任务" : "停止生成", "quiet stop-btn", async (control) => {
    if (job.state !== "queued" && !window.confirm("停止当前生成？这次未完成的视频将被清理。")) return;
    control.disabled = true;
    try {
      const result = await api("/api/jobs/" + job.job_id, { method: "DELETE" });
      toast(result.state === "cancelling" ? "收到停止请求。" : statusName[result.state]);
      activeKey = "";
      await pollStudio();
      if (view === "tasks") loadTasks();
    } catch (error) { toast("无法停止任务：" + error.message); }
    finally { control.disabled = false; }
  });
  if (job.state === "cancelling") { button.disabled = true; button.textContent = "正在停止…"; }
  return button;
}

let taskRowsKey = "";
function drawTasks(data) {
  const key = JSON.stringify([tasksScope, taskPages.cursors, data.jobs.map(
    (job) => [job.job_id, job.state, job.available]
  )]);
  taskPages.next = data.next;
  drawPageControls(taskPages, "task");
  if (key === taskRowsKey) return;
  taskRowsKey = key;
  const target = $("taskRows");
  target.replaceChildren();
  for (const job of data.jobs) {
    const row = node("article", "task-row");
    const text = node("div", "task-copy");
    const title = node("strong", "clip-title", job.title);
    title.title = job.title;
    text.append(title, node("p", "meta", description(job)));
    if (job.error) text.append(node("p", "warning task-error", job.error));
    const status = node("div", "task-status");
    status.append(node("span", "job-status " + job.state, statusName[job.state]));
    if (liveStates.has(job.state)) status.append(elapsedClock(job.started_at || job.created_at, "mono", ""));
    else if (Number.isFinite(job.elapsed_seconds)) status.append(node("span", "mono", clockText(job.elapsed_seconds)));
    const buttons = node("div", "row-actions");
    if (liveStates.has(job.state)) buttons.append(stopButton(job));
    else if (job.state === "completed") {
      buttons.append(link("查看作品", "quiet", pathFor(job)));
      if (job.available) buttons.append(downloadLink(job));
    } else buttons.append(action("复用并重试", "quiet", (button) => reuseJob(job.job_id, button)));
    row.append(text, status, buttons);
    target.append(row);
  }
  if (!data.jobs.length) target.append(empty(tasksScope === "active" ? "暂无排队任务。" : "暂无历史任务。"));
}

async function loadTasks() {
  const token = ++taskPages.request;
  try {
    const data = await api(queryFor(tasksScope, taskPages), { signal: AbortSignal.timeout(4000) });
    if (token === taskPages.request && view === "tasks") drawTasks(data);
  } catch (error) {
    if (token !== taskPages.request || view !== "tasks") return;
    taskRowsKey = "";
    $("taskRows").replaceChildren(empty("无法读取任务：" + error.message));
  }
}

function selectTaskScope(scope) {
  tasksScope = scope;
  taskPages.cursors = [null];
  $("activeTasks").setAttribute("aria-pressed", String(scope === "active"));
  $("taskHistory").setAttribute("aria-pressed", String(scope === "history"));
  loadTasks();
}

$("activeTasks").addEventListener("click", () => selectTaskScope("active"));
$("taskHistory").addEventListener("click", () => selectTaskScope("history"));
$("taskPrev").addEventListener("click", () => changePage(taskPages, -1, loadTasks));
$("taskNext").addEventListener("click", () => changePage(taskPages, 1, loadTasks));

async function pollStudio() {
  if (pollBusy || document.hidden) return;
  pollBusy = true;
  try {
    const data = await api("/api/jobs?scope=active", { signal: AbortSignal.timeout(4000) });
    const count = data.pending_jobs;
    $("taskBadge").hidden = !count;
    $("taskBadge").textContent = count;
    $("createQueue").textContent = count ? count + " 个待处理 · 查看任务" : "查看任务";
    const current = data.jobs.find((job) => job.state !== "queued");
    const key = current ? current.job_id + current.state : "idle";
    if (key !== activeKey) {
      drawStage(current);
      activeKey = key;
    }
    if (latestWork !== data.latest_work_id) {
      if (latestWork !== undefined && data.latest_work_id) toast("新作品已生成，可在作品库查看。");
      latestWork = data.latest_work_id;
      refreshRecent();
      if (view === "works" && workPages.cursors.length === 1) loadWorks();
    }
    if (view === "tasks") {
      if (tasksScope === "active" && taskPages.cursors.length === 1) {
        ++taskPages.request;
        drawTasks(data);
      }
      else await loadTasks();
    }
  } catch (error) {
    if (view === "tasks" && !activeKey) $("nowShowing").replaceChildren(empty("无法读取当前任务：" + error.message));
  } finally { pollBusy = false; }
}

$("freeBtn").addEventListener("click", async () => {
  const button = $("freeBtn");
  button.disabled = true;
  button.textContent = "正在释放…";
  try {
    await api("/api/free", { method: "POST" });
    toast("已卸载 Tela 模型，下次生成时重新加载。");
    await refreshHealth();
  } catch (error) { toast("释放失败：" + error.message); }
  finally { button.disabled = false; button.textContent = "释放 Tela 占用的显存"; }
});

function showView() {
  const hash = location.hash.slice(1);
  const match = /^work\/([a-f0-9]{32})$/.exec(hash);
  const next = match ? "detail" : ["tasks", "works"].includes(hash) ? hash : "create";
  if (view === "detail" && (next !== "detail" || detailId !== match[1])) {
    $("workDetail").replaceChildren();
    detailRequest++;
  }
  detailId = match ? match[1] : "";
  for (const screen of document.querySelectorAll(".view")) screen.hidden = screen.id !== "view-" + next;
  for (const item of document.querySelectorAll("[data-nav]")) {
    if (item.dataset.nav === (next === "detail" ? "works" : next)) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  if (view) {
    window.scrollTo(0, 0);
    $(next + "Title").focus({ preventScroll: true });
  }
  view = next;
  if (view === "tasks") { loadTasks(); refreshHealth(); }
  if (view === "works") loadWorks();
  if (view === "detail") { loadDetail(detailId); filmstrip($("detailStrip"), recentJobs.slice(0, 6), detailId); }
  pollStudio();
}

window.addEventListener("hashchange", showView);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) { pollStudio(); refreshHealth(); }
});
drawRecent();
showView();
refreshHealth();
setInterval(pollStudio, 2000);
setInterval(updateClocks, 1000);
setInterval(() => { if (!document.hidden) refreshHealth(); }, 5000);

