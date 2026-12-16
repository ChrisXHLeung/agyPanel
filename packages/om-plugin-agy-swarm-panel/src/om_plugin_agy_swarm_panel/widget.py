"""Self-contained Shadow DOM frontend widget for the Swarm & Subagent workspace."""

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
  const SLOT_ID = "om-plugin-slot-agy-swarm-panel";
  const OVERLAY_ID = "om-plugin-overlay-agy-swarm-panel";
  const TAB_Y_STORAGE_KEY = "omnigent:omplugin-swarm-tab-y";
  const DRAWER_WIDTH_STORAGE_KEY = "omnigent:omplugin-swarm-drawer-width";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SWARM_OPEN_POLL_MS = 5000;
  const SWARM_BG_POLL_MS = 15000;

  function loadSavedTabY() {
    try {
      const raw = localStorage.getItem(TAB_Y_STORAGE_KEY);
      if (raw === null || raw === "") return null;
      const n = Number(raw);
      return Number.isFinite(n) ? n : null;
    } catch {
      return null;
    }
  }

  function saveTabY(val) {
    try {
      if (val === null) {
        localStorage.removeItem(TAB_Y_STORAGE_KEY);
      } else {
        localStorage.setItem(TAB_Y_STORAGE_KEY, String(Math.round(val)));
      }
    } catch {}
  }

  function loadSavedDrawerWidth() {
    try {
      const raw = localStorage.getItem(DRAWER_WIDTH_STORAGE_KEY);
      if (raw !== null && raw !== "") {
        const n = Number(raw);
        if (Number.isFinite(n) && n >= 380) return Math.min(760, n);
      }
    } catch {}
    return 440;
  }

  function saveDrawerWidth(val) {
    try {
      localStorage.setItem(DRAWER_WIDTH_STORAGE_KEY, String(Math.round(val)));
    } catch {}
  }

  function clampDrawerWidth(w) {
    const vw = window.innerWidth || 1280;
    const maxW = Math.max(380, Math.min(760, Math.floor(vw * 0.85)));
    return Math.max(380, Math.min(maxW, Math.round(w)));
  }

  let currentSessionId = extractSessionId();
  let authBlocked = false;
  let swarmOpen = false;
  let swarmScope = currentSessionId ? "session" : "global";
  let swarmInspectSessionId = null;
  let swarmSubTab = "flow";
  let swarmDrawerWidth = loadSavedDrawerWidth();
  let swarmTabY = loadSavedTabY();
  let orgModalOpen = false;
  let orgModalFullscreen = false;
  let swarmShowHandoffs = true;
  let orgChartAutoFit = true;
  let orgChartZoom = 1;
  let selectedOrgNodeId = null;
  let swarmActiveOnly = false;
  let swarmAutoRefresh = true;
  let swarmData = null;
  let swarmLoading = false;
  let swarmLastFetchMs = 0;
  let lastHref = location.pathname + location.search;
  let tabDrag = null;
  let suppressTabClick = false;
  let drawerResizeDrag = null;
  let orgPanState = null;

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

  const slotHost = document.getElementById(SLOT_ID) || document.createElement("div");
  slotHost.id = SLOT_ID;
  const slotShadow = slotHost.shadowRoot || slotHost.attachShadow({ mode: "open" });
  slotShadow.textContent = "";

  const slotStyle = document.createElement("style");
  slotStyle.textContent = `
    :host {
      all: initial;
      font-family: var(--font-sans, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
      color: var(--foreground, #18181b);
    }
    *, *::before, *::after {
      box-sizing: border-box;
    }
    .swarm-tab {
      position: fixed;
      right: 0;
      top: 42%;
      z-index: 61;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 10px 8px 9px;
      border-radius: 10px 0 0 10px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      border-right: none;
      background: var(--card, rgba(255, 255, 255, 0.94));
      color: var(--foreground, #18181b);
      box-shadow: -4px 6px 20px -6px rgba(0, 0, 0, 0.25);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      font-size: 12px;
      font-weight: 500;
      line-height: 1;
      font-variant-numeric: tabular-nums;
      cursor: pointer;
      touch-action: none;
      user-select: none;
      -webkit-user-select: none;
      transition: border-color 0.15s ease, background-color 0.15s ease, padding-right 0.15s ease;
      white-space: nowrap;
    }
    .swarm-tab:hover {
      border-color: var(--muted-foreground, rgba(120, 120, 130, 0.55));
      padding-right: 13px;
    }
    .swarm-tab.active {
      border-color: var(--primary, #3b8ff5);
    }
    .swarm-tab-chevron {
      font-size: 13px;
      font-weight: 700;
      line-height: 1;
      opacity: 0.72;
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
      .swarm-tab {
        background: var(--card, rgba(24, 24, 27, 0.94));
        color: var(--foreground, #f4f4f5);
      }
    }
  `;

  const swarmTab = document.createElement("button");
  swarmTab.type = "button";
  swarmTab.className = "swarm-tab";
  swarmTab.setAttribute("aria-expanded", "false");
  swarmTab.setAttribute("aria-label", omT("Swarm 子代理分工面板", "Swarm subagent panel"));

  const swarmChevron = document.createElement("span");
  swarmChevron.className = "swarm-tab-chevron";
  swarmChevron.textContent = "‹";
  const swarmDot = document.createElement("span");
  swarmDot.className = "dot";
  const swarmTabLabel = document.createElement("span");
  swarmTabLabel.textContent = "Swarm";
  const swarmTabCount = document.createElement("span");
  swarmTabCount.className = "swarm-count";
  swarmTabCount.style.display = "none";

  swarmTab.append(swarmChevron, swarmDot, swarmTabLabel, swarmTabCount);
  slotShadow.append(slotStyle, swarmTab);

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
      left: auto;
      z-index: 63;
      width: min(440px, 85vw);
      max-width: min(760px, 85vw);
      display: none;
      flex-direction: column;
      border-left: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      background: var(--popover, var(--card, #ffffff));
      color: var(--popover-foreground, var(--foreground, #18181b));
      box-shadow: -12px 0 40px -12px rgba(0, 0, 0, 0.36);
      backdrop-filter: blur(18px);
      -webkit-backdrop-filter: blur(18px);
      font-size: 12.5px;
      overflow: hidden;
    }
    .drawer.open {
      display: flex;
    }
    .drawer-resize-handle {
      position: absolute;
      top: 0;
      left: -3px;
      bottom: 0;
      width: 7px;
      cursor: ew-resize;
      z-index: 5;
      background: transparent;
      transition: background-color 0.15s ease;
    }
    .drawer-resize-handle:hover,
    .drawer-resize-handle.dragging {
      background: rgba(59, 143, 245, 0.35);
    }
    .drawer-head {
      padding: 12px 16px 10px;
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
      flex-wrap: wrap;
    }
    .title-col {
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;
    }
    .title {
      font-size: 13.5px;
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
      gap: 6px;
      flex: 0 0 auto;
      flex-wrap: wrap;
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
    .btn.active {
      background: rgba(59, 143, 245, 0.12);
      border-color: rgba(59, 143, 245, 0.45);
      color: var(--status-blue, #3b8ff5);
    }
    .btn.org-header-btn {
      border-color: rgba(59, 143, 245, 0.38);
      font-weight: 500;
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
      flex-wrap: wrap;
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
      min-height: 0;
      overflow-y: auto;
      padding: 12px 16px 18px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      scrollbar-width: thin;
      scrollbar-color: rgba(120, 120, 130, 0.35) transparent;
    }
    .org-launch-card {
      padding: 9px 10px;
      border-radius: 9px;
      background: var(--muted, rgba(120, 120, 130, 0.08));
      border: 1px solid rgba(59, 143, 245, 0.28);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex: 0 0 auto;
    }
    .org-launch-info {
      display: flex;
      flex-direction: column;
      gap: 2px;
      min-width: 0;
      flex: 1 1 auto;
    }
    .org-launch-title {
      font-size: 12px;
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .org-launch-meta {
      font-size: 11px;
      color: var(--muted-foreground, #71717a);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .btn.org-expand-btn {
      flex: 0 0 auto;
      border-color: rgba(59, 143, 245, 0.42);
      background: rgba(59, 143, 245, 0.1);
      color: var(--status-blue, #3b8ff5);
      font-weight: 500;
    }
    .btn.org-expand-btn:hover:not(:disabled) {
      background: rgba(59, 143, 245, 0.18);
    }
    .org-modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 64;
      display: none;
      background: rgba(0, 0, 0, 0.48);
      backdrop-filter: blur(4px);
      -webkit-backdrop-filter: blur(4px);
    }
    .org-modal-backdrop.open {
      display: block;
    }
    .org-modal {
      position: fixed;
      top: 50%;
      left: 50%;
      transform: translate(-50%, -50%);
      z-index: 65;
      display: none;
      flex-direction: column;
      width: min(1160px, 92vw);
      height: min(84vh, 860px);
      border-radius: 14px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.28));
      background: var(--popover, var(--card, #ffffff));
      color: var(--popover-foreground, var(--foreground, #18181b));
      box-shadow: 0 24px 64px -16px rgba(0, 0, 0, 0.46);
      backdrop-filter: blur(18px);
      -webkit-backdrop-filter: blur(18px);
      font-size: 12.5px;
      overflow: hidden;
    }
    .org-modal.open {
      display: flex;
    }
    .org-modal.fullscreen {
      width: 96vw;
      height: 94vh;
      border-radius: 12px;
    }
    .org-modal-head {
      padding: 12px 16px;
      border-bottom: 1px solid var(--border, rgba(120, 120, 130, 0.2));
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      flex: 0 0 auto;
    }
    .org-modal-body {
      flex: 1 1 auto;
      min-height: 0;
      padding: 12px 16px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .org-modal-foot {
      padding: 10px 16px 12px;
      border-top: 1px solid var(--border, rgba(120, 120, 130, 0.16));
      flex: 0 0 auto;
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
      flex: 0 0 auto;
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
      flex: 0 0 auto;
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
    .st-badge.done {
      color: var(--status-green, #2ea65c);
      border-color: rgba(46, 166, 92, 0.32);
      background: rgba(46, 166, 92, 0.1);
    }
    .diag-card {
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--muted, rgba(120, 120, 130, 0.06));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.2));
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .diag-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }
    .diag-title {
      font-size: 12px;
      font-weight: 600;
    }
    .diag-controls {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      flex-wrap: wrap;
    }
    .btn-xs {
      height: 22px;
      padding: 0 7px;
      font-size: 10.5px;
      border-radius: 6px;
    }
    .prog-wrap {
      padding: 9px 10px;
      border-radius: 9px;
      background: var(--muted, rgba(120, 120, 130, 0.08));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.18));
      display: flex;
      flex-direction: column;
      gap: 6px;
      flex: 0 0 auto;
    }
    .prog-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 11.5px;
    }
    .prog-nums {
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .prog-track {
      height: 6px;
      border-radius: 9999px;
      background: rgba(120, 120, 130, 0.18);
      overflow: hidden;
    }
    .prog-fill {
      height: 100%;
      border-radius: 9999px;
      background: var(--status-green, #2ea65c);
      transition: width 0.2s ease;
    }
    .prog-meta {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: wrap;
      font-size: 11px;
      color: var(--muted-foreground, #71717a);
    }
    .prog-curr {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      min-width: 0;
      flex: 1 1 auto;
    }
    .prog-curr-title {
      color: var(--foreground, inherit);
      font-weight: 500;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .wf-list {
      display: flex;
      flex-direction: column;
      gap: 0;
    }
    .wf-step {
      padding: 8px 10px;
      border-radius: 8px;
      background: var(--card, rgba(255, 255, 255, 0.65));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.2));
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    .wf-step.in_progress {
      border-color: rgba(59, 143, 245, 0.55);
      box-shadow: 0 0 0 1px rgba(59, 143, 245, 0.16);
    }
    .wf-step.done {
      border-color: rgba(46, 166, 92, 0.36);
    }
    .wf-step.failed {
      border-color: rgba(240, 72, 88, 0.48);
    }
    .wf-step.blocked {
      border-color: rgba(212, 151, 42, 0.45);
    }
    .wf-step-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .wf-step-left {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      flex: 1 1 auto;
    }
    .wf-step-num {
      font-size: 11px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
      color: var(--muted-foreground, #71717a);
      flex: 0 0 auto;
    }
    .wf-step-icon {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 16px;
      height: 16px;
      border-radius: 9999px;
      font-size: 10.5px;
      font-weight: 700;
      flex: 0 0 auto;
      background: rgba(120, 120, 130, 0.14);
      color: var(--muted-foreground, #71717a);
    }
    .wf-step-icon.done {
      background: rgba(46, 166, 92, 0.16);
      color: var(--status-green, #2ea65c);
    }
    .wf-step-icon.in_progress {
      background: rgba(59, 143, 245, 0.16);
      color: var(--status-blue, #3b8ff5);
    }
    .wf-step-icon.waiting, .wf-step-icon.blocked {
      background: rgba(212, 151, 42, 0.16);
      color: var(--status-yellow, #d4972a);
    }
    .wf-step-icon.failed {
      background: rgba(240, 72, 88, 0.16);
      color: var(--status-red, #f04858);
    }
    .wf-step-title {
      font-size: 12px;
      font-weight: 600;
      min-width: 0;
      word-break: break-word;
    }
    .wf-step-detail {
      font-size: 11px;
      line-height: 1.38;
      color: var(--muted-foreground, #71717a);
      word-break: break-word;
    }
    .wf-owners {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px;
    }
    .wf-owner-chip {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 1px 6px;
      border-radius: 6px;
      font-size: 10.5px;
      background: rgba(120, 120, 130, 0.12);
      border: 1px solid rgba(120, 120, 130, 0.18);
    }
    .wf-owner-dot {
      width: 5px;
      height: 5px;
      border-radius: 9999px;
      flex: 0 0 auto;
    }
    .wf-conn {
      display: flex;
      justify-content: center;
      height: 22px;
      flex: 0 0 auto;
    }
    .wf-flow-dash {
      animation: omWfDash 1.1s linear infinite;
    }
    @keyframes omWfDash {
      to { stroke-dashoffset: -14; }
    }
    .handoff-strip {
      display: flex;
      flex-direction: column;
      gap: 4px;
      padding-top: 6px;
      border-top: 1px dashed var(--border, rgba(120, 120, 130, 0.22));
    }
    .handoff-head {
      font-size: 11px;
      font-weight: 600;
      color: var(--muted-foreground, #71717a);
    }
    .handoff-item {
      display: flex;
      align-items: flex-start;
      gap: 6px;
      font-size: 11px;
      line-height: 1.35;
      padding: 4px 6px;
      border-radius: 6px;
      background: rgba(120, 120, 130, 0.07);
    }
    .handoff-kind {
      flex: 0 0 auto;
      padding: 0 5px;
      border-radius: 4px;
      font-size: 10px;
      font-weight: 600;
      background: rgba(120, 120, 130, 0.16);
      color: var(--muted-foreground, #71717a);
    }
    .handoff-kind.done, .handoff-kind.verified {
      background: rgba(46, 166, 92, 0.15);
      color: var(--status-green, #2ea65c);
    }
    .handoff-kind.stall {
      background: rgba(240, 72, 88, 0.15);
      color: var(--status-red, #f04858);
    }
    .handoff-kind.review, .handoff-kind.brief {
      background: rgba(59, 143, 245, 0.15);
      color: var(--status-blue, #3b8ff5);
    }
    .handoff-body {
      min-width: 0;
      flex: 1 1 auto;
      word-break: break-word;
    }
    .handoff-route {
      font-weight: 600;
    }
    .handoff-time {
      flex: 0 0 auto;
      font-size: 10px;
      color: var(--muted-foreground, #71717a);
    }
    .org-viewport {
      flex: 1 1 auto;
      min-height: 0;
      border-radius: 8px;
      border: 1px solid var(--border, rgba(120, 120, 130, 0.18));
      background: var(--card, rgba(255, 255, 255, 0.55));
      padding: 8px;
      scrollbar-width: thin;
      scrollbar-color: rgba(120, 120, 130, 0.38) transparent;
    }
    .org-viewport.autofit {
      display: flex;
      align-items: center;
      justify-content: center;
      overflow: hidden;
    }
    .org-viewport.pannable {
      overflow: auto;
      cursor: grab;
    }
    .org-viewport.pannable.panning {
      cursor: grabbing;
      user-select: none;
    }
    .org-viewport::-webkit-scrollbar,
    .drawer-body::-webkit-scrollbar {
      width: 6px;
      height: 6px;
    }
    .org-viewport::-webkit-scrollbar-thumb,
    .drawer-body::-webkit-scrollbar-thumb {
      background: rgba(120, 120, 130, 0.35);
      border-radius: 9999px;
    }
    .org-viewport::-webkit-scrollbar-track,
    .drawer-body::-webkit-scrollbar-track {
      background: transparent;
    }
    .org-node {
      cursor: pointer;
    }
    .org-node-bg {
      fill: var(--card, rgba(255, 255, 255, 0.94));
      stroke: var(--border, rgba(120, 120, 130, 0.35));
      stroke-width: 1;
      transition: stroke 0.12s ease, stroke-width 0.12s ease;
    }
    .org-node:hover .org-node-bg {
      stroke: var(--muted-foreground, rgba(120, 120, 130, 0.65));
    }
    .org-node.selected .org-node-bg {
      stroke: var(--primary, #3b8ff5);
      stroke-width: 2;
    }
    .org-node-text {
      fill: var(--foreground, #18181b);
    }
    .org-node-desc {
      fill: var(--muted-foreground, #52525b);
    }
    .org-node-kind-bg {
      fill: rgba(120, 120, 130, 0.12);
      stroke: rgba(120, 120, 130, 0.24);
      stroke-width: 0.75;
    }
    .org-node-kind-txt {
      fill: var(--muted-foreground, #52525b);
    }
    .org-handoff-pill-bg {
      fill: var(--card, #ffffff);
      stroke: rgba(59, 143, 245, 0.45);
      stroke-width: 0.9;
    }
    .org-handoff-pill-txt {
      fill: var(--status-blue, #2563eb);
    }
    .org-pulse {
      animation: omOrgPulse 1.5s ease-in-out infinite;
      transform-box: fill-box;
      transform-origin: center;
    }
    @keyframes omOrgPulse {
      0%, 100% { opacity: 1; transform: scale(1); }
      50% { opacity: 0.4; transform: scale(0.75); }
    }
    .org-inspector {
      padding: 9px 11px;
      border-radius: 8px;
      background: var(--card, rgba(255, 255, 255, 0.72));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.22));
      display: flex;
      flex-direction: column;
      gap: 5px;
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
      padding: 8px 16px;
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
      .drawer, .org-modal {
        background: var(--popover, var(--card, #18181b));
        color: var(--popover-foreground, var(--foreground, #f4f4f5));
      }
      .seg-btn.active {
        background: var(--card, #27272a);
        color: var(--foreground, #f4f4f5);
      }
      .wf-step, .org-inspector {
        background: rgba(39, 39, 42, 0.65);
      }
      .org-viewport {
        background: rgba(18, 18, 22, 0.65);
      }
      .org-node-bg {
        fill: var(--card, rgba(39, 39, 42, 0.94));
      }
      .org-node-text {
        fill: var(--foreground, #f4f4f5);
      }
      .org-node-desc {
        fill: var(--muted-foreground, #d4d4d8);
      }
      .org-node-kind-bg {
        fill: rgba(161, 161, 170, 0.14);
        stroke: rgba(161, 161, 170, 0.25);
      }
      .org-node-kind-txt {
        fill: #d4d4d8;
      }
      .org-handoff-pill-bg {
        fill: rgba(24, 24, 27, 0.94);
        stroke: rgba(96, 165, 250, 0.55);
      }
      .org-handoff-pill-txt {
        fill: #93c5fd;
      }
    }
  `;

  const drawer = document.createElement("aside");
  drawer.className = "drawer";
  drawer.setAttribute("aria-label", omT("Swarm 子代理分工面板", "Swarm subagent panel"));

  const orgModalBackdrop = document.createElement("div");
  orgModalBackdrop.className = "org-modal-backdrop";
  orgModalBackdrop.addEventListener("click", () => setOrgModalOpen(false));

  const orgModal = document.createElement("div");
  orgModal.className = "org-modal";
  orgModal.setAttribute("role", "dialog");
  orgModal.setAttribute("aria-label", omT("组织架构图", "Organization chart"));

  overlayShadow.append(overlayStyle, drawer, orgModalBackdrop, orgModal);

  function applyTabPosition() {
    const vh = window.innerHeight || 800;
    const rect = swarmTab.getBoundingClientRect();
    const h = Math.max(rect.height || 34, 28);
    if (swarmTabY === null) {
      swarmTab.style.top = "42%";
      return;
    }
    const clamped = Math.max(12, Math.min(vh - h - 12, swarmTabY));
    swarmTab.style.top = `${Math.round(clamped)}px`;
  }

  function mountHosts() {
    if (!document.body) return;
    if (!document.body.contains(slotHost)) {
      document.body.appendChild(slotHost);
    }
    if (!document.body.contains(overlayHost)) {
      document.body.appendChild(overlayHost);
    }
    applyTabPosition();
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
      case "in_progress": return omT("进行中", "In progress");
      case "blocked": return omT("待确认/阻塞", "Awaiting input/blocked");
      case "waiting": return omT("等待中", "Waiting");
      case "pending": return omT("待开始", "Pending");
      case "skipped": return omT("已跳过", "Skipped");
      case "failed": return omT("失败", "Failed");
      case "killed": return omT("已终止", "Terminated");
      case "done": return omT("已完成", "Done");
      default: return st || omT("未知", "Unknown");
    }
  }

  function orgNodeCompleted(n) {
    return Boolean(n && n.completed_work && (n.status === "killed" || n.status === "done" || n.status === "waiting"));
  }

  function orgNodeEffectiveStatus(n) {
    return orgNodeCompleted(n) ? "done" : (n && n.status ? n.status : "waiting");
  }

  function orgNodeShowUnread(n) {
    return Boolean(n && Number(n.unread || 0) > 0 && (n.status === "working" || n.status === "waiting"));
  }

  function orgKindLabel(n) {
    const k = n?.kind || "worker";
    if (k === "coordinator") return omT("协调", "Coord");
    if (k === "thread") return omT("分组", "Group");
    if (k === "utility") return omT("监控", "Monitor");
    if (k === "subagent") return omT("子代理", "Sub");
    return omT("成员", "Worker");
  }

  function statusBadgeEl(st) {
    const span = document.createElement("span");
    const isActive = st === "working" || st === "in_progress";
    const cls = isActive
      ? "working"
      : (st === "blocked" || st === "waiting" || st === "failed" || st === "done" ? st : "");
    span.className = `st-badge ${cls}`.trim();
    if (isActive) {
      const p = document.createElement("span");
      p.className = "pulse-dot";
      span.append(p);
    }
    const t = document.createElement("span");
    t.textContent = statusBadgeLabel(st);
    span.append(t);
    return span;
  }

  function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v !== undefined && v !== null) {
          el.setAttribute(k, String(v));
        }
      }
    }
    return el;
  }

  function statusColor(st) {
    switch (st) {
      case "working":
      case "in_progress":
      case "done":
        return "#2ea65c";
      case "waiting":
        return "#3b8ff5";
      case "blocked":
        return "#d4972a";
      case "failed":
        return "#f04858";
      default:
        return "#8e99a4";
    }
  }

  function truncateText(text, maxChars) {
    const str = String(text || "");
    if (str.length <= maxChars) return str;
    return `${str.slice(0, Math.max(1, maxChars - 1))}…`;
  }

  function charVisualUnits(ch) {
    const code = ch.codePointAt(0) || 0;
    return code >= 0x2e80 ? 1.75 : 1;
  }

  function wrapSvgText(text, maxChars, maxLines) {
    const clean = String(text || "").replace(/\s+/g, " ").trim();
    if (!clean) return [];
    const limit = Math.max(4, Number(maxChars) || 28);
    const linesLimit = Math.max(1, Number(maxLines) || 2);
    const lines = [];
    let cur = "";
    let curUnits = 0;

    for (let i = 0; i < clean.length; i += 1) {
      const ch = clean[i];
      const u = charVisualUnits(ch);
      if (curUnits + u > limit && cur.length > 0) {
        let splitIdx = cur.lastIndexOf(" ");
        if (splitIdx > Math.floor(cur.length * 0.45)) {
          const headPart = cur.slice(0, splitIdx).trimEnd();
          const tailPart = cur.slice(splitIdx + 1);
          lines.push(headPart);
          cur = tailPart + ch;
          curUnits = 0;
          for (const c of cur) curUnits += charVisualUnits(c);
        } else {
          lines.push(cur.trimEnd());
          cur = ch === " " ? "" : ch;
          curUnits = ch === " " ? 0 : u;
        }
        if (lines.length === linesLimit) {
          const prev = lines[linesLimit - 1];
          lines[linesLimit - 1] = prev.length > 1 ? `${prev.slice(0, -1)}…` : "…";
          return lines;
        }
      } else {
        if (cur.length === 0 && ch === " ") continue;
        cur += ch;
        curUnits += u;
      }
    }
    if (cur.trim()) {
      lines.push(cur.trimEnd());
    }
    return lines.slice(0, linesLimit);
  }

  function cardEdgePoint(cx, cy, w, h, otherX, otherY, pad) {
    const dx = otherX - cx;
    const dy = otherY - cy;
    if (Math.abs(dx) < 0.01 && Math.abs(dy) < 0.01) return { x: cx, y: cy };
    const hw = w / 2 + (pad || 0);
    const hh = h / 2 + (pad || 0);
    const sx = Math.abs(dx) > 0.01 ? hw / Math.abs(dx) : Infinity;
    const sy = Math.abs(dy) > 0.01 ? hh / Math.abs(dy) : Infinity;
    const t = Math.min(sx, sy);
    return { x: cx + dx * t, y: cy + dy * t };
  }

  function workflowSourceLabel(src) {
    switch (src) {
      case "steps": return omT("步骤清单", "Steps");
      case "swarm_threads": return omT("协作线程", "Threads");
      case "subagent_waves": return omT("子代理波次", "Waves");
      default: return src || "";
    }
  }

  function renderProgressSummary(workflow) {
    const summary = workflow?.summary || {};
    const total = Number(summary.total || 0);
    const done = Number(summary.done || 0);
    const pct = Math.max(0, Math.min(100, Number(summary.percent || (total > 0 ? Math.round((done / total) * 100) : 0))));
    const rem = Math.max(0, total - done);

    const wrap = document.createElement("div");
    wrap.className = "prog-wrap";

    const top = document.createElement("div");
    top.className = "prog-top";
    const lbl = document.createElement("span");
    lbl.className = "diag-title";
    lbl.textContent = omT("流程进度", "Workflow progress");
    const nums = document.createElement("span");
    nums.className = "prog-nums";
    nums.textContent = `${done} / ${total} (${pct}%)`;
    top.append(lbl, nums);

    const track = document.createElement("div");
    track.className = "prog-track";
    const fill = document.createElement("div");
    fill.className = "prog-fill";
    fill.style.width = `${pct}%`;
    track.append(fill);

    const meta = document.createElement("div");
    meta.className = "prog-meta";
    const curr = document.createElement("div");
    curr.className = "prog-curr";
    if (summary.current_step_title) {
      const badge = document.createElement("span");
      badge.className = "st-badge working";
      badge.textContent = omT("当前步骤", "Current");
      const ct = document.createElement("span");
      ct.className = "prog-curr-title";
      ct.textContent = summary.current_step_title;
      ct.title = summary.current_step_title;
      curr.append(badge, ct);
    } else if (workflow?.source) {
      const sLbl = document.createElement("span");
      sLbl.textContent = workflowSourceLabel(workflow.source);
      curr.append(sLbl);
    }
    const remEl = document.createElement("span");
    remEl.textContent = omT(`剩余 ${rem} 步`, `${rem} left`);
    meta.append(curr, remEl);

    wrap.append(top, track, meta);
    return wrap;
  }

  function stepStatusIcon(st) {
    const icon = document.createElement("span");
    const cls = st || "pending";
    icon.className = `wf-step-icon ${cls}`;
    if (st === "in_progress") {
      const dot = document.createElement("span");
      dot.className = "pulse-dot";
      icon.append(dot);
    } else if (st === "done") {
      icon.textContent = "✓";
    } else if (st === "waiting" || st === "blocked") {
      icon.textContent = "⏸";
    } else if (st === "failed") {
      icon.textContent = "✕";
    } else {
      icon.textContent = "○";
    }
    return icon;
  }

  function createWorkflowConnectorSvg(status) {
    const box = document.createElement("div");
    box.className = "wf-conn";
    const svg = svgEl("svg", { width: 24, height: 22, viewBox: "0 0 24 22" });
    let stroke = "rgba(120, 120, 130, 0.45)";
    let dash = "3 3";
    let cls = "";
    if (status === "done") {
      stroke = "#2ea65c";
      dash = null;
    } else if (status === "in_progress") {
      stroke = "#3b8ff5";
      dash = "4 3";
      cls = "wf-flow-dash";
    } else if (status === "failed") {
      stroke = "#f04858";
      dash = null;
    } else if (status === "blocked" || status === "waiting") {
      stroke = status === "blocked" ? "#d4972a" : "#3b8ff5";
      dash = "4 3";
    }
    const lineAttrs = {
      x1: 12,
      y1: 0,
      x2: 12,
      y2: 15,
      stroke,
      "stroke-width": 2,
      "stroke-linecap": "round",
    };
    if (dash) lineAttrs["stroke-dasharray"] = dash;
    if (cls) lineAttrs.class = cls;
    svg.append(svgEl("line", lineAttrs));
    svg.append(svgEl("polygon", { points: "8,14 16,14 12,21", fill: stroke }));
    box.append(svg);
    return box;
  }

  function renderWorkflowDiagram(workflow) {
    const card = document.createElement("div");
    card.className = "diag-card";

    const head = document.createElement("div");
    head.className = "diag-head";
    const title = document.createElement("span");
    title.className = "diag-title";
    title.textContent = omT("工作流程图", "Workflow flowchart");
    head.append(title);

    const ctrls = document.createElement("div");
    ctrls.className = "diag-controls";
    if (workflow?.source) {
      const srcBadge = document.createElement("span");
      srcBadge.className = "st-badge";
      srcBadge.textContent = workflowSourceLabel(workflow.source);
      ctrls.append(srcBadge);
    }
    head.append(ctrls);
    card.append(head);

    const steps = Array.isArray(workflow?.steps) ? workflow.steps : [];
    if (steps.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = omT("暂无流程步骤数据", "No workflow steps available");
      card.append(empty);
      return card;
    }

    const list = document.createElement("div");
    list.className = "wf-list";

    steps.forEach((step, idx) => {
      const st = step.status || "pending";
      const stepEl = document.createElement("div");
      stepEl.className = `wf-step ${st}`;

      const top = document.createElement("div");
      top.className = "wf-step-top";
      const left = document.createElement("div");
      left.className = "wf-step-left";
      const num = document.createElement("span");
      num.className = "wf-step-num";
      num.textContent = `#${step.index ?? idx + 1}`;
      const stTitle = document.createElement("span");
      stTitle.className = "wf-step-title";
      stTitle.textContent = step.title || omT(`步骤 ${idx + 1}`, `Step ${idx + 1}`);
      left.append(stepStatusIcon(st), num, stTitle);
      top.append(left, statusBadgeEl(st));
      stepEl.append(top);

      if (step.detail) {
        const det = document.createElement("div");
        det.className = "wf-step-detail";
        det.textContent = step.detail;
        stepEl.append(det);
      }

      const owners = Array.isArray(step.owners) ? step.owners : [];
      if (owners.length > 0) {
        const ownersWrap = document.createElement("div");
        ownersWrap.className = "wf-owners";
        if (step.parallel && owners.length > 1) {
          const pBadge = document.createElement("span");
          pBadge.className = "st-badge waiting";
          pBadge.textContent = omT("并行", "Parallel");
          ownersWrap.append(pBadge);
        }
        const liveActivities = [];
        for (const owner of owners) {
          const chip = document.createElement("span");
          chip.className = "wf-owner-chip";
          const oDot = document.createElement("span");
          oDot.className = "wf-owner-dot";
          oDot.style.background = statusColor(owner.status);
          chip.append(oDot);
          if (owner.session_id) {
            const lnk = document.createElement("a");
            lnk.className = "sub-link";
            lnk.href = `${BASE_PATH}/c/${encodeURIComponent(owner.session_id)}`;
            lnk.textContent = owner.name || "Agent";
            chip.append(lnk);
          } else {
            const nm = document.createElement("span");
            nm.textContent = owner.name || "Agent";
            chip.append(nm);
          }
          ownersWrap.append(chip);
          if (owner.activity && (st === "in_progress" || st === "working" || st === "waiting" || st === "blocked")) {
            liveActivities.push(`${owner.name}: ${owner.activity}`);
          }
        }
        stepEl.append(ownersWrap);
        for (const actLine of liveActivities.slice(0, 3)) {
          const actEl = document.createElement("div");
          actEl.className = "sub-act";
          actEl.textContent = actLine;
          stepEl.append(actEl);
        }
      }

      list.append(stepEl);
      if (idx < steps.length - 1) {
        list.append(createWorkflowConnectorSvg(st));
      }
    });

    card.append(list);

    const handoffs = Array.isArray(workflow?.handoffs) ? workflow.handoffs : [];
    if (handoffs.length > 0) {
      const strip = document.createElement("div");
      strip.className = "handoff-strip";
      const hHead = document.createElement("div");
      hHead.className = "handoff-head";
      hHead.textContent = omT("最近交接", "Recent handoffs");
      strip.append(hHead);

      for (const h of handoffs.slice(-8)) {
        const row = document.createElement("div");
        row.className = "handoff-item";
        const kind = String(h.kind || "message");
        const kEl = document.createElement("span");
        kEl.className = `handoff-kind ${kind}`;
        kEl.textContent = kind === "brief" ? "brief" : `[${kind}]`;

        const hBody = document.createElement("div");
        hBody.className = "handoff-body";
        const route = document.createElement("span");
        route.className = "handoff-route";
        route.textContent = `${h.from || "?"} → ${h.to || "?"}`;
        hBody.append(route);
        if (h.snippet) {
          hBody.append(document.createTextNode(` · ${h.snippet}`));
        }
        row.append(kEl, hBody);
        if (h.time) {
          const tm = document.createElement("span");
          tm.className = "handoff-time";
          tm.textContent = formatEpochRelative(h.time);
          row.append(tm);
        }
        strip.append(row);
      }
      card.append(strip);
    }

    return card;
  }

  function isSessionView() {
    return Boolean(swarmInspectSessionId || (swarmScope === "session" && currentSessionId));
  }

  function hasOrgChartData(d) {
    return Boolean(
      isSessionView() &&
      d &&
      d.has_data &&
      d.org_chart &&
      Array.isArray(d.org_chart.nodes) &&
      d.org_chart.nodes.length > 0
    );
  }

  function normalizeSubTab(tab, hasNs) {
    if (tab === "overview") return "overview";
    if (tab === "board" && hasNs) return "board";
    return "flow";
  }

  function renderOrgChartQuickCard(orgChart) {
    const nodes = Array.isArray(orgChart?.nodes) ? orgChart.nodes : [];
    const edges = Array.isArray(orgChart?.edges) ? orgChart.edges : [];
    const handoffCount = edges.filter((e) => e.kind === "handoff").length;
    let activeCount = 0;
    let doneCount = 0;
    for (const n of nodes) {
      const st = orgNodeEffectiveStatus(n);
      if (st === "done") {
        doneCount += 1;
      } else if (st === "working" || st === "waiting") {
        activeCount += 1;
      }
    }

    const card = document.createElement("div");
    card.className = "org-launch-card";

    const info = document.createElement("div");
    info.className = "org-launch-info";

    const title = document.createElement("div");
    title.className = "org-launch-title";
    title.textContent = omT(`组织架构图 · ${nodes.length} 节点`, `Organization chart · ${nodes.length} nodes`);

    const meta = document.createElement("div");
    meta.className = "org-launch-meta";
    const metaParts = [
      omT(`${activeCount} 活跃`, `${activeCount} active`),
      omT(`${doneCount} 已完成`, `${doneCount} done`),
    ];
    if (handoffCount > 0) {
      metaParts.push(omT(`${handoffCount} 交接`, `${handoffCount} handoffs`));
    }
    meta.textContent = metaParts.join(" · ");
    info.append(title, meta);

    const expandBtn = document.createElement("button");
    expandBtn.type = "button";
    expandBtn.className = `btn org-expand-btn ${orgModalOpen ? "active" : ""}`.trim();
    expandBtn.textContent = omT("展开架构图 ⤢", "Expand org chart ⤢");
    expandBtn.addEventListener("click", () => {
      setOrgModalOpen(true);
    });

    card.append(info, expandBtn);
    return card;
  }

  function renderOrgChart(orgChart) {
    const nodes = Array.isArray(orgChart?.nodes) ? orgChart.nodes : [];
    const edges = Array.isArray(orgChart?.edges) ? orgChart.edges : [];
    const handoffEdges = edges.filter((e) => e.kind === "handoff");

    if (nodes.length === 0) {
      const emptyViewport = document.createElement("div");
      emptyViewport.className = "org-viewport autofit";
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = omT("暂无组织架构数据", "No organization chart available");
      emptyViewport.append(empty);
      const hint = document.createElement("div");
      hint.className = "subtitle";
      hint.textContent = omT("点击架构图中的任意节点查看详情", "Click any node in the org chart to inspect details");
      return { viewport: emptyViewport, inspector: hint };
    }

    const NODE_W = 224;
    const NODE_H = 86;
    const H_GAP = 26;
    const V_GAP = 52;
    const PAD_X = 24;
    const PAD_Y = 20;

    const nodesById = new Map(nodes.map((n) => [n.id, n]));
    const childrenMap = new Map(nodes.map((n) => [n.id, []]));
    const childAdded = new Map(nodes.map((n) => [n.id, new Set()]));
    const hierarchyEdges = [];

    function addChild(pid, cid) {
      if (!pid || !cid || pid === cid) return;
      if (!nodesById.has(pid) || !nodesById.has(cid)) return;
      const set = childAdded.get(pid);
      if (set && !set.has(cid)) {
        set.add(cid);
        childrenMap.get(pid).push(cid);
        hierarchyEdges.push({ from: pid, to: cid });
      }
    }

    for (const n of nodes) {
      if (n.parent_id) addChild(n.parent_id, n.id);
    }
    for (const e of edges) {
      if (!e.kind || e.kind === "hierarchy") {
        addChild(e.from, e.to);
      }
    }

    const roots = [];
    const rootSeen = new Set();
    if (orgChart.root_id && nodesById.has(orgChart.root_id)) {
      roots.push(orgChart.root_id);
      rootSeen.add(orgChart.root_id);
    }
    for (const n of nodes) {
      if (!rootSeen.has(n.id) && (!n.parent_id || !nodesById.has(n.parent_id))) {
        roots.push(n.id);
        rootSeen.add(n.id);
      }
    }
    if (roots.length === 0) {
      roots.push(nodes[0].id);
    }

    const subtreeWidth = new Map();
    const measured = new Set();
    function measureSubtree(id) {
      if (measured.has(id)) return subtreeWidth.get(id) || NODE_W;
      measured.add(id);
      const kids = (childrenMap.get(id) || []).filter((cid) => !measured.has(cid));
      if (kids.length === 0) {
        subtreeWidth.set(id, NODE_W);
        return NODE_W;
      }
      let sum = 0;
      kids.forEach((cid, idx) => {
        if (idx > 0) sum += H_GAP;
        sum += measureSubtree(cid);
      });
      const w = Math.max(NODE_W, sum);
      subtreeWidth.set(id, w);
      return w;
    }

    for (const rid of roots) measureSubtree(rid);
    for (const n of nodes) {
      if (!measured.has(n.id)) {
        roots.push(n.id);
        measureSubtree(n.id);
      }
    }

    const coords = new Map();
    const placed = new Set();
    function assignCoords(id, leftX, depth) {
      if (placed.has(id)) return;
      placed.add(id);
      const sw = subtreeWidth.get(id) || NODE_W;
      const x = leftX + (sw - NODE_W) / 2;
      const y = PAD_Y + depth * (NODE_H + V_GAP);
      coords.set(id, { x, y, depth });
      const kids = (childrenMap.get(id) || []).filter((cid) => !placed.has(cid));
      let totalKidsW = 0;
      kids.forEach((cid, idx) => {
        if (idx > 0) totalKidsW += H_GAP;
        totalKidsW += subtreeWidth.get(cid) || NODE_W;
      });
      let curX = leftX + Math.max(0, (sw - totalKidsW) / 2);
      for (const cid of kids) {
        const kw = subtreeWidth.get(cid) || NODE_W;
        assignCoords(cid, curX, depth + 1);
        curX += kw + H_GAP;
      }
    }

    let cursorX = PAD_X;
    for (const rid of roots) {
      if (placed.has(rid)) continue;
      assignCoords(rid, cursorX, 0);
      cursorX += (subtreeWidth.get(rid) || NODE_W) + H_GAP;
    }

    let maxX = PAD_X + NODE_W;
    let maxY = PAD_Y + NODE_H;
    for (const pos of coords.values()) {
      if (pos.x + NODE_W > maxX) maxX = pos.x + NODE_W;
      if (pos.y + NODE_H > maxY) maxY = pos.y + NODE_H;
    }
    const svgW = Math.max(320, Math.ceil(maxX + PAD_X));
    const svgH = Math.max(126, Math.ceil(maxY + PAD_Y));

    const svgAttrs = {
      viewBox: `0 0 ${svgW} ${svgH}`,
      preserveAspectRatio: "xMidYMid meet",
    };
    if (!orgChartAutoFit) {
      svgAttrs.width = Math.round(svgW * orgChartZoom);
      svgAttrs.height = Math.round(svgH * orgChartZoom);
    }
    const svg = svgEl("svg", svgAttrs);
    if (orgChartAutoFit) {
      svg.style.width = "100%";
      svg.style.height = "auto";
      svg.style.maxHeight = "100%";
      svg.style.display = "block";
    } else {
      svg.style.display = "block";
    }

    const defs = svgEl("defs");
    const hierMarker = svgEl("marker", {
      id: "om-org-arrow-hier",
      viewBox: "0 0 10 10",
      refX: 8,
      refY: 5,
      markerWidth: 6,
      markerHeight: 6,
      orient: "auto-start-reverse",
    });
    hierMarker.append(svgEl("path", {
      d: "M 0 1.5 L 8.5 5 L 0 8.5 z",
      fill: "rgba(120, 120, 130, 0.65)",
    }));
    const handoffMarker = svgEl("marker", {
      id: "om-org-arrow-handoff",
      viewBox: "0 0 10 10",
      refX: 8,
      refY: 5,
      markerWidth: 6,
      markerHeight: 6,
      orient: "auto-start-reverse",
    });
    handoffMarker.append(svgEl("path", {
      d: "M 0 1.5 L 8.5 5 L 0 8.5 z",
      fill: "#3b8ff5",
    }));
    defs.append(hierMarker, handoffMarker);
    svg.append(defs);

    const edgeGroup = svgEl("g");
    for (const e of hierarchyEdges) {
      const fp = coords.get(e.from);
      const tp = coords.get(e.to);
      if (!fp || !tp) continue;
      const x1 = fp.x + NODE_W / 2;
      const y1 = fp.y + NODE_H;
      const x2 = tp.x + NODE_W / 2;
      const y2 = tp.y - 3;
      const midY = (y1 + y2) / 2;
      edgeGroup.append(svgEl("path", {
        d: `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`,
        fill: "none",
        stroke: "rgba(120, 120, 130, 0.52)",
        "stroke-width": 1.6,
        "marker-end": "url(#om-org-arrow-hier)",
      }));
    }
    svg.append(edgeGroup);

    const nodeGroup = svgEl("g");
    for (const n of nodes) {
      const pos = coords.get(n.id);
      if (!pos) continue;
      const isSelected = selectedOrgNodeId === n.id;
      const effStatus = orgNodeEffectiveStatus(n);
      const stCol = statusColor(effStatus);
      const g = svgEl("g", { class: `org-node ${isSelected ? "selected" : ""}`.trim() });

      const tipParts = [n.name];
      if (n.task) tipParts.push(n.task);
      if (n.activity) tipParts.push(n.activity);
      const tip = svgEl("title");
      tip.textContent = tipParts.join(" — ");
      g.append(tip);

      const rectAttrs = {
        class: "org-node-bg",
        x: pos.x,
        y: pos.y,
        width: NODE_W,
        height: NODE_H,
        rx: 9,
      };
      if (n.kind === "thread" || n.kind === "utility") {
        rectAttrs["stroke-dasharray"] = "4 3";
      }
      g.append(svgEl("rect", rectAttrs));

      g.append(svgEl("rect", {
        x: pos.x + 2,
        y: pos.y + 6,
        width: 4,
        height: NODE_H - 12,
        rx: 2,
        fill: stCol,
      }));

      const kindText = orgKindLabel(n);
      const kindW = Math.max(40, Math.min(60, kindText.length * 6.5 + 14));
      const kindX = pos.x + NODE_W - kindW - 9;
      const kindY = pos.y + 8;
      g.append(svgEl("rect", {
        class: "org-node-kind-bg",
        x: kindX,
        y: kindY,
        width: kindW,
        height: 16,
        rx: 8,
      }));
      const kindEl = svgEl("text", {
        class: "org-node-kind-txt",
        x: kindX + kindW / 2,
        y: kindY + 11.5,
        "font-size": 9.5,
        "font-weight": 600,
        "text-anchor": "middle",
      });
      kindEl.textContent = kindText;
      g.append(kindEl);

      const nameEl = svgEl("text", {
        class: "org-node-text",
        x: pos.x + 12,
        y: pos.y + 21,
        "font-size": 13,
        "font-weight": 600,
      });
      nameEl.textContent = truncateText(n.name || n.id, 17);
      g.append(nameEl);

      const descRaw = n.task || (n.subtitle && n.subtitle !== "worker" ? n.subtitle : "") || n.activity || "";
      const descLines = wrapSvgText(descRaw, 30, 2);
      if (descLines.length > 0) {
        const descEl = svgEl("text", {
          class: "org-node-desc",
          x: pos.x + 12,
          y: pos.y + 39,
          "font-size": 10.5,
        });
        descLines.forEach((lineText, li) => {
          const tspan = svgEl("tspan", {
            x: pos.x + 12,
            dy: li === 0 ? 0 : 14,
          });
          tspan.textContent = lineText;
          descEl.append(tspan);
        });
        g.append(descEl);
      }

      if (n.status === "working") {
        g.append(svgEl("circle", {
          class: "org-pulse",
          cx: pos.x + NODE_W - 14,
          cy: pos.y + NODE_H - 14,
          r: 3.8,
          fill: "#2ea65c",
        }));
      }

      const stLabel = orgNodeCompleted(n) ? omT("✓ 已完成", "✓ Done") : statusBadgeLabel(n.status);
      const unreadSuffix = orgNodeShowUnread(n)
        ? omT(` · ${n.unread} 未读`, ` · ${n.unread} unread`)
        : "";
      const stText = svgEl("text", {
        x: pos.x + 12,
        y: pos.y + NODE_H - 11,
        "font-size": 10,
        "font-weight": 600,
        fill: stCol,
      });
      stText.textContent = truncateText(`${stLabel}${unreadSuffix}`, 28);
      g.append(stText);

      g.addEventListener("click", () => {
        selectedOrgNodeId = n.id;
        renderOrgModal();
      });

      nodeGroup.append(g);
    }
    svg.append(nodeGroup);

    if (swarmShowHandoffs && handoffEdges.length > 0) {
      const hGroup = svgEl("g");
      for (const he of handoffEdges) {
        const fp = coords.get(he.from);
        const tp = coords.get(he.to);
        if (!fp || !tp || he.from === he.to) continue;
        const scx = fp.x + NODE_W / 2;
        const scy = fp.y + NODE_H / 2;
        const tcx = tp.x + NODE_W / 2;
        const tcy = tp.y + NODE_H / 2;
        const startPt = cardEdgePoint(scx, scy, NODE_W, NODE_H, tcx, tcy, 2);
        const endPt = cardEdgePoint(tcx, tcy, NODE_W, NODE_H, scx, scy, 4);
        const dx = endPt.x - startPt.x;
        const dy = endPt.y - startPt.y;
        const dist = Math.hypot(dx, dy) || 1;
        const nx = -dy / dist;
        const ny = dx / dist;
        const bend = Math.min(48, Math.max(24, dist * 0.22));
        const c1x = startPt.x + dx * 0.25 + nx * bend;
        const c1y = startPt.y + dy * 0.25 + ny * bend;
        const c2x = startPt.x + dx * 0.75 + nx * bend;
        const c2y = startPt.y + dy * 0.75 + ny * bend;
        const p = svgEl("path", {
          d: `M ${startPt.x.toFixed(1)} ${startPt.y.toFixed(1)} C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${endPt.x.toFixed(1)} ${endPt.y.toFixed(1)}`,
          fill: "none",
          stroke: "#3b8ff5",
          "stroke-opacity": 0.72,
          "stroke-width": 1.5,
          "stroke-dasharray": "4 3",
          "marker-end": "url(#om-org-arrow-handoff)",
        });
        const tipText = [he.from, "->", he.to, he.label || "", he.count ? `(${he.count})` : ""].filter(Boolean).join(" ");
        const tEl = svgEl("title");
        tEl.textContent = tipText;
        p.append(tEl);
        hGroup.append(p);

        if (he.label) {
          const midX = 0.125 * startPt.x + 0.375 * c1x + 0.375 * c2x + 0.125 * endPt.x;
          const midY = 0.125 * startPt.y + 0.375 * c1y + 0.375 * c2y + 0.125 * endPt.y;
          const lblText = he.count && he.count > 1 ? `${he.label}×${he.count}` : String(he.label);
          const pillW = Math.max(32, Math.min(82, lblText.length * 6 + 10));
          hGroup.append(svgEl("rect", {
            class: "org-handoff-pill-bg",
            x: (midX - pillW / 2).toFixed(1),
            y: (midY - 8).toFixed(1),
            width: pillW,
            height: 16,
            rx: 8,
          }));
          const lblEl = svgEl("text", {
            class: "org-handoff-pill-txt",
            x: midX.toFixed(1),
            y: (midY + 3.2).toFixed(1),
            "font-size": 9,
            "font-weight": 600,
            "text-anchor": "middle",
          });
          lblEl.textContent = truncateText(lblText, 12);
          hGroup.append(lblEl);
        }
      }
      svg.append(hGroup);
    }

    const viewport = document.createElement("div");
    viewport.className = `org-viewport ${orgChartAutoFit ? "autofit" : "pannable"}`;
    if (!orgChartAutoFit) {
      viewport.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        const target = e.target;
        if (target && typeof target.closest === "function" && target.closest(".org-node")) return;
        orgPanState = {
          viewport,
          pointerId: e.pointerId,
          startX: e.clientX,
          startY: e.clientY,
          origLeft: viewport.scrollLeft || 0,
          origTop: viewport.scrollTop || 0,
          moved: false,
        };
        viewport.classList.add("panning");
      });
    }
    viewport.append(svg);

    let inspectorEl;
    const selectedNode = nodes.find((n) => n.id === selectedOrgNodeId) || null;
    if (selectedNode) {
      const insp = document.createElement("div");
      insp.className = "org-inspector";

      const iTop = document.createElement("div");
      iTop.className = "sub-top";
      const iName = document.createElement("span");
      iName.className = "sub-role";
      iName.textContent = selectedNode.name || selectedNode.id;
      iName.title = selectedNode.name || selectedNode.id;

      const iBadges = document.createElement("div");
      iBadges.className = "sub-badges";
      if (selectedNode.kind) {
        const kBadge = document.createElement("span");
        kBadge.className = "st-badge";
        kBadge.textContent = orgKindLabel(selectedNode);
        iBadges.append(kBadge);
      }
      iBadges.append(statusBadgeEl(orgNodeEffectiveStatus(selectedNode)));
      iTop.append(iName, iBadges);
      insp.append(iTop);

      if (selectedNode.task) {
        const tEl = document.createElement("div");
        tEl.className = "sub-task";
        tEl.textContent = omT(`职责：${selectedNode.task}`, `Task: ${selectedNode.task}`);
        insp.append(tEl);
      }
      if (selectedNode.activity) {
        const aEl = document.createElement("div");
        aEl.className = "sub-act";
        aEl.textContent = selectedNode.activity;
        insp.append(aEl);
      }

      const iMeta = document.createElement("div");
      iMeta.className = "sub-meta";
      const parts = [];
      if (selectedNode.model) parts.push(selectedNode.model);
      if (selectedNode.step_count > 0) parts.push(omT(`${selectedNode.step_count} 步`, `${selectedNode.step_count} steps`));
      if (orgNodeShowUnread(selectedNode)) parts.push(omT(`未读 ${selectedNode.unread}`, `${selectedNode.unread} unread`));
      const leftSpan = document.createElement("span");
      leftSpan.textContent = parts.join(" · ");
      iMeta.append(leftSpan);

      if (selectedNode.session_id) {
        const sLink = document.createElement("a");
        sLink.className = "sub-link";
        sLink.href = `${BASE_PATH}/c/${encodeURIComponent(selectedNode.session_id)}`;
        sLink.textContent = omT("查看会话 →", "View session →");
        iMeta.append(sLink);
      }
      insp.append(iMeta);
      inspectorEl = insp;
    } else {
      const hint = document.createElement("div");
      hint.className = "subtitle";
      hint.textContent = omT("点击架构图中的任意节点查看详情", "Click any node in the org chart to inspect details");
      inspectorEl = hint;
    }

    return { viewport, inspector: inspectorEl };
  }

  function renderOrgModal() {
    const visible = orgModalOpen && swarmOpen && !authBlocked && !isAuthRoute() && hasOrgChartData(swarmData);
    orgModalBackdrop.classList.toggle("open", visible);
    orgModal.className = `org-modal ${orgModalFullscreen ? "fullscreen" : ""} ${visible ? "open" : ""}`.trim();
    if (!visible) {
      return;
    }

    const prevViewport = orgModal.querySelector(".org-viewport");
    const prevScrollLeft = prevViewport ? prevViewport.scrollLeft : 0;
    const prevScrollTop = prevViewport ? prevViewport.scrollTop : 0;

    const orgChart = swarmData.org_chart;
    const nodes = Array.isArray(orgChart?.nodes) ? orgChart.nodes : [];
    const edges = Array.isArray(orgChart?.edges) ? orgChart.edges : [];
    const handoffEdges = edges.filter((e) => e.kind === "handoff");

    orgModal.textContent = "";

    const head = document.createElement("div");
    head.className = "org-modal-head";

    const titleCol = document.createElement("div");
    titleCol.className = "title-col";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = omT("组织架构图", "Organization chart");
    const sub = document.createElement("div");
    sub.className = "subtitle";
    const swarmTitle = swarmData?.native_swarm?.title;
    const nodeSummary = omT(`${nodes.length} 个节点`, `${nodes.length} nodes`);
    sub.textContent = swarmTitle ? `${swarmTitle} · ${nodeSummary}` : nodeSummary;
    titleCol.append(title, sub);

    const ctrls = document.createElement("div");
    ctrls.className = "diag-controls";
    if (handoffEdges.length > 0) {
      const hBtn = document.createElement("button");
      hBtn.type = "button";
      hBtn.className = `btn btn-xs ${swarmShowHandoffs ? "active" : ""}`.trim();
      hBtn.textContent = omT("交接连线", "Handoffs");
      hBtn.addEventListener("click", () => {
        swarmShowHandoffs = !swarmShowHandoffs;
        renderOrgModal();
      });
      ctrls.append(hBtn);
    }

    const fitBtn = document.createElement("button");
    fitBtn.type = "button";
    fitBtn.className = `btn btn-xs ${orgChartAutoFit ? "active" : ""}`.trim();
    fitBtn.textContent = omT("自适应", "Fit");
    fitBtn.title = omT("自适应画布宽度", "Auto-fit chart to viewport");
    fitBtn.addEventListener("click", () => {
      orgChartAutoFit = true;
      orgChartZoom = 1;
      renderOrgModal();
    });

    const zOut = document.createElement("button");
    zOut.type = "button";
    zOut.className = "btn btn-xs";
    zOut.textContent = "-";
    zOut.disabled = !orgChartAutoFit && orgChartZoom <= 0.51;
    zOut.title = omT("缩小", "Zoom out");
    zOut.addEventListener("click", () => {
      orgChartAutoFit = false;
      orgChartZoom = Math.max(0.5, Math.round((orgChartZoom - 0.25) * 100) / 100);
      renderOrgModal();
    });

    const zReset = document.createElement("button");
    zReset.type = "button";
    zReset.className = "btn btn-xs";
    zReset.textContent = `${Math.round(orgChartZoom * 100)}%`;
    zReset.title = omT("100% 原始尺寸", "100% actual size");
    zReset.addEventListener("click", () => {
      orgChartAutoFit = false;
      orgChartZoom = 1;
      renderOrgModal();
    });

    const zIn = document.createElement("button");
    zIn.type = "button";
    zIn.className = "btn btn-xs";
    zIn.textContent = "+";
    zIn.disabled = !orgChartAutoFit && orgChartZoom >= 1.99;
    zIn.title = omT("放大", "Zoom in");
    zIn.addEventListener("click", () => {
      orgChartAutoFit = false;
      orgChartZoom = Math.min(2.0, Math.round((orgChartZoom + 0.25) * 100) / 100);
      renderOrgModal();
    });

    const fullBtn = document.createElement("button");
    fullBtn.type = "button";
    fullBtn.className = `btn btn-xs ${orgModalFullscreen ? "active" : ""}`.trim();
    fullBtn.textContent = orgModalFullscreen ? omT("退出全屏 ⛶", "Exit full ⛶") : omT("全屏 ⛶", "Full ⛶");
    fullBtn.addEventListener("click", () => {
      orgModalFullscreen = !orgModalFullscreen;
      renderOrgModal();
    });

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-icon";
    closeBtn.setAttribute("aria-label", omT("关闭组织架构图", "Close organization chart"));
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", () => setOrgModalOpen(false));

    ctrls.append(fitBtn, zOut, zReset, zIn, fullBtn, closeBtn);
    head.append(titleCol, ctrls);

    const modalBody = document.createElement("div");
    modalBody.className = "org-modal-body";
    const rendered = renderOrgChart(orgChart);
    modalBody.append(rendered.viewport);

    const modalFoot = document.createElement("div");
    modalFoot.className = "org-modal-foot";
    modalFoot.append(rendered.inspector);

    orgModal.append(head, modalBody, modalFoot);

    if (!orgChartAutoFit && (prevScrollLeft > 0 || prevScrollTop > 0)) {
      rendered.viewport.scrollLeft = prevScrollLeft;
      rendered.viewport.scrollTop = prevScrollTop;
    }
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

  function renderTab() {
    if (authBlocked || isAuthRoute()) {
      slotHost.style.display = "none";
      swarmOpen = false;
      orgModalOpen = false;
      orgModalFullscreen = false;
      drawer.classList.remove("open");
      orgModalBackdrop.classList.remove("open");
      orgModal.classList.remove("open");
      swarmTab.setAttribute("aria-expanded", "false");
      return;
    }
    slotHost.style.display = "block";

    const activeCnt = Number(swarmData?.active_count || 0);
    const totalCnt = Number(swarmData?.total_count || 0);
    swarmTab.classList.toggle("active", swarmOpen);
    swarmTab.setAttribute("aria-expanded", String(swarmOpen));
    swarmChevron.textContent = swarmOpen ? "›" : "‹";

    if (activeCnt > 0) {
      swarmDot.className = "pulse-dot";
      swarmTabCount.textContent = String(activeCnt);
      swarmTabCount.className = "swarm-count live";
      swarmTabCount.style.display = "inline-flex";
      swarmTab.title = omT(`${activeCnt} 个子代理正在运行`, `${activeCnt} subagent(s) running`);
    } else if (totalCnt > 0) {
      swarmDot.className = "dot";
      swarmTabCount.textContent = String(totalCnt);
      swarmTabCount.className = "swarm-count";
      swarmTabCount.style.display = "inline-flex";
      swarmTab.title = omT(`共 ${totalCnt} 个子代理/分工记录`, `${totalCnt} subagent/assignment record(s)`);
    } else {
      swarmDot.className = "dot";
      swarmTabCount.style.display = "none";
      swarmTab.title = omT("打开 Swarm 子代理分工面板", "Open Swarm subagent panel");
    }

    applyTabPosition();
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
    if (orgNodeShowUnread(m)) {
      const u = document.createElement("span");
      u.className = "st-badge blocked";
      u.textContent = omT(`未读 ${m.unread}`, `${m.unread} unread`);
      badges.append(u);
    }
    badges.append(statusBadgeEl(orgNodeEffectiveStatus(m)));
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
        orgModalOpen = false;
        orgModalFullscreen = false;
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

    const activeSubTab = normalizeSubTab(swarmSubTab, Boolean(ns));
    swarmSubTab = activeSubTab;

    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";

    const subSeg = document.createElement("div");
    subSeg.className = "seg";
    const subTabs = [
      ["flow", omT("流程", "Workflow")],
      ["overview", omT("分工", "Details")],
    ];
    if (ns) {
      subTabs.push(["board", omT(`留言板 (${ns.board_total || 0})`, `Board (${ns.board_total || 0})`)]);
    }
    for (const [key, label] of subTabs) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `seg-btn ${activeSubTab === key ? "active" : ""}`.trim();
      b.textContent = label;
      b.addEventListener("click", () => {
        swarmSubTab = key;
        renderDrawer();
      });
      subSeg.append(b);
    }
    toolbar.append(subSeg);

    if (activeSubTab === "overview") {
      const filterBtn = document.createElement("button");
      filterBtn.type = "button";
      filterBtn.className = "btn";
      filterBtn.textContent = swarmActiveOnly ? omT("显示全部", "Show all") : omT("仅看活跃", "Active only");
      filterBtn.addEventListener("click", () => {
        swarmActiveOnly = !swarmActiveOnly;
        renderDrawer();
      });
      toolbar.append(filterBtn);
    }
    body.append(toolbar);

    if (activeSubTab === "flow") {
      const hasWf = Boolean(d.workflow);
      const hasOrg = Boolean(d.org_chart && Array.isArray(d.org_chart.nodes) && d.org_chart.nodes.length > 0);
      if (!hasWf && !hasOrg) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = omT("当前数据不含流程与架构视图，请切换至分工明细查看", "Diagram data unavailable; switch to Details tab");
        body.append(empty);
        const goDetails = document.createElement("button");
        goDetails.type = "button";
        goDetails.className = "btn";
        goDetails.style.alignSelf = "center";
        goDetails.textContent = omT("查看分工明细", "View details");
        goDetails.addEventListener("click", () => {
          swarmSubTab = "overview";
          renderDrawer();
        });
        body.append(goDetails);
        return;
      }
      if (d.workflow && d.workflow.summary) {
        body.append(renderProgressSummary(d.workflow));
      }
      if (hasOrg) {
        body.append(renderOrgChartQuickCard(d.org_chart));
      }
      body.append(renderWorkflowDiagram(d.workflow || null));
      return;
    }

    if (ns && activeSubTab === "board") {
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
        swarmSubTab = "flow";
        selectedOrgNodeId = null;
        orgModalOpen = false;
        orgModalFullscreen = false;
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
    drawer.className = `drawer ${visible ? "open" : ""}`.trim();
    if (!visible) {
      drawer.style.width = "";
      return;
    }

    const effectiveW = clampDrawerWidth(swarmDrawerWidth);
    drawer.style.width = `${effectiveW}px`;

    const prevBody = drawer.querySelector(".drawer-body");
    const prevScroll = prevBody ? prevBody.scrollTop : 0;

    drawer.textContent = "";

    const resizeHandle = document.createElement("div");
    resizeHandle.className = "drawer-resize-handle";
    resizeHandle.title = omT("拖动调整侧边栏宽度", "Drag to resize drawer width");
    resizeHandle.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      e.stopPropagation();
      const rect = drawer.getBoundingClientRect();
      drawerResizeDrag = {
        pointerId: e.pointerId,
        startX: e.clientX,
        origWidth: rect.width || clampDrawerWidth(swarmDrawerWidth),
      };
      resizeHandle.classList.add("dragging");
    });
    drawer.append(resizeHandle);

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

    if (hasOrgChartData(swarmData)) {
      const orgBtn = document.createElement("button");
      orgBtn.type = "button";
      orgBtn.className = `btn org-header-btn ${orgModalOpen ? "active" : ""}`.trim();
      orgBtn.textContent = omT("组织架构图 ⤢", "Org chart ⤢");
      orgBtn.title = omT("在独立浮层中查看组织架构图", "View organization chart in expanded overlay");
      orgBtn.addEventListener("click", () => {
        setOrgModalOpen(!orgModalOpen);
      });
      actions.append(orgBtn);
    }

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
        swarmSubTab = "flow";
        selectedOrgNodeId = null;
        if (key === "global") {
          orgModalOpen = false;
          orgModalFullscreen = false;
        }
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
    hint.textContent = omT("展开时每 5 秒自动同步 · 可沿右侧边缘上下拖动标签", "Syncs every 5 s while open · drag right-edge tab vertically");
    foot.append(hint);
    if (swarmTabY !== null) {
      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "link-btn";
      resetBtn.textContent = omT("重置标签位置", "Reset tab position");
      resetBtn.addEventListener("click", () => {
        swarmTabY = null;
        saveTabY(null);
        applyTabPosition();
        renderDrawer();
      });
      foot.append(resetBtn);
    }
    drawer.append(foot);

    if (prevScroll > 0) {
      body.scrollTop = prevScroll;
    }
  }

  function setOrgModalOpen(next) {
    orgModalOpen = Boolean(next) && swarmOpen && hasOrgChartData(swarmData);
    if (!orgModalOpen) {
      orgModalFullscreen = false;
    }
    renderDrawer();
    renderOrgModal();
  }

  function setSwarmOpen(next) {
    swarmOpen = next;
    if (!swarmOpen) {
      orgModalOpen = false;
      orgModalFullscreen = false;
    } else if (!currentSessionId && !swarmInspectSessionId) {
      swarmScope = "global";
    }
    renderTab();
    renderDrawer();
    renderOrgModal();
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
    if (swarmOpen && !drawerResizeDrag) renderDrawer();
    try {
      const params = new URLSearchParams({ scope: effectiveScope });
      if (effectiveSession) params.set("session_id", effectiveSession);
      const resp = await fetch(`${SWARM_URL}?${params.toString()}`, {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (resp.status === 401 || resp.status === 403) {
        authBlocked = true;
        renderTab();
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
      if (!hasOrgChartData(swarmData)) {
        orgModalOpen = false;
        orgModalFullscreen = false;
      }
      renderTab();
      if (swarmOpen && !drawerResizeDrag) {
        renderDrawer();
        renderOrgModal();
      }
    }
  }

  swarmTab.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const rect = swarmTab.getBoundingClientRect();
    tabDrag = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origTop: rect.top || Math.round((window.innerHeight || 800) * 0.42),
      moved: false,
    };
  });

  window.addEventListener("pointermove", (e) => {
    if (tabDrag && e.pointerId === tabDrag.pointerId) {
      const dx = e.clientX - tabDrag.startX;
      const dy = e.clientY - tabDrag.startY;
      if (!tabDrag.moved && Math.hypot(dx, dy) > 5) {
        tabDrag.moved = true;
      }
      if (tabDrag.moved) {
        swarmTabY = tabDrag.origTop + dy;
        applyTabPosition();
      }
    }
    if (drawerResizeDrag && e.pointerId === drawerResizeDrag.pointerId) {
      const dx = drawerResizeDrag.startX - e.clientX;
      swarmDrawerWidth = clampDrawerWidth(drawerResizeDrag.origWidth + dx);
      drawer.style.width = `${swarmDrawerWidth}px`;
    }
    if (orgPanState && e.pointerId === orgPanState.pointerId) {
      const dx = e.clientX - orgPanState.startX;
      const dy = e.clientY - orgPanState.startY;
      if (!orgPanState.moved && Math.hypot(dx, dy) > 3) {
        orgPanState.moved = true;
      }
      if (orgPanState.moved) {
        orgPanState.viewport.scrollLeft = Math.max(0, orgPanState.origLeft - dx);
        orgPanState.viewport.scrollTop = Math.max(0, orgPanState.origTop - dy);
      }
    }
  });

  function finishPointerOps(e) {
    if (tabDrag && e.pointerId === tabDrag.pointerId) {
      const wasMoved = tabDrag.moved;
      tabDrag = null;
      if (wasMoved) {
        suppressTabClick = true;
        const rect = swarmTab.getBoundingClientRect();
        swarmTabY = rect.top;
        applyTabPosition();
        saveTabY(swarmTabY);
      }
    }
    if (drawerResizeDrag && e.pointerId === drawerResizeDrag.pointerId) {
      drawerResizeDrag = null;
      const h = drawer.querySelector(".drawer-resize-handle");
      if (h) h.classList.remove("dragging");
      saveDrawerWidth(swarmDrawerWidth);
    }
    if (orgPanState && e.pointerId === orgPanState.pointerId) {
      orgPanState.viewport.classList.remove("panning");
      orgPanState = null;
    }
  }

  window.addEventListener("pointerup", finishPointerOps);
  window.addEventListener("pointercancel", finishPointerOps);

  swarmTab.addEventListener("click", (e) => {
    e.stopPropagation();
    if (suppressTabClick) {
      suppressTabClick = false;
      return;
    }
    setSwarmOpen(!swarmOpen);
  });

  window.addEventListener("resize", () => {
    applyTabPosition();
    if (swarmOpen) {
      const effectiveW = clampDrawerWidth(swarmDrawerWidth);
      drawer.style.width = `${effectiveW}px`;
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (orgModalOpen) {
      setOrgModalOpen(false);
      return;
    }
    if (swarmOpen) {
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
      selectedOrgNodeId = null;
      orgModalOpen = false;
      orgModalFullscreen = false;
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
        renderTab();
        if (swarmOpen) {
          renderDrawer();
          renderOrgModal();
        }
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
    renderTab();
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
