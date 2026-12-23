"use strict";

// Keep the scanner's secondary mode controls and template bindings.
(() => {
  let enabled = false;
  let running = false;
  let signature = "";
  const select = document.querySelector("#secondaryFilterSelect");
  const toggle = document.querySelector("#secondaryModeToggle");
  const start = document.querySelector("#start");
  const stop = document.querySelector("#stop");
  const originalStart = start.onclick;
  const originalStop = stop.onclick;

  window.renderSecondaryState = meta => {
    enabled = !!meta.settings.secondary_enabled;
    running = !!meta.secondary.running;
    toggle.checked = enabled;
    toggle.disabled = !!meta.scan.running || running;
    const templates = meta.framework?.secondary || [];
    const next = meta.framework ? JSON.stringify([templates, meta.settings.secondary_filter]) : signature;
    if (next !== signature) {
      signature = next;
      select.replaceChildren();
      select.add(new Option("选择二次筛选器", ""));
      templates.forEach(item => {
        const option = new Option(item.label, item.id);
        option.setAttribute("data-no-translate", "");
        select.add(option);
      });
      select.add(new Option("＋ 导入二次筛选器", "__import__"));
      select.value = meta.settings.secondary_filter || "";
      select.dispatchEvent(new Event("styled-select-sync"));
    }
    select.disabled = !!meta.scan.running || running;
    select.dispatchEvent(new Event("styled-select-sync"));
    document.querySelector("#deleteSecondaryFilter").disabled = running || !!meta.scan.running || !meta.settings.secondary_filter;
    document.querySelector("#secondaryStatus").textContent = meta.secondary.error ||
      (running ? `已处理 ${meta.secondary.processed}，保留 ${meta.secondary.accepted}` : enabled ? "对一次筛选数据库执行二次筛选" : "");
    if (enabled) {
      start.innerHTML = '<span class="button-icon">▶</span>开始二次筛选';
      start.disabled = running || !meta.settings.secondary_filter;
      stop.disabled = !running;
      document.querySelector("#pause").disabled = true;
    } else start.innerHTML = '<span class="button-icon">▶</span>开始勘测';
  };

  select.onchange = async () => {
    try {
      if (select.value === "__import__") {
        const path = await window.stellarryDesktop.chooseFrameworkTemplate("secondary");
        if (path) {
          const result = await api("/api/secondary/import", {method:"POST", body:JSON.stringify({path})});
          await api("/api/settings", {method:"POST", body:JSON.stringify({secondary_filter:result.template.id})});
        }
      } else await api("/api/settings", {method:"POST", body:JSON.stringify({secondary_filter:select.value, secondary_enabled:enabled && !!select.value})});
      await refresh(false, true);
    } catch (error) { toast(error.message); signature=""; await refresh(); }
  };
  toggle.onchange = async () => {
    try {
      await api("/api/settings", {method:"POST",body:JSON.stringify({secondary_enabled:toggle.checked})});
      await refresh(false,true);
    } catch (error) { toast(error.message); toggle.checked=enabled; }
  };
  document.querySelector("#deleteSecondaryFilter").onclick = async () => {
    try {
      await api("/api/secondary/delete", {method:"POST",body:JSON.stringify({id:select.value})});
      await refresh(false,true);
    } catch (error) { toast(error.message); }
  };
  start.onclick = async event => {
    if (!enabled) return originalStart(event);
    try { await api("/api/secondary/start",{method:"POST",body:"{}"}); await refresh(); }
    catch (error) { toast(error.message); }
  };
  stop.onclick = async event => {
    if (!enabled && !running) return originalStop(event);
    try { await api("/api/secondary/stop",{method:"POST",body:"{}"}); await refresh(); }
    catch (error) { toast(error.message); }
  };
})();
