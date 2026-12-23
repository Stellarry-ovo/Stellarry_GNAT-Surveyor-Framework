"use strict";
(() => {
const state = {meta:{settings:window.initialAppearance||{}},token:new URLSearchParams(location.search).get("token")};
function applyEdgeBrightness(theme, value = state.meta?.settings?.edge_brightness?.[theme] ?? (theme === "dark" ? 100 : 45)) {
  document.documentElement.style.setProperty("--edge-strength", `${value}%`);
  $("#edgeBrightness").value = value;
  $("#edgeValue").value = `${value}%`;
  notifyAppearanceChange();
}

function applyTheme(theme) {
  if (!["dark", "light", "cream", "matcha", "peach", "berry", "seafoam", "caramel", "transparent", "custom"].includes(theme)) theme = "light";
  document.documentElement.dataset.theme = theme;
  applyEdgeBrightness(theme);
  $$(".theme-option").forEach(button => {
    const selected = button.dataset.themeChoice === theme;
    button.classList.toggle("selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
  applyTransparentBackground();
  applyCustomThemeSettings(state.meta?.settings || {});
  const scheme = theme==="custom" ? document.documentElement.style.colorScheme : ["dark","transparent"].includes(theme) ? "dark" : "light";
  document.querySelector('meta[name="color-scheme"]').content = scheme;
  nativeWindow?.setTitlebarTheme?.(scheme);
}

let backgroundWrites = Promise.resolve();
const backgroundControls = [
  ["cardSurfaceOpacity", "background_transparency", 56],
  ["buttonSurfaceOpacity", "button_background_transparency", 52],
];
const surfaceColourControls = [
  ["cardSurfaceColor", "card_background_color", "#132427", "card"],
  ["buttonSurfaceColor", "button_background_color", "#112528", "button"],
  ["transparentTextColor", "transparent_text_color", "#F1F6FA", "text"],
  ["transparentAccentColor", "transparent_accent_color", "#39C5BB", "accent"],
];
let transparentSurfaceSnapshot = null;
const customThemeControls = [
  ["customPageColor", "custom_page_color", "#E2EAF0"],
  ["customCardColor", "custom_card_color", "#EFF3F5"],
  ["customButtonColor", "custom_button_color", "#EBF1F5"],
  ["customTextColor", "custom_text_color", "#1C3143"],
  ["customAccentColor", "custom_accent_color", "#66CCFF"],
];
let customThemeSnapshot = null;

// Only share presentation settings, never application paths unrelated to appearance.
const appearanceKeys = [
  "background_path", "background_blur", "background_video_muted", "edge_brightness",
  ...[...backgroundControls, ...surfaceColourControls, ...customThemeControls].map(([, key]) => key),
];
function currentAppearance() {
  const settings = state.meta.settings;
  const theme = document.documentElement.dataset.theme || "dark";
  return {
    ...Object.fromEntries(appearanceKeys.map(key => [key, settings[key]])),
    theme, motion_speed: uiMotion.speed,
    edge_brightness: {...settings.edge_brightness, [theme]: $("#edgeBrightness").valueAsNumber},
  };
}
let appearancePending = false;
function notifyAppearanceChange() {
  if (document.body.dataset.panel || appearancePending) return;
  appearancePending = true;
  queueMicrotask(() => {
    appearancePending = false;
    window.dispatchEvent(new Event("appearancechange"));
  });
}

function applyCustomThemeSettings(settings = state.meta?.settings || {}) {
  notifyAppearanceChange();
  const root = document.documentElement;
  const colors = {};
  for (const [id, key, fallback] of customThemeControls) {
    const color = /^#[0-9a-f]{6}$/i.test(String(settings[key] || "")) ? settings[key].toUpperCase() : fallback;
    colors[key] = color;
    const input = $("#" + id);
    if (input && input.value.toUpperCase() !== color) input.value = color;
    const code = $("#" + id + "Code");
    if (code && code.value.toUpperCase() !== color) code.value = color;
    root.style.setProperty("--" + key.replaceAll("_", "-"), color);
  }
  if (root.dataset.theme === "custom") {
    const [r,g,b] = colors.custom_card_color.slice(1).match(/../g).map(x => parseInt(x,16));
    root.style.colorScheme = (299*r + 587*g + 114*b >= 145000) ? "light" : "dark";
    const rgb = String(colors.custom_accent_color).slice(1).match(/../g).map(part => parseInt(part,16)).join(",");
    root.style.setProperty("--accent", colors.custom_accent_color);
    root.style.setProperty("--accent-rgb", rgb);
  } else {
    root.style.removeProperty("color-scheme");
    root.style.removeProperty("--accent");
    root.style.removeProperty("--accent-rgb");
  }
}

function applyTransparentSurfaceSettings(settings = state.meta?.settings || {}) {
  notifyAppearanceChange();
  const root = document.documentElement;
  for (const [id, key, fallback, part] of surfaceColourControls) {
    const colour = /^#[0-9a-f]{6}$/i.test(String(settings[key] || "")) ? settings[key] : fallback;
    const input = $("#" + id);
    if (input && input.value.toLowerCase() !== colour.toLowerCase()) input.value = colour;
    const code = $("#" + id + "Code");
    if (code && code.value.toUpperCase() !== colour.toUpperCase()) code.value = colour.toUpperCase();
    root.style.setProperty(`--transparent-${part}-color`, colour);
    const rgb = colour.slice(1).match(/../g).map(part => parseInt(part,16)).join(",");
    root.style.setProperty(`--transparent-${part}-rgb`, rgb);
    if (part === "text") {
      const [r,g,b] = rgb.split(",").map(Number);
      root.toggleAttribute("data-dark-glass-text", 299*r + 587*g + 114*b < 145000);
    }
  }
  for (const [id, key, fallback] of backgroundControls) {
    const input = $("#" + id);
    const value = String(settings[key] ?? fallback);
    if (input && input.value !== value) input.value = value;
    const outputId = id === "cardSurfaceOpacity" ? "cardSurfaceValue" : "buttonSurfaceValue";
    const output = $("#" + outputId);
    const colourId = id === "cardSurfaceOpacity" ? "cardSurfaceColor" : "buttonSurfaceColor";
    if (output) output.textContent = `${$("#" + colourId)?.value.toUpperCase() || ""} · ${value}%`;
    root.style.setProperty(id === "cardSurfaceOpacity" ? "--transparent-card-alpha" : "--transparent-button-alpha", String(Number(value) / 100));
  }
  for (const [surface, colourKey, opacityKey] of [
    ["card", "card_background_color", "background_transparency"],
    ["button", "button_background_color", "button_background_transparency"],
  ]) {
    const colour = String(settings[colourKey] || (surface === "card" ? "#132427" : "#112528")).slice(1);
    const rgb = colour.match(/../g).map(part => parseInt(part,16)).join(",");
    const opacity = Math.max(0, Math.min(100, Number(settings[opacityKey] ?? (surface === "card" ? 56 : 52)))) / 100;
    root.style.setProperty(`--transparent-${surface}-fill`, `rgba(${rgb},${opacity})`);
  }
  const transparent = root.dataset.theme === "transparent";
  for (const element of document.querySelectorAll(
    ".app-shell :is(.button,.icon-button,.window-button,.grade-settings-button,.close-choice-button,.modal-close,.category-chip),.modal-overlay :is(.button,.icon-button,.window-button,.grade-settings-button,.close-choice-button,.modal-close,.category-chip)"
  )) {
    if (transparent) element.style.setProperty("background", "var(--transparent-button-fill)", "important");
    else element.style.removeProperty("background");
  }
}

function applyVideoSound(settings) {
  const muted = settings.background_video_muted !== false;
  for (const button of $$("#videoSound [data-video-muted]")) {
    const selected = button.dataset.videoMuted === String(muted);
    button.classList.toggle("selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  }
  const video = $("#themeBackgroundVideo");
  const silent = muted || !!document.documentElement.dataset.panel || video.hidden;
  video.muted = silent;
  if (!silent && video.hasAttribute("src")) {
    const resume = () => {
      if (video.hidden || state.meta.settings.background_video_muted !== false) return;
      video.muted = false;
      video.play().catch(() => {});
    };
    video.play().catch(error => {
      if (error.name !== "NotAllowedError" || video.muted || video.hidden) return;
      video.muted = true;
      video.play().catch(() => {});
      document.addEventListener("click", resume, {once:true});
    });
  }
  notifyAppearanceChange();
}

function applyBackgroundEffects(settings) {
  const root = document.documentElement;
  applyTransparentSurfaceSettings(settings);
  const blur = Math.max(0, Math.min(2, Number(settings.background_blur) || 0));
  $$("#backgroundBlur [data-background-blur]").forEach(button => {
    const selected = Number(button.dataset.backgroundBlur) === blur;
    button.classList.toggle("selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
  root.style.setProperty("--background-blur", `${[0, 8, 20][blur]}px`);
  // WebView cannot sample the desktop. Native DWM blur makes this transparent
  // window opaque, so only the optional media layer receives CSS blur.
}

let currentMediaPath, mediaRevision=0;
function applyTransparentBackground() {
  const settings = state.meta?.settings || {};
  const active = document.documentElement.dataset.theme === "transparent";
  const layer = $("#themeBackground");
  const image = $("#themeBackgroundImage");
  const video = $("#themeBackgroundVideo");
  if (!layer || !image || !video) return;
  const path = settings.background_path || "";
  if(currentMediaPath!==path){currentMediaPath=path;mediaRevision++;}
  const url = active && path ? `/api/background?token=${encodeURIComponent(state.token)}&v=${mediaRevision}` : "";
  const isVideo = /\.(mp4|webm)$/i.test(path);
  layer.hidden = !active;
  // Apply CSS blur only to actual user-selected media. WebView cannot sample
  // desktop pixels, so the desktop itself remains clear when no media is set.
  layer.classList.toggle("has-media", active && Boolean(path));
  for (const media of [image, video]) {
    const source = (media === video) === isVideo ? url : "";
    media.hidden = !source;
    if ((media.getAttribute("src") || "") === source) continue;
    if (source) {
      media.src = source;
      if (media === video) video.play().catch(() => {});
    } else {
      if (media === video) video.pause();
      media.removeAttribute("src");
      if (media === video) video.load();
    }
  }
  const name = $("#themeBackgroundName");
  applyVideoSound(settings);
  if (name) name.textContent = path ? path.split(/[\\/]/).pop() : "未选择背景";
  applyBackgroundEffects(settings);
}

function waitForWindowComposition() {
  // Clearing/replacing a media source invalidates WebView2's transparent
  // surface. Let that surface reach the compositor before restoring the
  // selected page-level media effect.
  return new Promise(resolve => {
    let settled = false;
    let fallback = null;
    const finish = () => {
      if (settled) return;
      settled = true;
      if (fallback !== null) clearTimeout(fallback);
      resolve();
    };
    fallback = setTimeout(finish, 250);
    requestAnimationFrame(() => requestAnimationFrame(() => {
      setTimeout(finish, 80);
    }));
  });
}

async function saveTransparentSettings(values) {
  const write = backgroundWrites.then(() => api("/api/settings", {method: "POST",
    headers:{"Content-Type":"application/json","X-App-Token":state.token}, body: JSON.stringify(values)}));
  backgroundWrites = write.catch(() => {});
  await write;
  if ("background_path" in values) {
    state.meta.settings.background_path = values.background_path;
    state.meta.settings.legacy_background = false;
    applyTransparentBackground();
    // Updating/clearing a media source can reset WebView2 composition. Wait
    // until the transparent surface has settled, then reapply page-level blur.
    await waitForWindowComposition();
    applyTransparentBackground();
  }
}

function openTransparentThemeEditor(open) {
  const overlay = $("#transparentThemeOverlay");
  const trigger = $("#transparentThemeEditButton");
  const wasOpen = overlay.classList.contains("open");
  if (open) {
    transparentSurfaceSnapshot = {
      theme: document.documentElement.dataset.theme,
      values: Object.fromEntries([
        "background_video_muted",
        ...backgroundControls.map(([, key]) => key),
        ...surfaceColourControls.map(([, key]) => key),
      ].map(key => [key, state.meta?.settings?.[key]])),
    };
    applyTheme("transparent");
    applyTransparentSurfaceSettings(state.meta?.settings || {});
  } else if (transparentSurfaceSnapshot && state.meta?.settings) {
    const theme = transparentSurfaceSnapshot.theme || "dark";
    Object.assign(state.meta.settings, transparentSurfaceSnapshot.values);
    applyTransparentSurfaceSettings(state.meta.settings);
    transparentSurfaceSnapshot = null;
    applyTheme(theme);
  }
  uiMotion.dialog(overlay, open, trigger);
  if (open && !wasOpen) $("#transparentThemeClose")?.focus();
  if (!open && wasOpen && trigger?.isConnected) trigger.focus();
}

function openCustomThemeEditor(open) {
  const overlay = $("#customThemeOverlay");
  const trigger = $("#customThemeEditButton");
  const wasOpen = overlay.classList.contains("open");
  if (open) {
    customThemeSnapshot = {
      theme: document.documentElement.dataset.theme,
      values: Object.fromEntries(customThemeControls.map(([, key]) => [key, state.meta?.settings?.[key]])),
    };
    applyTheme("custom");
    applyCustomThemeSettings(state.meta?.settings || {});
  } else if (customThemeSnapshot && state.meta?.settings) {
    const theme = customThemeSnapshot.theme || "dark";
    Object.assign(state.meta.settings, customThemeSnapshot.values);
    applyCustomThemeSettings(state.meta.settings);
    customThemeSnapshot = null;
    applyTheme(theme);
  }
  uiMotion.dialog(overlay, open, trigger);
  if (open && !wasOpen) $("#customThemeClose")?.focus();
  if (!open && wasOpen && trigger?.isConnected) trigger.focus();
}

document.addEventListener("keydown",event=>{
  if(event.key!=="Escape" || event.defaultPrevented) return;
  const top=[...document.querySelectorAll(".modal-overlay.open")].at(-1);
  if(!top) return;
  if(top.id==="transparentThemeOverlay"){
    event.preventDefault();
    openTransparentThemeEditor(false);
  }else if(top.id==="customThemeOverlay"){
    event.preventDefault();
    openCustomThemeEditor(false);
  }else if(top.id==="gradeSettingsOverlay"){
    event.preventDefault();
    uiMotion.dialog(top,false);
  }else if(top.id==="closeChoiceOverlay"){
    event.preventDefault();
    openCloseChoice(false);
  }else if(top.id==="settingsOverlay"){
    event.preventDefault();
    uiMotion.dialog(top,false);
  }
});
  const edge = $("#edgeBrightness");
  let edgeWrites = Promise.resolve();
  edge.addEventListener("input", () => applyEdgeBrightness(document.documentElement.dataset.theme, edge.valueAsNumber));
  edge.addEventListener("change", () => {
    const theme = document.documentElement.dataset.theme;
    const value = edge.valueAsNumber;
    const settings = state.meta.settings;
    const levels = settings.edge_brightness ??= {};
    levels[theme] = value;
    edgeWrites = edgeWrites.then(async () => {
      try {
        await api("/api/settings", {method:"POST", body:JSON.stringify({edge_brightness:levels})});
      } catch (error) {
        toast(`凹凸感强度未保存：${error.message}`);
      }
    });
  });
  let savedSpeed = uiMotion.speed, pending = Promise.resolve(), revision = 0;
  $$(".motion-options [data-speed]").forEach(button => button.addEventListener("click", () => {
    const motion_speed = button.dataset.speed;
    const request = ++revision;
    uiMotion.apply(motion_speed);
    window.dispatchEvent(new Event("motionchange"));
    pending = pending.then(async () => {
      if (request !== revision) return;
      try {
        await api("/api/settings", {method:"POST", body:JSON.stringify({motion_speed})});
        savedSpeed = state.meta.settings.motion_speed = motion_speed;
      } catch (error) {
        if (request !== revision) return;
        uiMotion.apply(savedSpeed);
        window.dispatchEvent(new Event("motionchange"));
        toast(error.message);
      }
    });
  }));
  $$(".theme-option").forEach(button => button.addEventListener("click", () => {
    const theme = button.dataset.themeChoice;
    applyTheme(theme);
    saveTransparentSettings({theme})
      .then(() => { if (state.meta?.settings) state.meta.settings.theme = theme; })
      .catch(error => toast(error.message));
  }));
  $("#transparentThemeEditButton")?.addEventListener("click", event => {
    event.stopPropagation();
    openTransparentThemeEditor(true);
  });
  $("#customThemeEditButton")?.addEventListener("click", event => {
    event.stopPropagation();
    openCustomThemeEditor(true);
  });
  $("#customThemeClose")?.addEventListener("click", () => openCustomThemeEditor(false));
  $("#customThemeOverlay")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) openCustomThemeEditor(false);
  });
  $("#cancelCustomTheme")?.addEventListener("click", () => openCustomThemeEditor(false));
  $("#applyCustomTheme")?.addEventListener("click", async event => {
    const button = event.currentTarget;
    button.disabled = true;
    const values = Object.fromEntries(customThemeControls.map(([, key]) =>
      [key, String(state.meta.settings[key]).toUpperCase()]));
    try {
      await saveTransparentSettings({...values, theme:"custom"});
      const saved = Object.assign(state.meta.settings,values,{theme:"custom"});
      customThemeSnapshot = null;
      applyTheme(saved.theme);
      openCustomThemeEditor(false);
      toast("自定义主题已应用");
    } catch (error) { toast(error.message); }
    finally { button.disabled = false; }
  });
  $("#transparentThemeClose")?.addEventListener("click", () => openTransparentThemeEditor(false));
  $("#transparentThemeOverlay")?.addEventListener("click", event => {
    if (event.target === event.currentTarget) openTransparentThemeEditor(false);
  });
  $("#cancelTransparentTheme")?.addEventListener("click", () => openTransparentThemeEditor(false));
  $("#applyTransparentTheme")?.addEventListener("click", async event => {
    const button = event.currentTarget;
    button.disabled = true;
    const values = Object.fromEntries([
      ["background_video_muted", state.meta.settings.background_video_muted !== false],
      ...backgroundControls.map(([, key]) => [key, Number(state.meta.settings[key])]),
      ...surfaceColourControls.map(([, key]) => [key, String(state.meta.settings[key]).toUpperCase()]),
    ]);
    try {
      values.theme = "transparent";
      await saveTransparentSettings(values);
      state.meta.settings.theme = "transparent";
      transparentSurfaceSnapshot = null;
      applyTheme("transparent");
      openTransparentThemeEditor(false);
      toast("透明主题样式已应用");
    } catch (error) {
      toast(error.message);
    } finally {
      button.disabled = false;
    }
  });
  $("#videoSound").addEventListener("click", event => {
    const button = event.target.closest("[data-video-muted]");
    if (!button) return;
    state.meta.settings.background_video_muted = button.dataset.videoMuted === "true";
    applyVideoSound(state.meta.settings);
  });
  $("#backgroundBlur")?.addEventListener("click", event => {
    const button = event.target.closest("[data-background-blur]");
    if (!button) return;
    const value = Number(button.dataset.backgroundBlur);
    state.meta.settings.background_blur = value;
    applyBackgroundEffects(state.meta.settings);
    saveTransparentSettings({background_blur: value}).catch(error => toast(error.message));
  });
  for (const [id, key] of backgroundControls) {
    const input = $("#" + id);
    input.addEventListener("input", () => {
      state.meta.settings[key] = input.valueAsNumber;
      applyTransparentSurfaceSettings(state.meta.settings);
    });
  }
  for (const [id, key] of surfaceColourControls) {
    $("#" + id)?.addEventListener("input", event => {
      state.meta.settings[key] = event.target.value.toUpperCase();
      applyTransparentSurfaceSettings(state.meta.settings);
    });
    const code = $("#" + id + "Code");
    code?.addEventListener("input", () => {
      const value = code.value.trim().toUpperCase();
      if (/^#[0-9A-F]{6}$/.test(value)) {
        state.meta.settings[key] = value;
        applyTransparentSurfaceSettings(state.meta.settings);
      }
    });
    code?.addEventListener("blur", () => {
      let value = code.value.trim().toUpperCase();
      if (/^[0-9A-F]{6}$/.test(value)) value = `#${value}`;
      if (!/^#[0-9A-F]{6}$/.test(value)) {
        code.value = String(state.meta.settings[key] || $("#" + id)?.value || "#132427").toUpperCase();
        return;
      }
      state.meta.settings[key] = value;
      applyTransparentSurfaceSettings(state.meta.settings);
    });
  }
  for (const [id, key] of customThemeControls) {
    const input = $("#" + id);
    const preview = value => {
      const colour = String(value).trim().toUpperCase();
      if (!/^#[0-9A-F]{6}$/.test(colour)) return;
      state.meta.settings[key] = colour;
      applyCustomThemeSettings(state.meta.settings);
    };
    input?.addEventListener("input", () => preview(input.value));
    const code = $("#" + id + "Code");
    code?.addEventListener("input", () => preview(code.value));
    code?.addEventListener("blur", () => {
      let value = code.value.trim().toUpperCase();
      if (/^[0-9A-F]{6}$/.test(value)) value = `#${value}`;
      if (!/^#[0-9A-F]{6}$/.test(value)) {
        code.value = String(state.meta.settings[key] || "#E2EAF0").toUpperCase();
        return;
      }
      preview(value);
    });
  }
  $("#chooseThemeBackground")?.addEventListener("click", async () => {
    try {
      const path = await window.stellarryDesktop?.chooseBackground?.();
      if (!path) return;
      await saveTransparentSettings({background_path: path});
    } catch (error) { toast(error.message); }
  });
  $("#clearThemeBackground")?.addEventListener("click", () => saveTransparentSettings({background_path: ""}).catch(error => toast(error.message)));

let panelSettings=window.panelOrigin ? window.initialAppearance : null, lastShared;
window.applySurveyTheme = applyTheme;
window.currentAppearance = currentAppearance;
window.receiveAppearance = settings => {
  if (!settings || !panelMode) return;
  panelSettings = settings;
  Object.assign(state.meta.settings, settings);
  if (uiMotion.speed!==settings.motion_speed) uiMotion.apply(settings.motion_speed);
  if(document.documentElement.dataset.theme!==settings.theme || currentMediaPath!==settings.background_path) {
    applyTheme(settings.theme);
  } else {
    applyEdgeBrightness(settings.theme);
    applyVideoSound(settings);
    applyCustomThemeSettings(settings);
    applyBackgroundEffects(settings);
  }
};
window.loadAppearance = async settings => {
  state.meta.settings = {...settings,...panelSettings};
  const current = state.meta.settings;
  uiMotion.apply(current.motion_speed);
  savedSpeed = uiMotion.speed;
  applyTheme(current.theme);
  if (window.panelOrigin && panelMode) {
    window.panelOrigin.x-=window.screenX;
    window.panelOrigin.y-=window.screenY;
    uiMotion.reveal($(`.${panelMode}-card`), window.panelOrigin);
    window.panelOrigin = null;
  }
  if (!current.background_path && current.legacy_background) {
    try {
      const info = await api("/api/background-info");
      if (info.kind && current.legacy_background && !current.background_path && current===state.meta.settings) {
        current.background_path = `背景.${info.kind.split("/")[1]}`;
        applyTransparentBackground();
      }
    } catch (error) { toast(error.message); }
  }
};
function shareAppearance(){
  if(panelMode || !panelChannel || window.desktopClosing) return;
  const settings=currentAppearance(), key=JSON.stringify(settings);
  if(key===lastShared) return;
  lastShared=key;
  panelChannel.postMessage({type:"appearance",settings});
}
window.addEventListener("appearancechange",shareAppearance);
window.addEventListener("motionchange",shareAppearance);
for (const media of [$("#themeBackgroundVideo"),$("#themeBackgroundImage")]) {
  media.addEventListener("error",()=>{
    if (!media.hasAttribute("src") || media.hidden) return;
    $("#themeBackground").classList.remove("has-media");
    toast("背景无法播放或显示，请检查文件位置和编码格式");
  });
}
})();
