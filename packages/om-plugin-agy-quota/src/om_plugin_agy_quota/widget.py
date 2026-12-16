"""Standalone Shadow DOM floating dock quota widget JS."""

from __future__ import annotations

import hashlib

QUOTA_WIDGET_JS = r"""(() => {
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
  if (window.__OM_PLUGIN_AGY_QUOTA__) return;
  window.__OM_PLUGIN_AGY_QUOTA__ = { version: "0.1.1" };

  const BASE_PATH = (typeof window.__OMNIGENT_BASE_PATH__ === "string"
    ? window.__OMNIGENT_BASE_PATH__
    : "").replace(/\/+$/, "");
  const API_URL = `${BASE_PATH}/v1/usage/quota`;
  const DOCK_ID = "omnigent-omplugin-dock";
  const SLOT_ID = "om-plugin-slot-agy-quota";
  const OVERLAY_ID = "om-plugin-overlay-agy-quota";
  const POS_STORAGE_KEY = "omnigent:omplugin-dock-pos";
  const POLL_INTERVAL_MS = 120000;
  const TICK_INTERVAL_MS = 30000;

  let data = null;
  let loading = false;
  let open = false;
  let authBlocked = false;
  let blockedPath = null;
  let lastFetchMs = 0;
  let lastHref = location.pathname + location.search;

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
    } else if (document.body && !document.body.contains(dock)) {
      document.body.appendChild(dock);
    }

    if (window.__OMNIGENT_OMPLUGIN_DOCK__) {
      return window.__OMNIGENT_OMPLUGIN_DOCK__;
    }

    let customPos = loadSavedPos();
    let dragState = null;
    let lastDragAt = 0;

    function applyPosition() {
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const rect = dock.getBoundingClientRect();
      const w = Math.max(rect.width || 140, 60);
      const h = Math.max(rect.height || 30, 30);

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
      window.dispatchEvent(new CustomEvent("omnigent:omplugin-dock-layout"));
    }

    function resetPosition() {
      customPos = null;
      savePos(null);
      applyPosition();
    }

    if (!dock.dataset.omDockInitialized) {
      dock.dataset.omDockInitialized = "1";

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
          try {
            dock.setPointerCapture(e.pointerId);
          } catch {}
        }
        if (dragState.moved) {
          customPos = {
            x: dragState.origLeft + dx,
            y: dragState.origTop + dy,
          };
          applyPosition();
        }
      });

      function finishDrag(e) {
        if (!dragState || e.pointerId !== dragState.pointerId) return;
        const wasMoved = dragState.moved;
        dragState = null;
        try {
          if (dock.hasPointerCapture && dock.hasPointerCapture(e.pointerId)) {
            dock.releasePointerCapture(e.pointerId);
          }
        } catch {}
        if (wasMoved) {
          lastDragAt = Date.now();
          const rect = dock.getBoundingClientRect();
          customPos = { x: rect.left, y: rect.top };
          savePos(customPos);
        }
      }

      window.addEventListener("pointerup", finishDrag);
      window.addEventListener("pointercancel", finishDrag);
      window.addEventListener("resize", applyPosition);

      if (typeof MutationObserver === "function" && document.body) {
        let rafPending = false;
        const obs = new MutationObserver(() => {
          if (rafPending || customPos) return;
          rafPending = true;
          requestAnimationFrame(() => {
            rafPending = false;
            applyPosition();
          });
        });
        obs.observe(document.body, { childList: true, subtree: true });
      }
    }

    const api = {
      dock,
      applyPosition,
      resetPosition,
      hasCustomPos: () => Boolean(loadSavedPos()),
      wasDraggedRecently: () => Date.now() - lastDragAt < 250,
    };
    window.__OMNIGENT_OMPLUGIN_DOCK__ = api;
    return api;
  }

  const slot = document.getElementById(SLOT_ID) || document.createElement("div");
  slot.id = SLOT_ID;
  slot.setAttribute("data-om-plugin", "agy-quota");
  slot.style.display = "none";
  const slotShadow = slot.shadowRoot || slot.attachShadow({ mode: "open" });

  const slotStyle = document.createElement("style");
  slotStyle.textContent = `
    :host {
      all: initial;
      display: inline-flex;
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
    .dot.crit {
      background: var(--status-red, #f04858);
    }
    .dot.muted {
      background: var(--muted-foreground, #8e99a4);
    }
    .pill-text {
      overflow: hidden;
      text-overflow: ellipsis;
    }
    @media (prefers-color-scheme: dark) {
      .pill {
        background: var(--card, rgba(24, 24, 27, 0.92));
        color: var(--foreground, #f4f4f5);
      }
    }
  `;

  const pill = document.createElement("button");
  pill.type = "button";
  pill.className = "pill";
  pill.setAttribute("aria-expanded", "false");
  pill.setAttribute("aria-label", omT("AGY 剩余配额", "AGY remaining quota"));

  const dot = document.createElement("span");
  dot.className = "dot muted";
  const pillText = document.createElement("span");
  pillText.className = "pill-text";
  pillText.textContent = omT("配额 …", "Quota …");
  pill.append(dot, pillText);
  slotShadow.append(slotStyle, pill);

  const overlay = document.getElementById(OVERLAY_ID) || document.createElement("div");
  overlay.id = OVERLAY_ID;
  overlay.setAttribute("data-om-plugin", "agy-quota-overlay");
  const overlayShadow = overlay.shadowRoot || overlay.attachShadow({ mode: "open" });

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
    .btn-icon {
      width: 26px;
      padding: 0;
      font-size: 14px;
      line-height: 1;
    }
    .spin {
      display: inline-block;
      animation: agySpin 0.9s linear infinite;
    }
    @keyframes agySpin {
      from { transform: rotate(0deg); }
      to { transform: rotate(360deg); }
    }
    .banner {
      margin-bottom: 8px;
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
    .pools {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .pool {
      padding: 8px 9px;
      border-radius: 9px;
      background: var(--muted, rgba(120, 120, 130, 0.08));
      border: 1px solid var(--border, rgba(120, 120, 130, 0.16));
    }
    .pool-name {
      font-size: 12px;
      font-weight: 600;
      margin-bottom: 7px;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .row {
      display: flex;
      flex-direction: column;
      gap: 4px;
      margin-top: 6px;
    }
    .row:first-of-type {
      margin-top: 0;
    }
    .row-top {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 8px;
      font-size: 11.5px;
    }
    .row-label {
      color: var(--muted-foreground, #71717a);
    }
    .row-pct {
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .row-pct.ok { color: var(--status-green, #2ea65c); }
    .row-pct.warn { color: var(--status-yellow, #d4972a); }
    .row-pct.crit { color: var(--status-red, #f04858); }
    .bar-track {
      height: 5px;
      width: 100%;
      border-radius: 9999px;
      background: rgba(120, 120, 130, 0.22);
      overflow: hidden;
    }
    .bar-fill {
      height: 100%;
      border-radius: 9999px;
      transition: width 0.25s ease;
      background: var(--status-green, #2ea65c);
    }
    .bar-fill.warn { background: var(--status-yellow, #d4972a); }
    .bar-fill.crit { background: var(--status-red, #f04858); }
    .reset-text {
      font-size: 10.5px;
      color: var(--muted-foreground, #71717a);
      font-variant-numeric: tabular-nums;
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
    .empty {
      padding: 12px 4px;
      text-align: center;
      color: var(--muted-foreground, #71717a);
      font-size: 12px;
    }
    @media (prefers-color-scheme: dark) {
      .card {
        background: var(--popover, var(--card, #18181b));
        color: var(--popover-foreground, var(--foreground, #f4f4f5));
      }
    }
  `;

  const card = document.createElement("div");
  card.className = "card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-label", omT("AGY 剩余配额详情", "AGY remaining quota details"));
  overlayShadow.append(overlayStyle, card);

  let dockApi = null;

  function mount() {
    dockApi = ensureSharedDock();
    if (!dockApi.dock.contains(slot)) {
      dockApi.dock.appendChild(slot);
    }
    if (document.body && !document.body.contains(overlay)) {
      document.body.appendChild(overlay);
    }
  }

  function strippedPath() {
    let p = location.pathname || "/";
    if (BASE_PATH && p.startsWith(BASE_PATH)) {
      p = p.slice(BASE_PATH.length) || "/";
    }
    return p;
  }

  function isAuthRoute() {
    const p = strippedPath();
    return p === "/login" || p === "/register" || p.startsWith("/auth/");
  }

  function severityClass(pct) {
    if (typeof pct !== "number") return "muted";
    if (pct < 10) return "crit";
    if (pct < 20) return "warn";
    return "ok";
  }

  function worstSeverity(pools) {
    let worst = 100;
    let seen = false;
    for (const pool of pools || []) {
      for (const k of ["five_hour", "weekly"]) {
        const w = pool && pool[k];
        if (w && typeof w.remaining_pct === "number") {
          seen = true;
          if (w.remaining_pct < worst) worst = w.remaining_pct;
        }
      }
    }
    return seen ? severityClass(worst) : "muted";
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

  function formatReset(iso) {
    if (!iso) return omT("未开始计时", "Not started");
    const targetMs = Date.parse(iso);
    if (Number.isNaN(targetMs)) return iso;
    const diffMs = targetMs - Date.now();
    const dt = new Date(targetMs);
    const pad = (n) => String(n).padStart(2, "0");
    const sameDay = dt.toDateString() === new Date().toDateString();
    const localTime = sameDay
      ? `${pad(dt.getHours())}:${pad(dt.getMinutes())}`
      : `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
    if (diffMs <= 0) {
      return omT(`即将重置 · ${localTime}`, `Resets soon · ${localTime}`);
    }
    const totalMins = Math.floor(diffMs / 60000);
    const days = Math.floor(totalMins / (60 * 24));
    const hours = Math.floor((totalMins % (60 * 24)) / 60);
    const mins = totalMins % 60;
    let rel;
    if (days > 0) {
      rel = omT(`${days}天${hours}小时后重置`, `Resets in ${days}d ${hours}h`);
    } else if (hours > 0) {
      rel = omT(`${hours}小时${mins}分后重置`, `Resets in ${hours}h ${mins}m`);
    } else {
      rel = omT(`${Math.max(1, mins)}分钟后重置`, `Resets in ${Math.max(1, mins)} min`);
    }
    return `${rel} · ${localTime}`;
  }

  function buildSummary(pools) {
    if (!Array.isArray(pools) || pools.length === 0) {
      return { text: omT("配额不可用", "Quota unavailable"), title: omT("点击查看详情", "Click for details") };
    }
    const gemini = pools.find((p) => p.id === "gemini") || pools[0];
    const claude = pools.find((p) => p.id === "claude_gpt");
    const parts = [];
    if (gemini) {
      const prefix = gemini.id === "gemini" ? "G" : gemini.short_name;
      const fh = gemini.five_hour ? `5h ${gemini.five_hour.remaining_pct}%` : "";
      const wk = gemini.weekly ? omT(`周 ${gemini.weekly.remaining_pct}%`, `Wk ${gemini.weekly.remaining_pct}%`) : "";
      const joined = [fh, wk].filter(Boolean).join(" · ");
      if (joined) parts.push(`${prefix} ${joined}`);
    }
    if (claude) {
      const c5 = claude.five_hour?.remaining_pct;
      const cw = claude.weekly?.remaining_pct;
      const cParts = [];
      if (typeof c5 === "number" && c5 < 100) cParts.push(`5h ${c5}%`);
      if (typeof cw === "number" && cw < 100) cParts.push(omT(`周 ${cw}%`, `Wk ${cw}%`));
      if (cParts.length > 0) {
        parts.push(`C ${cParts.join(" · ")}`);
      }
    }
    const tooltipLines = pools.map((p) => {
      const fh = p.five_hour ? `5h ${p.five_hour.remaining_pct}%` : "5h -";
      const wk = p.weekly ? omT(`周 ${p.weekly.remaining_pct}%`, `Wk ${p.weekly.remaining_pct}%`) : omT("周 -", "Wk -");
      return `${p.name}: ${fh} / ${wk}`;
    });
    return {
      text: parts.join(" · ") || omT("AGY 配额", "AGY quota"),
      title: tooltipLines.join("\n"),
    };
  }

  function positionCard() {
    if (!open) return;
    const pRect = slot.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const cardW = Math.min(336, vw - 20);
    card.style.width = `${cardW}px`;

    const cRect = card.getBoundingClientRect();
    const cardH = cRect.height || 280;

    let left = pRect.left;
    if (left + cardW > vw - 10) {
      left = Math.max(10, pRect.right - cardW);
    }
    left = Math.max(10, Math.min(vw - cardW - 10, left));

    let top = pRect.top - cardH - 8;
    if (top < 10) {
      top = Math.min(vh - cardH - 10, pRect.bottom + 8);
    }
    top = Math.max(10, top);

    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
  }

  function renderPill() {
    if (authBlocked || isAuthRoute()) {
      slot.style.display = "none";
      open = false;
      card.classList.remove("open");
      pill.setAttribute("aria-expanded", "false");
      return;
    }
    slot.style.display = "inline-flex";

    if (!data && loading) {
      dot.className = "dot muted";
      pillText.textContent = omT("配额 …", "Quota …");
      pill.title = omT("正在获取 AGY 配额…", "Fetching AGY quota…");
    } else if (data && data.ok && Array.isArray(data.pools) && data.pools.length > 0) {
      const sev = worstSeverity(data.pools);
      dot.className = `dot ${sev === "ok" ? "" : sev}`.trim();
      const summary = buildSummary(data.pools);
      pillText.textContent = summary.text;
      pill.title = summary.title;
    } else {
      dot.className = "dot warn";
      pillText.textContent = omT("配额异常", "Quota error");
      pill.title = data?.error ? omT(`获取失败: ${data.error}`, `Fetch failed: ${data.error}`) : omT("点击查看或重试", "Click to view or retry");
    }

    if (dockApi) {
      dockApi.applyPosition();
    }
  }

  function createWindowRow(label, win) {
    const row = document.createElement("div");
    row.className = "row";

    const top = document.createElement("div");
    top.className = "row-top";

    const lbl = document.createElement("span");
    lbl.className = "row-label";
    lbl.textContent = label;

    const pctEl = document.createElement("span");
    const pct = win && typeof win.remaining_pct === "number" ? win.remaining_pct : null;
    const sev = severityClass(pct);
    pctEl.className = `row-pct ${sev}`;
    pctEl.textContent = pct !== null ? `${pct}%` : "--";

    top.append(lbl, pctEl);

    const track = document.createElement("div");
    track.className = "bar-track";
    const fill = document.createElement("div");
    fill.className = `bar-fill ${sev === "ok" ? "" : sev}`.trim();
    fill.style.width = `${pct !== null ? pct : 0}%`;
    track.append(fill);

    const reset = document.createElement("div");
    reset.className = "reset-text";
    reset.textContent = win ? formatReset(win.reset_at) : omT("无数据", "No data");

    row.append(top, track, reset);
    return row;
  }

  function renderCard() {
    card.textContent = "";
    card.classList.toggle("open", open && !authBlocked && !isAuthRoute());
    pill.setAttribute("aria-expanded", String(open));
    if (!open || authBlocked || isAuthRoute()) return;

    const header = document.createElement("div");
    header.className = "header";

    const titleCol = document.createElement("div");
    titleCol.className = "title-col";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = omT("AGY 剩余配额", "AGY remaining quota");
    const subtitle = document.createElement("div");
    subtitle.className = "subtitle";
    subtitle.textContent = loading
      ? omT("正在刷新…", "Refreshing…")
      : formatRelativeUpdate(data?.fetched_at);
    titleCol.append(title, subtitle);

    const actions = document.createElement("div");
    actions.className = "actions";

    const refreshBtn = document.createElement("button");
    refreshBtn.type = "button";
    refreshBtn.className = "btn";
    refreshBtn.disabled = loading;
    const iconSpan = document.createElement("span");
    iconSpan.textContent = "↻";
    if (loading) iconSpan.className = "spin";
    const textSpan = document.createElement("span");
    textSpan.textContent = loading ? omT("刷新中", "Refreshing") : omT("刷新", "Refresh");
    refreshBtn.append(iconSpan, textSpan);
    refreshBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      fetchQuota(true);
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

    if (data?.error) {
      const banner = document.createElement("div");
      banner.className = data.ok ? "banner" : "banner err";
      banner.textContent = data.ok
        ? omT(`后台刷新失败，显示缓存数据（${data.error}）`, `Background refresh failed; showing cached data (${data.error})`)
        : omT(`获取配额失败：${data.error}`, `Failed to fetch quota: ${data.error}`);
      card.append(banner);
    } else if (data?.stale) {
      const banner = document.createElement("div");
      banner.className = "banner";
      banner.textContent = omT("正在后台更新最新配额…", "Updating latest quota in the background…");
      card.append(banner);
    }

    if (data && Array.isArray(data.pools) && data.pools.length > 0) {
      const poolsEl = document.createElement("div");
      poolsEl.className = "pools";
      for (const pool of data.pools) {
        const poolCard = document.createElement("div");
        poolCard.className = "pool";

        const pHeader = document.createElement("div");
        pHeader.className = "pool-name";
        pHeader.textContent = pool.name || pool.short_name || pool.id;
        poolCard.append(pHeader);

        poolCard.append(createWindowRow(omT("5 小时剩余", "5-hour remaining"), pool.five_hour));
        poolCard.append(createWindowRow(omT("周剩余", "Weekly remaining"), pool.weekly));
        poolsEl.append(poolCard);
      }
      card.append(poolsEl);
    } else {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = loading ? omT("正在查询 agy /quota…", "Querying agy /quota…") : omT("暂无可用配额数据", "No quota data available");
      card.append(empty);
    }

    const footer = document.createElement("div");
    footer.className = "footer";
    const hint = document.createElement("span");
    hint.textContent = omT("每 2 分钟自动更新 · 可拖动角标", "Auto-updates every 2 min · drag the badge to move");
    footer.append(hint);

    const hasCustom = dockApi?.hasCustomPos ? dockApi.hasCustomPos() : Boolean(loadSavedPos());
    if (hasCustom) {
      const resetPosBtn = document.createElement("button");
      resetPosBtn.type = "button";
      resetPosBtn.className = "link-btn";
      resetPosBtn.textContent = omT("重置位置", "Reset position");
      resetPosBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (dockApi?.resetPosition) {
          dockApi.resetPosition();
        } else {
          savePos(null);
        }
        renderCard();
      });
      footer.append(resetPosBtn);
    }
    card.append(footer);
    positionCard();
  }

  function setOpen(next) {
    open = next;
    renderCard();
    if (open && (!data || Date.now() - lastFetchMs > POLL_INTERVAL_MS)) {
      fetchQuota(false);
    }
  }

  async function fetchQuota(forceRefresh) {
    if (isAuthRoute()) {
      renderPill();
      return;
    }
    if (authBlocked && blockedPath === location.pathname && !forceRefresh) {
      return;
    }
    if (loading && !forceRefresh) return;

    loading = true;
    renderPill();
    if (open) renderCard();

    try {
      const url = forceRefresh ? `${API_URL}?refresh=1` : API_URL;
      const resp = await fetch(url, {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (resp.status === 401 || resp.status === 403) {
        authBlocked = true;
        blockedPath = location.pathname;
        loading = false;
        renderPill();
        return;
      }
      authBlocked = false;
      blockedPath = null;
      const body = await resp.json();
      data = body;
      lastFetchMs = Date.now();
    } catch (err) {
      if (!data) {
        data = {
          ok: false,
          error: err instanceof Error ? err.message : omT("网络请求失败", "Network request failed"),
          pools: [],
          fetched_at: new Date().toISOString(),
        };
      }
    } finally {
      loading = false;
      renderPill();
      if (open) renderCard();
    }
  }

  pill.addEventListener("click", (e) => {
    e.stopPropagation();
    if (dockApi?.wasDraggedRecently && dockApi.wasDraggedRecently()) {
      return;
    }
    setOpen(!open);
  });

  document.addEventListener("click", (e) => {
    if (!open) return;
    const path = typeof e.composedPath === "function" ? e.composedPath() : [];
    if (!path.includes(slot) && !path.includes(overlay)) {
      setOpen(false);
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && open) {
      setOpen(false);
    }
  });

  window.addEventListener("omnigent:omplugin-dock-layout", () => {
    if (open) positionCard();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && !isAuthRoute()) {
      if (Date.now() - lastFetchMs >= POLL_INTERVAL_MS) {
        fetchQuota(false);
      } else {
        renderPill();
        if (open) renderCard();
      }
    }
  });

  function checkRouteChange() {
    const cur = location.pathname + location.search;
    if (cur !== lastHref) {
      lastHref = cur;
      if (!isAuthRoute() && authBlocked) {
        authBlocked = false;
        blockedPath = null;
        fetchQuota(false);
      } else {
        renderPill();
        if (open) renderCard();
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
    if (document.visibilityState === "visible" && !isAuthRoute() && !authBlocked) {
      fetchQuota(false);
    }
  }, POLL_INTERVAL_MS);

  setInterval(() => {
    if (dockApi) dockApi.applyPosition();
    if (open) renderCard();
  }, TICK_INTERVAL_MS);

  function init() {
    mount();
    renderPill();
    if (!isAuthRoute()) {
      fetchQuota(false);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
"""

WIDGET_BYTES = QUOTA_WIDGET_JS.encode("utf-8")
WIDGET_ETAG = f'"{hashlib.sha256(WIDGET_BYTES).hexdigest()}"'


def get_widget_js() -> str:
    """Return the standalone Shadow DOM quota widget JavaScript source."""
    return QUOTA_WIDGET_JS
