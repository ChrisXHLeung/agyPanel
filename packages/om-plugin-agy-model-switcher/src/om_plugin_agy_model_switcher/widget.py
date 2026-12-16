"""Standalone Shadow DOM JavaScript widget for the AGY model switcher plugin."""

from __future__ import annotations

import hashlib

MODEL_SWITCHER_WIDGET_JS = r"""(() => {
  const OM_LANG_ZH = (() => {
    try {
      const langs = navigator.languages && navigator.languages.length
        ? navigator.languages
        : [navigator.language || ""];
      return String(langs[0] || "").toLowerCase().startsWith("zh");
    } catch {
      return false;
    }
  })();
  const omT = (zh, en) => (OM_LANG_ZH ? zh : en);
  if (window.__OM_PLUGIN_AGY_MODEL_SWITCHER__) return;
  window.__OM_PLUGIN_AGY_MODEL_SWITCHER__ = true;

  const BASE_PATH = (typeof window.__OMNIGENT_BASE_PATH__ === "string"
    ? window.__OMNIGENT_BASE_PATH__
    : "").replace(/\/+$/, "");
  const MODELS_URL = `${BASE_PATH}/v1/usage/agy-models`;
  const SESSION_URL_PREFIX = `${BASE_PATH}/v1/usage/agy-session`;
  const DOCK_ID = "omnigent-omplugin-dock";
  const SLOT_ID = "om-plugin-slot-agy-model-switcher";
  const OVERLAY_ID = "om-plugin-overlay-agy-model-switcher";
  const POS_STORAGE_KEY = "omnigent:omplugin-dock-pos";
  const MODELS_TTL_MS = 600000;

  let open = false;
  let authBlocked = false;
  let blockedPath = null;
  let currentSessionId = extractSessionId();
  let sessionInfo = null;
  let sessionLoading = false;
  let modelsData = null;
  let modelsFetchMs = 0;
  let modelsLoading = false;
  let selectedModelId = "";
  let switching = false;
  let switchNotice = null;
  let dragState = null;
  let suppressNextClick = false;
  let lastHref = location.pathname + location.search;

  const SHARED_STYLE = `
    :host {
      all: initial;
      font-family: var(--font-sans, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
      color: var(--foreground, #18181b);
    }
    *, *::before, *::after {
      box-sizing: border-box;
    }
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      height: 30px;
      padding: 0 10px;
      border-radius: 9999px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      background: var(--card, rgba(255, 255, 255, 0.92));
      color: var(--foreground, #18181b);
      box-shadow: var(--composer-shadow, 0 6px 20px -8px rgba(0, 0, 0, 0.25));
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      font-size: 12px;
      line-height: 1;
      font-variant-numeric: tabular-nums;
      cursor: pointer;
      touch-action: none;
      user-select: none;
      -webkit-user-select: none;
      transition: border-color 0.15s ease, background-color 0.15s ease, transform 0.12s ease;
      max-width: 190px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .pill:hover {
      border-color: var(--muted-foreground, rgba(120, 120, 130, 0.55));
    }
    .pill:active {
      transform: scale(0.985);
    }
    .pill.active {
      border-color: var(--primary, #3b8ff5);
    }
    .dot {
      width: 7px;
      height: 7px;
      border-radius: 9999px;
      flex: 0 0 auto;
      background: var(--status-green, #2ea65c);
    }
    .dot.warn {
      background: var(--status-yellow, #d4972a);
    }
    .dot.muted {
      background: var(--muted-foreground, #8e99a4);
    }
    .pill-text {
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .card {
      position: fixed;
      z-index: 61;
      width: 336px;
      max-width: calc(100vw - 20px);
      max-height: calc(100vh - 24px);
      overflow-y: auto;
      border-radius: 12px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      background: var(--popover, var(--card, #ffffff));
      color: var(--popover-foreground, var(--foreground, #18181b));
      box-shadow: 0 18px 48px -12px rgba(0, 0, 0, 0.35);
      backdrop-filter: blur(16px);
      -webkit-backdrop-filter: blur(16px);
      padding: 12px;
      font-size: 12.5px;
      display: none;
    }
    .card.open {
      display: block;
    }
    .header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 10px;
      padding-bottom: 8px;
      border-bottom: 1px solid var(--border, rgba(120, 120, 130, 0.2));
    }
    .title-col {
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;
    }
    .title {
      font-size: 13px;
      font-weight: 600;
      letter-spacing: -0.01em;
    }
    .subtitle {
      font-size: 11px;
      color: var(--muted-foreground, #71717a);
    }
    .actions {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      flex: 0 0 auto;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 4px;
      height: 26px;
      padding: 0 8px;
      border-radius: 7px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.25));
      background: transparent;
      color: inherit;
      font-size: 11.5px;
      cursor: pointer;
      transition: background-color 0.12s ease;
    }
    .btn:hover:not(:disabled) {
      background: var(--muted, rgba(120, 120, 130, 0.14));
    }
    .btn:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }
    .btn-primary {
      background: var(--primary, #18181b);
      color: var(--primary-foreground, #ffffff);
      border-color: transparent;
      font-weight: 500;
    }
    .btn-primary:hover:not(:disabled) {
      opacity: 0.9;
      background: var(--primary, #18181b);
    }
    .btn-icon {
      width: 26px;
      padding: 0;
      font-size: 14px;
      line-height: 1;
    }
    .spin {
      display: inline-block;
      animation: agyModelSpin 0.9s linear infinite;
    }
    @keyframes agyModelSpin {
      from { transform: rotate(0deg); }
      to { transform: rotate(360deg); }
    }
    .model-box {
      padding: 9px;
      border-radius: 9px;
      background: var(--muted, rgba(120, 120, 130, 0.08));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.18));
      display: flex;
      flex-direction: column;
      gap: 7px;
    }
    .model-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
    }
    .model-title {
      font-size: 12px;
      font-weight: 600;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 7px;
      border-radius: 9999px;
      font-size: 10.5px;
      font-weight: 500;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.22));
      background: rgba(120, 120, 130, 0.1);
      color: var(--muted-foreground, #71717a);
    }
    .badge.live {
      color: var(--status-green, #2ea65c);
      border-color: rgba(46, 166, 92, 0.35);
      background: rgba(46, 166, 92, 0.12);
    }
    .badge.busy {
      color: var(--status-yellow, #d4972a);
      border-color: rgba(212, 151, 42, 0.35);
      background: rgba(212, 151, 42, 0.14);
    }
    .model-current {
      font-size: 11px;
      color: var(--muted-foreground, #71717a);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .model-controls {
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .model-select {
      flex: 1 1 auto;
      min-width: 0;
      height: 28px;
      padding: 0 8px;
      border-radius: 7px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      background: var(--background, #ffffff);
      color: var(--foreground, #18181b);
      font-size: 11.5px;
      outline: none;
    }
    .model-select:focus {
      border-color: var(--primary, #3b8ff5);
    }
    .model-feedback {
      font-size: 11px;
      line-height: 1.35;
      color: var(--status-green, #2ea65c);
    }
    .model-feedback.err {
      color: var(--status-red, #f04858);
    }
    .footer {
      margin-top: 9px;
      padding-top: 7px;
      border-top: 1px solid var(--border, rgba(120, 120, 130, 0.16));
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 10.5px;
      color: var(--muted-foreground, #71717a);
    }
    .link-btn {
      background: none;
      border: none;
      padding: 0;
      color: inherit;
      text-decoration: underline;
      font-size: 10.5px;
      cursor: pointer;
    }
    .link-btn:hover {
      color: var(--foreground, inherit);
    }
    @media (prefers-color-scheme: dark) {
      .pill {
        background: var(--card, rgba(24, 24, 27, 0.92));
        color: var(--foreground, #f4f4f5);
      }
      .card {
        background: var(--popover, var(--card, #18181b));
        color: var(--popover-foreground, var(--foreground, #f4f4f5));
      }
      .model-select {
        background: var(--background, #09090b);
        color: var(--foreground, #f4f4f5);
      }
    }
  `;

  const slotHost = document.createElement("div");
  slotHost.id = SLOT_ID;
  slotHost.setAttribute("data-om-plugin", "agy-model-switcher");
  slotHost.style.display = "none";
  const slotShadow = slotHost.attachShadow({ mode: "open" });

  const slotStyle = document.createElement("style");
  slotStyle.textContent = SHARED_STYLE;

  const pill = document.createElement("button");
  pill.type = "button";
  pill.className = "pill";
  pill.setAttribute("aria-expanded", "false");
  pill.setAttribute("aria-label", omT("Antigravity 会话模型切换", "Antigravity session model switcher"));

  const dot = document.createElement("span");
  dot.className = "dot muted";
  const pillText = document.createElement("span");
  pillText.className = "pill-text";
  pillText.textContent = omT("模型", "Model");
  pill.append(dot, pillText);
  slotShadow.append(slotStyle, pill);

  const overlayHost = document.createElement("div");
  overlayHost.id = OVERLAY_ID;
  overlayHost.setAttribute("data-om-plugin-overlay", "agy-model-switcher");
  const overlayShadow = overlayHost.attachShadow({ mode: "open" });

  const overlayStyle = document.createElement("style");
  overlayStyle.textContent = SHARED_STYLE;

  const card = document.createElement("div");
  card.className = "card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-label", omT("Antigravity 会话模型切换", "Antigravity session model switcher"));
  overlayShadow.append(overlayStyle, card);

  function strippedPath() {
    let p = location.pathname || "/";
    if (BASE_PATH && p.startsWith(BASE_PATH)) {
      p = p.slice(BASE_PATH.length) || "/";
    }
    return p;
  }

  function extractSessionId() {
    const m = /^\/c\/([A-Za-z0-9_-]+)/.exec(strippedPath());
    return m ? m[1] : null;
  }

  function isAuthRoute() {
    const p = strippedPath();
    return p === "/login" || p === "/register" || p.startsWith("/auth/");
  }

  function loadSavedPos() {
    try {
      const raw = localStorage.getItem(POS_STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed.x === "number" && typeof parsed.y === "number") {
        return { x: parsed.x, y: parsed.y };
      }
    } catch {}
    return null;
  }

  function savePos(pos) {
    try {
      if (pos === null) {
        localStorage.removeItem(POS_STORAGE_KEY);
      } else {
        localStorage.setItem(POS_STORAGE_KEY, JSON.stringify(pos));
      }
    } catch {}
  }

  function desktopSidebarRect() {
    const aside = document.querySelector('aside[aria-label="Conversations"]');
    if (!aside) return null;
    const styleVal = window.getComputedStyle(aside);
    if (styleVal.display === "none" || styleVal.visibility === "hidden") return null;
    const rect = aside.getBoundingClientRect();
    if (rect.width < 180 || rect.height < 120) return null;
    return rect;
  }

  function ensureDock() {
    let dock = document.getElementById(DOCK_ID);
    if (!dock) {
      dock = document.createElement("div");
      dock.id = DOCK_ID;
      dock.style.position = "fixed";
      dock.style.zIndex = "60";
      dock.style.display = "inline-flex";
      dock.style.alignItems = "center";
      dock.style.gap = "6px";
      dock.style.userSelect = "none";
      dock.style.webkitUserSelect = "none";
      if (document.body) {
        document.body.appendChild(dock);
      }
    }
    if (!dock.contains(slotHost)) {
      dock.appendChild(slotHost);
    }
    if (document.body && !document.body.contains(overlayHost)) {
      document.body.appendChild(overlayHost);
    }
    return dock;
  }

  function applyDockPosition() {
    const dock = ensureDock();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const rect = dock.getBoundingClientRect();
    const w = Math.max(rect.width || 120, 60);
    const h = Math.max(rect.height || 30, 30);
    const customPos = loadSavedPos();

    if (customPos) {
      const x = Math.max(8, Math.min(vw - w - 8, customPos.x));
      const y = Math.max(8, Math.min(vh - h - 8, customPos.y));
      dock.style.left = `${x}px`;
      dock.style.top = `${y}px`;
      dock.style.right = "auto";
      dock.style.bottom = "auto";
    } else {
      const sRect = desktopSidebarRect();
      if (sRect) {
        const x = Math.max(8, Math.min(vw - w - 8, sRect.left + 12));
        const y = Math.max(8, Math.min(vh - h - 8, sRect.bottom - h - 56));
        dock.style.left = `${x}px`;
        dock.style.top = `${y}px`;
        dock.style.right = "auto";
        dock.style.bottom = "auto";
      } else {
        dock.style.left = "auto";
        dock.style.top = "auto";
        dock.style.right = "14px";
        dock.style.bottom = "14px";
      }
    }

    if (open) {
      positionCard();
    }
  }

  function positionCard() {
    const pRect = slotHost.getBoundingClientRect();
    const anchor = pRect.width > 0 ? pRect : ensureDock().getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const cardW = Math.min(336, vw - 20);
    card.style.width = `${cardW}px`;

    const cRect = card.getBoundingClientRect();
    const cardH = cRect.height || 210;

    let left = anchor.left;
    if (left + cardW > vw - 10) {
      left = Math.max(10, anchor.right - cardW);
    }
    left = Math.max(10, Math.min(vw - cardW - 10, left));

    let top = anchor.top - cardH - 8;
    if (top < 10) {
      top = Math.min(vh - cardH - 10, anchor.bottom + 8);
    }
    top = Math.max(10, top);

    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
  }

  function shouldShowPill() {
    return Boolean(
      !authBlocked &&
      !isAuthRoute() &&
      currentSessionId &&
      sessionInfo &&
      sessionInfo.is_antigravity
    );
  }

  function sessionStatusMeta() {
    if (sessionInfo?.live && sessionInfo?.busy) {
      return { dotClass: "dot warn", badgeClass: "badge busy", label: omT("生成中", "Generating") };
    }
    if (sessionInfo?.live) {
      return { dotClass: "dot", badgeClass: "badge live", label: omT("运行中", "Running") };
    }
    return { dotClass: "dot muted", badgeClass: "badge", label: omT("休眠中", "Sleeping") };
  }

  function renderPill() {
    ensureDock();
    if (!shouldShowPill()) {
      slotHost.style.display = "none";
      open = false;
      card.classList.remove("open");
      pill.setAttribute("aria-expanded", "false");
      pill.classList.remove("active");
      return;
    }

    slotHost.style.display = "inline-flex";
    const status = sessionStatusMeta();
    dot.className = status.dotClass;

    const curText = sessionInfo.current_model || sessionInfo.model_override || omT("默认模型", "Default model");
    pillText.textContent = curText;
    pill.title = omT(`Antigravity 模型: ${curText} (${status.label})`, `Antigravity model: ${curText} (${status.label})`);
    pill.classList.toggle("active", open);
    pill.setAttribute("aria-expanded", String(open));
    applyDockPosition();
  }

  function resolveInitialModelSelection(models) {
    if (!Array.isArray(models) || models.length === 0) return "";
    if (selectedModelId && models.some((m) => m.id === selectedModelId)) {
      return selectedModelId;
    }
    if (sessionInfo?.current_model_id && models.some((m) => m.id === sessionInfo.current_model_id)) {
      return sessionInfo.current_model_id;
    }
    if (sessionInfo?.current_model) {
      const target = String(sessionInfo.current_model).trim().toLowerCase();
      const match = models.find(
        (m) => m.id.toLowerCase() === target || m.display_name.toLowerCase() === target
      );
      if (match) return match.id;
    }
    return models[0].id;
  }

  function renderModelSection() {
    if (!shouldShowPill()) return null;

    const box = document.createElement("div");
    box.className = "model-box";

    const head = document.createElement("div");
    head.className = "model-head";

    const title = document.createElement("span");
    title.className = "model-title";
    title.textContent = omT("当前会话模型", "Current session model");

    const status = sessionStatusMeta();
    const badge = document.createElement("span");
    badge.className = status.badgeClass;
    badge.textContent = status.label;
    head.append(title, badge);
    box.append(head);

    const currentLabel = document.createElement("div");
    currentLabel.className = "model-current";
    const curText = sessionInfo.current_model || sessionInfo.model_override || omT("默认模型", "Default model");
    currentLabel.textContent = sessionLoading ? omT("正在读取会话状态…", "Reading session state…") : omT(`当前：${curText}`, `Current: ${curText}`);
    currentLabel.title = curText;
    box.append(currentLabel);

    const models = modelsData?.models;
    if (modelsLoading && (!Array.isArray(models) || models.length === 0)) {
      const hint = document.createElement("div");
      hint.className = "model-current";
      hint.textContent = omT("正在加载可用模型列表…", "Loading available models…");
      box.append(hint);
      return box;
    }

    if (!Array.isArray(models) || models.length === 0) {
      const errHint = document.createElement("div");
      errHint.className = "model-feedback err";
      errHint.textContent = modelsData?.error
        ? omT(`加载模型列表失败：${modelsData.error}`, `Failed to load models: ${modelsData.error}`)
        : omT("暂无可用模型列表", "No models available");
      box.append(errHint);
      return box;
    }

    selectedModelId = resolveInitialModelSelection(models);

    const controls = document.createElement("div");
    controls.className = "model-controls";

    const select = document.createElement("select");
    select.className = "model-select";
    select.setAttribute("aria-label", omT("选择 Antigravity 模型", "Select Antigravity model"));
    select.disabled = switching;

    const groups = new Map();
    for (const m of models) {
      const g = m.group || "Other";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(m);
    }
    for (const [groupName, items] of groups.entries()) {
      const optgroup = document.createElement("optgroup");
      optgroup.label = groupName;
      for (const item of items) {
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = item.display_name;
        if (item.id === selectedModelId) opt.selected = true;
        optgroup.append(opt);
      }
      select.append(optgroup);
    }
    select.addEventListener("change", (e) => {
      selectedModelId = e.target.value;
      switchNotice = null;
    });

    const switchBtn = document.createElement("button");
    switchBtn.type = "button";
    switchBtn.className = "btn btn-primary";
    switchBtn.disabled = switching || !selectedModelId || Boolean(sessionInfo.live && sessionInfo.busy);
    switchBtn.textContent = switching ? omT("切换中…", "Switching…") : omT("切换", "Switch");
    if (sessionInfo.live && sessionInfo.busy) {
      switchBtn.title = omT("会话正在生成回复，完成后可切换", "Session is generating a reply; switch after it finishes");
    }
    switchBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      submitModelSwitch();
    });

    controls.append(select, switchBtn);
    box.append(controls);

    if (switchNotice) {
      const fb = document.createElement("div");
      fb.className = switchNotice.ok ? "model-feedback" : "model-feedback err";
      fb.textContent = switchNotice.text;
      box.append(fb);
    } else if (sessionInfo.live && sessionInfo.busy) {
      const fb = document.createElement("div");
      fb.className = "model-current";
      fb.textContent = omT("回复生成中，请等待本轮完成后再切换", "A reply is being generated; wait for this turn to finish before switching");
      box.append(fb);
    } else if (!sessionInfo.live) {
      const fb = document.createElement("div");
      fb.className = "model-current";
      fb.textContent = omT("会话当前休眠，切换将保存并在下次唤醒时生效", "Session is asleep; the switch will be saved and applied on next wake");
      box.append(fb);
    }

    return box;
  }

  function renderCard() {
    card.textContent = "";
    const visible = open && shouldShowPill();
    card.classList.toggle("open", visible);
    pill.classList.toggle("active", visible);
    pill.setAttribute("aria-expanded", String(visible));
    if (!visible) return;

    const header = document.createElement("div");
    header.className = "header";

    const titleCol = document.createElement("div");
    titleCol.className = "title-col";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = omT("Antigravity 模型切换", "Antigravity model switcher");
    const subtitle = document.createElement("div");
    subtitle.className = "subtitle";
    const curText = sessionInfo.current_model || sessionInfo.model_override || omT("默认模型", "Default model");
    subtitle.textContent = sessionLoading || modelsLoading
      ? omT("正在刷新…", "Refreshing…")
      : omT(`当前：${curText}`, `Current: ${curText}`);
    titleCol.append(title, subtitle);

    const actions = document.createElement("div");
    actions.className = "actions";

    const busyRefresh = sessionLoading || modelsLoading;
    const refreshBtn = document.createElement("button");
    refreshBtn.type = "button";
    refreshBtn.className = "btn";
    refreshBtn.disabled = busyRefresh;
    const iconSpan = document.createElement("span");
    iconSpan.textContent = "↻";
    if (busyRefresh) iconSpan.className = "spin";
    const textSpan = document.createElement("span");
    textSpan.textContent = busyRefresh ? omT("刷新中", "Refreshing") : omT("刷新", "Refresh");
    refreshBtn.append(iconSpan, textSpan);
    refreshBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (currentSessionId) {
        fetchSessionInfo(currentSessionId);
      }
      fetchModels(true);
    });

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-icon";
    closeBtn.setAttribute("aria-label", omT("关闭", "Close"));
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      setOpen(false);
    });

    actions.append(refreshBtn, closeBtn);
    header.append(titleCol, actions);
    card.append(header);

    const modelSection = renderModelSection();
    if (modelSection) {
      card.append(modelSection);
    }

    const footer = document.createElement("div");
    footer.className = "footer";
    const hint = document.createElement("span");
    hint.textContent = omT("仅在 Antigravity 会话显示 · 可拖动", "Shown only in Antigravity sessions · draggable");
    footer.append(hint);

    if (loadSavedPos()) {
      const resetPosBtn = document.createElement("button");
      resetPosBtn.type = "button";
      resetPosBtn.className = "link-btn";
      resetPosBtn.textContent = omT("重置位置", "Reset position");
      resetPosBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        savePos(null);
        applyDockPosition();
        renderCard();
      });
      footer.append(resetPosBtn);
    }
    card.append(footer);
    positionCard();
  }

  function setOpen(next) {
    open = Boolean(next) && shouldShowPill();
    renderCard();
    if (open && currentSessionId) {
      fetchSessionInfo(currentSessionId);
      fetchModels(false);
    }
  }

  async function fetchModels(forceRefresh) {
    if (isAuthRoute() || authBlocked) return;
    if (!forceRefresh && modelsData && modelsData.ok && Date.now() - modelsFetchMs < MODELS_TTL_MS) {
      return;
    }
    if (modelsLoading && !forceRefresh) return;
    modelsLoading = true;
    if (open) renderCard();
    try {
      const url = forceRefresh ? `${MODELS_URL}?refresh=1` : MODELS_URL;
      const resp = await fetch(url, {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (resp.status === 401 || resp.status === 403) {
        authBlocked = true;
        blockedPath = location.pathname;
        renderPill();
        return;
      }
      const body = await resp.json();
      modelsData = body;
      modelsFetchMs = Date.now();
    } catch (err) {
      if (!modelsData) {
        modelsData = {
          ok: false,
          error: err instanceof Error ? err.message : omT("加载模型失败", "Failed to load models"),
          models: [],
        };
      }
    } finally {
      modelsLoading = false;
      if (open) renderCard();
    }
  }

  async function fetchSessionInfo(sessionId) {
    if (!sessionId || isAuthRoute() || authBlocked) return;
    sessionLoading = true;
    if (open) renderCard();
    try {
      const resp = await fetch(
        `${SESSION_URL_PREFIX}/${encodeURIComponent(sessionId)}`,
        {
          credentials: "same-origin",
          cache: "no-store",
        }
      );
      if (resp.status === 401) {
        authBlocked = true;
        blockedPath = location.pathname;
        renderPill();
        return;
      }
      if (!resp.ok) {
        if (currentSessionId === sessionId) {
          sessionInfo = null;
        }
        return;
      }
      const body = await resp.json();
      if (currentSessionId !== sessionId) return;
      sessionInfo = body;
      if (body.current_model_id) {
        selectedModelId = body.current_model_id;
      }
      if (body.is_antigravity) {
        fetchModels(false);
      }
    } catch {
      // Ignore transient network errors when probing session context.
    } finally {
      sessionLoading = false;
      renderPill();
      if (open) renderCard();
    }
  }

  async function submitModelSwitch() {
    if (!currentSessionId || !selectedModelId || switching) return;
    const targetSessionId = currentSessionId;
    const targetModelId = selectedModelId;
    switching = true;
    switchNotice = null;
    if (open) renderCard();
    try {
      const resp = await fetch(
        `${SESSION_URL_PREFIX}/${encodeURIComponent(targetSessionId)}/model`,
        {
          method: "POST",
          credentials: "same-origin",
          cache: "no-store",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model: targetModelId }),
        }
      );
      const body = await resp.json().catch(() => ({}));
      if (currentSessionId !== targetSessionId) return;
      if (!resp.ok || body.ok === false) {
        const msg = body.error || body.detail || omT(`切换失败 (HTTP ${resp.status})`, `Switch failed (HTTP ${resp.status})`);
        switchNotice = { ok: false, text: msg };
      } else {
        const displayName = body.display_name || targetModelId;
        sessionInfo = {
          ...(sessionInfo || {}),
          is_antigravity: true,
          current_model: displayName,
          current_model_id: targetModelId,
          model_override: targetModelId,
          reported_model: body.mode === "live" ? displayName : sessionInfo?.reported_model,
        };
        selectedModelId = targetModelId;
        switchNotice = {
          ok: true,
          text: body.detail || omT(`已切换到 ${displayName}`, `Switched to ${displayName}`),
        };
        setTimeout(() => {
          if (currentSessionId === targetSessionId) {
            fetchSessionInfo(targetSessionId);
          }
        }, 800);
      }
    } catch (err) {
      switchNotice = {
        ok: false,
        text: err instanceof Error ? err.message : omT("网络请求失败", "Network request failed"),
      };
    } finally {
      switching = false;
      renderPill();
      if (open) renderCard();
    }
  }

  pill.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const dock = ensureDock();
    const rect = dock.getBoundingClientRect();
    dragState = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origLeft: rect.left,
      origTop: rect.top,
      moved: false,
    };
    try {
      pill.setPointerCapture(e.pointerId);
    } catch {}
  });

  pill.addEventListener("pointermove", (e) => {
    if (!dragState || e.pointerId !== dragState.pointerId) return;
    const dx = e.clientX - dragState.startX;
    const dy = e.clientY - dragState.startY;
    if (!dragState.moved && Math.hypot(dx, dy) > 5) {
      dragState.moved = true;
    }
    if (dragState.moved) {
      savePos({
        x: dragState.origLeft + dx,
        y: dragState.origTop + dy,
      });
      applyDockPosition();
    }
  });

  function finishDrag(e) {
    if (!dragState || e.pointerId !== dragState.pointerId) return;
    const wasMoved = dragState.moved;
    dragState = null;
    try {
      pill.releasePointerCapture(e.pointerId);
    } catch {}
    if (wasMoved) {
      suppressNextClick = true;
      const rect = ensureDock().getBoundingClientRect();
      savePos({ x: rect.left, y: rect.top });
    }
  }

  pill.addEventListener("pointerup", finishDrag);
  pill.addEventListener("pointercancel", finishDrag);

  pill.addEventListener("click", (e) => {
    e.stopPropagation();
    if (suppressNextClick) {
      suppressNextClick = false;
      return;
    }
    setOpen(!open);
  });

  document.addEventListener("click", (e) => {
    if (!open) return;
    const path = typeof e.composedPath === "function" ? e.composedPath() : [];
    if (!path.includes(slotHost) && !path.includes(overlayHost)) {
      setOpen(false);
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && open) {
      setOpen(false);
    }
  });

  window.addEventListener("resize", () => {
    applyDockPosition();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && !isAuthRoute() && !authBlocked) {
      if (open && currentSessionId) {
        fetchSessionInfo(currentSessionId);
      }
    }
  });

  function checkRouteChange() {
    const cur = location.pathname + location.search;
    const nextSessionId = extractSessionId();
    const sessionChanged = nextSessionId !== currentSessionId;
    if (sessionChanged) {
      currentSessionId = nextSessionId;
      sessionInfo = null;
      selectedModelId = "";
      switchNotice = null;
      open = false;
      if (!isAuthRoute() && !authBlocked && currentSessionId) {
        fetchSessionInfo(currentSessionId);
      }
    }
    if (cur !== lastHref) {
      lastHref = cur;
      if (!isAuthRoute() && authBlocked && blockedPath !== location.pathname) {
        authBlocked = false;
        blockedPath = null;
        if (currentSessionId) fetchSessionInfo(currentSessionId);
      } else {
        renderPill();
        if (open) renderCard();
      }
    } else if (sessionChanged) {
      renderPill();
    }
  }

  window.addEventListener("popstate", checkRouteChange);

  const origPushState = history.pushState;
  history.pushState = function (...args) {
    const ret = origPushState.apply(this, args);
    checkRouteChange();
    return ret;
  };
  const origReplaceState = history.replaceState;
  history.replaceState = function (...args) {
    const ret = origReplaceState.apply(this, args);
    checkRouteChange();
    return ret;
  };

  function init() {
    ensureDock();
    renderPill();
    if (!isAuthRoute() && currentSessionId) {
      fetchSessionInfo(currentSessionId);
    }
    if (typeof MutationObserver === "function" && document.body) {
      let rafPending = false;
      const obs = new MutationObserver(() => {
        if (rafPending || loadSavedPos()) return;
        rafPending = true;
        requestAnimationFrame(() => {
          rafPending = false;
          applyDockPosition();
        });
      });
      obs.observe(document.body, { childList: true, subtree: true });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
"""

MODEL_SWITCHER_WIDGET_BYTES = MODEL_SWITCHER_WIDGET_JS.encode("utf-8")
MODEL_SWITCHER_WIDGET_ETAG = f'"{hashlib.sha256(MODEL_SWITCHER_WIDGET_BYTES).hexdigest()}"'
