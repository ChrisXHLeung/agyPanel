"""Self-contained Shadow DOM frontend widget for the Swarm & Subagent drawer."""

from __future__ import annotations

import hashlib

SWARM_WIDGET_JS = r"""(() => {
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
  if (window.__OM_PLUGIN_AGY_SWARM_PANEL__) return;
  window.__OM_PLUGIN_AGY_SWARM_PANEL__ = true;

  const BASE_PATH = (typeof window.__OMNIGENT_BASE_PATH__ === "string"
    ? window.__OMNIGENT_BASE_PATH__
    : "").replace(/\/+$/, "");
  const SWARM_URL = `${BASE_PATH}/v1/usage/swarm`;
  const DOCK_ID = "omnigent-omplugin-dock";
  const SLOT_ID = "om-plugin-slot-agy-swarm-panel";
  const OVERLAY_ID = "om-plugin-overlay-agy-swarm-panel";
  const POS_STORAGE_KEY = "omnigent:omplugin-dock-pos";
  const SWARM_OPEN_POLL_MS = 5000;
  const SWARM_BG_POLL_MS = 15000;

  let currentSessionId = extractSessionId();
  let authBlocked = false;
  let swarmOpen = false;
  let swarmScope = currentSessionId ? "session" : "global";
  let swarmInspectSessionId = null;
  let swarmSubTab = "overview";
  let swarmActiveOnly = false;
  let swarmAutoRefresh = true;
  let swarmData = null;
  let swarmLoading = false;
  let swarmLastFetchMs = 0;
  let lastHref = location.pathname + location.search;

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

  function ensureSharedDock() {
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

    if (window.__OMNIGENT_OMPLUGIN_DOCK__) {
      return { dock, controller: window.__OMNIGENT_OMPLUGIN_DOCK__ };
    }

    let customPos = loadSavedPos();
    let dragState = null;
    let suppressNextClick = false;

    function applyDockPosition() {
      const target = document.getElementById(DOCK_ID);
      if (!target) return;
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const rect = target.getBoundingClientRect();
      const w = Math.max(rect.width || 90, 48);
      const h = Math.max(rect.height || 30, 30);

      if (customPos) {
        const x = Math.max(8, Math.min(vw - w - 8, customPos.x));
        const y = Math.max(8, Math.min(vh - h - 8, customPos.y));
        target.style.left = `${x}px`;
        target.style.top = `${y}px`;
        target.style.right = "auto";
        target.style.bottom = "auto";
        return;
      }

      const sRect = desktopSidebarRect();
      if (sRect) {
        const x = Math.max(8, Math.min(vw - w - 8, sRect.left + 12));
        const y = Math.max(8, Math.min(vh - h - 8, sRect.bottom - h - 56));
        target.style.left = `${x}px`;
        target.style.top = `${y}px`;
        target.style.right = "auto";
        target.style.bottom = "auto";
      } else {
        target.style.left = "auto";
        target.style.top = "auto";
        target.style.right = "14px";
        target.style.bottom = "14px";
      }
    }

    if (!dock.dataset.omDockInit) {
      dock.dataset.omDockInit = "1";

      dock.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        const rect = dock.getBoundingClientRect();
        dragState = {
          pointerId: e.pointerId,
          startX: e.clientX,
          startY: e.clientY,
          origLeft: rect.left,
          origTop: rect.top,
          moved: false,
        };
      });

      window.addEventListener("pointermove", (e) => {
        if (!dragState || e.pointerId !== dragState.pointerId) return;
        const dx = e.clientX - dragState.startX;
        const dy = e.clientY - dragState.startY;
        if (!dragState.moved && Math.hypot(dx, dy) > 5) {
          dragState.moved = true;
        }
        if (dragState.moved) {
          customPos = {
            x: dragState.origLeft + dx,
            y: dragState.origTop + dy,
          };
          applyDockPosition();
        }
      });

      function finishDrag(e) {
        if (!dragState || e.pointerId !== dragState.pointerId) return;
        const wasMoved = dragState.moved;
        dragState = null;
        if (wasMoved) {
          suppressNextClick = true;
          const rect = dock.getBoundingClientRect();
          customPos = { x: rect.left, y: rect.top };
          savePos(customPos);
        }
      }

      window.addEventListener("pointerup", finishDrag);
      window.addEventListener("pointercancel", finishDrag);

      dock.addEventListener(
        "click",
        (e) => {
          if (suppressNextClick) {
            suppressNextClick = false;
            e.stopPropagation();
            e.preventDefault();
          }
        },
        true
      );

      window.addEventListener("resize", () => {
        applyDockPosition();
      });

      if (typeof MutationObserver === "function" && document.body) {
        let rafPending = false;
        const obs = new MutationObserver(() => {
          if (rafPending || customPos) return;
          rafPending = true;
          requestAnimationFrame(() => {
            rafPending = false;
            applyDockPosition();
          });
        });
        obs.observe(document.body, { childList: true, subtree: true });
      }
    }

    const controller = {
      reposition: applyDockPosition,
      hasCustomPos: () => Boolean(loadSavedPos()),
      resetPosition: () => {
        customPos = null;
        savePos(null);
        applyDockPosition();
      },
    };
    window.__OMNIGENT_OMPLUGIN_DOCK__ = controller;
    applyDockPosition();
    return { dock, controller };
  }

  const slotHost = document.getElementById(SLOT_ID) || document.createElement("div");
  slotHost.id = SLOT_ID;
  slotHost.style.display = "inline-flex";
  slotHost.style.alignItems = "center";
  const slotShadow = slotHost.shadowRoot || slotHost.attachShadow({ mode: "open" });
  slotShadow.textContent = "";

  const slotStyle = document.createElement("style");
  slotStyle.textContent = `
    :host {
      all: initial;
      display: inline-flex;
      align-items: center;
      font-family: var(--font-sans, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
      color: var(--foreground, #18181b);
    }
    *, *::before, *::after {
      box-sizing: border-box;
    }
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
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
      transition: border-color 0.15s ease, background-color 0.15s ease, transform 0.12s ease;
      max-width: calc(100vw - 24px);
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
      background: var(--muted-foreground, #8e99a4);
    }
    .pulse-dot {
      width: 6px;
      height: 6px;
      border-radius: 9999px;
      flex: 0 0 auto;
      background: var(--status-green, #2ea65c);
      animation: omSwarmPulse 1.5s ease-in-out infinite;
    }
    @keyframes omSwarmPulse {
      0%, 100% { opacity: 1; transform: scale(1); }
      50% { opacity: 0.45; transform: scale(0.8); }
    }
    .swarm-count {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 16px;
      height: 16px;
      padding: 0 5px;
      border-radius: 9999px;
      font-size: 10.5px;
      font-weight: 600;
      background: var(--muted, rgba(120, 120, 130, 0.16));
      color: var(--muted-foreground, #71717a);
    }
    .swarm-count.live {
      background: rgba(46, 166, 92, 0.18);
      color: var(--status-green, #2ea65c);
    }
    @media (prefers-color-scheme: dark) {
      .pill {
        background: var(--card, rgba(24, 24, 27, 0.92));
        color: var(--foreground, #f4f4f5);
      }
    }
  `;

  const swarmPill = document.createElement("button");
  swarmPill.type = "button";
  swarmPill.className = "pill";
  swarmPill.setAttribute("aria-expanded", "false");
  swarmPill.setAttribute("aria-label", omT("Swarm 子代理分工面板", "Swarm subagent panel"));

  const swarmDot = document.createElement("span");
  swarmDot.className = "dot";
  const swarmPillLabel = document.createElement("span");
  swarmPillLabel.textContent = "Swarm";
  const swarmPillCount = document.createElement("span");
  swarmPillCount.className = "swarm-count";
  swarmPillCount.style.display = "none";

  swarmPill.append(swarmDot, swarmPillLabel, swarmPillCount);
  slotShadow.append(slotStyle, swarmPill);

  const overlayHost = document.getElementById(OVERLAY_ID) || document.createElement("div");
  overlayHost.id = OVERLAY_ID;
  const overlayShadow = overlayHost.shadowRoot || overlayHost.attachShadow({ mode: "open" });
  overlayShadow.textContent = "";

  const overlayStyle = document.createElement("style");
  overlayStyle.textContent = `
    :host {
      all: initial;
      font-family: var(--font-sans, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
      color: var(--foreground, #18181b);
    }
    *, *::before, *::after {
      box-sizing: border-box;
    }
    .drawer {
      position: fixed;
      top: 0;
      right: 0;
      bottom: 0;
      width: 420px;
      max-width: 100vw;
      z-index: 62;
      display: none;
      flex-direction: column;
      border-left: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      background: var(--popover, var(--card, #ffffff));
      color: var(--popover-foreground, var(--foreground, #18181b));
      box-shadow: -12px 0 40px -12px rgba(0, 0, 0, 0.32);
      backdrop-filter: blur(18px);
      -webkit-backdrop-filter: blur(18px);
      font-size: 12.5px;
    }
    .drawer.open {
      display: flex;
    }
    .drawer-head {
      padding: 12px 14px 10px;
      border-bottom: 1px solid var(--border, rgba(120, 120, 130, 0.2));
      display: flex;
      flex-direction: column;
      gap: 9px;
      flex: 0 0 auto;
    }
    .drawer-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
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
    .btn-icon {
      width: 26px;
      padding: 0;
      font-size: 14px;
      line-height: 1;
    }
    .drawer-tabs {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .seg {
      display: inline-flex;
      padding: 2px;
      border-radius: 8px;
      background: var(--muted, rgba(120, 120, 130, 0.12));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.16));
      gap: 2px;
    }
    .seg-btn {
      border: none;
      background: transparent;
      color: var(--muted-foreground, #71717a);
      padding: 4px 10px;
      border-radius: 6px;
      font-size: 11.5px;
      font-weight: 500;
      cursor: pointer;
    }
    .seg-btn.active {
      background: var(--card, #ffffff);
      color: var(--foreground, #18181b);
      box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
    }
    .drawer-body {
      flex: 1 1 auto;
      overflow-y: auto;
      padding: 12px 14px 18px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .banner {
      padding: 6px 8px;
      border-radius: 8px;
      font-size: 11px;
      line-height: 1.35;
      background: rgba(212, 151, 42, 0.14);
      border: 1px solid rgba(212, 151, 42, 0.35);
      color: var(--foreground, inherit);
    }
    .banner.err {
      background: rgba(240, 72, 88, 0.14);
      border-color: rgba(240, 72, 88, 0.35);
    }
    .stats-bar {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 6px;
    }
    .stat-box {
      padding: 7px 8px;
      border-radius: 8px;
      background: var(--muted, rgba(120, 120, 130, 0.08));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.16));
      display: flex;
      flex-direction: column;
      gap: 2px;
    }
    .stat-val {
      font-size: 14px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .stat-lbl {
      font-size: 10.5px;
      color: var(--muted-foreground, #71717a);
    }
    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }
    .sub-card {
      padding: 9px 10px;
      border-radius: 9px;
      background: var(--muted, rgba(120, 120, 130, 0.08));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.18));
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .sub-card.clickable {
      cursor: pointer;
      transition: border-color 0.12s ease, background-color 0.12s ease;
    }
    .sub-card.clickable:hover {
      border-color: var(--muted-foreground, rgba(120, 120, 130, 0.45));
    }
    .sub-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .sub-role {
      font-size: 12.5px;
      font-weight: 600;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .sub-badges {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      flex: 0 0 auto;
    }
    .st-badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 7px;
      border-radius: 9999px;
      font-size: 10.5px;
      font-weight: 500;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.22));
      color: var(--muted-foreground, #71717a);
      background: rgba(120, 120, 130, 0.08);
    }
    .st-badge.working {
      color: var(--status-green, #2ea65c);
      border-color: rgba(46, 166, 92, 0.35);
      background: rgba(46, 166, 92, 0.12);
    }
    .st-badge.blocked {
      color: var(--status-yellow, #d4972a);
      border-color: rgba(212, 151, 42, 0.35);
      background: rgba(212, 151, 42, 0.14);
    }
    .st-badge.waiting {
      color: var(--status-blue, #3b8ff5);
      border-color: rgba(59, 143, 245, 0.35);
      background: rgba(59, 143, 245, 0.12);
    }
    .st-badge.failed {
      color: var(--status-red, #f04858);
      border-color: rgba(240, 72, 88, 0.35);
      background: rgba(240, 72, 88, 0.12);
    }
    .pulse-dot {
      width: 6px;
      height: 6px;
      border-radius: 9999px;
      background: var(--status-green, #2ea65c);
      animation: omDrawerPulse 1.5s ease-in-out infinite;
    }
    @keyframes omDrawerPulse {
      0%, 100% { opacity: 1; transform: scale(1); }
      50% { opacity: 0.45; transform: scale(0.8); }
    }
    .sub-task {
      font-size: 11.5px;
      line-height: 1.4;
      color: var(--foreground, inherit);
      word-break: break-word;
    }
    .sub-act {
      font-size: 11px;
      line-height: 1.38;
      color: var(--muted-foreground, #71717a);
      word-break: break-word;
    }
    .sub-err {
      font-size: 11px;
      line-height: 1.35;
      color: var(--status-red, #f04858);
    }
    .sub-meta {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 10.5px;
      color: var(--muted-foreground, #71717a);
    }
    .sub-link {
      color: var(--status-blue, #3b8ff5);
      text-decoration: none;
      font-weight: 500;
    }
    .sub-link:hover {
      text-decoration: underline;
    }
    .thread-group {
      display: flex;
      flex-direction: column;
      gap: 6px;
      padding: 8px 9px;
      border-radius: 9px;
      border: 1px dashed var(--border, rgba(120, 120, 130, 0.28));
    }
    .thread-title {
      font-size: 12px;
      font-weight: 600;
    }
    .thread-goal {
      font-size: 11px;
      color: var(--muted-foreground, #71717a);
      margin-bottom: 2px;
    }
    .mention {
      display: inline-block;
      padding: 0 4px;
      border-radius: 4px;
      background: rgba(59, 143, 245, 0.14);
      color: var(--status-blue, #3b8ff5);
      font-weight: 500;
    }
    .role-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
    }
    .role-chip {
      padding: 1px 6px;
      border-radius: 6px;
      font-size: 10.5px;
      background: rgba(120, 120, 130, 0.12);
      color: var(--foreground, inherit);
    }
    .empty {
      padding: 12px 4px;
      text-align: center;
      color: var(--muted-foreground, #71717a);
      font-size: 12px;
    }
    .drawer-foot {
      padding: 8px 14px;
      border-top: 1px solid var(--border, rgba(120, 120, 130, 0.16));
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 10.5px;
      color: var(--muted-foreground, #71717a);
      flex: 0 0 auto;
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
      .drawer {
        background: var(--popover, var(--card, #18181b));
        color: var(--popover-foreground, var(--foreground, #f4f4f5));
      }
      .seg-btn.active {
        background: var(--card, #27272a);
        color: var(--foreground, #f4f4f5);
      }
    }
  `;

  const drawer = document.createElement("aside");
  drawer.className = "drawer";
  drawer.setAttribute("aria-label", omT("Swarm 子代理分工面板", "Swarm subagent panel"));
  overlayShadow.append(overlayStyle, drawer);

  let dockController = null;

  function mountHosts() {
    if (!document.body) return;
    const ensured = ensureSharedDock();
    dockController = ensured.controller;
    if (!ensured.dock.contains(slotHost)) {
      ensured.dock.appendChild(slotHost);
    }
    if (!document.body.contains(overlayHost)) {
      document.body.appendChild(overlayHost);
    }
    dockController.reposition();
  }

  function formatRelativeUpdate(iso) {
    if (!iso) return omT("尚未获取", "Not fetched yet");
    const ms = Date.parse(iso);
    if (Number.isNaN(ms)) return omT("未知", "Unknown");
    const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    if (diffSec < 45) return omT("刚刚更新", "Updated just now");
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return omT(`${mins} 分钟前更新`, `Updated ${mins} min ago`);
    const hours = Math.floor(mins / 60);
    return omT(`${hours} 小时前更新`, `Updated ${hours} h ago`);
  }

  function formatEpochRelative(ts) {
    if (!ts) return "";
    const ms = typeof ts === "number" ? (ts < 1e12 ? ts * 1000 : ts) : Date.parse(String(ts));
    if (Number.isNaN(ms)) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
    if (diffSec < 60) return omT("刚刚", "just now");
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return omT(`${mins}m 前`, `${mins}m ago`);
    const hours = Math.floor(mins / 60);
    if (hours < 24) return omT(`${hours}h 前`, `${hours}h ago`);
    const days = Math.floor(hours / 24);
    return omT(`${days}d 前`, `${days}d ago`);
  }

  function statusBadgeLabel(st) {
    switch (st) {
      case "working": return omT("运行中", "Running");
      case "blocked": return omT("待确认/阻塞", "Awaiting input/blocked");
      case "waiting": return omT("等待中", "Waiting");
      case "failed": return omT("失败", "Failed");
      case "killed": return omT("已终止", "Terminated");
      case "done": return omT("已完成", "Done");
      default: return st || omT("未知", "Unknown");
    }
  }

  function statusBadgeEl(st) {
    const span = document.createElement("span");
    const cls = st === "working" || st === "blocked" || st === "waiting" || st === "failed" ? st : "";
    span.className = `st-badge ${cls}`.trim();
    if (st === "working") {
      const p = document.createElement("span");
      p.className = "pulse-dot";
      span.append(p);
    }
    const t = document.createElement("span");
    t.textContent = statusBadgeLabel(st);
    span.append(t);
    return span;
  }

  function renderMentionText(container, text) {
    const str = String(text || "");
    const re = /(@[A-Za-z0-9_-]+)/g;
    let lastIdx = 0;
    let match;
    while ((match = re.exec(str)) !== null) {
      if (match.index > lastIdx) {
        container.append(document.createTextNode(str.slice(lastIdx, match.index)));
      }
      const chip = document.createElement("span");
      chip.className = "mention";
      chip.textContent = match[1];
      container.append(chip);
      lastIdx = re.lastIndex;
    }
    if (lastIdx < str.length) {
      container.append(document.createTextNode(str.slice(lastIdx)));
    }
  }

  function renderPill() {
    if (authBlocked || isAuthRoute()) {
      slotHost.style.display = "none";
      swarmOpen = false;
      drawer.classList.remove("open");
      swarmPill.setAttribute("aria-expanded", "false");
      return;
    }
    slotHost.style.display = "inline-flex";

    const activeCnt = Number(swarmData?.active_count || 0);
    const totalCnt = Number(swarmData?.total_count || 0);
    swarmPill.classList.toggle("active", swarmOpen);
    swarmPill.setAttribute("aria-expanded", String(swarmOpen));

    if (activeCnt > 0) {
      swarmDot.className = "pulse-dot";
      swarmPillCount.textContent = String(activeCnt);
      swarmPillCount.className = "swarm-count live";
      swarmPillCount.style.display = "inline-flex";
      swarmPill.title = omT(`${activeCnt} 个子代理正在运行`, `${activeCnt} subagent(s) running`);
    } else if (totalCnt > 0) {
      swarmDot.className = "dot";
      swarmPillCount.textContent = String(totalCnt);
      swarmPillCount.className = "swarm-count";
      swarmPillCount.style.display = "inline-flex";
      swarmPill.title = omT(`共 ${totalCnt} 个子代理/分工记录`, `${totalCnt} subagent/assignment record(s)`);
    } else {
      swarmDot.className = "dot";
      swarmPillCount.style.display = "none";
      swarmPill.title = omT("打开 Swarm 子代理分工面板", "Open Swarm subagent panel");
    }

    if (dockController) {
      dockController.reposition();
    }
  }

  function renderSwarmMemberCard(m) {
    const cardEl = document.createElement("div");
    cardEl.className = "sub-card";

    const top = document.createElement("div");
    top.className = "sub-top";
    const nameEl = document.createElement("span");
    nameEl.className = "sub-role";
    nameEl.textContent = m.name + (m.role && m.role !== "worker" ? ` · ${m.role}` : "");
    nameEl.title = nameEl.textContent;

    const badges = document.createElement("div");
    badges.className = "sub-badges";
    if (m.unread > 0) {
      const u = document.createElement("span");
      u.className = "st-badge blocked";
      u.textContent = omT(`未读 ${m.unread}`, `${m.unread} unread`);
      badges.append(u);
    }
    badges.append(statusBadgeEl(m.status));
    top.append(nameEl, badges);
    cardEl.append(top);

    if (m.task) {
      const taskEl = document.createElement("div");
      taskEl.className = "sub-task";
      taskEl.textContent = omT(`职责：${m.task}`, `Task: ${m.task}`);
      cardEl.append(taskEl);
    }
    if (m.activity) {
      const actEl = document.createElement("div");
      actEl.className = "sub-act";
      actEl.textContent = m.activity;
      cardEl.append(actEl);
    }

    const meta = document.createElement("div");
    meta.className = "sub-meta";
    const leftParts = [];
    if (m.model) leftParts.push(m.model);
    if (m.step_count > 0) leftParts.push(omT(`${m.step_count} 步`, `${m.step_count} steps`));
    if (m.updated_at) leftParts.push(formatEpochRelative(m.updated_at));
    const leftSpan = document.createElement("span");
    leftSpan.textContent = leftParts.join(" · ") || (m.wake_mode ? omT(`唤醒: ${m.wake_mode}`, `Wake: ${m.wake_mode}`) : "");
    meta.append(leftSpan);
    cardEl.append(meta);
    return cardEl;
  }

  function renderSubagentCard(sub) {
    const cardEl = document.createElement("div");
    cardEl.className = "sub-card";
    if (sub.depth > 1) {
      cardEl.style.marginLeft = `${Math.min(24, (sub.depth - 1) * 12)}px`;
    }

    const top = document.createElement("div");
    top.className = "sub-top";

    const roleEl = document.createElement("span");
    roleEl.className = "sub-role";
    roleEl.textContent = sub.role || "Subagent";
    roleEl.title = sub.role || "Subagent";

    const badges = document.createElement("div");
    badges.className = "sub-badges";
    if (sub.agent_type) {
      const typeBadge = document.createElement("span");
      typeBadge.className = "st-badge";
      typeBadge.textContent = sub.agent_type;
      badges.append(typeBadge);
    }
    badges.append(statusBadgeEl(sub.status));
    top.append(roleEl, badges);
    cardEl.append(top);

    if (sub.task_summary) {
      const taskEl = document.createElement("div");
      taskEl.className = "sub-task";
      taskEl.textContent = sub.task_summary;
      cardEl.append(taskEl);
    }
    if (sub.latest_activity && sub.latest_activity !== sub.task_summary) {
      const actEl = document.createElement("div");
      actEl.className = "sub-act";
      actEl.textContent = sub.latest_activity;
      cardEl.append(actEl);
    }
    if (sub.blocked_on) {
      const blkEl = document.createElement("div");
      blkEl.className = "sub-err";
      blkEl.textContent = omT(`阻塞原因：${sub.blocked_on}`, `Blocked on: ${sub.blocked_on}`);
      cardEl.append(blkEl);
    }

    const meta = document.createElement("div");
    meta.className = "sub-meta";
    const metaParts = [];
    if (sub.model) metaParts.push(sub.model);
    if (typeof sub.cost_usd === "number" && sub.cost_usd > 0) {
      metaParts.push(`$${sub.cost_usd.toFixed(2)}`);
    }
    if (sub.updated_at) metaParts.push(formatEpochRelative(sub.updated_at));
    const leftSpan = document.createElement("span");
    leftSpan.textContent = metaParts.join(" · ");

    const link = document.createElement("a");
    link.className = "sub-link";
    link.href = `${BASE_PATH}/c/${encodeURIComponent(sub.id)}`;
    link.textContent = omT("查看会话 →", "View session →");

    meta.append(leftSpan, link);
    cardEl.append(meta);
    return cardEl;
  }

  function renderSessionSwarmBody(body, d) {
    const inspectId = swarmInspectSessionId;
    if (inspectId) {
      const navRow = document.createElement("div");
      navRow.className = "toolbar";
      const backBtn = document.createElement("button");
      backBtn.type = "button";
      backBtn.className = "btn";
      backBtn.textContent = omT("← 返回全局", "← Back to global");
      backBtn.addEventListener("click", () => {
        swarmInspectSessionId = null;
        fetchSwarm(true);
      });
      const openLink = document.createElement("a");
      openLink.className = "sub-link";
      openLink.href = `${BASE_PATH}/c/${encodeURIComponent(d?.root_session_id || inspectId)}`;
      openLink.textContent = omT("打开会话 →", "Open session →");
      navRow.append(backBtn, openLink);
      body.append(navRow);
    }

    if (!d || !d.has_data) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = currentSessionId || inspectId
        ? omT("该会话暂无 Swarm 或子代理分工记录", "No Swarm or subagent records for this session")
        : omT("当前不在会话页，可切换至全局近期查看", "Not on a session page; switch to Global recent to browse");
      body.append(empty);

      if (!inspectId && swarmScope === "session") {
        const goGlobal = document.createElement("button");
        goGlobal.type = "button";
        goGlobal.className = "btn";
        goGlobal.style.alignSelf = "center";
        goGlobal.textContent = omT("查看全局近期子代理", "View recent subagents globally");
        goGlobal.addEventListener("click", () => {
          swarmScope = "global";
          swarmInspectSessionId = null;
          fetchSwarm(true);
        });
        body.append(goGlobal);
      }
      return;
    }

    const ns = d.native_swarm;
    const tree = d.subagent_tree;
    const sc = ns?.counts || {};
    const tc = tree?.counts || {};

    const workingCnt = Number(sc.working || 0) + Number(tc.working || 0);
    const waitBlkCnt = Number(sc.waiting || 0) + Number(tc.waiting || 0) + Number(tc.blocked || 0);
    const doneCnt = Number(sc.killed || 0) + Number(tc.done || 0);
    const failedCnt = Number(tc.failed || 0);

    const statsBar = document.createElement("div");
    statsBar.className = "stats-bar";
    for (const [val, lbl] of [
      [workingCnt, omT("运行中", "Running")],
      [waitBlkCnt, omT("等待/阻塞", "Waiting/blocked")],
      [doneCnt, omT("已完成", "Done")],
      [failedCnt, omT("异常", "Errors")],
    ]) {
      const box = document.createElement("div");
      box.className = "stat-box";
      const vEl = document.createElement("span");
      vEl.className = "stat-val";
      vEl.textContent = String(val);
      const lEl = document.createElement("span");
      lEl.className = "stat-lbl";
      lEl.textContent = lbl;
      box.append(vEl, lEl);
      statsBar.append(box);
    }
    body.append(statsBar);

    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";

    if (ns) {
      const subSeg = document.createElement("div");
      subSeg.className = "seg";
      for (const [key, label] of [
        ["overview", omT("分工总览", "Overview")],
        ["board", omT(`留言板 (${ns.board_total || 0})`, `Board (${ns.board_total || 0})`)],
      ]) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = `seg-btn ${swarmSubTab === key ? "active" : ""}`.trim();
        b.textContent = label;
        b.addEventListener("click", () => {
          swarmSubTab = key;
          renderDrawer();
        });
        subSeg.append(b);
      }
      toolbar.append(subSeg);
    } else {
      const lbl = document.createElement("span");
      lbl.className = "subtitle";
      lbl.textContent = omT(`共 ${tc.total || 0} 个子代理`, `${tc.total || 0} subagent(s) total`);
      toolbar.append(lbl);
    }

    const filterBtn = document.createElement("button");
    filterBtn.type = "button";
    filterBtn.className = "btn";
    filterBtn.textContent = swarmActiveOnly ? omT("显示全部", "Show all") : omT("仅看活跃", "Active only");
    filterBtn.addEventListener("click", () => {
      swarmActiveOnly = !swarmActiveOnly;
      renderDrawer();
    });
    toolbar.append(filterBtn);
    body.append(toolbar);

    if (ns && swarmSubTab === "board") {
      const posts = Array.isArray(ns.board) ? [...ns.board].reverse() : [];
      if (posts.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = omT("留言板暂无消息", "No messages on the board yet");
        body.append(empty);
      } else {
        for (const p of posts) {
          const cardEl = document.createElement("div");
          cardEl.className = "sub-card";
          const top = document.createElement("div");
          top.className = "sub-top";
          const ag = document.createElement("span");
          ag.className = "sub-role";
          ag.textContent = `#${p.seq} ${p.agent}`;
          const tm = document.createElement("span");
          tm.className = "subtitle";
          tm.textContent = formatEpochRelative(p.time);
          top.append(ag, tm);

          const txt = document.createElement("div");
          txt.className = "sub-task";
          renderMentionText(txt, p.text);
          cardEl.append(top, txt);
          body.append(cardEl);
        }
      }
      return;
    }

    if (ns) {
      if (ns.goal && (ns.goal.title || ns.goal.line)) {
        const goalBox = document.createElement("div");
        goalBox.className = "sub-card";
        const gt = document.createElement("div");
        gt.className = "sub-role";
        gt.textContent = omT(`Swarm 目标：${ns.goal.title || ns.title}`, `Swarm goal: ${ns.goal.title || ns.title}`);
        goalBox.append(gt);
        if (ns.goal.line) {
          const gl = document.createElement("div");
          gl.className = "sub-act";
          gl.textContent = ns.goal.line;
          goalBox.append(gl);
        }
        body.append(goalBox);
      }

      const members = Array.isArray(ns.members) ? ns.members : [];
      const visibleMembers = swarmActiveOnly
        ? members.filter((m) => m.status === "working" || m.status === "waiting")
        : members;
      const byName = new Map(visibleMembers.map((m) => [m.name, m]));
      const assigned = new Set();

      for (const t of ns.threads || []) {
        const tMembers = (t.tasks || []).map((name) => byName.get(name)).filter(Boolean);
        if (tMembers.length === 0) continue;
        const grp = document.createElement("div");
        grp.className = "thread-group";
        const tt = document.createElement("div");
        tt.className = "thread-title";
        tt.textContent = t.title || t.id;
        grp.append(tt);
        if (t.goal) {
          const tg = document.createElement("div");
          tg.className = "thread-goal";
          tg.textContent = t.goal;
          grp.append(tg);
        }
        for (const m of tMembers) {
          assigned.add(m.name);
          grp.append(renderSwarmMemberCard(m));
        }
        body.append(grp);
      }

      const unassigned = visibleMembers.filter((m) => !assigned.has(m.name));
      for (const m of unassigned) {
        body.append(renderSwarmMemberCard(m));
      }
    }

    if (tree && Array.isArray(tree.subagents) && tree.subagents.length > 0) {
      if (tree.root) {
        const rootCard = document.createElement("div");
        rootCard.className = "sub-card";
        const rTop = document.createElement("div");
        rTop.className = "sub-top";
        const rTitle = document.createElement("span");
        rTitle.className = "sub-role";
        rTitle.textContent = omT(`主代理：${tree.root.title}`, `Main agent: ${tree.root.title}`);
        rTitle.title = tree.root.title;
        const rBadge = document.createElement("span");
        rBadge.className = "st-badge";
        rBadge.textContent = tree.root.model || "Coordinator";
        rTop.append(rTitle, rBadge);
        rootCard.append(rTop);
        body.append(rootCard);
      }

      const subs = swarmActiveOnly
        ? tree.subagents.filter(
            (s) => s.status === "working" || s.status === "blocked" || s.status === "waiting"
          )
        : tree.subagents;
      if (subs.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = omT("当前没有活跃中的子代理", "No active subagents");
        body.append(empty);
      } else {
        for (const sub of subs) {
          body.append(renderSubagentCard(sub));
        }
      }
    }
  }

  function renderGlobalSwarmBody(body, d) {
    const sessions = Array.isArray(d?.sessions) ? d.sessions : [];
    if (sessions.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = swarmLoading ? omT("正在加载全局子代理记录…", "Loading global subagent records…") : omT("近期暂无包含 Swarm 或子代理的会话", "No recent sessions with Swarm or subagents");
      body.append(empty);
      return;
    }

    for (const s of sessions) {
      const cardEl = document.createElement("div");
      cardEl.className = "sub-card clickable";
      cardEl.addEventListener("click", () => {
        swarmInspectSessionId = s.id;
        swarmSubTab = "overview";
        fetchSwarm(true);
      });

      const top = document.createElement("div");
      top.className = "sub-top";
      const title = document.createElement("span");
      title.className = "sub-role";
      title.textContent = s.swarm_title || s.title || "Untitled";
      title.title = s.title || "";

      const badges = document.createElement("div");
      badges.className = "sub-badges";
      const modeBadge = document.createElement("span");
      modeBadge.className = "st-badge";
      modeBadge.textContent = s.mode === "both" ? "Swarm+Sub" : s.mode === "swarm" ? "Swarm" : "Subagents";
      badges.append(modeBadge);

      const cntBadge = document.createElement("span");
      cntBadge.className = `st-badge ${s.active_count > 0 ? "working" : ""}`.trim();
      cntBadge.textContent = s.active_count > 0 ? omT(`${s.active_count}/${s.total_count} 活跃`, `${s.active_count}/${s.total_count} active`) : omT(`共 ${s.total_count}`, `${s.total_count} total`);
      badges.append(cntBadge);

      top.append(title, badges);
      cardEl.append(top);

      if (Array.isArray(s.preview_roles) && s.preview_roles.length > 0) {
        const chips = document.createElement("div");
        chips.className = "role-chips";
        for (const r of s.preview_roles) {
          const c = document.createElement("span");
          c.className = "role-chip";
          c.textContent = r;
          chips.append(c);
        }
        cardEl.append(chips);
      }

      const meta = document.createElement("div");
      meta.className = "sub-meta";
      const timeEl = document.createElement("span");
      timeEl.textContent = omT(`更新于 ${formatEpochRelative(s.updated_at)}`, `Updated ${formatEpochRelative(s.updated_at)}`);
      const inspectHint = document.createElement("span");
      inspectHint.className = "sub-link";
      inspectHint.textContent = omT("展开分工 →", "Expand →");
      meta.append(timeEl, inspectHint);
      cardEl.append(meta);

      body.append(cardEl);
    }
  }

  function renderDrawer() {
    const visible = swarmOpen && !authBlocked && !isAuthRoute();
    drawer.classList.toggle("open", visible);
    if (!visible) return;

    const prevBody = drawer.querySelector(".drawer-body");
    const prevScroll = prevBody ? prevBody.scrollTop : 0;

    drawer.textContent = "";

    const head = document.createElement("div");
    head.className = "drawer-head";

    const top = document.createElement("div");
    top.className = "drawer-top";

    const titleCol = document.createElement("div");
    titleCol.className = "title-col";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = omT("Swarm · 子代理分工", "Swarm · Subagents");
    const sub = document.createElement("div");
    sub.className = "subtitle";
    sub.textContent = swarmLoading
      ? omT("正在同步…", "Syncing…")
      : formatRelativeUpdate(swarmData?.fetched_at);
    titleCol.append(title, sub);

    const actions = document.createElement("div");
    actions.className = "actions";

    const autoBtn = document.createElement("button");
    autoBtn.type = "button";
    autoBtn.className = "btn";
    autoBtn.textContent = swarmAutoRefresh ? omT("自动 5s: 开", "Auto 5s: on") : omT("自动 5s: 关", "Auto 5s: off");
    autoBtn.addEventListener("click", () => {
      swarmAutoRefresh = !swarmAutoRefresh;
      renderDrawer();
    });

    const refBtn = document.createElement("button");
    refBtn.type = "button";
    refBtn.className = "btn";
    refBtn.disabled = swarmLoading;
    refBtn.textContent = swarmLoading ? "↻" : omT("刷新", "Refresh");
    refBtn.addEventListener("click", () => fetchSwarm(true));

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-icon";
    closeBtn.setAttribute("aria-label", omT("关闭 Swarm 面板", "Close Swarm panel"));
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", () => setSwarmOpen(false));

    actions.append(autoBtn, refBtn, closeBtn);
    top.append(titleCol, actions);

    const tabsRow = document.createElement("div");
    tabsRow.className = "drawer-tabs";
    const scopeSeg = document.createElement("div");
    scopeSeg.className = "seg";
    for (const [key, label] of [
      ["session", omT("当前会话", "This session")],
      ["global", omT("全局近期", "Global recent")],
    ]) {
      const btn = document.createElement("button");
      btn.type = "button";
      const isActive = swarmInspectSessionId ? key === "global" : swarmScope === key;
      btn.className = `seg-btn ${isActive ? "active" : ""}`.trim();
      btn.textContent = label;
      btn.addEventListener("click", () => {
        swarmScope = key;
        swarmInspectSessionId = null;
        swarmSubTab = "overview";
        fetchSwarm(true);
      });
      scopeSeg.append(btn);
    }
    tabsRow.append(scopeSeg);
    head.append(top, tabsRow);
    drawer.append(head);

    const body = document.createElement("div");
    body.className = "drawer-body";

    if (swarmData?.error) {
      const banner = document.createElement("div");
      banner.className = "banner err";
      banner.textContent = omT(`获取分工状态失败：${swarmData.error}`, `Failed to fetch subagent status: ${swarmData.error}`);
      body.append(banner);
    }

    if (swarmInspectSessionId || (swarmScope === "session" && currentSessionId)) {
      renderSessionSwarmBody(body, swarmData);
    } else if (swarmScope === "session" && !currentSessionId) {
      renderSessionSwarmBody(body, null);
    } else {
      renderGlobalSwarmBody(body, swarmData);
    }

    drawer.append(body);

    const foot = document.createElement("div");
    foot.className = "drawer-foot";
    const hint = document.createElement("span");
    hint.textContent = omT("展开时每 5 秒自动同步 · 可拖动浮标", "Syncs every 5 s while open · drag the badge to move");
    foot.append(hint);
    if (dockController && dockController.hasCustomPos()) {
      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "link-btn";
      resetBtn.textContent = omT("重置位置", "Reset position");
      resetBtn.addEventListener("click", () => {
        dockController.resetPosition();
        renderDrawer();
      });
      foot.append(resetBtn);
    }
    drawer.append(foot);

    if (prevScroll > 0) {
      body.scrollTop = prevScroll;
    }
  }

  function setSwarmOpen(next) {
    swarmOpen = next;
    if (swarmOpen && !currentSessionId && !swarmInspectSessionId) {
      swarmScope = "global";
    }
    renderPill();
    renderDrawer();
    if (swarmOpen) {
      fetchSwarm(true);
    }
  }

  async function fetchSwarm(force) {
    if (isAuthRoute() || authBlocked) return;
    const effectiveSession = swarmInspectSessionId || (swarmScope === "session" ? currentSessionId : null);
    const effectiveScope = effectiveSession ? "session" : "global";
    if (!swarmOpen && !currentSessionId && !force) return;
    if (swarmLoading && !force) return;

    swarmLoading = true;
    if (swarmOpen) renderDrawer();
    try {
      const params = new URLSearchParams({ scope: effectiveScope });
      if (effectiveSession) params.set("session_id", effectiveSession);
      const resp = await fetch(`${SWARM_URL}?${params.toString()}`, {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (resp.status === 401 || resp.status === 403) {
        authBlocked = true;
        renderPill();
        return;
      }
      const body = await resp.json();
      swarmData = body;
      swarmLastFetchMs = Date.now();
    } catch (err) {
      if (!swarmData) {
        swarmData = {
          ok: false,
          error: err instanceof Error ? err.message : omT("网络请求失败", "Network request failed"),
        };
      }
    } finally {
      swarmLoading = false;
      renderPill();
      if (swarmOpen) renderDrawer();
    }
  }

  swarmPill.addEventListener("click", (e) => {
    e.stopPropagation();
    setSwarmOpen(!swarmOpen);
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && swarmOpen) {
      setSwarmOpen(false);
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && !isAuthRoute() && !authBlocked) {
      if (swarmOpen && swarmAutoRefresh) {
        fetchSwarm(false);
      }
    }
  });

  function checkRouteChange() {
    const cur = location.pathname + location.search;
    const nextSessionId = extractSessionId();
    const sessionChanged = nextSessionId !== currentSessionId;
    if (sessionChanged) {
      currentSessionId = nextSessionId;
      swarmInspectSessionId = null;
      if (currentSessionId) {
        swarmScope = "session";
      } else if (swarmScope === "session") {
        swarmScope = "global";
      }
      if (!isAuthRoute() && !authBlocked) {
        fetchSwarm(true);
      }
    }
    if (cur !== lastHref) {
      lastHref = cur;
      if (!isAuthRoute() && authBlocked) {
        authBlocked = false;
        fetchSwarm(true);
      } else {
        renderPill();
        if (swarmOpen) renderDrawer();
      }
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

  setInterval(() => {
    if (document.visibilityState !== "visible" || isAuthRoute() || authBlocked) return;
    if (swarmOpen && swarmAutoRefresh) {
      fetchSwarm(false);
    } else if (!swarmOpen && currentSessionId && Date.now() - swarmLastFetchMs >= SWARM_BG_POLL_MS) {
      fetchSwarm(false);
    }
  }, SWARM_OPEN_POLL_MS);

  function init() {
    mountHosts();
    renderPill();
    if (!isAuthRoute() && currentSessionId) {
      fetchSwarm(false);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
"""

SWARM_WIDGET_BYTES = SWARM_WIDGET_JS.encode("utf-8")
SWARM_WIDGET_ETAG = f'"{hashlib.sha256(SWARM_WIDGET_BYTES).hexdigest()}"'
