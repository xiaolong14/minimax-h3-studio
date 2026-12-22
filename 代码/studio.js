/* ============================================================
   MiniMax H3 Studio · 对话式视频创作工作台
   结构沿用灵光 AURA：左创作记录 / 中对话创作 / 右画布预览
   ============================================================ */
(function () {
  'use strict';

  /* ---------------- 常量 ---------------- */
  var MODELS = {
    text: { id: 'minimax-h3-t2v', short: 'H3 T2V', label: 'MiniMax H3 · Text to Video' },
    image: { id: 'minimax-h3-i2v', short: 'H3 I2V', label: 'MiniMax H3 · Image to Video' },
    references: { id: 'minimax-h3-r2v', short: 'H3 R2V', label: 'MiniMax H3 · Reference to Video' }
  };
  var MODE_NAME = { text: '文生视频', image: '首尾帧图生', references: '多参考生成' };
  var STATUS_NAME = {
    queued: '排队中', loading: '加载模型', generating: '正在生成', cancelling: '正在停止',
    completed: '已完成', failed: '生成失败', cancelled: '已停止'
  };
  var LIVE_STATES = { queued: 1, loading: 1, generating: 1, cancelling: 1 };
  var REFERENCE_KINDS = {
    image: { label: '参考图片', limit: 9, unit: '张' },
    video: { label: '引导视频', limit: 16, unit: '段' },
    audio: { label: '外部音频', limit: 4, unit: '条' }
  };
  var IDEAS = [
    { mode: 'text', size: '1280x704', frames: '124', prompt: '沿海列车驶过晨雾，镜头低位跟拍，海浪与车轮声渐近' },
    { mode: 'text', size: '736x1312', frames: '124', prompt: '雨夜巷口，霓虹在积水里晃动，镜头缓慢推近一盏灯' },
    { mode: 'image', size: '1280x704', frames: '73', prompt: '午后麦田逆光，风吹过穗尖，镜头轻轻前移' },
    { mode: 'references', size: '736x1312', frames: '124', prompt: '沙丘日落，旅人剪影走过脊线，风声与低频鼓点' }
  ];
  var STORE_KEY = 'h3-studio-state-v1';
  var THEME_KEY = 'h3-studio-theme';
  var SUBMISSION_KEY = 'h3-studio-submission';
  var MAX_PIXELS = 1920 * 1088;
  var MAX_UPLOAD = 20 * 1024 * 1024;
  var UI_SELECTS = ['size', 'duration', 'quality', 'vramBudget', 'audio', 'libraryMode', 'libraryOrder'];
  // 推理方案显示名称与社区档位标记：首屏兜底，读取 /api/inference-profiles 后按服务端元数据更新
  var INFERENCE_NAMES = {
    default: '皮卡文戏快速', pika: '皮卡文戏快速', anyflow: 'AnyFlow 2.0', base: '原版 H3',
    wushu: '功夫 V7 组合', combat: '武戏双段组合', combat_fast: '武戏双段提速组合', realism: '写实人像', camera: '运镜强化'
  };
  var COMMUNITY_PROFILES = { wushu: 1, combat: 1, combat_fast: 1, realism: 1, camera: 1 };
  // 两段式武戏档位：分段、采样器与噪声表由档位固定，界面禁止单独覆盖
  var STAGED_PROFILES = { combat: 1, combat_fast: 1 };
  // 切换推理方案时清空的采样参数，让新方案的推荐默认值生效
  var PROFILE_RESET_FIELDS = ['steps', 'sampler', 'cfg', 'shift', 'knots', 'lora_strength', 'step_cache'];
  // 服务端 inference_profiles.py 提供的方案元数据：分组、名称、默认采样和步间缓存推荐
  var profileMeta = null;
  var STEP_CACHE_NAMES = { liteca: 'LiteCa', tea: 'Tea', taylor: 'Taylor' };

  /* ---------------- 工具 ---------------- */
  function $(id) { return document.getElementById(id); }
  function $$(selector, root) { return Array.prototype.slice.call((root || document).querySelectorAll(selector)); }

  /** 创建带类名和文本的元素 */
  function node(tag, className, label) {
    var element = document.createElement(tag);
    if (className) element.className = className;
    if (label != null) element.textContent = label;
    return element;
  }

  /** 转义 HTML，避免提示词或文件名破坏结构 */
  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /** 生成 32 位十六进制任务编号 */
  function jobId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), function (byte) {
      return byte.toString(16).padStart(2, '0');
    }).join('');
  }

  /** 把原生 select 构建成 Bootstrap 下拉菜单，原生元素继续作为数据源 */
  function buildUiSelects() {
    UI_SELECTS.forEach(function (id) {
      var select = $(id);
      var wrap = document.querySelector('[data-ui-select="' + id + '"]');
      if (!select || !wrap) return;
      var menu = wrap.querySelector('.ui-select-menu');
      menu.replaceChildren();

      function addOption(option) {
        var item = node('button', 'ui-select-option');
        item.type = 'button';
        item.dataset.value = option.value;
        item.append(node('span', '', option.textContent), node('i', 'bi bi-check2'));
        item.addEventListener('click', function () {
          if (option.disabled) return;
          select.value = option.value;
          select.dispatchEvent(new Event('change', { bubbles: true }));
          syncUiSelectLabels();
        });
        menu.append(item);
      }

      Array.from(select.children).forEach(function (child) {
        if (child.tagName === 'OPTGROUP') {
          menu.append(node('li', 'ui-select-group', child.label));
          Array.from(child.children).forEach(addOption);
        } else if (child.tagName === 'OPTION') {
          addOption(child);
        }
      });
    });
    syncUiSelectLabels();
  }

  /** 同步自定义下拉的选中文本与禁用状态 */
  function syncUiSelectLabels() {
    UI_SELECTS.forEach(function (id) {
      var select = $(id);
      var wrap = document.querySelector('[data-ui-select="' + id + '"]');
      if (!select || !wrap) return;
      var chosen = select.selectedOptions[0];
      var label = wrap.querySelector('.ui-select-value');
      if (label) label.textContent = chosen ? chosen.textContent : '请选择';
      wrap.classList.toggle('is-empty', !chosen);
      var options = Array.from(select.options);
      Array.from(wrap.querySelectorAll('.ui-select-option')).forEach(function (item) {
        var option = options.find(function (candidate) { return candidate.value === item.dataset.value; });
        item.classList.toggle('is-selected', Boolean(option && option.selected));
        item.disabled = !option || option.disabled;
      });
    });
  }

  /** 生成会话 / 消息的本地短编号 */
  function uid(prefix) {
    return (prefix || 'id') + '-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  }

  /** 秒数格式化为 mm:ss */
  function clockText(seconds) {
    if (!Number.isFinite(seconds)) return '—';
    var total = Math.max(0, Math.floor(seconds));
    var minutes = String(Math.floor(total / 60)).padStart(2, '0');
    return minutes + ':' + String(total % 60).padStart(2, '0');
  }

  /** 秒数保留两位小数并带单位 */
  function secondsText(seconds) {
    return Number.isFinite(seconds) ? seconds.toFixed(2) + ' 秒' : '—';
  }

  /** 时间戳格式化为 HH:MM */
  function timeShort(ts) {
    var date = new Date(ts || Date.now());
    return String(date.getHours()).padStart(2, '0') + ':' + String(date.getMinutes()).padStart(2, '0');
  }

  /** 会话列表使用的中文相对时间 */
  function relativeTime(ts) {
    var diff = Date.now() - (ts || Date.now());
    if (diff < 60 * 1000) return '刚刚';
    if (diff < 60 * 60 * 1000) return Math.floor(diff / 60000) + ' 分钟前';
    if (diff < 24 * 60 * 60 * 1000) return Math.floor(diff / 3600000) + ' 小时前';
    return dayLabel(ts);
  }

  /** 按日期分组标签：今天 / 昨天 / 月-日 */
  function dayLabel(ts) {
    var date = new Date(ts || Date.now());
    var today = new Date();
    var start = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
    var oneDay = 24 * 60 * 60 * 1000;
    if (date.getTime() >= start) return '今天';
    if (date.getTime() >= start - oneDay) return '昨天';
    return (date.getMonth() + 1) + '月' + date.getDate() + '日';
  }

  /** 截断提示词作为标题 */
  function shortPrompt(text, length) {
    var clean = String(text || '').replace(/\s+/g, ' ').trim();
    return clean.length > length ? clean.slice(0, length) + '…' : (clean || '未命名创作');
  }

  var toastTimerMap = [];
  /** 右下角轻提示，tone 支持 warn / error */
  function toast(message, tone) {
    var icon = tone === 'warn' ? 'exclamation-triangle' : tone === 'error' ? 'x-circle' : 'check2-circle';
    var item = node('div', 'toast-app' + (tone ? ' is-' + tone : ''));
    item.innerHTML = '<i class="bi bi-' + icon + '"></i><span>' + escapeHtml(message) + '</span>';
    item.style.transition = 'opacity .25s ease, transform .25s ease';
    $('toastContainer').appendChild(item);
    var removeTimer = window.setTimeout(function () {
      item.style.opacity = '0';
      item.style.transform = 'translateY(5px)';
      window.setTimeout(function () { item.remove(); }, 280);
    }, 2800);
    toastTimerMap.push(removeTimer);
  }

  var confirmCallback = null;
  /** 打开通用确认弹窗 */
  function confirmAction(title, text, callback) {
    $('confirmTitle').textContent = title;
    $('confirmText').textContent = text;
    confirmCallback = callback;
    bootstrap.Modal.getOrCreateInstance($('confirmModal')).show();
  }

  /* ---------------- 页面服务 API ---------------- */
  /** 把相对路径解析到当前页面服务 */
  function studioUrl(path) {
    return new URL(String(path).replace(/^\//, ''), document.baseURI);
  }

  /** 统一请求封装：非 2xx 或 ok=false 时抛出带 status 的错误 */
  async function api(path, options) {
    var response = await fetch(studioUrl(path), options || {});
    var body = await response.json().catch(function () { return {}; });
    if (!response.ok || body.ok === false) {
      var error = new Error(body.error || ('HTTP ' + response.status));
      error.status = response.status;
      throw error;
    }
    return body;
  }

  /** 成片与封面地址 */
  function mediaUrl(job, query) {
    if (!job || !job.result || !job.result.media_url) return '';
    return studioUrl(job.result.media_url + (query || '')).href;
  }

  /* ---------------- 本地存储 ---------------- */
  /** 默认创作草稿 */
  function defaultDraft() {
    return {
      mode: 'text', prompt: '', size: '864x480', frames: '73', quality: 'default',
      seed: '-1', vram_budget: 'auto', spark: true, audio: 'generate', width: '', height: '',
      inference_options: {}, files: { first: null, last: null, sourceAudio: null, references: [] }
    };
  }

  /** 创建新的创作会话 */
  function createSession() {
    var session = {
      id: uid('session'), title: '未命名创作', updatedAt: Date.now(),
      selectedJobId: null, messages: [], draft: defaultDraft()
    };
    return session;
  }

  /** 补齐旧数据或缺失字段，保证渲染安全 */
  function normalizeDraft(raw) {
    var draft = Object.assign(defaultDraft(), raw || {});
    if (raw && raw.quality === 'anyflow' && !raw.inference_options) draft.legacy_anyflow = true;
    var files = Object.assign({ first: null, last: null, sourceAudio: null, references: [] }, (raw && raw.files) || {});
    if (!Array.isArray(files.references)) files.references = [];
    draft.files = files;
    return draft;
  }

  /** 读取本地创作状态，首次进入时创建默认会话 */
  function loadStore() {
    try {
      var raw = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
      if (raw && Array.isArray(raw.sessions) && raw.sessions.length) {
        raw.settings = Object.assign({ autoSelect: true, favorites: {} }, raw.settings || {});
        if (!raw.settings.favorites || typeof raw.settings.favorites !== 'object') raw.settings.favorites = {};
        raw.sessions.forEach(function (session) {
          if (!session.id) session.id = uid('session');
          if (!Array.isArray(session.messages)) session.messages = [];
          if (!session.updatedAt) session.updatedAt = Date.now();
          session.draft = normalizeDraft(session.draft);
        });
        if (!raw.sessions.some(function (s) { return s.id === raw.activeId; })) {
          raw.activeId = raw.sessions[0].id;
        }
        return raw;
      }
    } catch (error) {
      console.warn('[H3 Studio] 本地创作记录读取失败', error);
    }
    var session = createSession();
    return { activeId: session.id, sessions: [session], settings: { autoSelect: true, favorites: {} } };
  }

  var store = loadStore();

  /** 持久化整个本地状态 */
  function saveStore() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(store));
    } catch (error) {
      console.warn('[H3 Studio] 本地创作记录写入失败', error);
    }
  }

  /** 当前激活的创作会话 */
  function currentSession() {
    var session = store.sessions.find(function (item) { return item.id === store.activeId; });
    if (!session) {
      session = createSession();
      store.sessions.push(session);
      store.activeId = session.id;
    }
    return session;
  }

  /** 更新会话排序时间 */
  function touchSession(session) {
    session.updatedAt = Date.now();
  }

  /* ---------------- 运行状态 ---------------- */
  var state = {
    mode: 'text',
    files: { first: null, last: null, sourceAudio: null, references: [] },
    uploading: false,
    submitting: false
  };
  var jobCache = {};
  var resolving = {};
  var selection = new Set();
  var libraryPages = { cursors: [null], next: null, request: 0 };
  var taskPages = { cursors: [null], next: null, request: 0 };
  var tasksScope = 'active';
  var libraryItems = [];
  var libraryQuery = '';
  var libraryTimer;
  var searchTimer;
  var pollBusy = false;
  var latestWorkId = null;
  var chatSignature = '';
  var apiController = null;
  var connectionModels = [];
  var view = 'chat';
  var previousPresetSize = '864x480';

  /* ============================================================
     左栏：创作记录
     ============================================================ */
  /** 渲染单个会话条目 */
  function sessionItemHtml(session) {
    var outputs = session.messages.filter(function (message) { return message.jobId && message.state === 'completed'; }).length;
    var active = session.id === store.activeId;
    var meta = relativeTime(session.updatedAt) + (outputs ? ' · ' + outputs + ' 项' : '');
    return '' +
      '<div class="session-item' + (active ? ' is-active' : '') + '" data-session="' + escapeHtml(session.id) + '" tabindex="0" role="button">' +
        '<span class="session-icon"><i class="bi bi-camera-video"></i></span>' +
        '<span class="session-main">' +
          '<span class="session-name">' + escapeHtml(session.title) + '</span>' +
          '<span class="session-meta">' + escapeHtml(meta) + '</span>' +
        '</span>' +
        '<div class="dropdown">' +
          '<button class="icon-btn session-more" data-bs-toggle="dropdown" aria-label="创作操作"><i class="bi bi-three-dots"></i></button>' +
          '<ul class="dropdown-menu dropdown-menu-end">' +
            '<li><button class="dropdown-item" data-session-action="rename" data-id="' + escapeHtml(session.id) + '"><i class="bi bi-pencil"></i>重命名</button></li>' +
            '<li><button class="dropdown-item is-danger" data-session-action="delete" data-id="' + escapeHtml(session.id) + '"><i class="bi bi-trash3"></i>删除创作</button></li>' +
          '</ul>' +
        '</div>' +
      '</div>';
  }

  /** 渲染左栏会话列表（按更新时间排序并支持搜索） */
  function renderSessions() {
    var sessions = store.sessions.slice();
    var query = ($('sessionSearch').value || '').trim().toLowerCase();
    if (query) {
      sessions = sessions.filter(function (session) {
        if (session.title.toLowerCase().indexOf(query) >= 0) return true;
        return session.messages.some(function (message) {
          return message.role === 'user' && String(message.text || '').toLowerCase().indexOf(query) >= 0;
        });
      });
    }
    sessions.sort(function (a, b) { return b.updatedAt - a.updatedAt; });
    $('sessionCountHint').textContent = sessions.length;
    if (!sessions.length) {
      $('sessionList').innerHTML = '<div class="session-empty">没有找到匹配的创作。<br>换个关键词，或新建一个。</div>';
      return;
    }
    var html = '';
    var lastGroup = '';
    sessions.forEach(function (session) {
      var group = dayLabel(session.updatedAt);
      if (group !== lastGroup) {
        html += '<div class="session-group-label">' + group + '</div>';
        lastGroup = group;
      }
      html += sessionItemHtml(session);
    });
    $('sessionList').innerHTML = html;
  }

  /* ============================================================
     中部：对话渲染
     ============================================================ */
  /** 消息对应的任务快照：优先使用内存缓存 */
  function jobOf(message) {
    return (message.jobId && jobCache[message.jobId]) || message.job || null;
  }

  /** 当前会话里最后一条已完成消息 */
  function lastCompletedMessage(session) {
    for (var i = session.messages.length - 1; i >= 0; i--) {
      var message = session.messages[i];
      if (message.jobId && message.state === 'completed') return message;
    }
    return null;
  }

  /** 当前画布应该展示的消息 */
  function stageMessage() {
    var session = currentSession();
    if (session.selectedJobId) {
      var picked = session.messages.find(function (message) { return message.jobId === session.selectedJobId; });
      if (picked) return picked;
    }
    return lastCompletedMessage(session);
  }

  /** 生成中的进度块（沿用 AURA 的 thinking 样式） */
  function thinkingHtml(message) {
    var stateName = message.state || 'queued';
    var progress = { submitting: 8, queued: 14, loading: 32, generating: 68, cancelling: 55 }[stateName] || 12;
    var activeIndex = { submitting: 0, queued: 0, loading: 1, generating: 2, cancelling: 2 }[stateName] || 0;
    var steps = ['提交任务', '加载模型', '生成画面', '封装成片'];
    return '' +
      '<div class="thinking">' +
        '<div class="thinking-head"><span class="thinking-orbit"></span><span>正在渲染 · ' + MODELS[message.meta && message.meta.mode || 'text'].label + '</span></div>' +
        '<div class="thinking-bar"><i style="width:' + progress + '%"></i></div>' +
        '<ul class="thinking-steps">' +
          steps.map(function (step, index) {
            var cls = index === activeIndex ? 'is-active' : index < activeIndex ? 'is-done' : '';
            return '<li class="' + cls + '">' + step + '</li>';
          }).join('') +
        '</ul>' +
      '</div>';
  }

  /** 已完成的成片卡片 */
  function jobCardHtml(message) {
    var job = jobOf(message);
    var meta = message.meta || {};
    var selected = currentSession().selectedJobId === message.jobId;
    var width = (job && job.result && job.result.width) || meta.width || 0;
    var height = (job && job.result && job.result.height) || meta.height || 0;
    var ratio = width && height ? width + ' / ' + height : '16 / 9';
    var available = Boolean(job && job.available !== false);
    var thumb = available ? mediaUrl(job, '?variant=thumbnail') : '';
    var favorite = Boolean(store.settings.favorites[message.jobId]);
    var seconds = job && Number.isFinite(job.target_seconds) ? job.target_seconds : meta.frames / 24;
    return '' +
      '<div class="result-grid is-single">' +
        '<div class="job-card' + (selected ? ' is-selected' : '') + '" data-job="' + escapeHtml(message.jobId) + '" tabindex="0" role="button" aria-label="在画布查看这段成片">' +
          '<div class="job-figure" style="aspect-ratio:' + ratio + '">' +
            (available
              ? '<img src="' + escapeHtml(thumb) + '" alt="成片封面" loading="lazy">' +
                '<span class="job-play"><i class="bi bi-play-fill"></i></span>'
              : '<span class="job-placeholder"><i class="bi bi-film"></i><span>文件已失效</span></span>') +
            '<span class="job-badge">' + escapeHtml(MODE_NAME[meta.mode] || '成片') + ' · MP4</span>' +
            '<span class="job-state' + (message.state === 'failed' ? ' is-failed' : '') + '">' +
              escapeHtml(message.state === 'failed' ? '生成失败' : secondsText(seconds)) + '</span>' +
          '</div>' +
          '<div class="job-facts">' +
            '<span>' + (width && height ? width + '×' + height : '—') + '</span>' +
            '<span>' + (Number.isFinite(seconds) ? secondsText(seconds) : '—') + '</span>' +
            '<span>SEED ' + escapeHtml(String(meta.seed === -1 ? '随机' : meta.seed)) + '</span>' +
          '</div>' +
          '<div class="job-actions">' +
            (available ? '<a href="' + escapeHtml(mediaUrl(job, '?download=1')) + '" download><i class="bi bi-download"></i>下载</a>' : '') +
            '<button type="button" data-job-action="reuse" data-id="' + escapeHtml(message.jobId) + '"><i class="bi bi-arrow-repeat"></i>复用参数</button>' +
            '<button type="button" data-job-action="favorite" data-id="' + escapeHtml(message.jobId) + '">' +
              '<i class="bi bi-heart' + (favorite ? '-fill' : '') + '"></i>收藏</button>' +
          '</div>' +
        '</div>' +
      '</div>';
  }

  /** 单条消息的 HTML */
  function messageHtml(message) {
    if (message.role === 'user') {
      return '' +
        '<div class="message message-user">' +
          '<div>' +
            '<div class="bubble">' + escapeHtml(message.text) + '</div>' +
            '<div class="message-time">' + timeShort(message.ts) + '</div>' +
          '</div>' +
        '</div>';
    }

    var live = message.state === 'submitting' || LIVE_STATES[message.state];
    if (live) {
      return '' +
        '<div class="message message-ai is-pending">' +
          '<div class="ai-avatar">H</div>' +
          '<div class="message-main">' +
            '<div class="message-head"><span class="message-name">H3 STUDIO</span><span class="message-time">' + escapeHtml(STATUS_NAME[message.state] || '准备中') + '</span></div>' +
            thinkingHtml(message) +
          '</div>' +
        '</div>';
    }

    if (message.state === 'failed' || message.state === 'cancelled') {
      return '' +
        '<div class="message message-ai">' +
          '<div class="ai-avatar">H</div>' +
          '<div class="message-main">' +
            '<div class="message-head"><span class="message-name">H3 STUDIO</span><span class="message-time">' + timeShort(message.ts) + '</span></div>' +
            '<p class="message-job-note">' + escapeHtml(STATUS_NAME[message.state] || '生成失败') + '：' + escapeHtml(message.error || '任务没有完成，可以调整参数后重试。') + '</p>' +
            '<div class="followups">' +
              '<button class="followup" data-job-action="reuse" data-id="' + escapeHtml(message.jobId) + '"><i class="bi bi-arrow-repeat"></i>复用参数重试</button>' +
            '</div>' +
          '</div>' +
        '</div>';
    }

    var job = jobOf(message);
    var text = job && Number.isFinite(job.target_seconds)
      ? '成片已完成 · ' + secondsText(job.target_seconds) + ' · ' + (job.result ? job.result.width + '×' + job.result.height : '')
      : '成片已完成。';
    return '' +
      '<div class="message message-ai">' +
        '<div class="ai-avatar">H</div>' +
        '<div class="message-main">' +
          '<div class="message-head"><span class="message-name">H3 STUDIO</span><span class="message-time">' + timeShort(message.ts) + '</span></div>' +
          '<p class="message-job-note">' + escapeHtml(text) + '</p>' +
          jobCardHtml(message) +
          '<div class="followups">' +
            '<button class="followup" data-job-action="clone" data-id="' + escapeHtml(message.jobId) + '"><i class="bi bi-lightning-charge"></i>再生成一版</button>' +
            '<button class="followup" data-job-action="reuse" data-id="' + escapeHtml(message.jobId) + '"><i class="bi bi-arrow-repeat"></i>复用参数</button>' +
            '<button class="followup" data-job-action="preview" data-id="' + escapeHtml(message.jobId) + '"><i class="bi bi-arrows-fullscreen"></i>放大预览</button>' +
          '</div>' +
        '</div>' +
      '</div>';
  }

  /** 渲染对话区，签名未变化时跳过重绘 */
  function renderChat(force) {
    var session = currentSession();
    var signature = session.id + '|' + session.selectedJobId + '|' + session.messages.map(function (message) {
      return [message.id, message.role, message.state || '', message.error || '', message.text || ''].join(':');
    }).join(',');
    if (!force && signature === chatSignature) return;
    chatSignature = signature;
    $('chatEmpty').hidden = session.messages.length > 0;
    $('messageList').innerHTML = session.messages.map(messageHtml).join('');
  }

  /** 新消息后滚动到底部 */
  function scrollChat(force) {
    requestAnimationFrame(function () {
      var el = $('chatScroll');
      var nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 180;
      if (force || nearBottom) el.scrollTop = el.scrollHeight;
    });
  }

  /* ============================================================
     中部：输入区
     ============================================================ */
  function inferenceFields() {
    return $$('[data-h3-option]');
  }

  function collectInferenceOptions() {
    var options = {};
    inferenceFields().forEach(function (field) {
      if (field.value.trim()) options[field.id] = field.value.trim();
    });
    return options;
  }

  /** 方案元数据条目：quality 的 default 按服务端给出的别名对应皮卡方案 */
  function profileEntry(profile) {
    if (!profileMeta || !profileMeta.profiles) return null;
    var id = (profileMeta.aliases && profileMeta.aliases[profile]) || profile;
    return profileMeta.profiles[id] || null;
  }

  /** 用服务端方案元数据重建推理下拉，并同步名称与社区档位标记 */
  function applyProfileMetadata(meta) {
    if (!meta || !meta.groups || !meta.profiles) return;
    profileMeta = meta;
    Object.keys(meta.profiles).forEach(function (id) {
      var entry = meta.profiles[id] || {};
      if (entry.label) INFERENCE_NAMES[id] = entry.label;
      if (entry.community) COMMUNITY_PROFILES[id] = 1;
      if (entry.staged) STAGED_PROFILES[id] = 1;
      else delete STAGED_PROFILES[id];
    });
    var select = $('quality');
    var chosen = select.value;
    select.replaceChildren();
    meta.groups.forEach(function (group) {
      var optgroup = document.createElement('optgroup');
      optgroup.label = group.label || '';
      (group.options || []).forEach(function (option) {
        var item = document.createElement('option');
        item.value = option.value;
        item.textContent = option.label;
        optgroup.append(item);
      });
      select.append(optgroup);
    });
    var values = Array.from(select.options).map(function (option) { return option.value; });
    select.value = values.indexOf(chosen) >= 0 ? chosen : (values[0] || 'default');
    buildUiSelects();
    syncInferenceControls();
    saveDraft();
  }

  /** 读取推理方案元数据；失败时保持 index.html 的静态选项与文案 */
  async function loadProfileMetadata() {
    try {
      applyProfileMetadata(await api('/api/inference-profiles', { cache: 'no-store', signal: AbortSignal.timeout(8000) }));
    } catch (error) { /* 页面照常可用 */ }
  }

  function syncInferenceControls() {
    var profile = $('quality').value;
    var entry = profileEntry(profile);
    var staged = Boolean(STAGED_PROFILES[profile]);
    var checkpoint = $('checkpoint');
    var supported = state.mode === 'image' ? 'fl2va' : 'ref2va';
    checkpoint.options[0].textContent = state.mode === 'references' ? '自动（Ref2VA）' : '自动（FL2VA）';
    Array.from(checkpoint.options).forEach(function (option) {
      option.disabled = Boolean(option.value) && state.mode !== 'text' && option.value !== supported;
    });
    if (checkpoint.selectedOptions[0] && checkpoint.selectedOptions[0].disabled) checkpoint.value = '';
    var stepsInput = $('steps');
    var samplerSelect = $('sampler');
    var knotsInput = $('knots');
    var stepCacheSelect = $('step_cache');
    if (entry && entry.sampling) {
      var defaults = entry.sampling;
      stepsInput.placeholder = staged ? '固定 ' + defaults.steps + ' 步（两段）' : '默认 ' + defaults.steps;
      samplerSelect.options[0].textContent = (staged ? '固定（' : '方案默认（') + defaults.sampler + '）';
      $('cfg').placeholder = '默认 ' + defaults.cfg;
      $('shift').placeholder = '默认 ' + defaults.shift;
      var cache = defaults.step_cache;
      stepCacheSelect.options[0].textContent = cache && cache !== 'off'
        ? '方案默认（' + (STEP_CACHE_NAMES[cache] || cache) + '）'
        : '默认（关闭）';
    }
    ['steps', 'sampler', 'knots', 'step_cache'].forEach(function (id) {
      var field = $(id);
      field.disabled = staged;
      if (staged) field.value = '';
    });
    stepsInput.title = staged ? '两段式武戏档位的分段与总步数由档位固定。' : '每次生成更新潜变量的次数。留空使用方案默认值。';
    samplerSelect.title = staged ? '两段式武戏档位固定为 er_sde → lcm。' : '决定每一步如何更新潜变量。';
    knotsInput.title = staged ? '两段式武戏档位使用档位自带的固定噪声表。' : '使用 0 到 1 的递减数值，以 0 结尾。';
    stepCacheSelect.title = staged
      ? '两段式武戏档位固定关闭步间缓存。'
      : '复用相邻采样步的结果提速；原版 H3 32 步和社区武戏 25 步默认用 LiteCa，选「关闭」可停用；少步蒸馏方案会自动跳过。';
    var loraStrength = $('lora_strength');
    loraStrength.disabled = profile === 'base';
    loraStrength.placeholder = COMMUNITY_PROFILES[profile] ? '组合倍率 1' : '默认 1';
    loraStrength.title = staged
      ? '作为两段 LoRA 链的整组倍率，默认 1 就是武戏工作流配比；两段式档位不设 1.65 上限。'
      : COMMUNITY_PROFILES[profile]
        ? '作为整组 LoRA 权重的倍率，默认 1 就是作者推荐配比，调高后总权重最多 1.65。'
        : '决定适配权重对主模型的影响。';
  }

  /** 清空手动调整过的采样参数，让切换后的推理方案使用推荐默认值 */
  function resetProfileOverrides() {
    PROFILE_RESET_FIELDS.forEach(function (fieldId) {
      $(fieldId).value = '';
    });
  }

  /** 从表单收集草稿 */
  function collectDraft() {
    return {
      mode: state.mode,
      prompt: $('promptInput').value,
      size: $('size').value,
      frames: $('duration').value,
      quality: $('quality').value,
      legacy_anyflow: $('quality').dataset.legacyAnyflow === '1',
      inference_options: collectInferenceOptions(),
      seed: $('seed').value,
      vram_budget: $('vramBudget').value,
      spark: $('spark').checked,
      audio: $('audio').value,
      width: $('outputWidth').value,
      height: $('outputHeight').value,
      files: state.files
    };
  }

  /** 将当前表单写回会话草稿 */
  function saveDraft() {
    var session = currentSession();
    session.draft = collectDraft();
    saveStore();
  }

  /** 输入框自适应高度 */
  function autoGrow() {
    var el = $('promptInput');
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 132) + 'px';
  }

  /** 切换生成方式，并同步上传入口 */
  function setMode(mode) {
    state.mode = MODELS[mode] ? mode : 'text';
    $$('.mode-btn').forEach(function (button) {
      var active = button.getAttribute('data-mode') === state.mode;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    $('promptInput').placeholder = state.mode === 'text'
      ? '描述镜头里的场景、动作和声音，例如：沿海列车驶过晨雾，镜头低位跟拍…'
      : state.mode === 'image'
        ? '描述画面如何运动，例如：风吹过麦田，镜头缓慢前移…'
        : '描述参考素材如何组合成镜头，例如：让图片里的角色走进雨夜巷口…';
    syncAttachVisibility();
    updateAudioControls();
    syncInferenceControls();
    syncHeader();
  }

  /** 根据模式显示上传按钮与音频设置 */
  function syncAttachVisibility() {
    var imageMode = state.mode === 'image';
    var refMode = state.mode === 'references';
    $$('.attach-btn').forEach(function (button) {
      var slot = button.getAttribute('data-attach');
      if (slot === 'first' || slot === 'last') button.hidden = !imageMode;
      else if (slot === 'image' || slot === 'video' || slot === 'audio') button.hidden = !refMode;
    });
    $('sourceAudioArea').hidden = refMode;
    var hasButtons = imageMode || refMode;
    var hasChips = $('attachChips').childElementCount > 0;
    $('attachRow').hidden = !hasButtons && !hasChips;
    $('attachHint').hidden = !refMode;
    $('attachHint').textContent = refMode ? '参考素材按顺序提交' : '';
  }

  /** 把文件对象格式化为上传条目 */
  function fileChip(label, file, onRemove) {
    var chip = node('span', 'attach-chip');
    chip.append(node('em', '', label), node('span', '', file.name));
    if (file.uploading) {
      chip.append(node('em', '', '上传中'));
    } else {
      var remove = node('button', '', '×');
      remove.type = 'button';
      remove.setAttribute('aria-label', '移除 ' + file.name);
      remove.addEventListener('click', onRemove);
      chip.append(remove);
    }
    return chip;
  }

  /** 渲染已上传素材标签 */
  function renderAttachments() {
    var box = $('attachChips');
    box.replaceChildren();
    if (state.mode === 'image') {
      if (state.files.first) {
        box.append(fileChip('首帧', state.files.first, function () {
          state.files.first = null; renderAttachments(); updateAudioControls(); saveDraft();
        }));
      }
      if (state.files.last) {
        box.append(fileChip('尾帧', state.files.last, function () {
          state.files.last = null; renderAttachments(); updateAudioControls(); saveDraft();
        }));
      }
      if (state.files.first && state.files.last && state.files.first.id !== state.files.last.id) {
        /* 首尾不同时可一键沿用首帧 */
        var copy = node('button', 'attach-btn', '首帧设为尾帧');
        copy.type = 'button';
        copy.addEventListener('click', function () {
          state.files.last = state.files.first;
          renderAttachments(); updateAudioControls(); saveDraft();
        });
        box.append(copy);
      }
    }
    if (state.mode === 'references') {
      state.files.references.forEach(function (file, index) {
        var label = REFERENCE_KINDS[file.kind] ? REFERENCE_KINDS[file.kind].label : '参考素材';
        box.append(fileChip('顺序 ' + (index + 1) + ' · ' + label, file, function () {
          state.files.references.splice(index, 1);
          renderAttachments(); updateAudioControls(); saveDraft();
        }));
      });
    }
    if (state.mode !== 'references' && state.files.sourceAudio) {
      box.append(fileChip('输入音频', state.files.sourceAudio, function () {
        state.files.sourceAudio = null; renderAttachments(); updateAudioControls(); saveDraft();
      }));
    }
    syncAttachVisibility();
  }

  /** “沿用输入音轨”是否可用，并同步提示 */
  function updateAudioControls() {
    var refMode = state.mode === 'references';
    var videos = refMode ? state.files.references.filter(function (file) { return file.kind === 'video'; }).length : 0;
    var audios = refMode ? state.files.references.filter(function (file) { return file.kind === 'audio'; }).length : 0;
    var hasSource = refMode ? (audios > 0 || videos === 1) : Boolean(state.files.sourceAudio);
    var forced = $('audio').querySelector('[value="forced"]');
    forced.disabled = !hasSource;
    if (!hasSource && $('audio').value === 'forced') $('audio').value = 'generate';
    syncUiSelectLabels();
  }

  /** 读取输出尺寸，自定义时校验 32 倍数与像素上限 */
  function readOutputSize() {
    if ($('size').value !== 'custom') {
      var pair = $('size').value.split('x').map(Number);
      return { width: pair[0], height: pair[1] };
    }
    var width = $('outputWidth').valueAsNumber;
    var height = $('outputHeight').valueAsNumber;
    if (![width, height].every(function (side) { return Number.isInteger(side) && side > 0 && side % 32 === 0; })) {
      return { error: '请输入宽度和高度，均需为 32 的正整数倍。' };
    }
    if (width * height > MAX_PIXELS) {
      return { error: '自定义尺寸超出 2,088,960 像素上限。' };
    }
    return { width: width, height: height };
  }

  /** 更新底部状态文案 */
  function setStatus(message, failed) {
    var status = $('formStatus');
    status.textContent = message || '';
    status.classList.toggle('warning', Boolean(failed));
  }

  /** 同步表单控件、模型标签与上传区 */
  function syncComposer() {
    var session = currentSession();
    var draft = session.draft || defaultDraft();
    $('size').value = draft.size;
    previousPresetSize = draft.size === 'custom' ? previousPresetSize : draft.size;
    $('duration').value = draft.frames;
    var inference = draft.inference_options || {};
    var profile = inference.inference || draft.quality;
    var profileOptions = Array.from($('quality').options).map(function (option) { return option.value; });
    $('quality').value = profileOptions.indexOf(profile) >= 0 ? profile : 'default';
    $('quality').dataset.legacyAnyflow = draft.legacy_anyflow ? '1' : '';
    inferenceFields().forEach(function (field) {
      field.value = inference[field.id] == null ? '' : String(inference[field.id]);
    });
    if (draft.quality === 'high' && !inference.inference && !inference.steps && !inference.knots) $('steps').value = '8';
    $('seed').value = draft.seed;
    $('vramBudget').value = draft.vram_budget;
    $('spark').checked = Boolean(draft.spark);
    $('audio').value = draft.audio;
    $('outputWidth').value = draft.width;
    $('outputHeight').value = draft.height;
    $('advancedPanel').hidden = $('advancedPanel').dataset.userOpen !== '1';
    $('advancedToggle').classList.toggle('is-open', !$('advancedPanel').hidden);
    $('advancedToggle').setAttribute('aria-expanded', String(!$('advancedPanel').hidden));
    $('outputWidth').closest('.adv-field').hidden = draft.size !== 'custom';
    $('outputHeight').closest('.adv-field').hidden = draft.size !== 'custom';
    setMode(draft.mode);
    renderAttachments();
    syncHeader();
    syncUiSelectLabels();
    saveDraft();
  }

  /** 顶栏与会话标题 */
  function syncHeader() {
    var session = currentSession();
    var title = session.title || '未命名创作';
    $('topSessionName').textContent = title;
    $('chatTitleText').textContent = title;
    var model = MODELS[state.mode] || MODELS.text;
    $('chatModelPill').innerHTML = '<i class="bi bi-stars"></i>' + model.short;
    document.title = title + ' · MiniMax H3 Studio';
  }

  /** 数量统计：左栏、顶栏与本次产物 */
  function updateCounts() {
    var outputs = store.sessions.reduce(function (total, session) {
      return total + session.messages.filter(function (message) { return message.jobId && message.state === 'completed'; }).length;
    }, 0);
    $('libraryCount').textContent = outputs;
    $('railAssetCount').textContent = outputs;
  }

  /* ============================================================
     会话切换与新建
     ============================================================ */
  /** 加载指定会话到界面 */
  function applySession(session) {
    state.files = normalizeDraft(session.draft).files;
    chatSignature = '';
    // 先写入草稿再同步控件，避免 syncComposer 读回旧会话的输入
    $('promptInput').value = (session.draft && session.draft.prompt) || '';
    $('advancedPanel').dataset.userOpen = '0';
    syncComposer();
    autoGrow();
    renderChat(true);
    renderStage();
    renderFilmstrip();
    updateCounts();
    scrollChat(true);
  }

  /** 选择会话 */
  function selectSession(id) {
    if (id === store.activeId) return;
    saveDraft();
    store.activeId = id;
    saveStore();
    var session = currentSession();
    applySession(session);
    renderSessions();
    closeRail();
  }

  /** 新建创作 */
  function newSession() {
    saveDraft();
    var session = createSession();
    store.sessions.push(session);
    store.activeId = session.id;
    saveStore();
    applySession(session);
    renderSessions();
    $('promptInput').focus();
    closeRail();
    if (window.innerWidth < 992) setView('chat');
  }

  /** 重命名会话 */
  function renameSession(id, title) {
    var session = store.sessions.find(function (item) { return item.id === id; });
    if (!session || !title.trim()) return;
    session.title = title.trim().slice(0, 40);
    touchSession(session);
    saveStore();
    renderSessions();
    syncHeader();
  }

  /** 删除会话，删除最后一个时自动补一个新会话 */
  function deleteSession(id) {
    var session = store.sessions.find(function (item) { return item.id === id; });
    if (!session) return;
    confirmAction('删除创作', '将删除「' + session.title + '」的对话与本地记录，已生成的成片仍保留在作品库。', function () {
      store.sessions = store.sessions.filter(function (item) { return item.id !== id; });
      if (!store.sessions.length) store.sessions.push(createSession());
      if (!store.sessions.some(function (item) { return item.id === store.activeId; })) {
        store.activeId = store.sessions[0].id;
      }
      saveStore();
      applySession(currentSession());
      renderSessions();
      updateCounts();
      toast('创作已删除');
    });
  }

  /* ============================================================
     上传
     ============================================================ */
  /** 上传单个素材，返回 {id,name} */
  async function uploadOne(file) {
    if (file.size > MAX_UPLOAD) throw new Error(file.name + ' 超过 20 MiB。');
    var form = new FormData();
    form.append('file', file);
    var response = await api('/api/upload', { method: 'POST', body: form });
    return { id: response.file_id, name: response.filename };
  }

  /** 处理文件选择：按模式与数量限制上传 */
  async function handleUpload(input, slot) {
    var selected = Array.from(input.files || []);
    input.value = '';
    if (!selected.length || state.uploading) return;
    var kind = null;
    if (slot === 'image' || slot === 'video' || slot === 'audio') {
      kind = slot;
      var limitInfo = REFERENCE_KINDS[kind];
      var existing = state.files.references.filter(function (file) { return file.kind === kind; }).length;
      if (selected.length + existing > limitInfo.limit) {
        toast('最多上传 ' + limitInfo.limit + ' ' + limitInfo.unit + limitInfo.label + '。', 'warn');
        return;
      }
    }
    state.uploading = true;
    setStatus('正在上传素材…');
    var controls = $$('input[type="file"]');
    controls.forEach(function (control) { control.disabled = true; });
    try {
      for (var i = 0; i < selected.length; i++) {
        var file = selected[i];
        var saved = await uploadOne(file);
        if (kind) {
          saved.kind = kind;
          state.files.references.push(saved);
        } else {
          state.files[slot] = saved;
        }
        renderAttachments();
        updateAudioControls();
        saveDraft();
      }
      setStatus('素材已上传');
    } catch (error) {
      toast('上传失败：' + error.message, 'error');
      setStatus('上传失败', true);
    } finally {
      state.uploading = false;
      controls.forEach(function (control) { control.disabled = false; });
    }
  }

  /* ============================================================
     提交生成
     ============================================================ */
  /** 读取待提交参数并校验 */
  function buildPayload() {
    var prompt = $('promptInput').value.trim();
    if (!prompt) return { error: '先描述一个镜头，再开始生成。' };
    if (state.mode === 'image' && !state.files.first && !state.files.last) {
      return { error: '请上传首帧或尾帧图片。' };
    }
    if (state.mode === 'references' && !state.files.references.some(function (file) { return file.kind !== 'audio'; })) {
      return { error: '请上传参考图片或引导视频。' };
    }
    var size = readOutputSize();
    if (size.error) return { error: size.error };

    var first = state.mode === 'image' ? state.files.first : null;
    var last = state.mode === 'image' ? state.files.last : null;
    var sourceAudio = state.mode === 'references' ? null : state.files.sourceAudio;
    var refs = state.mode === 'references' ? state.files.references : [];
    var assets = [first, last, sourceAudio].concat(refs).filter(Boolean);
    var inferenceOptions = collectInferenceOptions();
    var profile = $('quality').value;
    var legacyAnyFlow = profile === 'anyflow' && $('quality').dataset.legacyAnyflow === '1'
      && Object.keys(inferenceOptions).length === 0;
    if (profile === 'base') delete inferenceOptions.lora_strength;
    if (profile !== 'default' && !legacyAnyFlow) inferenceOptions.inference = profile;
    return {
      prompt: prompt,
      width: size.width,
      height: size.height,
      frames: Number($('duration').value),
      seed: $('seed').value === '' ? -1 : Number($('seed').value),
      inferenceOptions: inferenceOptions,
      quality: legacyAnyFlow ? 'anyflow' : undefined,
      vram_budget: $('vramBudget').value,
      spark: $('spark').checked,
      audio: $('audio').value,
      firstFrame: first,
      lastFrame: last,
      sourceAudio: sourceAudio,
      references: refs,
      assetNames: Object.fromEntries(assets.map(function (file) { return [file.id, file.name]; }))
    };
  }

  /** 提交生成任务，加入对话并开始轮询 */
  async function submitPrompt() {
    if (state.submitting) return;
    if (state.uploading) {
      setStatus('请等素材上传完成。', true);
      return;
    }
    var payload = buildPayload();
    if (payload.error) {
      setStatus(payload.error, true);
      $('composerForm').classList.remove('is-shaking');
      void $('composerForm').offsetWidth;
      $('composerForm').classList.add('is-shaking');
      $('promptInput').focus();
      return;
    }

    var session = currentSession();
    /* 生成前先查依赖：缺什么当场说清楚，不让用户排队十几分钟后才发现白等 */
    var blocked = envBlockReason(state.mode, payload);
    if (blocked) {
      session.messages.push({
        id: uid('message'), role: 'assistant', ts: Date.now(), state: 'failed', error: blocked
      });
      touchSession(session);
      saveStore();
      renderChat(true);
      renderSessions();
      scrollChat(true);
      toast('缺少运行依赖，任务未提交', 'error');
      return;
    }
    var requestBody = {
      mode: state.mode, prompt: payload.prompt, width: payload.width, height: payload.height,
      frames: payload.frames, seed: payload.seed, spark: payload.spark,
      vram_budget: payload.vram_budget, audio: payload.audio, quality: payload.quality,
      ...payload.inferenceOptions,
      first_frame: payload.firstFrame && payload.firstFrame.id,
      last_frame: payload.lastFrame && payload.lastFrame.id,
      source_audio: payload.sourceAudio && payload.sourceAudio.id,
      references: payload.references.map(function (file) { return file.id; }),
      asset_names: payload.assetNames
    };
    var signature = JSON.stringify(requestBody);
    var pending = readSubmission();
    var taskId = pending && pending.signature === signature ? pending.id : jobId();
    writeSubmission({ id: taskId, signature: signature });

    /* 第一次创作时用提示词命名，保持会话列表可读 */
    var firstUser = session.messages.filter(function (message) { return message.role === 'user'; }).length === 0;
    if (firstUser || session.title === '未命名创作') session.title = shortPrompt(payload.prompt, 18);

    var userMessage = { id: uid('message'), role: 'user', text: payload.prompt, ts: Date.now() };
    var assistantMessage = {
      id: uid('message'), role: 'assistant', ts: Date.now(), jobId: taskId,
      state: 'submitting', error: '',
      meta: {
        mode: state.mode, prompt: payload.prompt, seed: payload.seed,
        width: payload.width, height: payload.height, frames: payload.frames, size: payload.width + 'x' + payload.height
      }
    };
    session.messages.push(userMessage, assistantMessage);
    session.selectedJobId = taskId;
    touchSession(session);
    session.draft = Object.assign(collectDraft(), { prompt: '' });
    saveStore();

    $('promptInput').value = '';
    autoGrow();
    setStatus('');
    state.submitting = true;
    $('generateBtn').disabled = true;
    $('generateBtn').classList.add('is-busy');
    renderChat(true);
    renderSessions();
    renderStage();
    scrollChat(true);

    try {
      await api('/api/render', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ job_id: taskId }, requestBody)),
        signal: AbortSignal.timeout(10000)
      });
      writeSubmission(null);
      assistantMessage.state = 'queued';
      saveStore();
      renderChat(true);
      pollActive();
      toast('任务已提交，生成期间可以继续创作。');
    } catch (error) {
      if (error.status >= 400 && error.status < 500) writeSubmission(null);
      assistantMessage.state = 'failed';
      assistantMessage.error = error.status
        ? error.message
        : '未收到提交结果。用相同参数再次提交会沿用任务编号。';
      saveStore();
      setStatus('提交失败：' + assistantMessage.error, true);
      renderChat(true);
    } finally {
      state.submitting = false;
      $('generateBtn').disabled = false;
      $('generateBtn').classList.remove('is-busy');
      renderStage();
    }
  }

  /** 读取未完成提交的幂等记录 */
  function readSubmission() {
    try { return JSON.parse(sessionStorage.getItem(SUBMISSION_KEY) || 'null'); } catch (error) { return null; }
  }

  /** 记录或清除未完成提交 */
  function writeSubmission(value) {
    try {
      if (value == null) sessionStorage.removeItem(SUBMISSION_KEY);
      else sessionStorage.setItem(SUBMISSION_KEY, JSON.stringify(value));
    } catch (error) { /* 隐私模式下忽略 */ }
  }

  /* ============================================================
     任务轮询
     ============================================================ */
  /** 更新顶栏任务角标 */
  function setTaskCount(count) {
    $('taskCount').textContent = count || 0;
  }

  /** 单个任务收尾：读取详情并落到消息上 */
  async function resolveJob(message, session) {
    if (resolving[message.jobId]) return false;
    resolving[message.jobId] = true;
    try {
      var job = await api('/api/jobs/' + message.jobId, { signal: AbortSignal.timeout(5000) });
      jobCache[message.jobId] = job;
      message.job = job;
      message.state = job.state || 'completed';
      if (message.state === 'failed') message.error = job.error || '生成失败。';
      if (message.state === 'completed' && store.settings.autoSelect && currentSession().id === session.id) {
        session.selectedJobId = message.jobId;
      }
      return true;
    } catch (error) {
      message.state = 'failed';
      message.error = '任务记录已失效，或页面服务已重启。';
      return true;
    } finally {
      delete resolving[message.jobId];
    }
  }

  /** 轮询进行中的任务，收尾已完成或失败的对话消息 */
  async function pollActive() {
    if (pollBusy || document.hidden) return;
    pollBusy = true;
    try {
      var data = await api('/api/jobs?scope=active', { signal: AbortSignal.timeout(4000) });
      setTaskCount(data.pending_jobs);
      var liveJobs = {};
      data.jobs.forEach(function (job) { liveJobs[job.job_id] = job; });
      var changed = false;
      for (var s = 0; s < store.sessions.length; s++) {
        var session = store.sessions[s];
        for (var m = 0; m < session.messages.length; m++) {
          var message = session.messages[m];
          if (!message.jobId || message.state === 'submitting' || !LIVE_STATES[message.state]) continue;
          var live = liveJobs[message.jobId];
          if (live) {
            jobCache[live.job_id] = live;
            message.job = live;
            if (live.state !== message.state) {
              message.state = live.state;
              changed = true;
            }
          } else {
            var settled = await resolveJob(message, session);
            if (settled) changed = true;
          }
        }
      }

      if (data.latest_work_id && data.latest_work_id !== latestWorkId) {
        latestWorkId = data.latest_work_id;
        if ($('libraryPanel').classList.contains('show')) loadLibrary();
      }
      if (changed) {
        saveStore();
        renderChat(true);
        renderSessions();
        updateCounts();
        renderStage();
        renderFilmstrip();
      }
      if ($('tasksPanel').classList.contains('show')) {
        if (tasksScope === 'active' && taskPages.cursors.length === 1) {
          renderTasks({ jobs: data.jobs, next: null });
        } else {
          loadTasks();
        }
      }
    } catch (error) {
      /* 轮询失败保持静默，健康检查会单独提示 */
    } finally {
      pollBusy = false;
    }
  }

  /* ============================================================
     画布
     ============================================================ */
  /** 无成片时的默认空状态文案 */
  var EMPTY_TITLE = '尚未生成画面';
  var EMPTY_COPY = '在中间描述一个镜头，或点击一个灵感起点。\n成片会实时出现在这里。';

  /** 设置画布空状态文案 */
  function showStageEmpty(title, copy) {
    $('stageEmpty').hidden = false;
    $('stageRendering').hidden = true;
    $('canvasShell').hidden = true;
    $('stageMeta').classList.add('is-empty');
    $('stageEmpty').querySelector('.stage-empty-title').textContent = title || EMPTY_TITLE;
    $('stageEmpty').querySelector('.stage-empty-copy').textContent = copy || EMPTY_COPY;
    $('stageRatio').textContent = '—';
    $('metaPromptText').textContent = '生成后，这里会显示画面对应的提示词。';
    $('metaMode').textContent = '—';
    $('metaSize').textContent = '—';
    $('metaDuration').textContent = '—';
    $('metaSeed').textContent = '—';
    $('stageDownload').hidden = true;
    $('stageReuse').disabled = true;
  }

  /** 渲染右侧画布 */
  function renderStage() {
    var message = stageMessage();
    if (!message) {
      showStageEmpty();
      return;
    }
    var meta = message.meta || {};
    var job = jobOf(message);

    if (message.state === 'submitting' || LIVE_STATES[message.state]) {
      $('stageEmpty').hidden = true;
      $('canvasShell').hidden = true;
      $('stageRendering').hidden = false;
      $('stageMeta').classList.add('is-empty');
      var stateName = message.state === 'submitting' ? '准备提交' : (STATUS_NAME[message.state] || '正在渲染');
      $('stageStateTitle').textContent = stateName;
      $('stageStateCopy').textContent = message.state === 'loading'
        ? '正在按显存预算加载模型，首次生成会稍慢。'
        : message.state === 'queued'
          ? '任务已排队，前面的任务完成后自动开始。'
          : '生成完成后成片会自动出现在这里。';
      $('stageRatio').textContent = meta.width && meta.height ? meta.width + '×' + meta.height : '—';
      $('metaPromptText').textContent = meta.prompt || '—';
      $('metaMode').textContent = MODE_NAME[meta.mode] || '—';
      $('metaSize').textContent = meta.width && meta.height ? meta.width + '×' + meta.height : '—';
      $('metaDuration').textContent = Number.isFinite(meta.frames) ? secondsText(meta.frames / 24) : '—';
      $('metaSeed').textContent = meta.seed === -1 ? '随机' : String(meta.seed == null ? '—' : meta.seed);
      $('stageDownload').hidden = true;
      $('stageReuse').disabled = true;
      return;
    }

    if (message.state === 'failed' || message.state === 'cancelled') {
      showStageEmpty('生成未完成', message.error || STATUS_NAME[message.state] || '可以复用参数后重试。');
      if (meta.prompt) $('metaPromptText').textContent = meta.prompt;
      return;
    }

    if (!job || job.available === false) {
      showStageEmpty('成片文件已失效', '临时目录中的文件可能已被清理，可以复用参数重新生成。');
      if (meta.prompt) $('metaPromptText').textContent = meta.prompt;
      $('stageReuse').disabled = false;
      return;
    }

    $('stageEmpty').hidden = true;
    $('stageRendering').hidden = true;
    $('canvasShell').hidden = false;
    $('stageMeta').classList.remove('is-empty');

    var width = job.result ? job.result.width : meta.width;
    var height = job.result ? job.result.height : meta.height;
    var seconds = Number.isFinite(job.target_seconds) ? job.target_seconds : meta.frames / 24;
    var video = $('stageVideo');
    var source = mediaUrl(job);
    if (video.getAttribute('src') !== source) {
      video.poster = mediaUrl(job, '?variant=thumbnail');
      video.src = source;
    }
    $('stageRatio').textContent = width && height ? width + '×' + height : '—';
    $('stageAssetType').textContent = MODE_NAME[meta.mode] || 'VIDEO';
    $('stageTimecode').textContent = clockText(seconds);
    $('metaPromptText').textContent = meta.prompt || (job.result && job.result.prompt) || '—';
    $('metaMode').textContent = MODE_NAME[meta.mode] || '视频';
    $('metaSize').textContent = width && height ? width + '×' + height : '—';
    $('metaDuration').textContent = secondsText(seconds);
    $('metaSeed').textContent = meta.seed === -1 ? '随机' : String(meta.seed == null ? '—' : meta.seed);
    var download = $('stageDownload');
    download.href = mediaUrl(job, '?download=1');
    download.hidden = false;
    $('stageReuse').disabled = false;
    paintFavorite();
    fitStage(width, height);
  }

  /** 根据画布可用空间和成片比例计算播放器尺寸 */
  function fitStage(width, height) {
    var shell = $('canvasShell');
    if (shell.hidden) return;
    var body = $('stageBody');
    var style = window.getComputedStyle(body);
    var padX = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
    var padY = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    var availableWidth = Math.max(120, body.clientWidth - padX);
    var availableHeight = Math.max(100, body.clientHeight - padY);
    var ratio = width && height ? width / height : 16 / 9;
    var w = availableWidth;
    var h = w / ratio;
    if (h > availableHeight) {
      h = availableHeight;
      w = h * ratio;
    }
    shell.style.width = Math.round(w) + 'px';
    shell.style.height = Math.round(h) + 'px';
  }

  /** 同步画布收藏状态 */
  function paintFavorite() {
    var message = stageMessage();
    if (!message) return;
    var favorite = Boolean(store.settings.favorites[message.jobId]);
    var button = $('stageFavBtn');
    button.classList.toggle('is-fav', favorite);
    button.innerHTML = '<i class="bi bi-heart' + (favorite ? '-fill' : '') + '"></i>';
  }

  /** 渲染本次产物胶片条 */
  function renderFilmstrip() {
    var session = currentSession();
    var outputs = session.messages.filter(function (message) {
      return message.jobId && message.state === 'completed';
    });
    $('filmCount').textContent = outputs.length;
    if (!outputs.length) {
      $('filmstrip').innerHTML = '<div class="filmstrip-empty"><i class="bi bi-stars"></i>完成第一次生成后，产物会排在这里</div>';
      return;
    }
    $('filmstrip').innerHTML = outputs.map(function (message) {
      var job = jobOf(message);
      var selected = session.selectedJobId === message.jobId ? ' is-selected' : '';
      var thumb = job && job.available !== false
        ? '<img src="' + escapeHtml(mediaUrl(job, '?variant=thumbnail')) + '" alt="" loading="lazy">'
        : '<span class="film-missing">失效</span>';
      return '<button class="film-thumb' + selected + '" type="button" data-select-job="' + escapeHtml(message.jobId) + '" title="' + escapeHtml(shortPrompt((message.meta && message.meta.prompt) || '', 30)) + '">' +
        thumb + '<span class="film-type"><i class="bi bi-play-fill"></i></span></button>';
    }).join('');
  }

  /** 选择画布上的成片 */
  function selectJob(id) {
    var message = null;
    var session = null;
    for (var s = 0; s < store.sessions.length; s++) {
      var found = store.sessions[s].messages.find(function (item) { return item.jobId === id; });
      if (found) { message = found; session = store.sessions[s]; break; }
    }
    if (!message) {
      /* 作品库里的外部任务：读取详情后直接预览 */
      previewJob(id);
      return;
    }
    if (store.activeId !== session.id) {
      saveDraft();
      store.activeId = session.id;
      applySession(session);
      renderSessions();
    }
    session.selectedJobId = id;
    touchSession(session);
    saveStore();
    renderChat(true);
    renderStage();
    renderFilmstrip();
    closeRail();
    if (window.innerWidth < 992) setView('stage');
  }

  /* ============================================================
     作品库
     ============================================================ */
  /** 打开作品库并加载第一页 */
  function openLibrary() {
    bootstrap.Offcanvas.getOrCreateInstance($('libraryPanel')).show();
  }

  /** 读取作品列表（支持搜索、模式、排序与分页） */
  async function loadLibrary() {
    var token = ++libraryPages.request;
    $('libraryGrid').replaceChildren(node('p', 'empty', '正在读取作品…'));
    var params = new URLSearchParams({ scope: 'works', order: $('libraryOrder').value });
    if ($('libraryMode').value) params.set('mode', $('libraryMode').value);
    if (libraryQuery) params.set('q', libraryQuery);
    var cursor = libraryPages.cursors[libraryPages.cursors.length - 1];
    if (cursor) params.set('after', cursor);
    try {
      var data = await api('/api/jobs?' + params.toString(), { signal: AbortSignal.timeout(5000) });
      if (token !== libraryPages.request) return;
      libraryPages.next = data.next;
      libraryItems = data.jobs;
      renderLibrary();
    } catch (error) {
      if (token !== libraryPages.request) return;
      libraryItems = [];
      $('libraryGrid').replaceChildren(node('p', 'empty', '无法读取作品：' + error.message));
      $('libraryEmpty').hidden = true;
      updateLibraryFoot();
    }
  }

  /** 渲染作品卡片网格 */
  function renderLibrary() {
    var filter = $('libraryPanel').querySelector('.library-tab.is-active').getAttribute('data-filter');
    var items = libraryItems;
    if (filter === 'favorite') {
      items = items.filter(function (job) { return store.settings.favorites[job.job_id]; });
    }
    var grid = $('libraryGrid');
    grid.replaceChildren();
    items.forEach(function (job) {
      var card = node('article', 'library-card');
      card.dataset.job = job.job_id;
      var favorite = Boolean(store.settings.favorites[job.job_id]);
      var width = job.result ? job.result.width : 0;
      var height = job.result ? job.result.height : 0;
      var ratio = width && height ? width + ' / ' + height : '16 / 9';
      var available = job.available !== false && job.state === 'completed';
      card.innerHTML = '' +
        '<div class="library-figure" data-lib-action="detail" data-id="' + escapeHtml(job.job_id) + '" style="aspect-ratio:' + ratio + '" role="button" tabindex="0" aria-label="查看作品">' +
          (available
            ? '<img src="' + escapeHtml(mediaUrl(job, '?variant=thumbnail')) + '" alt="" loading="lazy">' +
              '<span class="play-mark"><i class="bi bi-play-fill"></i></span>'
            : '<span class="library-missing">文件已失效</span>') +
          '<span class="library-type">' + escapeHtml(MODE_NAME[job.mode] || '视频') + ' · ' + escapeHtml(secondsText(job.target_seconds)) + '</span>' +
          (available ? '<input class="library-check" type="checkbox" data-lib-check="' + escapeHtml(job.job_id) + '" aria-label="选择作品"' + (selection.has(job.job_id) ? ' checked' : '') + '>' : '') +
        '</div>' +
        '<div class="library-info">' +
          '<span class="library-prompt" title="' + escapeHtml(job.title) + '">' + escapeHtml(shortPrompt(job.title, 16)) + '</span>' +
          '<button type="button" data-lib-action="favorite" data-id="' + escapeHtml(job.job_id) + '" title="收藏" class="' + (favorite ? 'is-fav' : '') + '">' +
            '<i class="bi bi-heart' + (favorite ? '-fill' : '') + '"></i></button>' +
          (available ? '<a href="' + escapeHtml(mediaUrl(job, '?download=1')) + '" download title="下载"><i class="bi bi-download"></i></a>' : '') +
          '<button type="button" data-lib-action="reuse" data-id="' + escapeHtml(job.job_id) + '" title="复用参数"><i class="bi bi-arrow-repeat"></i></button>' +
        '</div>';
      if (selection.has(job.job_id)) card.classList.add('is-checked');
      grid.append(card);
    });
    $('libraryEmpty').hidden = items.length > 0;
    if (!items.length) {
      var message = filter === 'favorite' ? '还没有收藏的作品。在卡片上点爱心即可收藏。' : '这里还没有作品。在对话里生成第一段成片吧。';
      $('libraryEmpty').querySelector('p').textContent = message;
    }
    updateLibraryFoot();
  }

  /** 同步作品库底部计数与分页按钮 */
  function updateLibraryFoot() {
    $('libraryFootCount').textContent = '本页 ' + libraryItems.length + ' 件' + (libraryPages.next ? ' · 还有更多' : '');
    $('libraryPrev').hidden = libraryPages.cursors.length <= 1;
    $('libraryNext').hidden = !libraryPages.next;
    var count = selection.size;
    $('libraryBatch').disabled = !count;
    $('libraryBatch').textContent = count ? '下载所选（' + count + '）' : '批量下载';
    $('libraryClear').hidden = !count;
  }

  /** 切换作品库页码 */
  function pageLibrary(direction) {
    if (direction < 0 && libraryPages.cursors.length > 1) libraryPages.cursors.pop();
    if (direction > 0 && libraryPages.next) libraryPages.cursors.push(libraryPages.next);
    loadLibrary();
  }

  /** 收藏开关（保存在本机） */
  function toggleFavorite(id) {
    if (store.settings.favorites[id]) delete store.settings.favorites[id];
    else store.settings.favorites[id] = true;
    saveStore();
    renderLibrary();
    renderChat(true);
    renderStage();
  }

  /* ============================================================
     作品详情与复用
     ============================================================ */
  /** 打开作品详情弹窗 */
  async function openWorkDetail(id) {
    closeLibrary();
    var modal = bootstrap.Modal.getOrCreateInstance($('detailModal'));
    $('detailTitle').textContent = '作品详情';
    $('detailBody').replaceChildren(node('p', 'empty', '正在读取作品…'));
    modal.show();
    try {
      var job = await api('/api/jobs/' + id, { signal: AbortSignal.timeout(5000) });
      jobCache[id] = job;
      renderWorkDetail(job);
    } catch (error) {
      $('detailBody').replaceChildren(node('p', 'empty', '无法读取作品：' + error.message));
    }
  }

  /** 填充作品详情内容 */
  function renderWorkDetail(job) {
    var recipe = job.recipe || {};
    $('detailTitle').textContent = shortPrompt(job.title, 24);
    var grid = $('detailBody');
    grid.replaceChildren();
    var screen = node('div', 'detail-screen');
    if (job.available !== false) {
      var video = node('video');
      video.controls = true;
      video.playsInline = true;
      video.preload = 'metadata';
      video.poster = mediaUrl(job, '?variant=thumbnail');
      video.src = mediaUrl(job);
      screen.append(video);
    } else {
      screen.append(node('p', 'empty', '原视频已从临时目录清理。'));
    }

    var panel = node('section', 'detail-info');
    var actions = node('div', 'detail-actions');
    if (job.available !== false) {
      var download = node('a', 'primary');
      download.href = mediaUrl(job, '?download=1');
      download.download = '';
      download.innerHTML = '<i class="bi bi-download"></i>下载 MP4';
      actions.append(download);
    }
    var reuse = node('button', 'btn-quiet', '复用参数和素材');
    reuse.type = 'button';
    reuse.addEventListener('click', function () {
      applyRecipe(recipe);
      bootstrap.Modal.getOrCreateInstance($('detailModal')).hide();
    });
    actions.append(reuse);

    var details = node('dl', 'recipe');
    var completed = job.completed_at ? new Date(job.completed_at * 1000).toLocaleString('zh-CN') : '—';
    var audioName = { generate: '生成声音', forced: '沿用输入音轨', none: '静音' }[recipe.audio] || '—';
    var inference = recipe.inference_options || {};
    var profile = inference.inference || recipe.quality || 'default';
    var steps = job.result && job.result.steps || inference.steps ||
      { anyflow: 4, base: 32, high: 8, wushu: 25, combat: 14, combat_fast: 12, realism: 25, camera: 25 }[profile] || 6;
    var profileEntryMeta = profileEntry(profile);
    var stages = profileEntryMeta && profileEntryMeta.sampling && profileEntryMeta.sampling.stages;
    var stepsText = stages
      ? stages.map(function (stage) { return stage.steps; }).join('+') + ' 步'
      : steps + ' 步';
    var checkpoint = inference.checkpoint;
    if (!checkpoint || checkpoint === 'auto') {
      checkpoint = recipe.mode === 'references' || (recipe.mode === 'image' && !inference.inference && profile === 'anyflow') ? 'ref2va' : 'fl2va';
    }
    [
      ['来源', job.origin || 'Studio'],
      ['规格', [MODE_NAME[job.mode], job.size ? job.size.replace('x', '×') : '', secondsText(job.target_seconds)].filter(Boolean).join(' · ')],
      ['完成时间', completed],
      ['推理设置', [checkpoint.toUpperCase(), INFERENCE_NAMES[profile] || INFERENCE_NAMES.pika, stepsText, 'VAE 解码 ' + (inference.vae_video_dec || 'int8').toUpperCase()].join(' · ')],
      ['运行设置', String(recipe.vram_budget || 'auto').toUpperCase() + ' · Spark ' + (recipe.spark ? '开' : '关')],
      ['随机种子', recipe.seed === -1 ? '随机（-1）' : String(recipe.seed)],
      ['输出声音', audioName]
    ].forEach(function (pair) {
      details.append(node('dt', 'meta', pair[0]), node('dd', '', pair[1]));
    });

    panel.append(actions, details, node('h2', '', '提示词'), node('p', 'detail-prompt', recipe.prompt || job.title));
    var assets = recipeAssets(recipe);
    if (assets) {
      panel.append(node('h2', '', '生成素材'), assets);
    }
    panel.append(node('p', 'storage-note', '作品使用临时存储，清理后仅保留记录。'));
    grid.append(screen, panel);
  }

  /** 生成素材清单 */
  function recipeAssets(recipe) {
    var raw = recipe.assets || {};
    var groups = [
      [raw.source_video, '源视频'], [raw.first_frame, '首帧'], [raw.last_frame, '尾帧'], [raw.source_audio, '输入音频']
    ];
    (raw.references || []).forEach(function (file) {
      groups.push([file, '顺序 ' + (file.order == null ? '?' : file.order) + ' · ' + (REFERENCE_KINDS[file.kind] ? REFERENCE_KINDS[file.kind].label : '参考素材')]);
    });
    var items = groups.filter(function (group) { return Boolean(group[0]); });
    if (!items.length) return null;
    var list = node('ul', 'asset-list');
    items.forEach(function (group) {
      var row = node('li');
      row.append(node('span', 'meta', group[1]), node('span', 'asset-name', group[0].name));
      if (!group[0].available) row.append(node('span', 'warning', '已失效'));
      list.append(row);
    });
    return list;
  }

  /** 读取任务详情并复用参数 */
  async function reuseJob(id) {
    if (state.uploading || state.submitting) {
      toast('请等当前上传或提交结束后再复用。', 'warn');
      return;
    }
    try {
      var job = jobCache[id] && jobCache[id].recipe ? jobCache[id] : await api('/api/jobs/' + id, { signal: AbortSignal.timeout(5000) });
      jobCache[id] = job;
      applyRecipe(job.recipe || {});
    } catch (error) {
      toast('无法复用：' + error.message, 'error');
    }
  }

  /** 把作品参数与素材写回输入区 */
  function applyRecipe(recipe) {
    var assets = recipe.assets || {};
    var missing = [];
    function usable(file) {
      if (!file) return null;
      if (file.available) return { id: file.id, name: file.name, kind: file.kind };
      missing.push(file.name);
      return null;
    }
    var draft = defaultDraft();
    draft.mode = recipe.mode || 'text';
    draft.prompt = recipe.prompt || '';
    var preset = recipe.width && recipe.height ? recipe.width + 'x' + recipe.height : '864x480';
    var hasPreset = Array.from($('size').options).some(function (option) { return option.value === preset; });
    draft.size = hasPreset ? preset : 'custom';
    draft.width = hasPreset ? '' : String(recipe.width || '');
    draft.height = hasPreset ? '' : String(recipe.height || '');
    draft.frames = String(recipe.frames || '73');
    draft.seed = String(recipe.seed == null ? -1 : recipe.seed);
    draft.quality = recipe.quality === 'high' || recipe.quality === 'anyflow' || COMMUNITY_PROFILES[recipe.quality]
      ? recipe.quality : 'default';
    draft.inference_options = recipe.inference_options || {};
    draft.legacy_anyflow = draft.quality === 'anyflow' && !draft.inference_options.inference;
    draft.vram_budget = recipe.vram_budget || 'auto';
    draft.spark = recipe.spark !== false;
    draft.audio = recipe.audio || 'generate';
    draft.files = {
      first: draft.mode === 'image' ? usable(assets.first_frame) : null,
      last: draft.mode === 'image' ? usable(assets.last_frame) : null,
      sourceAudio: draft.mode === 'references' ? null : usable(assets.source_audio),
      references: draft.mode === 'references'
        ? (assets.references || []).map(usable).filter(Boolean)
        : []
    };
    if (draft.audio === 'forced' && !(draft.files.references.filter(function (file) { return file.kind === 'audio'; }).length || draft.files.sourceAudio)) {
      draft.audio = 'generate';
    }

    var session = currentSession();
    session.draft = draft;
    saveStore();
    state.files = normalizeDraft(draft).files;
    $('promptInput').value = draft.prompt;
    syncComposer();
    autoGrow();
    renderChat(true);
    renderStage();
    $('advancedPanel').dataset.userOpen = '1';
    $('advancedPanel').hidden = false;
    $('advancedToggle').classList.add('is-open');
    $('advancedToggle').setAttribute('aria-expanded', 'true');
    saveDraft();
    setView('chat');
    $('promptInput').focus();
    toast(missing.length
      ? '已复用可用的参数和素材，请补传：' + missing.join('、')
      : '已载入提示词、参数和素材，可直接生成。', missing.length ? 'warn' : null);
    closeLibrary();
  }

  /** 复用参数并立即再生成一版 */
  async function cloneJob(id) {
    if (state.uploading || state.submitting) {
      toast('请等当前上传或提交结束后再试。', 'warn');
      return;
    }
    await reuseJob(id);
    if (!$('promptInput').value.trim()) return;
    submitPrompt();
  }

  /* ============================================================
     预览
     ============================================================ */
  /** 按任务编号查找已缓存的快照 */
  function findJob(id) {
    if (jobCache[id]) return jobCache[id];
    for (var s = 0; s < store.sessions.length; s++) {
      var message = store.sessions[s].messages.find(function (item) { return item.jobId === id && item.job; });
      if (message) return message.job;
    }
    return null;
  }

  /** 打开成片放大预览 */
  async function previewJob(id, title) {
    var job = findJob(id);
    if (!job) {
      try {
        job = await api('/api/jobs/' + id, { signal: AbortSignal.timeout(5000) });
        jobCache[id] = job;
      } catch (error) {
        toast('无法读取成片：' + error.message, 'error');
        return;
      }
    }
    if (job.available === false) {
      toast('该成片文件已失效。', 'warn');
      return;
    }
    $('previewTitle').textContent = title || shortPrompt(job.title || '成片预览', 30);
    var video = $('previewVideo');
    video.src = mediaUrl(job);
    video.poster = mediaUrl(job, '?variant=thumbnail');
    $('previewDownload').href = mediaUrl(job, '?download=1');
    bootstrap.Modal.getOrCreateInstance($('previewModal')).show();
  }

  /** 预览当前画布成片 */
  function previewStage() {
    var message = stageMessage();
    if (!message) return;
    previewJob(message.jobId, (message.meta && shortPrompt(message.meta.prompt, 30)) || '成片预览');
  }

  /* ============================================================
     任务队列
     ============================================================ */
  /** 任务描述文本 */
  function jobDescription(job) {
    return [
      MODE_NAME[job.mode] || '视频',
      job.size ? job.size.replace('x', '×') : '',
      secondsText(job.target_seconds)
    ].filter(Boolean).join(' · ');
  }

  /** 读取任务列表 */
  async function loadTasks() {
    var token = ++taskPages.request;
    var params = new URLSearchParams({ scope: tasksScope });
    var cursor = taskPages.cursors[taskPages.cursors.length - 1];
    if (cursor) params.set('after', cursor);
    try {
      var data = await api('/api/jobs?' + params.toString(), { signal: AbortSignal.timeout(4000) });
      if (token !== taskPages.request || !$('tasksPanel').classList.contains('show')) return;
      taskPages.next = data.next;
      renderTasks(data);
    } catch (error) {
      if (token !== taskPages.request) return;
      $('taskRows').replaceChildren(node('p', 'empty', '无法读取任务：' + error.message));
    }
  }

  /** 渲染任务行 */
  function renderTasks(data) {
    taskPages.next = data.next;
    $('taskPrev').hidden = taskPages.cursors.length <= 1;
    $('taskNext').hidden = !data.next;
    $('taskFootCount').textContent = data.jobs.length + ' 条' + (data.next ? ' · 还有更多' : '');
    var target = $('taskRows');
    target.replaceChildren();
    data.jobs.forEach(function (job) {
      var row = node('article', 'task-row');
      var copy = node('div', 'task-copy');
      var title = node('strong', '', job.title || '未命名任务');
      title.title = job.title || '';
      copy.append(title, node('p', 'meta', jobDescription(job)));
      if (job.error) copy.append(node('p', 'task-error', job.error));
      var status = node('div', 'task-status');
      var badge = node('span', 'job-status ' + job.state, STATUS_NAME[job.state] || job.state);
      status.append(badge);
      if (LIVE_STATES[job.state]) {
        var clock = node('span', 'mono', Number.isFinite(job.started_at) ? clockText(Date.now() / 1000 - job.started_at) : '');
        if (Number.isFinite(job.started_at)) clock.dataset.started = job.started_at;
        status.append(clock);
      } else if (Number.isFinite(job.elapsed_seconds)) {
        status.append(node('span', 'mono', clockText(job.elapsed_seconds)));
      }
      var actions = node('div', 'row-actions');
      if (LIVE_STATES[job.state]) {
        var stop = node('button', 'quiet stop-btn', job.state === 'queued' ? '取消任务' : '停止生成');
        stop.type = 'button';
        stop.addEventListener('click', function () { stopJob(job, stop); });
        actions.append(stop);
      } else if (job.state === 'completed') {
        var viewButton = node('button', 'quiet', '查看作品');
        viewButton.type = 'button';
        viewButton.addEventListener('click', function () { openWorkDetail(job.job_id); });
        actions.append(viewButton);
        if (job.available !== false) {
          var download = node('a', 'quiet', '下载');
          download.href = mediaUrl(job, '?download=1');
          download.download = '';
          actions.append(download);
        }
      } else {
        var retry = node('button', 'quiet', '复用并重试');
        retry.type = 'button';
        retry.addEventListener('click', function () { reuseJob(job.job_id); });
        actions.append(retry);
      }
      row.append(copy, status, actions);
      target.append(row);
    });
    if (!data.jobs.length) {
      target.append(node('p', 'empty', tasksScope === 'active' ? '暂无进行中的任务。' : '暂无历史任务。'));
    }
  }

  /** 停止或取消任务 */
  function stopJob(job, button) {
    var run = async function () {
      button.disabled = true;
      try {
        var result = await api('/api/jobs/' + job.job_id, { method: 'DELETE' });
        toast(result.state === 'cancelling' ? '收到停止请求。' : (STATUS_NAME[result.state] || '已更新任务状态'));
        await pollActive();
        loadTasks();
      } catch (error) {
        toast('无法停止任务：' + error.message, 'error');
      } finally {
        button.disabled = false;
      }
    };
    if (job.state !== 'queued') {
      confirmAction('停止生成', '停止后这次未完成的视频会被清理，确定继续吗？', run);
    } else {
      run();
    }
  }

  /* ============================================================
     健康状态与设置
     ============================================================ */
  /** 根据 /api/health 更新状态标签与资源仪表 */
  function setHealth(data) {
    var phase = data.state || (data.ready ? 'ready' : 'loading');
    var labels = {
      idle: ['待命 · 按需加载', '页面在线，模型尚未加载', '未加载'],
      loading: ['模型加载中', '正在按所选预算加载模型', '加载中'],
      generating: ['正在生成', '生成进行中', '已加载'],
      cancelling: ['正在停止', '正在停止当前任务', '正在卸载'],
      ready: ['推理服务在线', '已连接，可以生成', '已加载']
    };
    var label = labels[phase] || labels.loading;
    $('healthLabel').textContent = label[0];
    $('healthDot').className = 'demo-dot' + (phase === 'loading' ? ' loading' : '');
    $('healthStatus').textContent = label[1];
    $('runtimeState') && ($('runtimeState').textContent = label[1]);
    $('modelState').textContent = data.vram_budget ? label[2] + ' · ' + data.vram_budget : label[2];
    $('gpuName').textContent = data.gpu || 'GPU 信息暂不可用';
    if (data.default_vram_budget && !$('vramBudget').dataset.userPicked && $('vramBudget').value === 'auto') {
      $('vramBudget').value = data.default_vram_budget;
      syncUiSelectLabels();
      saveDraft();
    }
    if (data.data_root) $('dataPath').textContent = data.data_root;
    if (Number.isFinite(data.disk_free_gib)) $('diskFree').textContent = data.disk_free_gib.toFixed(1) + ' GiB';
    renderEnvBanner(data.preflight);
    $('renderCount').textContent = (data.renders || 0) + ' 次生成';
    setMeter('vram', (data.vram_total_mb - data.vram_free_mb) / 1024, data.vram_total_mb / 1024);
    var memory = data.memory;
    $('ramLabel').textContent = memory && memory.scope === 'cgroup' ? '容器内存占用' : '系统内存占用';
    setMeter('ram', memory && memory.used_bytes / 1024 ** 3, memory && memory.total_bytes / 1024 ** 3);
  }

  /** 设置显存/内存进度条 */
  function setMeter(prefix, used, total) {
    var available = Number.isFinite(used) && Number.isFinite(total) && total > 0;
    var percent = available ? Math.min(100, Math.max(0, used / total * 100)) : 0;
    $(prefix + 'Meter').style.width = percent.toFixed(1) + '%';
    $(prefix + 'Percent').textContent = available ? percent.toFixed(0) + '%' : '—';
    $(prefix + 'Used').textContent = available ? Math.max(0, used).toFixed(1) + ' GiB 已用' : '暂无数据';
    $(prefix + 'Total').textContent = available ? total.toFixed(1) + ' GiB 总量' : '';
  }

  /** 拉取健康状态 */
  async function refreshHealth() {
    try {
      setHealth(await api('/api/health', { cache: 'no-store', signal: AbortSignal.timeout(4000) }));
    } catch (error) {
      $('healthDot').className = 'demo-dot offline';
      $('healthLabel').textContent = '服务未连接';
      $('healthStatus').textContent = '等待 Tela 服务';
      setMeter('vram');
      setMeter('ram');
    }
  }

  /* ============================================================
     运行环境提示
     缺依赖只提示，不禁用任何按钮：页面照常可用。
     ============================================================ */
  var preflightData = null;
  var ENV_HIDE_KEY = 'h3-studio-env-hidden';
  var ENV_LEVEL_TEXT = { error: '缺依赖', warn: '注意', ok: '正常' };

  /** 只保留需要用户处理的项；silent 项只进清单，不触发顶部横幅 */
  function envIssues(data) {
    return ((data && data.items) || []).filter(function (item) {
      return item.level !== 'ok' && !item.silent;
    });
  }

  /** 关掉横幅后，只有问题集合变化才重新出现 */
  function envSignature(issues) {
    return issues.map(function (item) { return item.id + ':' + item.level; }).join('|');
  }

  function envHidden(signature) {
    try { return Boolean(signature) && localStorage.getItem(ENV_HIDE_KEY) === signature; } catch (error) { return false; }
  }

  function envHide(signature) {
    try { localStorage.setItem(ENV_HIDE_KEY, signature || ''); } catch (error) { /* 隐私模式下忽略 */ }
  }

  /** 顶部提示条：缺什么、怎么补、现在能干什么 */
  function renderEnvBanner(data) {
    if (!data || !data.items) return;
    preflightData = data;
    var banner = $('envBanner');
    if (!banner) return;
    var issues = envIssues(data);
    if (!issues.length) {
      banner.hidden = true;
      banner.dataset.signature = '';
      return;
    }
    var errors = issues.filter(function (item) { return item.level === 'error'; });
    var modes = (data.usable_modes || []).map(function (mode) { return MODE_NAME[mode] || mode; });
    var title = errors.length
      ? (errors.length === 1 ? errors[0].title : errors.length + ' 项依赖缺失，部分生成不可用')
      : (issues.length === 1 ? issues[0].title : issues.length + ' 项需要注意');
    /* 顶栏一次说清三件事：缺什么、怎么补、现在能干什么 */
    var parts = [];
    if (errors.length) {
      if (errors[0].detail) parts.push(errors[0].detail.split('；')[0]);
      if (errors[0].fix) parts.push('处理：' + errors[0].fix.split('；')[0]);
    }
    parts.push(modes.length ? '当前可用：' + modes.join('、') : '生成暂不可用，其余功能正常');
    $('envBannerTitle').textContent = title;
    $('envBannerDetail').textContent = parts.join(' · ');
    banner.classList.toggle('is-warn', errors.length === 0);
    $('envBannerIcon').innerHTML = '<i class="bi ' +
      (errors.length ? 'bi-exclamation-triangle-fill' : 'bi-info-circle-fill') + '"></i>';
    banner.dataset.signature = envSignature(issues);
    banner.hidden = envHidden(banner.dataset.signature);
  }

  /** 清单：每项写清现状、影响、怎么补 */
  function renderEnvList(data) {
    var list = $('envList');
    if (!list) return;
    var items = (data && data.items) || [];
    list.replaceChildren.apply(list, items.map(function (item) {
      var box = node('div', 'env-item');
      var head = node('div', 'env-item-head');
      head.append(node('span', 'env-level is-' + item.level, ENV_LEVEL_TEXT[item.level] || item.level));
      head.append(node('span', 'env-item-title', item.title));
      box.append(head);
      if (item.detail) box.append(node('div', 'env-item-detail', item.detail));
      if (item.fix) box.append(node('div', 'env-item-fix', item.fix));
      return box;
    }));
    var errors = items.filter(function (item) { return item.level === 'error'; }).length;
    var warns = items.filter(function (item) { return item.level === 'warn'; }).length;
    var modes = ((data && data.usable_modes) || []).map(function (mode) { return MODE_NAME[mode] || mode; });
    $('envSummary').textContent = '缺 ' + errors + ' 项、注意 ' + warns + ' 项 · ' +
      (modes.length ? '可用：' + modes.join('、') : '暂不能生成，其余功能正常') +
      ' · 服务照常运行，不影响打开页面。';
    $('envChecked').textContent = data && data.checked_at_text ? '检查于 ' + data.checked_at_text : '';
  }

  /** 重新自检 */
  async function refreshEnvCheck() {
    $('envSummary').textContent = '正在重新检查运行环境…';
    try {
      var data = await api('/api/preflight', { cache: 'no-store', signal: AbortSignal.timeout(20000) });
      renderEnvBanner(data);
      renderEnvList(data);
    } catch (error) {
      $('envSummary').textContent = '检查失败：' + error.message;
    }
  }

  function openEnvModal() {
    renderEnvList(preflightData);
    bootstrap.Modal.getOrCreateInstance($('envModal')).show();
    if (!preflightData || !(preflightData.items || []).length) refreshEnvCheck();
  }

  /** 生成前的本地拦截：缺什么当场说，不让人白等 */
  function envBlockReason(mode, payload) {
    if (!preflightData || preflightData.fail_open) return '';
    var usable = preflightData.usable_modes || [];
    if (usable.indexOf(mode) < 0) {
      var unusable = (preflightData.unusable || {})[mode];
      if (unusable) return (MODE_NAME[mode] || mode) + '暂不可用：' + unusable.reason + '。处理：' + unusable.fix;
      return (MODE_NAME[mode] || mode) + '暂不可用，运行环境还没就绪。';
    }
    var profile = (payload && payload.inferenceOptions && payload.inferenceOptions.inference) ||
      (payload && payload.quality);
    if (profile === 'anyflow') {
      var anyflow = (preflightData.items || []).find(function (item) { return item.id === 'models_anyflow'; });
      if (anyflow && anyflow.level !== 'ok') {
        return 'AnyFlow 档位缺少适配器：' + anyflow.detail + '。处理：' + anyflow.fix;
      }
    }
    if (COMMUNITY_PROFILES[profile]) {
      var community = (preflightData.items || []).find(function (item) { return item.id === 'models_community'; });
      if (community && community.level !== 'ok' && community.profile_missing) {
        var checkpoint = (payload.inferenceOptions && payload.inferenceOptions.checkpoint) || '';
        var variant = checkpoint === 'ref2va' || (!checkpoint && mode === 'references') ? 'ref2va' : 'fl2va';
        var missing = ((community.profile_missing[profile] || {})[variant]) || [];
        if (missing.length) {
          return (INFERENCE_NAMES[profile] || profile) + '缺少社区权重：' + missing.join('、') +
            '。处理：改用文戏快速档或原版 H3；或按《武戏社区模型下载指南》下载后，放进 models/ 下的 diffusion_models 或 loras 目录，点“重新检查”。';
        }
      }
    }
    return '';
  }

  /** 读取 API 接入配置 */
  async function loadApiConfig() {
    if (apiController) apiController.abort();
    var controller = new AbortController();
    apiController = controller;
    $('apiBaseUrl').textContent = studioUrl('/v1').href;
    $('apiConfigStatus').textContent = '正在读取实例配置。';
    try {
      var config = await api('/api/video-config', { signal: controller.signal });
      if (controller.signal.aborted) return;
      connectionModels = config.models || [];
      $('apiAccessKey').value = config.key || '';
      $('apiCookies').value = config.cookies || '';
      $('apiModels').replaceChildren.apply($('apiModels'), connectionModels.map(function (id) { return node('li', '', id); }));
      $('apiConfigStatus').textContent = config.cookies ? '' : '当前网页请求没有携带 Cookie，可先复制 Key。';
      updateApiButtons();
    } catch (error) {
      if (!controller.signal.aborted) $('apiConfigStatus').textContent = '读取实例配置失败：' + error.message;
    }
  }

  /** 重置 API 配置视图 */
  function resetApiConfig() {
    if (apiController) apiController.abort();
    apiController = null;
    connectionModels = [];
    $('apiAccessKey').value = '';
    $('apiCookies').value = '';
    $('apiModels').replaceChildren();
    $('apiCopyFallback').hidden = true;
    $('apiCopyFallback').value = '';
    updateApiButtons();
  }

  /** 复制按钮的可用状态 */
  function updateApiButtons() {
    var hasKey = Boolean(connectionModels.length && $('apiAccessKey').value.trim());
    $('copyApiKey').disabled = !hasKey;
    $('copyApiCookies').disabled = !hasKey || !$('apiCookies').value.trim();
    $('regenerateApiKey').disabled = !hasKey;
  }

  /** 复制 API 接入信息 */
  async function copyConfig(includeCookies) {
    var lines = [
      'API地址：' + $('apiBaseUrl').textContent,
      'key：' + $('apiAccessKey').value.trim()
    ];
    if (includeCookies) lines.push('cookies：' + $('apiCookies').value.trim());
    var value = lines.concat(['', '模型ID列表'], connectionModels).join('\n');
    try {
      await navigator.clipboard.writeText(value);
      $('apiConfigStatus').textContent = '已复制接入配置。';
    } catch (error) {
      var fallback = $('apiCopyFallback');
      fallback.hidden = false;
      fallback.value = value;
      fallback.select();
      $('apiConfigStatus').textContent = '剪贴板不可用，请复制已选中的文本。';
    }
  }

  /** 重新生成 API Key */
  async function regenerateKey() {
    if (!connectionModels.length) return;
    confirmAction('重新生成 Key', '旧 Key 会立即失效，正在使用它的客户端需要同步更新。继续吗？', async function () {
      var controller = apiController;
      $('apiConfigStatus').textContent = '正在生成新 Key。';
      try {
        var config = await api('/api/video-config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'regenerate' }),
          signal: controller ? controller.signal : undefined
        });
        if (controller && controller.signal.aborted) return;
        $('apiAccessKey').value = config.key || '';
        $('apiCookies').value = config.cookies || '';
        $('apiConfigStatus').textContent = '新 Key 已生效，旧 Key 已失效。';
        updateApiButtons();
      } catch (error) {
        $('apiConfigStatus').textContent = '生成失败：' + error.message;
      }
    });
  }

  /* ============================================================
     主题与视图
     ============================================================ */
  /** 切换深浅主题并保存 */
  function setTheme(theme) {
    var value = theme === 'light' ? 'light' : 'dark';
    document.documentElement.dataset.theme = value;
    document.documentElement.dataset.bsTheme = value;
    document.querySelector('meta[name="theme-color"]').content = value === 'dark' ? '#0a0908' : '#f4efe6';
    $('themeButton').innerHTML = '<i class="bi bi-' + (value === 'dark' ? 'sun' : 'moon-stars') + '"></i>';
    try { localStorage.setItem(THEME_KEY, value); } catch (error) { /* 忽略 */ }
  }

  /** 移动端切换对话/画布 */
  function setView(next) {
    view = next === 'stage' ? 'stage' : 'chat';
    document.body.classList.toggle('view-stage', view === 'stage');
    $$('.view-btn').forEach(function (button) {
      button.classList.toggle('is-active', button.getAttribute('data-view') === view);
    });
    if (view === 'stage') {
      requestAnimationFrame(function () {
        var message = stageMessage();
        var width = message && message.meta ? message.meta.width : 0;
        var height = message && message.meta ? message.meta.height : 0;
        if (message && message.job && message.job.result) {
          width = message.job.result.width;
          height = message.job.result.height;
        }
        renderStage();
        fitStage(width, height);
      });
    }
  }

  /** 关闭移动端左栏 */
  function closeRail() {
    document.body.classList.remove('rail-open');
  }

  /** 关闭作品库 offcanvas */
  function closeLibrary() {
    var panel = bootstrap.Offcanvas.getInstance($('libraryPanel'));
    if (panel) panel.hide();
  }

  /* ============================================================
     事件绑定
     ============================================================ */
  function bindEvents() {
    /* ---- 运行环境提示（页面可能被旧版 HTML 打开，元素缺失时跳过） ---- */
    var envOpen = $('envBannerOpen'), envCloseBtn = $('envBannerClose'), envRecheckBtn = $('envRecheck');
    if (envOpen) envOpen.addEventListener('click', openEnvModal);
    if (envCloseBtn) {
      envCloseBtn.addEventListener('click', function () {
        var banner = $('envBanner');
        envHide(banner.dataset.signature);
        banner.hidden = true;
      });
    }
    if (envRecheckBtn) envRecheckBtn.addEventListener('click', refreshEnvCheck);

    /* ---- 左栏 ---- */
    $('sessionList').addEventListener('click', function (event) {
      if (event.target.closest('.session-more')) return;
      var action = event.target.closest('[data-session-action]');
      if (action) {
        var id = action.getAttribute('data-id');
        if (action.getAttribute('data-session-action') === 'rename') {
          var session = store.sessions.find(function (item) { return item.id === id; });
          $('renameInput').value = session ? session.title : '';
          $('renameModal').dataset.target = id;
          bootstrap.Modal.getOrCreateInstance($('renameModal')).show();
        } else {
          deleteSession(id);
        }
        return;
      }
      var item = event.target.closest('.session-item');
      if (item) selectSession(item.getAttribute('data-session'));
    });
    $('sessionList').addEventListener('keydown', function (event) {
      if (event.key !== 'Enter') return;
      var item = event.target.closest('.session-item');
      if (item) selectSession(item.getAttribute('data-session'));
    });
    $('sessionSearch').addEventListener('input', renderSessions);

    /* ---- 顶栏与通用动作 ---- */
    document.addEventListener('click', function (event) {
      var trigger = event.target.closest('[data-action]');
      if (!trigger) return;
      var action = trigger.getAttribute('data-action');
      if (action === 'toggle-rail') {
        document.body.classList.toggle('rail-open');
      } else if (action === 'new-session') {
        newSession();
      } else if (action === 'open-library') {
        openLibrary();
      } else if (action === 'open-tasks') {
        bootstrap.Offcanvas.getOrCreateInstance($('tasksPanel')).show();
      } else if (action === 'rename-session') {
        $('renameInput').value = currentSession().title;
        $('renameModal').dataset.target = currentSession().id;
        bootstrap.Modal.getOrCreateInstance($('renameModal')).show();
      } else if (action === 'delete-session') {
        deleteSession(currentSession().id);
      } else if (action === 'reuse-last') {
        reuseLastPrompt();
      } else if (action === 'use-idea') {
        applyIdea(Number(trigger.getAttribute('data-idea')));
      } else if (action === 'random-idea') {
        applyIdea(Math.floor(Math.random() * IDEAS.length));
      } else if (action === 'favorite-stage') {
        var message = stageMessage();
        if (message) toggleFavorite(message.jobId);
      } else if (action === 'preview-stage') {
        previewStage();
      } else if (action === 'reuse-stage') {
        var current = stageMessage();
        if (current) reuseJob(current.jobId);
      } else if (action === 'copy-prompt') {
        var prompt = $('metaPromptText').textContent;
        if (!prompt || prompt === '—') return;
        navigator.clipboard.writeText(prompt).then(function () {
          toast('提示词已复制');
        }).catch(function () {
          toast('剪贴板不可用', 'warn');
        });
      } else if (action === 'clear-all') {
        confirmAction('清空全部创作', '将删除所有会话、草稿与收藏，已生成的成片仍保留在作品库。确定继续吗？', function () {
          localStorage.removeItem(STORE_KEY);
          localStorage.removeItem(THEME_KEY);
          location.reload();
        });
      }
    });

    /* ---- 中部对话 ---- */
    $('chatTitle').addEventListener('click', function () {
      $('renameInput').value = currentSession().title;
      $('renameModal').dataset.target = currentSession().id;
    });
    $('renameSave').addEventListener('click', function () {
      renameSession($('renameModal').dataset.target || currentSession().id, $('renameInput').value);
      bootstrap.Modal.getOrCreateInstance($('renameModal')).hide();
    });
    $('renameInput').addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        $('renameSave').click();
      }
    });

    $('messageList').addEventListener('click', function (event) {
      var action = event.target.closest('[data-job-action]');
      if (action) {
        var id = action.getAttribute('data-id');
        var kind = action.getAttribute('data-job-action');
        if (kind === 'reuse') reuseJob(id);
        else if (kind === 'clone') cloneJob(id);
        else if (kind === 'favorite') toggleFavorite(id);
        else if (kind === 'preview') previewJob(id);
        return;
      }
      if (event.target.closest('a')) return;
      var card = event.target.closest('[data-job]');
      if (card) selectJob(card.getAttribute('data-job'));
    });
    $('messageList').addEventListener('keydown', function (event) {
      if (event.key !== 'Enter') return;
      var card = event.target.closest('[data-job]');
      if (card) selectJob(card.getAttribute('data-job'));
    });

    /* ---- 输入区 ---- */
    $$('.mode-btn').forEach(function (button) {
      button.addEventListener('click', function () {
        setMode(button.getAttribute('data-mode'));
        saveDraft();
      });
    });
    $('promptInput').addEventListener('input', function () {
      autoGrow();
      saveDraft();
    });
    $('promptInput').addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        $('composerForm').requestSubmit();
      }
    });
    $('composerForm').addEventListener('submit', function (event) {
      event.preventDefault();
      submitPrompt();
    });

    $$('.attach-btn').forEach(function (button) {
      button.addEventListener('click', function () {
        var slot = button.getAttribute('data-attach');
        var map = {
          first: 'uploadFirst', last: 'uploadLast', image: 'uploadImage',
          video: 'uploadVideo', audio: 'uploadAudio', sourceAudio: 'uploadSourceAudio'
        };
        if (map[slot]) $(map[slot]).click();
      });
    });
    [['uploadFirst', 'first'], ['uploadLast', 'last'], ['uploadImage', 'image'],
      ['uploadVideo', 'video'], ['uploadAudio', 'audio'], ['uploadSourceAudio', 'sourceAudio']
    ].forEach(function (pair) {
      $(pair[0]).addEventListener('change', function (event) {
        handleUpload(event.target, pair[1]);
      });
    });

    $('size').addEventListener('change', function () {
      var isCustom = $('size').value === 'custom';
      if (isCustom && !$('outputWidth').value && !$('outputHeight').value) {
        var pair = previousPresetSize.split('x');
        $('outputWidth').value = pair[0];
        $('outputHeight').value = pair[1];
      }
      if (!isCustom) previousPresetSize = $('size').value;
      $('outputWidth').closest('.adv-field').hidden = !isCustom;
      $('outputHeight').closest('.adv-field').hidden = !isCustom;
      if (isCustom) {
        $('advancedPanel').hidden = false;
        $('advancedToggle').classList.add('is-open');
        $('advancedPanel').dataset.userOpen = '1';
      }
      saveDraft();
    });
    ['size', 'duration', 'quality', 'seed', 'vramBudget', 'audio'].forEach(function (id) {
      var handler = function () {
        if (id === 'vramBudget') $('vramBudget').dataset.userPicked = '1';
        if (id === 'audio') updateAudioControls();
        if (id === 'quality') {
          delete $('quality').dataset.legacyAnyflow;
          resetProfileOverrides();
          syncInferenceControls();
        }
        syncUiSelectLabels();
        saveDraft();
      };
      $(id).addEventListener('change', handler);
      if (id === 'seed') $(id).addEventListener('input', saveDraft);
    });
    inferenceFields().forEach(function (field) {
      field.addEventListener('input', saveDraft);
    });
    $('spark').addEventListener('change', saveDraft);
    $('advancedToggle').addEventListener('click', function () {
      var panel = $('advancedPanel');
      var open = panel.hidden;
      panel.hidden = !open;
      panel.dataset.userOpen = open ? '1' : '0';
      $('advancedToggle').classList.toggle('is-open', open);
      $('advancedToggle').setAttribute('aria-expanded', String(open));
    });

    /* ---- 画布 ---- */
    $('filmstrip').addEventListener('click', function (event) {
      var button = event.target.closest('[data-select-job]');
      if (button) selectJob(button.getAttribute('data-select-job'));
    });
    $('stageVideo').addEventListener('loadedmetadata', function () {
      var message = stageMessage();
      var width = this.videoWidth || (message && message.meta && message.meta.width);
      var height = this.videoHeight || (message && message.meta && message.meta.height);
      fitStage(width, height);
      $('stageTimecode').textContent = clockText(this.duration);
    });
    window.addEventListener('resize', function () {
      var message = stageMessage();
      var job = message && jobOf(message);
      fitStage(job && job.result ? job.result.width : message && message.meta && message.meta.width,
        job && job.result ? job.result.height : message && message.meta && message.meta.height);
    });

    /* ---- 视图切换 ---- */
    $$('.view-btn').forEach(function (button) {
      button.addEventListener('click', function () { setView(button.getAttribute('data-view')); });
    });
    $('themeButton').addEventListener('click', function () {
      setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
    });

    /* ---- 作品库 ---- */
    $('libraryPanel').addEventListener('show.bs.offcanvas', function () {
      libraryPages.cursors = [null];
      loadLibrary();
    });
    $('librarySearch').addEventListener('input', function () {
      clearTimeout(libraryTimer);
      libraryTimer = setTimeout(function () {
        libraryQuery = $('librarySearch').value.trim();
        libraryPages.cursors = [null];
        loadLibrary();
      }, 250);
    });
    $('libraryMode').addEventListener('change', function () { libraryPages.cursors = [null]; loadLibrary(); });
    $('libraryOrder').addEventListener('change', function () { libraryPages.cursors = [null]; loadLibrary(); });
    $$('#libraryPanel .library-tab').forEach(function (tab) {
      tab.addEventListener('click', function () {
        $$('#libraryPanel .library-tab').forEach(function (item) { item.classList.toggle('is-active', item === tab); });
        renderLibrary();
      });
    });
    $('libraryGrid').addEventListener('click', function (event) {
      var check = event.target.closest('[data-lib-check]');
      if (check) {
        event.stopPropagation();
        var id = check.getAttribute('data-lib-check');
        if (check.checked && selection.size >= 12) {
          check.checked = false;
          toast('每次最多选择 12 条作品。', 'warn');
          return;
        }
        if (check.checked) selection.add(id); else selection.delete(id);
        var card = check.closest('.library-card');
        if (card) card.classList.toggle('is-checked', check.checked);
        updateLibraryFoot();
        return;
      }
      var action = event.target.closest('[data-lib-action]');
      if (action) {
        var jobIdValue = action.getAttribute('data-id');
        var kind = action.getAttribute('data-lib-action');
        if (kind === 'detail') openWorkDetail(jobIdValue);
        else if (kind === 'favorite') toggleFavorite(jobIdValue);
        else if (kind === 'reuse') reuseJob(jobIdValue);
        return;
      }
      var figure = event.target.closest('.library-figure');
      if (figure) openWorkDetail(figure.getAttribute('data-id'));
    });
    $('libraryPrev').addEventListener('click', function () { pageLibrary(-1); });
    $('libraryNext').addEventListener('click', function () { pageLibrary(1); });
    $('libraryClear').addEventListener('click', function () {
      selection.clear();
      $$('#libraryGrid .library-check').forEach(function (check) { check.checked = false; });
      $$('#libraryGrid .library-card').forEach(function (card) { card.classList.remove('is-checked'); });
      updateLibraryFoot();
    });
    $('libraryBatch').addEventListener('click', async function () {
      if (!selection.size) return;
      var button = $('libraryBatch');
      button.disabled = true;
      var params = new URLSearchParams();
      selection.forEach(function (id) { params.append('id', id); });
      var url = studioUrl('/api/works/download?' + params.toString());
      try {
        var head = await fetch(url, { method: 'HEAD', signal: AbortSignal.timeout(4000) });
        if (head.status === 404) {
          toast('部分作品已失效，请重新选择。', 'warn');
          selection.clear();
          await loadLibrary();
          return;
        }
        if (!head.ok) throw new Error('HTTP ' + head.status);
        var link = node('a');
        link.href = url.href;
        link.download = 'minimax-h3-works.zip';
        link.click();
      } catch (error) {
        toast('无法准备批量下载：' + error.message, 'error');
      } finally {
        updateLibraryFoot();
      }
    });

    /* ---- 任务队列 ---- */
    $('tasksPanel').addEventListener('show.bs.offcanvas', function () {
      taskPages.cursors = [null];
      loadTasks();
      refreshHealth();
    });
    $$('#tasksPanel .library-tab').forEach(function (tab) {
      tab.addEventListener('click', function () {
        tasksScope = tab.getAttribute('data-scope');
        taskPages.cursors = [null];
        $$('#tasksPanel .library-tab').forEach(function (item) { item.classList.toggle('is-active', item === tab); });
        loadTasks();
      });
    });
    $('taskPrev').addEventListener('click', function () {
      if (taskPages.cursors.length > 1) taskPages.cursors.pop();
      loadTasks();
    });
    $('taskNext').addEventListener('click', function () {
      if (taskPages.next) taskPages.cursors.push(taskPages.next);
      loadTasks();
    });

    /* ---- 设置 ---- */
    $('settingsModal').addEventListener('show.bs.modal', function () {
      refreshHealth();
      loadApiConfig();
    });
    $('settingsModal').addEventListener('hidden.bs.modal', resetApiConfig);
    $('freeBtn').addEventListener('click', async function () {
      var button = $('freeBtn');
      button.disabled = true;
      button.textContent = '正在释放…';
      try {
        var result = await api('/api/free', { method: 'POST' });
        toast(result.freed_in_place ? '已释放 Tela 占用的显存，下次生成快速恢复。' : '已卸载 Tela 模型，下次生成时重新加载。');
        await refreshHealth();
      } catch (error) {
        toast('释放失败：' + error.message, 'error');
      } finally {
        button.disabled = false;
        button.textContent = '释放 Tela 占用的显存';
      }
    });
    $('autoSelectSwitch').addEventListener('change', function () {
      store.settings.autoSelect = $('autoSelectSwitch').checked;
      saveStore();
    });
    $('apiAccessKey').addEventListener('input', updateApiButtons);
    $('apiCookies').addEventListener('input', updateApiButtons);
    $('copyApiKey').addEventListener('click', function () { copyConfig(false); });
    $('copyApiCookies').addEventListener('click', function () { copyConfig(true); });
    $('regenerateApiKey').addEventListener('click', regenerateKey);

    /* ---- 预览 ---- */
    $('previewModal').addEventListener('hidden.bs.modal', function () {
      var video = $('previewVideo');
      video.pause();
      video.removeAttribute('src');
      video.load();
    });
    $('detailModal').addEventListener('hidden.bs.modal', function () {
      var video = $('detailBody').querySelector('video');
      if (!video) return;
      video.pause();
      video.removeAttribute('src');
      video.load();
    });

    /* ---- 通用确认 ---- */
    $('confirmOk').addEventListener('click', function () {
      bootstrap.Modal.getOrCreateInstance($('confirmModal')).hide();
      var callback = confirmCallback;
      confirmCallback = null;
      if (callback) callback();
    });
    $('confirmModal').addEventListener('hidden.bs.modal', function () {
      confirmCallback = null;
    });

    /* ---- 快捷键 ---- */
    document.addEventListener('keydown', function (event) {
      var tag = (event.target.tagName || '').toLowerCase();
      var typing = tag === 'input' || tag === 'textarea' || tag === 'select' || event.target.isContentEditable;
      if (event.key === 'Escape') {
        closeRail();
        return;
      }
      if (typing || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === 'n' || event.key === 'N') {
        event.preventDefault();
        newSession();
      } else if (event.key === '/') {
        event.preventDefault();
        $('promptInput').focus();
      }
    });

    /* ---- 可见性 ---- */
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) {
        pollActive();
        refreshHealth();
        updateClocks();
      }
    });
  }

  /** 沿用上次提示词 */
  function reuseLastPrompt() {
    var session = currentSession();
    var lastUser = null;
    for (var i = session.messages.length - 1; i >= 0; i--) {
      if (session.messages[i].role === 'user') { lastUser = session.messages[i]; break; }
    }
    var lastJob = null;
    for (var j = session.messages.length - 1; j >= 0; j--) {
      if (session.messages[j].jobId && session.messages[j].meta) { lastJob = session.messages[j]; break; }
    }
    if (!lastUser && !lastJob) {
      toast('这段创作还没有提示词', 'warn');
      return;
    }
    $('promptInput').value = lastJob ? lastJob.meta.prompt : lastUser.text;
    if (lastJob) {
      var meta = lastJob.meta;
      var sizeValue = meta.size || (meta.width + 'x' + meta.height);
      var hasPreset = Array.from($('size').options).some(function (option) { return option.value === sizeValue; });
      $('size').value = hasPreset ? sizeValue : 'custom';
      if (!hasPreset) {
        $('outputWidth').value = meta.width;
        $('outputHeight').value = meta.height;
        $('outputWidth').closest('.adv-field').hidden = false;
        $('outputHeight').closest('.adv-field').hidden = false;
      }
      if (meta.frames) $('duration').value = String(meta.frames);
      setMode(meta.mode || 'text');
    }
    autoGrow();
    syncUiSelectLabels();
    saveDraft();
    $('promptInput').focus();
    toast('已沿用上次提示词');
  }

  /** 应用灵感卡片 */
  function applyIdea(index) {
    var idea = IDEAS[index];
    if (!idea) return;
    setMode(idea.mode);
    $('size').value = idea.size;
    previousPresetSize = idea.size;
    $('duration').value = idea.frames;
    $('promptInput').value = idea.prompt;
    autoGrow();
    syncUiSelectLabels();
    saveDraft();
    $('promptInput').focus();
    toast('镜头灵感已填入，按 Enter 开始生成');
  }

  /** 更新所有进行中任务的计时文本 */
  function updateClocks() {
    var now = Date.now() / 1000;
    $$('[data-started]').forEach(function (clock) {
      clock.textContent = clockText(now - Number(clock.getAttribute('data-started')));
    });
  }

  /* ============================================================
     启动
     ============================================================ */
  /** 首次进入：恢复主题、会话与设置 */
  function boot() {
    setTheme(localStorage.getItem(THEME_KEY) || 'dark');
    $('autoSelectSwitch').checked = store.settings.autoSelect !== false;
    buildUiSelects();
    var session = currentSession();
    applySession(session);
    renderSessions();
    updateCounts();
    renderFilmstrip();
    setView('chat');
    bindEvents();
    loadProfileMetadata();
    refreshHealth();
    pollActive();
    window.setInterval(pollActive, 2000);
    window.setInterval(updateClocks, 1000);
    window.setInterval(function () {
      if (!document.hidden) refreshHealth();
    }, 5000);
    window.setInterval(function () {
      if (!document.hidden) renderSessions();
    }, 60000);
  }

  boot();
})();
