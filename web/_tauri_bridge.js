"use strict";

// Native desktop operations are owned by Tauri; application data uses /api/.
(() => {
  const invoke = window.__TAURI__?.core?.invoke;
  if (invoke) {
  const shutdownSignal = new AbortController();
  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input, options = {}) => {
    if (window.desktopClosing) throw new DOMException("窗口正在退出", "AbortError");
    const signal = options.signal || (input instanceof Request ? input.signal : null);
    // Older WebView2 has AbortController but no AbortSignal.any. Keep the
    // forwarding listeners alive through response-body consumption as well.
    if (!signal) return originalFetch(input, {...options, signal: shutdownSignal.signal});
    if (typeof AbortSignal.any === "function") {
      return originalFetch(input, {...options, signal: AbortSignal.any([signal, shutdownSignal.signal])});
    }
    const controller = new AbortController();
    const forward = source => {
      controller.abort(source.reason);
      signal.removeEventListener("abort", onRequestAbort);
      shutdownSignal.signal.removeEventListener("abort", onShutdown);
    };
    const onRequestAbort = () => forward(signal);
    const onShutdown = () => forward(shutdownSignal.signal);
    signal.addEventListener("abort", onRequestAbort, {once: true});
    shutdownSignal.signal.addEventListener("abort", onShutdown, {once: true});
    if (signal.aborted) onRequestAbort();
    else if (shutdownSignal.signal.aborted) onShutdown();
    try {
      const response = await originalFetch(input, {...options, signal: controller.signal});
      // Callers consume JSON/text immediately; use a stream wrapper so abort
      // remains effective until the body is read, cancelled or fails.
      if (!response.body) { onRequestComplete(); return response; }
      const reader = response.body.getReader();
      const body = new ReadableStream({
        async pull(target) {
          try {
            const part = await reader.read();
            if (part.done) { onRequestComplete(); target.close(); }
            else target.enqueue(part.value);
          } catch (error) { onRequestComplete(); target.error(error); }
        },
        cancel(reason) { onRequestComplete(); return reader.cancel(reason); }
      });
      const wrapped = new Response(body, {status: response.status, statusText: response.statusText, headers: response.headers});
      for (const key of ["url", "redirected", "type"]) Object.defineProperty(wrapped, key, {value: response[key]});
      return wrapped;
    } catch (error) { onRequestComplete(); throw error; }
    function onRequestComplete() {
      signal.removeEventListener("abort", onRequestAbort);
      shutdownSignal.signal.removeEventListener("abort", onShutdown);
    }
  };
  window.prepareDesktopShutdown = () => {
    window.desktopClosing = true;
    shutdownSignal.abort();
    window.dispatchEvent(new Event("stellarry-desktop-shutdown"));
    return invoke("desktop_action", {action: "shutdownReady"});
  };
  window.addEventListener("unhandledrejection", event => {
    if (window.desktopClosing) { event.preventDefault(); return; }
    if (window.toast) window.toast(String(event.reason?.message || event.reason));
  });
  const call = (action, value = "") => invoke("desktop_action", { action, value });
  const bridge = {};
  bridge.saveExport = (name, bytes) => invoke("save_export", {name, data:Array.from(bytes)});
  for (const name of ["startMove", "minimize", "toggleMaximize", "closeWindow",
    "minimizeToTray", "quitApplication", "openPanel", "setTitlebarTheme",
    "chooseLegacyDirectory", "chooseBackground", "chooseSaveDirectory", "chooseGameExecutable", "chooseFrameworkTemplate",
    "clipboardRead", "clipboardWrite", "chooseDatabase", "toggleAlwaysOnTop", "windowState"]) {
    bridge[name] = (...args) => call(name, String(args[0] ?? ""));
  }
  window.stellarryDesktop = bridge;

  // Package QA is explicitly requested by the native host, with isolated data.
  if (new URL(location.href).searchParams.get("desktop-smoke") === "1") {
    (async () => {
      const deadline = Date.now() + 30000;
      let report;
      try {
        while (!document.querySelector("#categoryGrid button") || !window.surveyorInitialised) {
          if (Date.now() > deadline) throw new Error("前端初始化超时");
          await new Promise(resolve => setTimeout(resolve, 100));
        }
        await bridge.setTitlebarTheme(document.documentElement.dataset.theme || "light");
        const response = await fetch("/api/meta", {headers: {"X-App-Token": new URL(location.href).searchParams.get("token")}});
        if (!response.ok) throw new Error(`后台响应 ${response.status}`);
        report = {ok: true, host: "tauri", categoryCount: document.querySelectorAll("#categoryGrid button").length};
      } catch (error) { report = {ok: false, error: String(error)}; }
      await invoke("desktop_smoke_report", {report});
    })();
  }

  const syncMotion = () => document.documentElement.classList.toggle("motion-paused", document.hidden || !!window.desktopClosing);
  document.addEventListener("visibilitychange", syncMotion);
  window.addEventListener("stellarry-desktop-shutdown", syncMotion);
  syncMotion();

  }

  // The styled menu belongs to the page, not to the native IPC availability.
  // Local browser QA and desktop windows must expose the same editing actions.
  const bridge = window.stellarryDesktop || {
    clipboardRead: () => navigator.clipboard.readText(),
    clipboardWrite: text => navigator.clipboard.writeText(text),
  };
  let menu = null;
  const dismiss = () => { menu?.remove(); menu = null; };
  document.addEventListener("pointerdown", event => {
    if (!event.target.closest(".desktop-context-menu")) dismiss();
  }, true);
  document.addEventListener("keydown", event => { if (event.key === "Escape") dismiss(); });
  document.addEventListener("contextmenu", event => {
    event.preventDefault(); dismiss();
    const input = event.target.closest("input,textarea,[contenteditable=true]");
    const editable = input && !input.disabled && !input.readOnly;
    const selection = input && typeof input.selectionStart === "number"
      ? input.value.slice(input.selectionStart, input.selectionEnd) : String(window.getSelection());
    menu = document.createElement("div");
    menu.className = "desktop-context-menu";
    menu.setAttribute("role", "menu");
    const add = (label, action, enabled = true) => {
      const item = document.createElement("button");
      item.className = "button";
      item.type = "button"; item.textContent = label; item.disabled = !enabled;
      item.setAttribute("role", "menuitem");
      item.addEventListener("pointerdown", e => e.preventDefault());
      item.addEventListener("click", async () => {
        dismiss();
        try { await action(); } catch (error) { window.toast?.(error.message); }
      });
      menu.append(item);
    };
    const editCommand = name => { input?.focus(); document.execCommand(name); };
    const custom = window.surveyorContextActions?.(event.target) || [];
    custom.forEach(item => add(item.label, item.action, item.enabled !== false));
    if (editable) {
      add("撤销", () => editCommand("undo"));
      add("重做", () => editCommand("redo"));
      add("剪切", async () => { await bridge.clipboardWrite(selection); editCommand("delete"); }, !!selection);
    }
    if (editable || selection) add("复制", () => bridge.clipboardWrite(selection), !!selection);
    if (editable) {
      add("粘贴", async () => { const text = await bridge.clipboardRead(); input.focus(); document.execCommand("insertText", false, text); });
      add("全选", () => { input.focus(); if (input.select) input.select(); else document.execCommand("selectAll"); });
    } else if (selection) add("全选", () => document.execCommand("selectAll"));
    else if (!custom.length) add("刷新", () => location.reload());
    document.body.append(menu);
    menu.style.left = `${Math.max(8, Math.min(event.clientX, innerWidth - menu.offsetWidth - 8))}px`;
    menu.style.top = `${Math.max(8, Math.min(event.clientY, innerHeight - menu.offsetHeight - 8))}px`;
    menu.style.transformOrigin = `${event.clientX - menu.offsetLeft}px ${event.clientY - menu.offsetTop}px`;
  });
})();
