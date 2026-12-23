"use strict";
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
let accepted = false,
  results = [],
  resultsGalaxy = null,
  resultsSyncNs = 0,
  selectedPortal = "",
  refreshing = false,
  toastTimer = 0,
  closeBehavior = "ask",
  previewLoading = false;
let activeGrade = "";
let favoritesView = false, favoriteRows = [];
let activeGradeExplicit = false;
let selectedCategories = [];
let refreshMode = "auto";
let manualRefreshPending = false;
let lastScanRunning = false;
let lastScanPaused = false;
let lastScanFinishing = false;
let lastSecondaryRunning = false;
let multithreadingEnabled = false;
let searchParametersDirty = false;
const panelMode = new URLSearchParams(location.search).get("panel") || "";
let panelChannel = null;
let applyingPanelMessage = false;
let nativeWindow = null;
let currentDetailRow = null;
let currentDetailPreview = false;
let runtimeFeatures = {};
let selectedSaveSlot = 0;
let selectedGamePid = 0;
let savedGamePid = 0;
let saveListRequest = 0;
let gameProcessListRequest = 0;
async function loadGameProcesses(wantedPid = Number($("#gameProcessSelect")?.value || 0)) {
  const request = ++gameProcessListRequest;
  const select = $("#gameProcessSelect");
  if (!select) return;
  select.disabled = true;
  select.dispatchEvent(new Event("styled-select-sync"));
  try {
    const data = await api("/api/game-processes");
    if (request !== gameProcessListRequest) return;
    select.innerHTML = '<option value="0">未选择进程 · 游戏功能不可用</option>';
    for (const process of data.processes || []) {
      const option = document.createElement("option");
      option.value = String(process.pid);
      const path = String(process.path || "");
      const official = /[\\/]steamapps[\\/]common[\\/]/i.test(path);
      const english = window.surveyorI18n?.language === "en";
      option.textContent = `PID ${process.pid} · ${official
        ? (english ? "Steam release" : "Steam 正式版")
        : (english ? "Other game instance" : "其他游戏实例")}`;
      option.dataset.path = path;
      option.setAttribute("data-no-translate", "");
      option.title = path;
      select.appendChild(option);
    }
    const selected = (data.processes || []).some((item) => Number(item.pid) === Number(wantedPid))
      ? String(wantedPid) : "0";
    select.value = selected;
    selectedGamePid = Number(selected);
    updateGameProcessNote();
  } catch (error) {
    if (request === gameProcessListRequest)
      $("#gameProcessNote").textContent = error.message;
  } finally {
    if (request === gameProcessListRequest) {
      select.disabled = false;
      select.dispatchEvent(new Event("styled-select-sync"));
      applyRuntimeFeatures();
    }
  }
}
function updateGameProcessNote() {
  const option = $("#gameProcessSelect")?.selectedOptions[0];
  const pending = selectedGamePid !== savedGamePid;
  const english = window.surveyorI18n?.language === "en";
  if (!selectedGamePid) {
    $("#gameProcessNote").textContent = english
      ? "No game is selected by default. Choose the correct process; its PID appears in the option and full path below."
      : "默认不连接任何游戏。请选择正确进程；选项显示 PID，路径会显示在此处。";
  } else {
    $("#gameProcessNote").textContent =
      `${pending ? (english ? "Selection not saved · " : "尚未保存选择 · ") : ""}PID ${selectedGamePid} · ${option?.dataset.path || (english ? "Process path unavailable" : "进程路径不可用")}`;
  }
}
function applySaveSelection() {
  for (const selector of ["#jumpSelected","#detailNativeJump","#applyRestorePoint","#readRestorePoint"]) {
    const button = $(selector);
    if (!button) continue;
    if (!selectedSaveSlot) { button.disabled=true;button.dataset.saveBlocked="1";button.title="请先在设置中选择游戏存档并保存"; }
    else if (button.dataset.saveBlocked) { delete button.dataset.saveBlocked;button.disabled=!!button.dataset.featureBlocked;button.title=button.dataset.featureBlocked?button.title:""; if(selector==="#detailNativeJump"&&!currentDetailRow)button.disabled=true; }
  }
}
async function loadSaveSlots() {
  const request = ++saveListRequest;
  const select = $("#saveSlotSelect");
  const wanted = Number(select.value || 0);
  select.disabled = true;
  select.dispatchEvent(new Event("styled-select-sync"));
  try {
    const data = await api(`/api/save-slots?directory=${encodeURIComponent($("#saveDirectory").value)}`);
    if(request !== saveListRequest) return;
    select.innerHTML = '<option value="0">未选择存档 · 传送不可用</option>';
    for(const row of data.slots) {
      const option=document.createElement("option");
      option.value=String(row.slot);
      option.dataset.saveName=row.name;
      option.dataset.noTranslate="";
      option.disabled=!row.available;
      select.appendChild(option);
    }
    updateSaveLabels();
    select.value=data.slots.some(row=>row.slot===wanted&&row.available)?String(wanted):"0";
    $("#saveSlotNote").textContent=data.slots.length?"请选择与游戏当前载入相同的存档，并保存。切换游戏存档后也需更新此选择。":"此目录未找到可用恢复点，请检查存档目录，并在游戏内创建恢复点。";
  } catch(error) { if(request === saveListRequest) { select.innerHTML='<option value="0">读取失败 · 请刷新存档列表</option>';$("#saveSlotNote").textContent=error.message; } }
  finally { if(request === saveListRequest) { select.disabled=false;select.dispatchEvent(new Event("styled-select-sync")); } }
}
function updateSaveLabels() {
  const english=window.surveyorI18n?.language==="en";
  for(const option of document.querySelectorAll("#saveSlotSelect option[data-save-name]")) {
    option.textContent=`${option.dataset.saveName} · ${english?"Save":"存档"} ${option.value}${option.disabled?(english?" (unreadable)":"（无法读取）"):""}`;
  }
  $("#saveSlotSelect")?.dispatchEvent(new Event("styled-select-sync"));
}
window.addEventListener("surveyor-language-changed", updateSaveLabels);
function applyRuntimeFeatures() {
  const controls = {survey:["#start"],full_preview:["#coordinateSearchButton","#generateFullDetail"],upload_status:["#calibrateUploadStatus"],restore_reload:["#applyRestorePoint"],surface_jump:["#jumpSelected","#detailNativeJump"]};
  const processBlocked = !selectedGamePid || selectedGamePid !== savedGamePid;
  const processReason = !selectedGamePid
    ? "请先在设置中选择游戏进程（PID）"
    : "所选游戏进程尚未保存；请保存设置后使用";
  for (const [name, selectors] of Object.entries(controls)) {
    // In secondary mode the shared start button runs a database-only pass.
    // Any missing fields that require live game data are validated by the
    // secondary worker when it reaches those records.
    if (name === "survey" && $("#secondaryModeToggle")?.checked) continue;
    const feature = name === "surface_jump"
      ? (runtimeFeatures.restore_reload?.available ? runtimeFeatures.survey : runtimeFeatures.restore_reload)
      : runtimeFeatures[name];
    for (const selector of selectors) {
      const button = $(selector);
      if (!button) continue;
      if (processBlocked || !feature?.available) {
        button.disabled=true;
        button.dataset.featureBlocked="1";
        button.title=processBlocked ? processReason : feature?.reason || "该功能未通过版本校准";
      } else if (button.dataset.featureBlocked) {
        delete button.dataset.featureBlocked;
        button.disabled=false;
        button.title="";
      }
    }
  }
  const calibrate = $("#calibrateRuntime");
  if (calibrate) {
    const calibrationBlocked = !selectedGamePid || lastScanRunning || calibrate.dataset.calibrationRunning === "1";
    calibrate.disabled = calibrationBlocked;
    calibrate.title = !selectedGamePid
      ? "请先选择要校准的游戏进程（PID）"
      : selectedGamePid !== savedGamePid
        ? "将使用当前选择的进程校准，并单独保存该 PID"
        : "";
  }
  applySaveSelection();
}
let refreshGeneration = 0;
let resultsByGrade = new Map();
let resultsById = new Map();
let activeDatabasePath = "";
let page = 1, pageKey = "", pageSize = 0;
const emptyDetailMarkup = $("#detailContent").innerHTML;
function clearStoredDetailIfDeleted() {
  if (!currentDetailPreview && currentDetailRow && !currentDetailRow.favorite && !results.some(row => row.id === currentDetailRow.id)) {
    resetDetail();
  }
}
function resetDetail() {
    currentDetailRow = null;
    currentDetailPreview = false;
    selectedPortal = "";
    localStorage.removeItem("surveyor-selected-portal");
    $("#detailContent").className = "detail-content empty-state";
    $("#detailContent").innerHTML = emptyDetailMarkup;
    $("#detailBadge").classList.add("hidden");
    delete $("#detailBadge").dataset.grade;
    $("#detailGradeTag").hidden = $("#detailActionRow").hidden = true;
    $("#exportDetailPng").disabled = true;
    $("#detailNativeJump").disabled = true;
}
function confirmRecordDeletion(message) {
  return new Promise(resolve => {
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay open";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.innerHTML = `<section class="record-delete-dialog"><h2>删除数据库记录</h2><p>${esc(message)}</p><p class="delete-note">仅删除当前数据库、对应周目的记录。删除后可再次勘测；此操作不可撤销。</p><div><button class="button" data-cancel>取消</button><button class="button delete-confirm" data-confirm>确认删除</button></div></section>`;
    const finish = value => { document.removeEventListener("keydown", onKey); overlay.remove(); resolve(value); };
    const onKey = event => { if (event.key === "Escape") finish(false); };
    overlay.querySelector("[data-cancel]").onclick = () => finish(false);
    overlay.querySelector("[data-confirm]").onclick = () => finish(true);
    overlay.onclick = event => { if (event.target === overlay) finish(false); };
    document.addEventListener("keydown", onKey);
    document.body.append(overlay);
    overlay.querySelector("[data-cancel]").focus();
  });
}
async function deleteArchivedRecords(payload, message) {
  if (lastScanRunning || lastSecondaryRunning || lastScanFinishing) return toast("请先停止任务并等待写入收尾，再删除数据");
  payload = { ...payload, database_path: activeDatabasePath };
  if (!await confirmRecordDeletion(message)) return;
  const outcome = await api("/api/results/delete", { method: "POST", body: JSON.stringify(payload) });
  while (refreshing) await new Promise(resolve => setTimeout(resolve, 30));
  resultsSyncNs = 0;
  await refresh(false);
  clearStoredDetailIfDeleted();
  panelChannel?.postMessage({ type: "records-deleted" });
  toast(`已删除 ${outcome.deleted} 条记录 · 相关坐标可再次勘测`);
}
window.surveyorContextActions = target => {
  const grade = target.closest("#gradeRail .grade-button");
  if (grade) return [{ label: "删除该等级所有数据", enabled: !lastScanRunning && !lastSecondaryRunning && !lastScanFinishing,
    action: () => deleteArchivedRecords({ mode: "grade", grade: grade.dataset.grade, galaxy: Number($("#galaxy").value) },
      `删除第 ${$("#galaxy").value} 周目 ${grade.dataset.grade} 等级的所有数据？`) }];
  const tr = target.closest("#resultRows tr[data-portal]");
  const row = tr && !favoritesView && results.find(item => item.portal === tr.dataset.portal);
  if (row) return [{ label: "删除该星球数据", enabled: !lastScanRunning && !lastSecondaryRunning && !lastScanFinishing,
    action: () => deleteArchivedRecords({ mode: "single", id: row.id, portal: row.portal, galaxy: row.galaxy },
      `删除第 ${row.galaxy} 周目 ${row.portal} 的单条记录？`) }];
  return [];
};
const RESOURCE_PREVIEWS = [
  ["骨龙", "assets/game-models/features/bone_dragon.png"],
  ["泰坦蠕虫", "assets/game-models/features/titan_worm.png"],
  ["海面水晶", "assets/game-models/features/sea_crystal_crystals.png"],
  ["怪异水晶生物", "assets/game-models/creatures/weirdcrystal.png"],
  ["三角龙", "assets/game-models/creatures/triceratops.png"],
  ["钻地生物", "assets/game-models/creatures/drill.png"],
  ["Lush 树木 01", "assets/game-models/hqtree/01.png"],
  ["Lush 树木 27", "assets/game-models/hqtree/27.png"],
];

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const value = await response.json();
  if (!response.ok) {
    if (path !== "/api/meta") {
      try {
        const meta = await api("/api/meta");
        runtimeFeatures = meta.runtime_features || {};
        applyRuntimeFeatures();
        panelChannel?.postMessage({type:"runtime-features",features:runtimeFeatures});
      } catch (_) {}
    }
    throw Error(value.error || "请求失败");
  }
  return value;
}
function esc(value) {
  return String(value ?? "").replace(
    /[&<>'"]/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[
        char
      ],
  );
}
function toast(text) {
  const node = $("#toast");
  node.textContent = text;
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 3200);
}
function position(value = {}) {
  return `${Number(value.x || 0).toFixed(1)}, ${Number(value.y || 0).toFixed(1)}, ${Number(value.z || 0).toFixed(1)}`;
}
function stateLabel(scan) {
  return scan.error
    ? "异常"
    : scan.paused
      ? "已暂停"
      : scan.running
        ? "勘测中"
        : "待机";
}
function setTheme(theme) {
  window.applySurveyTheme(theme);
}
function markRefreshPending(pending = true) {
  manualRefreshPending = Boolean(pending);
  $("#refreshButton")?.classList.toggle("pending", manualRefreshPending);
}
function applyRefreshMode(mode) {
  refreshMode = mode === "manual" ? "manual" : "auto";
  $$(".refresh-mode-option").forEach((node) => {
    const selected = node.dataset.refreshChoice === refreshMode;
    node.classList.toggle("selected", selected);
    node.setAttribute("aria-checked", String(selected));
  });
  const button = $("#refreshButton");
  button.dataset.mode = refreshMode;
  button.title = refreshMode === "manual" ? "刷新界面 · 手动模式" : "立即刷新界面";
  $("#refreshModeNote").textContent =
    refreshMode === "manual" ? "后台持续勘测 · 按需同步界面" : "自动同步界面数据";
  markRefreshPending(refreshMode === "manual" && lastScanRunning);
}
function renderGradeRail(grades) {
  if (!grades.some((item) => item.name === activeGrade))
    activeGrade = grades[0]?.name || "";
  const rail = $("#gradeRail");
  const buttons = [...rail.querySelectorAll(".grade-button")];
  if (buttons.length !== grades.length || grades.some((item,i)=>buttons[i].dataset.grade!==item.name)) {
    buttons.forEach(button=>button.remove());
    rail.insertAdjacentHTML("beforeend",grades.map(item=>
      `<button type="button" class="grade-button${item.name === activeGrade ? " selected" : ""}" data-grade="${esc(item.name)}"><span>${esc(item.name)}</span><small></small></button>`
    ).join(""));
  }
  for (const button of rail.querySelectorAll(".grade-button")) {
    const selected=button.dataset.grade===activeGrade;
    button.classList.toggle("selected",selected);
    button.setAttribute("aria-pressed",String(selected));
    const count=`(${(resultsByGrade.get(button.dataset.grade)||[]).length})`;
    if(button.lastElementChild.textContent!==count) button.lastElementChild.textContent=count;
  }
  $("#gradeRail").style.setProperty(
    "--grade-count",
    Math.max(2, grades.length),
  );
  const activeIndex = Math.max(0, grades.findIndex((item) => item.name === activeGrade));
  $("#gradeRail .grade-indicator").style.transform = `translateX(${activeIndex * 100}%)`;
  $$("#gradeRail .grade-button").forEach(
    (button) =>
      (button.onclick = () => {
        if(favoritesView) setFavorites(false,true);
        activeGrade = button.dataset.grade;
        activeGradeExplicit = true;
        renderGradeRail(window.currentGrades || []);
        renderRows();
        if (!applyingPanelMessage && panelChannel)
          panelChannel.postMessage({ type: "grade", grade: activeGrade });
      }),
  );
}
function renderFramework(meta) {
  window.frameworkMeta = meta;
  const scoring = $("#scoringProfileSelect"),
    filter = $("#searchFilterSelect");
  scoring.innerHTML =
    meta.framework.scoring
      .map(
        (item) => `<option data-no-translate value="${esc(item.id)}" data-description="${esc(item.description || "")}" data-deletable="${item.deletable ? "true" : "false"}">${esc(item.label)}</option>`,
      )
      .join("") + '<option value="__import__">＋ 导入评分版本…</option>';
  filter.innerHTML =
    meta.framework.filters
      .filter(
        (item) =>
          item.scoringProfile === "*" ||
          item.scoringProfile === meta.settings.scoring_profile,
      )
      .map(
        (item) => `<option ${item.id === "universal.no_filter" ? "" : "data-no-translate"} value="${esc(item.id)}" data-description="${esc(item.description || "")}" data-deletable="${item.deletable ? "true" : "false"}">${esc(item.label)}</option>`,
      )
      .join("") + '<option value="__import__">＋ 导入筛选器…</option>';
  scoring.value = meta.settings.scoring_profile;
  filter.value = meta.settings.search_filter;
  scoring.dispatchEvent(new Event("styled-select-sync"));
  filter.dispatchEvent(new Event("styled-select-sync"));
  window.currentGrades = meta.settings.grade_scheme || [];
  renderGradeRail(window.currentGrades);
}
function renderCategories(meta) {
  if (!selectedCategories.length)
    selectedCategories = [...(meta.settings.categories || meta.categories)];
  $("#categoryGrid").innerHTML = meta.categories
    .map(
      (name) =>
        `<button class="category-chip ${selectedCategories.includes(name) ? "selected" : ""}" type="button" data-category="${esc(name)}"><span>${esc(name)}</span></button>`,
    )
    .join("");
  $$("#categoryGrid button").forEach(
    (button) =>
      (button.onclick = () => {
        const name = button.dataset.category;
        selectedCategories = selectedCategories.includes(name)
          ? selectedCategories.filter((item) => item !== name)
          : [...selectedCategories, name];
        if (!selectedCategories.length) selectedCategories = [name];
        renderCategories(meta);
      }),
  );
  $("#toggleCategories").textContent =
    selectedCategories.length === meta.categories.length ? "取消全选" : "全选";
  $("#toggleCategories").onclick = () => {
    selectedCategories =
      selectedCategories.length === meta.categories.length
        ? [meta.categories[0]]
        : [...meta.categories];
    renderCategories(meta);
  };
}
async function saveFrameworkSelection() {
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        scoring_profile: $("#scoringProfileSelect").value,
        search_filter: $("#searchFilterSelect").value,
      }),
    });
    await refresh(false, true);
  } catch (error) {
    toast(error.message);
    await refresh(false, true);
  }
}
async function importTemplate(kind) {
  try {
    const path = await nativeWindow?.chooseFrameworkTemplate(kind);
    if (!path) return;
    await api("/api/framework/import", {
      method: "POST",
      body: JSON.stringify({ kind, path }),
    });
    toast("模板已导入");
    await refresh(false, true);
  } catch (error) {
    toast(error.message);
  }
}
async function deleteTemplate(kind, requestedId = "") {
  const select = $(
    kind === "filter" ? "#searchFilterSelect" : "#scoringProfileSelect",
  );
  try {
    await api("/api/framework/delete", {
      method: "POST",
      body: JSON.stringify({ kind, id: requestedId || select.value }),
    });
    toast("模板已删除");
    await refresh(false, true);
  } catch (error) {
    toast(error.message);
  }
}
function openGradeSettings() {
  const grades = window.currentGrades || [];
  $("#gradeSettingsRows").innerHTML = grades
    .map(
      (item, index) =>
        `<div class="grade-settings-row"><input class="grade-name" value="${esc(item.name)}" maxlength="8"><input class="grade-minimum" type="number" min="-1000" max="123" value="${Number(item.minimum)}"><input class="grade-color" type="text" maxlength="7" aria-label="等级颜色" value="${esc(item.color || defaultGradeColor(item.name,$("#scoringProfileSelect").value))}"><button type="button" data-remove-grade="${index}">×</button></div>`,
    )
    .join("");
  uiMotion.dialog($("#gradeSettingsOverlay"),true,$("#gradeSettingsButton"));
}

function installPanelMode() {
  if (!["detail", "results"].includes(panelMode)) return;
  document.body.dataset.panel = panelMode;
  document.documentElement.dataset.panel = panelMode;
  const purpose = $(".brand-purpose");
  if (purpose)
    purpose.textContent = panelMode === "detail" ? "星球详细信息" : "已收录星球";
  const header = $(".header-card");
  const tools = $(panelMode === "detail" ? ".detail-heading-actions" : ".results-heading-actions");
  if (header && tools) {
    tools.classList.add("panel-nav-tools");
    header.appendChild(tools);
  }
  if (panelMode === "results" && header) {
    const grades = $("#gradeToolbar");
    grades.classList.add("panel-nav-grade-toolbar");
    header.appendChild(grades);
  }
}

function installPanelSync() {
  if (typeof BroadcastChannel === "undefined") return;
  panelChannel = new BroadcastChannel("stellarry-gnat-surveyor-ui");
  panelChannel.addEventListener("message", async (event) => {
    const message = event.data || {};
    applyingPanelMessage = true;
    try {
      if (message.type === "runtime-features") {
        runtimeFeatures = message.features || {};
        applyRuntimeFeatures();
      } else if (message.type === "grade" && message.grade) {
        setFavorites(false);
        activeGrade = message.grade;
        renderGradeRail(window.currentGrades || []);
        renderRows();
      } else if (message.type === "records-deleted") {
        while (refreshing) await new Promise(resolve => setTimeout(resolve, 30));
        resultsSyncNs = 0;
        await refresh(false);
        clearStoredDetailIfDeleted();
      } else if (message.type === "scan-state") {
        lastScanRunning = Boolean(message.running);
        lastSecondaryRunning = Boolean(message.secondary);
        lastScanFinishing = Boolean(message.finishing);
        if (!message.running && !message.secondary) await refresh(false);
      } else if (message.type === "selection" && message.portal) {
        await selectResult(message.portal);
      } else if (message.type === "detail" && panelMode === "detail" && message.row) {
        renderDetail(message.row, Boolean(message.preview), false);
      } else if (message.type === "appearance" && panelMode) {
        window.receiveAppearance(message.settings);
      } else if (message.type === "request-state" && !panelMode) {
        panelChannel.postMessage({
          type: "state",
          grade: activeGrade,
          portal: selectedPortal,
          appearance: window.currentAppearance(),
          row: currentDetailRow,
          preview: currentDetailPreview,
        });
      } else if (message.type === "state" && panelMode) {
        activeGrade = message.grade || activeGrade;
        selectedPortal = message.portal || selectedPortal;
        window.receiveAppearance(message.appearance);
        renderGradeRail(window.currentGrades || []);
        renderRows();
        if (panelMode === "detail" && message.row)
          renderDetail(message.row, Boolean(message.preview), false);
      }
    } finally {
      applyingPanelMessage = false;
    }
  });
  if (panelMode) panelChannel.postMessage({ type: "request-state" });
}

function enhanceSelectControls() {
  if ($("#styledSelectMenu")) return;
  const menu = document.createElement("div");
  menu.id = "styledSelectMenu";
  menu.className = "styled-select-menu";
  menu.setAttribute("role", "listbox");
  menu.hidden = true;
  document.body.appendChild(menu);
  let active = null;
  const close = () => {
    active?.trigger.setAttribute("aria-expanded", "false");
    active = null;
    menu.hidden = true;
    menu.replaceChildren();
  };
  const sync = (control) => {
    const option = control.select.selectedOptions[0];
    control.trigger.querySelector("span").textContent = window.surveyorI18n?.sourceText(option) || option?.textContent || "—";
    control.trigger.querySelector("span").toggleAttribute("data-no-translate", option?.hasAttribute("data-no-translate") || false);
    control.trigger.disabled = control.select.disabled;
  };
  const open = (control) => {
    if (control.select.disabled) return;
    if (active?.select === control.select) return close();
    close();
    active = control;
    const items = [...control.select.options].map((option) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "styled-select-option";
      item.dataset.value = option.value;
      item.innerHTML = `<strong>${esc(window.surveyorI18n?.sourceText(option) || option.textContent)}</strong>${option.dataset.description ? `<small>${esc(option.dataset.description)}</small>` : ""}`;
      if (option.hasAttribute("data-no-translate")) item.querySelector("strong").setAttribute("data-no-translate", "");
      if (option.dataset.deletable === "true" && option.value !== "__import__") {
        const remove = document.createElement("span");
        remove.className = "styled-select-option-delete";
        remove.textContent = "×";
        remove.title = `删除${control.select.id === "searchFilterSelect" ? "筛选器" : "评分版本"}`;
        remove.setAttribute("role", "button");
        remove.tabIndex = 0;
        const requestDelete = (event) => {
          event.preventDefault();
          event.stopPropagation();
          close();
          deleteTemplate(control.select.id === "searchFilterSelect" ? "filter" : "scoring", option.value);
        };
        remove.onclick = requestDelete;
        remove.onkeydown = (event) => {
          if (["Enter", " "].includes(event.key)) requestDelete(event);
        };
        item.appendChild(remove);
      }
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", String(option.selected));
      item.disabled = option.disabled;
      item.onclick = () => {
        control.select.value = option.value;
        control.select.dispatchEvent(new Event("change", { bubbles: true }));
        sync(control);
        close();
        control.trigger.focus();
      };
      return item;
    });
    menu.replaceChildren(...items);
    const rect = control.trigger.getBoundingClientRect();
    const below = innerHeight - rect.bottom;
    const desired = Math.min(286, Math.max(96, items.length * 34 + 10));
    const openAbove = below < Math.min(desired, 180) && rect.top > below;
    const menuWidth = control.select.id === "searchFilterSelect"
      ? Math.min(340, Math.max(280, rect.width))
      : control.select.id === "scoringProfileSelect"
        ? Math.min(220, Math.max(170, rect.width))
        : rect.width;
    menu.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - menuWidth - 8))}px`;
    menu.style.width = `${menuWidth}px`;
    menu.style.maxHeight = `${Math.max(96, Math.min(286, openAbove ? rect.top - 12 : below - 12))}px`;
    menu.style.top = openAbove ? "auto" : `${rect.bottom + 5}px`;
    menu.style.bottom = openAbove ? `${innerHeight - rect.top + 5}px` : "auto";
    menu.hidden = false;
    control.trigger.setAttribute("aria-expanded", "true");
    menu.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  };
  $$('select').forEach((select, index) => {
    if (select.dataset.styled === "1") return;
    const labels = Array.from(select.labels || []);
    select.dataset.styled = "1";
    select.classList.add("styled-select-native");
    const wrapper = document.createElement("span");
    const compact = ["scoringProfileSelect", "searchFilterSelect", "secondaryFilterSelect"].includes(select.id);
    wrapper.className = `styled-select${compact ? " styled-select-compact" : ""}`;
    select.parentNode.insertBefore(wrapper, select);
    wrapper.appendChild(select);
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "styled-select-trigger";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    trigger.innerHTML = '<span></span><i aria-hidden="true"></i>';
    select.inert = true;
    select.tabIndex = -1;
    trigger.id = `${select.id || `styled-${index}`}-trigger`;
    wrapper.appendChild(trigger);
    for (const label of labels) label.htmlFor = trigger.id;
    const name = select.getAttribute("aria-label");
    if (name) trigger.setAttribute("aria-label", name);
    const control = { select, trigger };
    sync(control);
    trigger.onclick = () => open(control);
    trigger.onkeydown = (event) => {
      if (["Enter", " ", "ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        open(control);
      }
    };
    select.addEventListener("change", () => sync(control));
    select.addEventListener("styled-select-sync", () => sync(control));
  });
  document.addEventListener("pointerdown", (event) => {
    if (active && !event.target.closest(".styled-select, .styled-select-menu")) close();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && active) {event.preventDefault();close();}
  });
  window.addEventListener("resize", close);
}

function bindSmoothScrolling() {
  let idleTimer = 0;
  const onScroll = () => {
    document.body.classList.add("is-scrolling");
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => document.body.classList.remove("is-scrolling"), 130);
  };
  $$(".detail-content, .sidebar").forEach((element) =>
    element.addEventListener("scroll", onScroll, { passive: true }),
  );
  new ResizeObserver(() => {
    if ($(".table-shell").clientHeight && capacity() !== pageSize) renderRows();
  }).observe($(".table-shell"));
}

function initialiseNativeWindow() {
  nativeWindow = window.stellarryDesktop || null;
}

function rebuildResultGroups() {
  resultsByGrade = new Map();
  resultsById = new Map();
  results.forEach((row) => {
    resultsById.set(String(row.id), row);
    const grade = String((row.generation || {}).grade || "");
    if (!resultsByGrade.has(grade)) resultsByGrade.set(grade, []);
    resultsByGrade.get(grade).push(row);
  });
}

function mergeResultChanges(changes) {
  if (!changes.length) return;
  const appended = [];
  let gradeChanged = false;
  changes.forEach((row) => {
    const key = String(row.id);
    const prior = resultsById.get(key);
    if (prior) {
      const priorGrade = String((prior.generation || {}).grade || "");
      if (prior.detail_available && !row.detail_available) {
        row = prior;
      } else {
        const loadedGeneration = prior._uiDetailLoaded
          ? { ...(prior.generation || {}) }
          : null;
        Object.assign(prior, row);
        if (loadedGeneration)
          prior.generation = { ...loadedGeneration, ...(row.generation || {}) };
        row = prior;
      }
      gradeChanged ||= priorGrade !== String((row.generation || {}).grade || "");
    } else {
      appended.push(row);
      resultsById.set(key, row);
    }
  });
  if (appended.length) {
    appended.sort((left, right) => Number(left.id) - Number(right.id));
    if (!results.length || Number(results.at(-1).id) < Number(appended[0].id)) {
      results.push(...appended);
    } else {
      results.push(...appended);
      results.sort((left, right) => Number(left.id) - Number(right.id));
    }
  }
  if (gradeChanged) {
    rebuildResultGroups();
  } else {
    appended.forEach((row) => {
      const grade = String((row.generation || {}).grade || "");
      if (!resultsByGrade.has(grade)) resultsByGrade.set(grade, []);
      resultsByGrade.get(grade).push(row);
    });
  }
}

function capacity() {
  const shell = $(".table-shell");
  return Math.max(1, Math.floor((shell.clientHeight - shell.querySelector("thead").offsetHeight) / 30));
}
function goToPage(target) {
  page = target;
  renderRows();
}
function drawPager(last) {
  const nav = document.getElementById("resultPager");
  const key = `${page}/${last}`;
  if (nav.dataset.range === key) return;
  nav.dataset.range = key;
  nav.replaceChildren();
  function button(label, target) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.disabled = target < 1 || target > last;
    b.onclick = () => goToPage(target);
    if (label === String(page)) b.setAttribute("aria-current", "page");
    nav.append(b);
    return b;
  }
  function jump() {
    const b = button("…", page);
    b.title = "跳转到指定页";
    b.setAttribute("aria-label", b.title);
    b.onclick = () => {
      const input = document.createElement("input");
      input.type = "number";
      input.min = 1;
      input.max = last;
      input.value = page;
      input.setAttribute("aria-label", "跳转页码");
      b.replaceWith(input);
      input.onblur = () => input.replaceWith(b);
      input.onkeydown = event => {
        if (event.key === "Escape") input.blur();
        if (event.key !== "Enter") return;
        event.preventDefault();
        const value = input.valueAsNumber;
        if (!Number.isInteger(value) || value < 1 || value > last) {
          toast(`请输入 1 至 ${last} 的整数页码`);
          return;
        }
        input.blur();
        goToPage(value);
      };
      input.focus();
      input.select();
    };
  }
  const home = button("首页", 1);
  if (page === 1) {
    home.disabled = true;
    home.setAttribute("aria-current", "page");
  }
  button("上一页", page - 1);
  const first = Math.max(2, Math.min(page - 1, last - 3));
  if (last > 5 && first + 3 === last) jump();
  for (let n = first; n < Math.min(first + 3, last); n++) button(String(n), n);
  if (first + 3 < last) jump();
  if (last > 1) button(String(last), last);
  button("下一页", page + 1);
}

function renderRows(focusIndex = -1) {
  const body = $("#resultRows");
  const visible = favoritesView ? favoriteRows : activeGrade
    ? (resultsByGrade.get(activeGrade) || [])
    : results;
  $("#noResults").classList.toggle("hidden", visible.length > 0);
  const key = JSON.stringify([activeDatabasePath, favoritesView, activeGrade, $("#galaxy").value, $("#minimumInput").value]);
  const size = capacity();
  if (key !== pageKey) page = 1;
  else if (size !== pageSize) page = 1 + Math.floor((page - 1) * pageSize / size);
  if (Number.isInteger(focusIndex) && focusIndex >= 0) page = 1 + Math.floor(focusIndex / size);
  pageKey = key;
  pageSize = size;
  const last = Math.ceil(visible.length / size) || 1;
  page = Math.min(page, last);
  drawPager(last);
  const start = (page - 1) * size;
  body.innerHTML = visible
    .slice(start, start + size)
    .map((row, offset) => {
      const index = start + offset;
      const g = row.generation || {};
      const name = g.default_procedural_planet_name || g.planet_name || `星球 ${Number(row.slot) + 1}`;
      const upload = uploadStatusLabel(g.planet_upload_evidence === "NATIVE_DISCOVERY_UI_RECORD" ? g.planet_upload_status : null);
      return `<tr data-index="${index}" data-portal="${esc(row.portal)}" class="${row.portal === selectedPortal && (!favoritesView || row.galaxy===currentDetailRow?.galaxy) ? "selected" : ""}"><td class="dot-column">${row.seen ? "" : '<i class="unread-dot"></i>'}</td><td>${index + 1}</td><td>${esc(g.score ?? "—")}</td><td class="portal">${esc(row.portal)}</td><td class="upload-status" data-state="${esc(g.planet_upload_status || "PENDING_OR_UNAVAILABLE")}">${esc(upload)}</td><td data-no-translate title="${esc(name)}">${esc(name)}</td></tr>`;
    })
    .join("");
  body
    .querySelectorAll("tr[data-index]")
    .forEach(
      (node) => (node.onclick = () => favoritesView ? chooseFavorite(visible[Number(node.dataset.index)]) : selectResult(node.dataset.portal)),
    );
}
function uploadStatusLabel(status) {
  if (status === "UPLOADED") return "已上传";
  if (status === "NOT_UPLOADED") return "未上传";
  return "未确认";
}
function detailItem(label, value) {
  return `<div class="info-item"><span>${esc(label)}</span><strong title="${esc(value)}">${esc(value)}</strong></div>`;
}
function detailValue(value) {
  if (Array.isArray(value)) return value.join("、");
  if (value && typeof value === "object") return JSON.stringify(value, null, 2);
  return String(value ?? "—");
}
function contractGroupsHtml(contract) {
  if (!contract || !Array.isArray(contract.groups)) return "";
  return contract.groups.map((group) => {
    const items = (group.items || []).map((item) => {
      const resource = Array.isArray(item.asset_refs) && item.asset_refs.length;
      const tag = resource ? "button" : "div";
      const scrollable = item.key === "creature_roles" ? " info-item-scroll" : "";
      const attrs = resource
        ? ` type="button" class="info-item info-item-resource${scrollable}" data-asset-group="${esc(group.id)}" data-asset-key="${esc(item.key)}" title="查看游戏资源外观"`
        : ` class="info-item${scrollable}"`;
      const swatch = item.colour_hex
        ? `<i class="inline-colour-swatch" style="--swatch:${esc(item.colour_hex)}" title="${esc(item.colour_hex)}"></i>`
        : "";
      const originalName = ["planet_name", "system_name", "galaxy_name"].includes(item.key);
      return `<${tag}${attrs}><span>${esc(item.label)}</span><strong${originalName ? " data-no-translate" : ""}>${esc(detailValue(item.value))}${swatch}</strong>${resource ? '<i class="asset-action-label" aria-hidden="true">查看外观</i>' : ""}</${tag}>`;
    }).join("");
    return items ? `<section class="detail-info-group" data-group="${esc(group.id || "other")}"><h4 class="detail-section-title">${esc(group.title || "其他信息")}</h4><div class="info-grid">${items}</div></section>` : "";
  }).join("");
}
function assetsForItem(contract, item) {
  const refs = new Set(Array.isArray(item?.asset_refs) ? item.asset_refs : []);
  return (Array.isArray(contract?.asset_catalog) ? contract.asset_catalog : [])
    .filter((asset) => refs.has(asset.id));
}
function openAssetBrowser(title, assets, source) {
  document.querySelector("#runtimeAssetLightbox")?.remove();
  const overlay = document.createElement("div");
  overlay.id = "runtimeAssetLightbox";
  overlay.className = "asset-lightbox";
  overlay.setAttribute("role", "dialog");
  overlay.setAttribute("aria-modal", "true");
  const cards = assets.map((asset) => {
    const variables = Array.isArray(asset.variable_names) && asset.variable_names.length
      ? asset.variable_names.join("、") : asset.native_name;
    return `<article class="asset-preview-card">${asset.preview_url ? `<img src="${esc(asset.preview_url)}" alt="${esc(asset.translated_name || asset.native_name)} 外观" loading="lazy">` : '<div class="asset-image-missing">该模型预览尚未构建</div>'}<div><b>${esc(asset.translated_name || asset.native_name || "未命名资源")}</b><code>${esc(variables || "—")}</code></div></article>`;
  }).join("");
  overlay.innerHTML = `<div class="asset-lightbox-panel${assets.length === 1 ? " single" : ""}"><button class="asset-lightbox-close" type="button" aria-label="关闭">×</button><header><h3>${esc(title)}</h3><span>${assets.length} 项游戏资源</span></header><div class="asset-preview-grid">${cards || '<div class="asset-image-missing">没有可展示的资源</div>'}</div></div>`;
  const close = () => uiMotion.dialog(overlay,false,source,true);
  overlay.querySelector(".asset-lightbox-close").onclick = close;
  overlay.onclick = (event) => { if (event.target === overlay) close(); };
  document.body.appendChild(overlay);
  uiMotion.dialog(overlay,true,source);
}
function renderDetail(row, preview = false, broadcast = true) {
  currentDetailRow = row;
  currentDetailPreview = preview;
  const generation = row.generation || {};
  const array20 = Number(generation.array_20_count || 0),
    array10 = Number(generation.array_10_count || 0);
  const planetName = generation.default_procedural_planet_name || generation.planet_name || `星球 ${Number(row.slot) + 1}`;
  const scoreLabel = generation.score === undefined || generation.score === null
    ? generation.grade || "未评分"
    : `${generation.scoring_system_label ? generation.scoring_system_label+" · " : ""}${generation.grade || "—"} · ${generation.score} 分`;
  $("#detailBadge").textContent = `${row.favorite ? "收藏 · " : preview && !row.detail_available ? "临时 · " : ""}${scoreLabel}`;
  $("#detailBadge").classList.remove("hidden");
  $("#detailContent").className = "detail-content";
  const contract = generation.full_detail_contract || generation.compact_detail_contract;
  const grouped = contractGroupsHtml(contract);
  const scoreBreakdown = contract?.score_breakdown;
  const scoreItems = generation.scoring_breakdown || (Array.isArray(scoreBreakdown?.items) ? scoreBreakdown.items : []);
  const score = {items:scoreItems.map(item=>({...item,group:item.group || (item.points<0?"扣分项":"客观分")})),evidence_incomplete:scoreBreakdown?.evidence_incomplete};
    const groups = [...new Set(["客观分", "附加分一", "附加分二", "补偿",
      ...(score.items || []).map(item => item.group).filter(Boolean), "扣分项"])];
    const groupedItems = groups.map(group => {
      const rows = (score.items || []).filter(item => item.group === group);
      const body = rows.length
        ? rows.map(item => `<div class="score-item${Number(item.points) < 0 ? " negative" : ""}"><span>${esc(item.label)}</span><b>${Number(item.points) >= 0 ? "+" : ""}${esc(item.points)}</b></div>`).join("")
        : (group === "扣分项" && score.evidence_incomplete ? '<div class="score-item"><span>此记录未保存完整评分依据</span><b>—</b></div>'
          : group === "扣分项" && !(score.items || []).some(item => Number(item.points) < 0) ? '<div class="score-item score-clear"><span>无扣分</span><b>0</b></div>' : "");
      return body ? `<section class="score-group"><h5>${esc(group)}</h5><div class="score-items">${body}</div></section>` : "";
    }).join("");

  const scoreBreakdownHtml = scoreItems.length ? `<h4 class="detail-section-title">评分明细 · ${esc(generation.score ?? scoreBreakdown?.score ?? "—")} 分</h4><div class="score-groups">${groupedItems}</div>` : "";
  $("#detailContent").innerHTML = `
  ${preview && !row.favorite && !row.detail_available ? '<div class="preview-notice"><i></i><span><b>坐标预览</b>不会自动加入勘测结果；点击星星可保存到收藏夹。</span></div>' : ""}
  <div class="detail-title-row"><h3 class="detail-title" data-no-translate><span>[${esc(generation.grade || "—")}]</span> ${esc(planetName)}</h3><div class="detail-title-actions"><button id="calibrateUploadStatus" class="button detail-full-button" type="button">校准上传状态</button>${!preview && !row.detail_available ? '<button id="generateFullDetail" class="button detail-full-button" type="button">生成完整信息</button>' : ""}</div></div>
  <section class="detail-info-group"><h4 class="detail-section-title">在线发现服务</h4><div class="info-grid">${detailItem("星球上传状态", uploadStatusLabel(generation.planet_upload_evidence === "NATIVE_DISCOVERY_UI_RECORD" ? generation.planet_upload_status : null))}</div></section>
  ${grouped || `<div class="info-grid">${detailItem("传送门坐标", row.portal)}${detailItem("周目", row.galaxy)}${detailItem("星球序号", Number(row.slot) + 1)}${detailItem("评级", generation.grade || "—")}${detailItem("分数", generation.score ?? "—")}${detailItem("星球大小", row.planet_size)}${detailItem("空间位置", position(row.position))}${generation.category ? detailItem("类别", generation.category) : ""}</div>`}
  ${scoreBreakdownHtml}
  <section class="generation-summary"><div class="detail-inline-actions"><button id="jumpSelected" class="button detail-jump-button" type="button">传送至该坐标</button></div></section>`;
  $("#detailContent").querySelectorAll("[data-asset-group][data-asset-key]").forEach((button) => {
    button.onclick = () => {
      const group = contract?.groups?.find((value) => value.id === button.dataset.assetGroup);
      const item = group?.items?.find((value) => value.key === button.dataset.assetKey);
      openAssetBrowser(item?.label || "资源外观", assetsForItem(contract, item),button);
    };
  });
  $("#jumpSelected").onclick = () => jumpToResult(row, $("#jumpSelected"));
  window.installArchiveDetail?.(row, preview);
  $("#calibrateUploadStatus").onclick = async () => {
    const button = $("#calibrateUploadStatus");
    button.disabled = true;
    button.textContent = "校准中…";
    try {
      const result = await api("/api/upload-status/calibrate", {
        method: "POST", body: JSON.stringify({ portal: row.portal, galaxy: row.galaxy, generation }),
      });
      Object.assign(row.generation, result.fields);
      results.filter((item) => item.portal === row.portal && item.galaxy === row.galaxy).forEach((item) => {
        Object.assign(item.generation, result.fields);
      });
      renderRows();
      renderDetail(row, preview);
      toast(result.fields.planet_upload_status === "PENDING_OR_UNAVAILABLE"
        ? "游戏尚未确认该星球的上传状态；未将查询成功视为上传" : "已同步游戏中的星球上传状态");
    } catch (error) {
      toast(error.message);
    } finally {
      button.disabled = false;
      button.textContent = "校准上传状态";
      applyRuntimeFeatures();
    }
  };
  const fullDetailButton = $("#generateFullDetail");
  if (fullDetailButton) fullDetailButton.onclick = () => {
    if (lastScanRunning) return toast("请先停止当前勘测任务");
    if (previewLoading) return toast("正在生成坐标预览，请稍候");
    const portal = String(row.portal || "").trim().toUpperCase();
    if (!/^[0-9A-F]{12}$/.test(portal)) return toast("当前记录缺少有效的 12 位坐标");
    const galaxy = Math.max(
      1,
      Math.min(256, Number(row.galaxy) || Number($("#galaxy").value) || 1),
    );
    $("#coordinateInput").value = portal;
    $("#galaxy").value = galaxy;
    $("#coordinateSearchForm").requestSubmit();
  };
  const headingJump = $("#detailNativeJump");
  if (headingJump) {
    headingJump.disabled = false;
    headingJump.onclick = () => jumpToResult(row, headingJump);
  }
  if (broadcast && !applyingPanelMessage && panelChannel)
    panelChannel.postMessage({ type: "detail", row, preview });
  applyRuntimeFeatures();
}
async function selectResult(portal) {
  const branch = activeDatabasePath;
  selectedPortal = portal;
  localStorage.setItem("surveyor-selected-portal", portal);
  const row = results.find((item) => item.portal === portal);
  if (row && !row.seen && row.id) {
    row.seen = true;
    api("/api/result-seen", { method: "POST", body: JSON.stringify({ id: row.id }) }).catch(() => {});
  }
  renderRows();
  if (row && !row._uiDetailLoaded) {
    try {
      const detail = await api(`/api/result?id=${encodeURIComponent(row.id)}`);
      Object.assign(row, detail, { _uiDetailLoaded: true, seen: true });
    } catch (error) {
      toast(error.message);
      return;
    }
  }
  if (selectedPortal!==portal || favoritesView || branch!==activeDatabasePath) return;
  if (row) renderDetail(row, false);
  if (!applyingPanelMessage && panelChannel)
    panelChannel.postMessage({ type: "selection", portal });
}
function fillRestoreFromResult(row) {
  const p = row.position || {};
  $("#restoreGalaxy").value = row.galaxy || 1;
  $("#restorePortal").value = row.portal || "";
  $("#restoreX").value = p.x ?? 0;
  $("#restoreY").value = p.y ?? 0;
  $("#restoreZ").value = p.z ?? 0;
  uiMotion.dialog($("#settingsOverlay"), true, $("#settingsButton"));
  $("#restorePointStatus").textContent =
    "已从星球档案填入坐标，请确认后写入并重载恢复点";
}
async function watchReloadDiagnostic(requestId, portal) {
  const buttons = [$("#jumpSelected"), $("#detailNativeJump")].filter(Boolean);
  const deadline = Date.now() + 180000;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 2000));
    let diagnostic;
    try {
      diagnostic = await api(`/api/reload-diagnostic?id=${encodeURIComponent(requestId)}`);
    } catch (error) {
      if (error && String(error.message || error).includes("不存在")) continue;
      continue;
    }
    if (diagnostic.final_status === "arrived") {
      buttons.forEach((button) => { button.dataset.state = "ok"; button.textContent = "已到达目标"; });
      toast(`已到达 ${portal}；游戏主存档已写入目标，诊断记录 ${requestId}`);
      return;
    }
    if (diagnostic.final_status === "unconfirmed") {
      buttons.forEach((button) => { button.dataset.state = "error"; button.textContent = "未确认到达"; });
      toast(`未确认到达：游戏未在限定时间内写回目标主存档；现场保留，未自动重复提交。诊断 ${requestId}`);
      return;
    }
    if (diagnostic.final_status === "failed") {
      buttons.forEach((button) => { button.dataset.state = "error"; button.textContent = "传送失败 · 查看诊断"; });
      toast(`重载失败：${diagnostic.final_detail || "见诊断记录"}`);
      return;
    }
  }
  buttons.forEach((button) => { button.dataset.state = "error"; button.textContent = "未确认到达"; });
  toast(`未确认到达：诊断等待超时；现场保留，未自动重复提交。诊断 ${requestId}`);
}

async function jumpToResult(row, sourceButton) {
  if (lastScanRunning) return toast("请先停止当前勘测任务，再执行坐标传送");
  const portal = String(row?.portal || "").trim().toUpperCase();
  const galaxy = Number(row?.galaxy || 1);
  if (!/^[0-9A-F]{12}$/.test(portal)) return toast("当前星球的传送门坐标无效");
  const buttons = [$("#jumpSelected"), $("#detailNativeJump")].filter(Boolean);
  buttons.forEach((button) => {
    button.disabled = true;
    button.dataset.state = "loading";
    button.textContent = "正在生成目标位置…";
  });
  toast(`正在传送至第 ${galaxy} 周目 ${portal}；游戏将自动执行一次恢复点重载`);
  try {
    const data = await api("/api/restore-point/native-jump", {
      method: "POST", body: JSON.stringify({ portal, galaxy }),
    });
    const position = Array.isArray(data.surface_position)
      ? data.surface_position.map((value) => Number(value).toFixed(1)).join(", ") : "";
    buttons.forEach((button) => {
      button.dataset.state = "ok";
      button.textContent = "已提交恢复点重载";
    });
    toast(`已写入 ${portal} 恢复点并提交原生重载${position ? ` · ${position}` : ""}${data.diagnostic_id ? ` · 诊断 ${data.diagnostic_id}` : ""}；请等待载入并确认落点，自动存档未修改`);
    if (data.diagnostic_id) void watchReloadDiagnostic(data.diagnostic_id, portal);
  } catch (error) {
    buttons.forEach((button) => {
      button.dataset.state = "error";
      button.textContent = "传送失败 · 重试";
    });
    toast(error.message);
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
    if (sourceButton && !sourceButton.isConnected) sourceButton.disabled = false;
    applyRuntimeFeatures();
  }
}
function openAssets() {
  const grid = $("#assetGrid");
  grid.innerHTML = RESOURCE_PREVIEWS.map(
    ([label, path]) =>
      `<button class="asset-card" type="button" data-asset="${path}"><img src="${path}" alt="${esc(label)}"><span>${esc(label)}</span></button>`,
  ).join("");
  grid.querySelectorAll(".asset-card").forEach(
    (card) =>
      (card.onclick = () => {
        const image = card.querySelector("img");
        grid.innerHTML = `<div class="asset-focus"><img src="${image.src}" alt="${image.alt}"><b>${image.alt}</b><button id="backAssets" class="button">返回资源列表</button></div>`;
        $("#backAssets").onclick = openAssets;
      }),
  );
  uiMotion.dialog($("#assetOverlay"),true,document.activeElement);
}

async function refresh(automaticRequest = false, hydrateControls = false) {
  if (window.desktopClosing) return;
  if (automaticRequest && refreshMode !== "auto") return;
  if (automaticRequest && accepted && !lastScanRunning && !lastSecondaryRunning && !lastScanFinishing) return;
  if (refreshing) return;
  refreshing = true;
  const generation = ++refreshGeneration;
  const requestedGalaxy = Math.max(1, Math.min(256, Number($("#galaxy").value) || 1));
  const button = $("#refreshButton");
  if (!automaticRequest) {
    button.classList.add("loading");
    button.disabled = true;
  }
  try {
    const progress = automaticRequest && accepted && lastScanRunning && !hydrateControls;
    const meta = await api(`/api/meta?galaxy=${requestedGalaxy}${progress ? "&progress=1" : ""}`);
    const branchChanged=activeDatabasePath !== meta.database_path;
    if (branchChanged) {
      if (activeDatabasePath) resetDetail();
      favoritesView = false;
      favoriteRows = [];
      window.resetArchiveView?.();
      activeDatabasePath = meta.database_path;
      results = [];
      resultsSyncNs = 0;
      resultsGalaxy = null;
      rebuildResultGroups();
      selectedPortal = "";
    }
    if (generation !== refreshGeneration) return;
    if (automaticRequest && (meta.settings.refresh_mode || "auto") !== "auto")
      return;
    $("#countdown").textContent = meta.agreement.remaining_seconds;
    if (!meta.agreement.accepted) return;
    const hydrate = hydrateControls || !accepted;
    if (hydrate) window.surveyorI18n?.setLanguage(meta.settings.language || "zh-CN");
    accepted = true;
    window.surveyorInitialised = true;
    $("#agreement").classList.remove("open");
    lastScanRunning = Boolean(meta.scan.running);
    lastSecondaryRunning = Boolean(meta.secondary?.running);
    lastScanFinishing = Boolean(meta.scan.finishing);
    if(!panelMode){
      if(hydrate || branchChanged){
        $("#legacyDirectory").value=meta.settings.legacy_directory||"";
        window.refreshLegacyDatabases?.();
      }
      window.updateImportControls?.();
    }
    if (!panelMode && panelChannel)
      panelChannel.postMessage({ type: "scan-state", running: lastScanRunning, secondary: lastSecondaryRunning, finishing: lastScanFinishing });
    // Match the scanner refresh contract: settings/framework controls are
    // hydrated only at startup or after a structural template change. Live
    // refreshes synchronize scan state and archived results only.
    if (hydrate) {
      window.loadAppearance?.(meta.settings);
      renderFramework(meta);
      renderCategories(meta);
      savedGamePid = Number(meta.settings.game_process_pid || 0);
      if (document.activeElement !== $("#gameProcessSelect")) {
        selectedGamePid = savedGamePid;
        loadGameProcesses(savedGamePid);
      }
      applyRefreshMode(meta.settings.refresh_mode || "auto");
      closeBehavior = meta.settings.close_behavior || "ask";
      multithreadingEnabled = meta.settings.multithreading_enabled === true;
      $$(".close-behavior-option").forEach((node) => {
        const on = node.dataset.closeBehavior === closeBehavior;
        node.classList.toggle("selected", on);
        node.setAttribute("aria-checked", String(on));
      });
      if (!searchParametersDirty && document.activeElement !== $("#galaxy"))
        $("#galaxy").value = meta.settings.galaxy;
      if (document.activeElement !== $("#gamePath"))
        $("#gamePath").value = meta.settings.game_executable || "";
      if (document.activeElement !== $("#saveDirectory"))
        $("#saveDirectory").value = meta.settings.save_directory || "";
      if (!searchParametersDirty && document.activeElement !== $("#minimumInput"))
        $("#minimumInput").value = meta.settings.minimum_score;
    }
    if (hydrate) {
      const threadingToggle = $("#multithreadingToggle");
      threadingToggle.classList.toggle("selected", multithreadingEnabled);
      threadingToggle.setAttribute("aria-checked", String(multithreadingEnabled));
      const policy = meta.scan.policy || {};
      $("#multithreadingNote").textContent = multithreadingEnabled
        ? (policy.candidate_workers
            ? `${policy.candidate_workers} 个候选线程 · 为游戏保留 ${policy.reserved_for_game || 0} 线程`
            : "开始勘测时自动确定安全线程数")
        : "关闭时使用单候选线程";
      const calibration = meta.calibration || { state: "idle", message: "尚未执行版本校准" };
      if (!$("#calibrateRuntime").dataset.calibrationRunning) showCalibration(calibration);
    }
    const calibration = meta.calibration || { state: "idle" };
    $("#calibrateRuntime").disabled = !!$("#calibrateRuntime").dataset.calibrationRunning || !selectedGamePid
      || calibration.state === "running"
      || meta.scan.running;
    const scan = meta.scan,
      label = stateLabel(scan),
      last = scan.last_portal || "尚无结果";
    document.body.classList.toggle("is-scanning", scan.running && !scan.paused);
    $("#runLabel").textContent = label;
    $("#pulse").dataset.state = scan.error
      ? "error"
      : scan.paused
        ? "paused"
        : scan.running
          ? "running"
          : "idle";
    $("#systems").textContent = scan.systems;
    $("#planets").textContent = Number(meta.database?.planets || 0);
    $("#rate").textContent = Number(scan.rate).toFixed(2);
    $("#statusText").textContent =
      scan.error || scan.paused
        ? scan.error || "勘测已暂停"
        : scan.running
          ? "正在从游戏中勘测星球信息"
          : "请启动游戏并载入存档后开始勘测";
    $("#version").textContent =
      `${meta.version} · 第 ${$("#galaxy").value} 周目 · ${last}`;
    const runtimeFieldError = String(scan.error || "").includes("评分字段");
    $("#gameState").textContent = scan.error && !runtimeFieldError
      ? "连接异常"
      : runtimeFieldError
        ? "游戏已连接 · 评分数据未就绪"
      : scan.running || scan.paused
        ? "游戏已连接"
        : "开始时检测";
    if (meta.runtime_features) runtimeFeatures = meta.runtime_features;
    selectedSaveSlot = Number(meta.settings.save_slot || 0);
    $("#start").disabled = scan.running;
    $("#pause").disabled = !scan.running;
    $("#stop").disabled = !scan.running;
    $("#pause").innerHTML = scan.paused
      ? "<span>▶</span>继续"
      : "<span>Ⅱ</span>暂停";
    lastScanPaused = !!scan.paused;
    const sameGalaxy = resultsGalaxy === requestedGalaxy;
    const sync = await api(
      `/api/results?galaxy=${requestedGalaxy}&since_ns=${sameGalaxy ? resultsSyncNs : 0}`,
    );
    if (generation !== refreshGeneration) return;
    const incomingResults = Array.isArray(sync.results) ? sync.results : [];
    if (automaticRequest && sameGalaxy && !sync.full && !incomingResults.length) {
      resultsSyncNs = Number(sync.sync_ns || resultsSyncNs || 0);
      window.renderSecondaryState?.(meta);
      applyRuntimeFeatures();
      markRefreshPending(false);
      return;
    }
    if (!sameGalaxy || sync.full) {
      results = incomingResults.slice().sort(
        (left, right) => Number(left.id) - Number(right.id),
      );
      resultsGalaxy = requestedGalaxy;
      rebuildResultGroups();
    } else mergeResultChanges(incomingResults);
    resultsSyncNs = Number(sync.sync_ns || resultsSyncNs || 0);
    if (!activeGradeExplicit && results.length) {
      const populated = (window.currentGrades || []).find((item) =>
        results.some((row) => (row.generation || {}).grade === item.name),
      );
      if (populated) activeGrade = populated.name;
    }
    renderGradeRail(window.currentGrades || []);
    if (panelMode === "detail")
      selectedPortal =
        localStorage.getItem("surveyor-selected-portal") || selectedPortal;
    if (selectedPortal && !results.some((row) => row.portal === selectedPortal))
      selectedPortal = "";
    renderRows();
    if (selectedPortal && !favoritesView && !currentDetailRow?.favorite) {
      const selected = results.find((row) => row.portal === selectedPortal);
      if (currentDetailPreview) {
        renderDetail(currentDetailRow, true);
      } else if (currentDetailRow?.detail_available && selected && !selected.detail_available) {
        renderDetail(currentDetailRow, false);
      } else {
        selectResult(selectedPortal);
      }
    }
    window.renderSecondaryState?.(meta);
    applyRuntimeFeatures();
    markRefreshPending(false);
  } catch (error) {
    if (accepted) toast(error.message);
  } finally {
    if (!automaticRequest) {
      button.disabled = false;
      button.classList.remove("loading");
    }
    refreshing = false;
  }
}

$("#accept").onclick = async () => {
  try {
    await api("/api/agreement", {
      method: "POST",
      body: JSON.stringify({ text: $("#agreementText").value }),
    });
    await refresh(false, true);
  } catch (error) {
    $("#agreementError").textContent = error.message;
  }
};
$("#agreementText").addEventListener("keydown", (event) => {
  if (event.key === "Enter") $("#accept").click();
});
$("#start").onclick = async () => {
  try {
    const galaxy = Number($("#galaxy").value);
    const minimumScore = Number($("#minimumInput").value);
    await api("/api/scan/start", {
      method: "POST",
      body: JSON.stringify({
        galaxy,
        minimum_score: minimumScore,
        categories: selectedCategories,
      }),
    });
    searchParametersDirty = false;
    toast("已开始勘测");
    await refresh();
  } catch (error) {
    toast(error.message);
  }
};
$("#pause").onclick = async () => {
  try {
    const path = lastScanPaused ? "/api/scan/resume" : "/api/scan/pause";
    await api(path, { method: "POST", body: "{}" });
    await refresh();
  } catch (error) {
    toast(error.message);
  }
};
$("#stop").onclick = async () => {
  try {
    await api("/api/scan/stop", { method: "POST", body: "{}" });
    toast("勘测已停止");
    await refresh();
  } catch (error) {
    toast(error.message);
  }
};
$("#refreshButton").onclick = () => refresh(false);
function popout(kind, button) {
  try {
    const origin=uiMotion.bounds(button);
    if(origin){origin.x+=window.screenX;origin.y+=window.screenY;}
    localStorage.setItem(`panel-appearance-${kind}`, JSON.stringify({
      at:Date.now(), settings:window.currentAppearance(), origin
    }));
  } catch {}
  nativeWindow?.openPanel(kind);
}
$("#popoutDetail").onclick = e => popout("detail",e.currentTarget);
$("#popoutResults").onclick = e => popout("results",e.currentTarget);
$("#windowMinimize").onclick = () => nativeWindow?.minimize();
$("#windowMaximize").onclick = () => nativeWindow?.toggleMaximize();
function openCloseChoice(open) {
  uiMotion.dialog($("#closeChoiceOverlay"),open,$("#windowClose"));
}
function requestMainWindowClose() {
  if (panelMode) nativeWindow?.closeWindow();
  else if (closeBehavior === "tray") nativeWindow?.minimizeToTray();
  else if (closeBehavior === "exit") nativeWindow?.quitApplication();
  else openCloseChoice(true);
}
window.requestMainWindowClose = requestMainWindowClose;
$("#windowClose").onclick = requestMainWindowClose;
$("#cancelCloseChoice").onclick = () => openCloseChoice(false);
$("#closeChoiceOverlay").onclick = (event) => {
  if (event.target === $("#closeChoiceOverlay")) openCloseChoice(false);
};
$("#closeToTray").onclick = () => {
  openCloseChoice(false);
  nativeWindow?.minimizeToTray();
};
$("#closeAndExit").onclick = () => {
  openCloseChoice(false);
  nativeWindow?.quitApplication();
};
$$(".close-behavior-option").forEach(
  (node) =>
    (node.onclick = async () => {
      closeBehavior = node.dataset.closeBehavior;
      $$(".close-behavior-option").forEach((item) =>
        item.classList.toggle("selected", item === node),
      );
      try {
        await api("/api/settings", {
          method: "POST",
          body: JSON.stringify({ close_behavior: closeBehavior }),
        });
      } catch (error) {
        toast(error.message);
      }
    }),
);
document
  .querySelector(".header-card")
  .addEventListener("mousedown", (event) => {
    if (event.button === 0 && !event.target.closest("button,input,select"))
      nativeWindow?.startMove();
  });
document.querySelector(".header-card").addEventListener("dblclick", (event) => {
  if (!event.target.closest("button,input,select"))
    nativeWindow?.toggleMaximize();
});
function showSettingsTab(tab) {
  const modal=$(".settings-modal");
  modal.querySelector(".theme-options").hidden=tab!=="appearance";
  for(const section of modal.querySelectorAll(".settings-subsection")) {
    const group=section.classList.contains("restore-point-tool")?"game":section.classList.contains("credits-card")?"about":section.classList.contains("language-settings")||section.querySelector(".close-behavior-control")?"appearance":"survey";
    section.dataset.settingsGroup=group==="survey"?"scan":group;
    section.hidden=group!==tab;
  }
  $$("[data-settings-tab]").forEach(button=>{button.classList.toggle("selected",button.dataset.settingsTab===tab);button.setAttribute("aria-pressed",String(button.dataset.settingsTab===tab));});
}
$$("[data-settings-tab]").forEach(button=>button.onclick=()=>showSettingsTab(button.dataset.settingsTab));
showSettingsTab("appearance");
$("#languageSelect").onchange = () => window.surveyorI18n?.setLanguage($("#languageSelect").value);
$("#refreshSaveSlots").onclick=loadSaveSlots;
$("#saveDirectory").addEventListener("change",()=>{$("#saveSlotSelect").value="0";loadSaveSlots();});
$("#refreshGameProcesses").onclick = () => loadGameProcesses(selectedGamePid);
$("#gameProcessSelect").addEventListener("change", () => {
  selectedGamePid = Number($("#gameProcessSelect").value || 0);
  updateGameProcessNote();
  applyRuntimeFeatures();
});
$("#gameProcessSelect").addEventListener("styled-select-sync", updateGameProcessNote);
window.addEventListener("surveyor-language-changed", updateGameProcessNote);
$("#settingsButton").onclick = () => {
  uiMotion.dialog($("#settingsOverlay"), true, $("#settingsButton"));
  $("#saveSlotSelect").innerHTML=`<option value="${selectedSaveSlot}">正在读取存档…</option>`;
  loadSaveSlots();
  loadGameProcesses(selectedGamePid);
};
$("#closeSettings").onclick = () =>
  uiMotion.dialog($("#settingsOverlay"), false);
$("#settingsOverlay").onclick = (event) => {
  if (event.target === $("#settingsOverlay"))
    uiMotion.dialog($("#settingsOverlay"), false);
};
for (const input of [$("#galaxy"), $("#minimumInput")]) {
  input.addEventListener("input", () => {
    searchParametersDirty = true;
  });
}
$("#galaxy").addEventListener("change", () => {
  resetDetail();
  refresh(false);
});
$("#closeAssets").onclick = () => uiMotion.dialog($("#assetOverlay"),false);
$("#assetOverlay").onclick = (event) => {
  if (event.target === $("#assetOverlay"))
    uiMotion.dialog($("#assetOverlay"),false);
};
$("#multithreadingToggle").onclick = async () => {
  multithreadingEnabled = !multithreadingEnabled;
  const node = $("#multithreadingToggle");
  node.classList.toggle("selected", multithreadingEnabled);
  node.setAttribute("aria-checked", String(multithreadingEnabled));
  $("#multithreadingNote").textContent = multithreadingEnabled
    ? "下次开始勘测时自动确定安全线程数"
    : "关闭时使用单候选线程";
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ multithreading_enabled: multithreadingEnabled }),
    });
    toast(multithreadingEnabled ? "多线程加速已开启" : "多线程加速已关闭");
  } catch (error) {
    multithreadingEnabled = !multithreadingEnabled;
    node.classList.toggle("selected", multithreadingEnabled);
    node.setAttribute("aria-checked", String(multithreadingEnabled));
    toast(error.message);
  }
};
$("#readRestorePoint").onclick = async () => {
  try {
    const value = await api("/api/restore-point");
    $("#restoreGalaxy").value = value.galaxy;
    $("#restorePortal").value = value.portal;
    [$("#restoreX").value, $("#restoreY").value, $("#restoreZ").value] =
      value.position;
    $("#restorePointStatus").textContent = "已读取当前恢复点";
  } catch (error) {
    $("#restorePointStatus").textContent = error.message;
  }
};
$("#applyRestorePoint").onclick = async () => {
  try {
    $("#restorePointStatus").textContent = "正在写入并请求游戏重载恢复点…";
    await api("/api/restore-point", {
      method: "POST",
      body: JSON.stringify({
        galaxy: Number($("#restoreGalaxy").value),
        portal: $("#restorePortal").value,
        x: Number($("#restoreX").value),
        y: Number($("#restoreY").value),
        z: Number($("#restoreZ").value),
      }),
    });
    $("#restorePointStatus").textContent = "游戏已消费恢复点重载请求";
  } catch (error) {
    $("#restorePointStatus").textContent = error.message;
  }
};
$("#saveSettings").onclick = async () => {
  if($("#saveSlotSelect").disabled) return toast("正在读取存档列表，请稍候再保存");
  try {
    const galaxy = Number($("#galaxy").value);
    const minimumScore = Number($("#minimumInput").value);
    const savedSettings = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        game_executable: $("#gamePath").value,
        game_process_pid: Number($("#gameProcessSelect").value || 0),
        save_directory: $("#saveDirectory").value,
        save_slot: Number($("#saveSlotSelect").value),
        galaxy,
        theme: document.documentElement.dataset.theme,
        motion_speed:uiMotion.speed,
        language: window.surveyorI18n?.language || "zh-CN",
        close_behavior: closeBehavior,
        minimum_score: minimumScore,
        categories: selectedCategories,
        refresh_mode: refreshMode,
        multithreading_enabled: multithreadingEnabled,
      }),
    });
    searchParametersDirty = false;
    savedGamePid = Number(savedSettings.game_process_pid || 0);
    selectedGamePid = savedGamePid;
    updateGameProcessNote();
    selectedSaveSlot = Number(savedSettings.save_slot || 0);
    applyRuntimeFeatures();
    uiMotion.dialog($("#settingsOverlay"), false);
    toast("设置已保存");
    await refresh();
  } catch (error) {
    toast(error.message);
  }
};
$("#browseGameExecutable").onclick = async () => {
  const value = await nativeWindow?.chooseGameExecutable($("#gamePath").value);
  if (value) $("#gamePath").value = value;
};
$("#browseSaveDirectory").onclick = async () => {
  const value = await nativeWindow?.chooseSaveDirectory(
    $("#saveDirectory").value,
  );
  if (value) { $("#saveDirectory").value = value;$("#saveSlotSelect").value="0";await loadSaveSlots(); }
};
function showCalibration(result) {
  const status = $("#calibrationStatus"), version = $("#calibrationVersion");
  const running = result.state === "running", complete = ["ok", "partial"].includes(result.state);
  status.closest(".runtime-calibration").dataset.state = result.state;
  $("#calibrationMeter").hidden = !running && !complete;
  version.textContent = complete ? result.version_label || "" : "";
  version.hidden = !version.textContent;
  const en = document.documentElement.lang === "en";
  const labels = en ? {survey:"Survey",full_preview:"Full preview",upload_status:"Upload status",restore_reload:"Restore point"}
    : {survey:"勘测",full_preview:"完整预览",upload_status:"上传状态",restore_reload:"恢复点重载"};
  const disabled = Object.keys(labels).filter(key => result.features?.[key]?.available === false);
  status.textContent = running ? "" : result.state === "ok" ? "校准完成"
    : result.state === "partial" ? (en ? "Unavailable: " : "不可用：") + disabled.map(key => labels[key]).join(en ? ", " : "、")
    : result.state === "error" ? "校准失败，请检查游戏进程和存档后重试" : "尚未执行版本校准";
  const value = complete ? 100 : running ? result.percent || 0 : 0;
  $("#calibrationProgress").value = value;
  $("#calibrationPercent").textContent = `${value}%`;
  return status.textContent;
}
$("#calibrateRuntime").onclick = async () => {
  const button = $("#calibrateRuntime");
  if (button.disabled || button.dataset.calibrationRunning) return;
  const pid = selectedGamePid;
  button.disabled = true;
  button.dataset.calibrationRunning = "1";
  button.classList.add("loading");
  showCalibration({state:"running"});
  let polling = true, timer;
  const controller = new AbortController();
  async function poll() {
    try {
      const response = await fetch("/api/runtime/calibration-progress", {cache:"no-store",signal:controller.signal});
      if (response.ok) {
        const {percent} = await response.json();
        if (polling && Number.isInteger(percent) && percent > $("#calibrationProgress").value && percent < 100)
          showCalibration({state:"running",percent});
      }
    } catch { /* A missed update must not interrupt calibration. */ }
    if (polling) timer = setTimeout(poll, 400);
  }
  timer = setTimeout(poll, 200);
  try {
    const result = await api("/api/runtime/calibrate", {
      method: "POST",
      body: JSON.stringify({ game_process_pid: pid }),
    });
    polling = false;
    savedGamePid = pid;
    updateGameProcessNote();
    const summary = showCalibration(result);
    runtimeFeatures = result.features || {};
    applyRuntimeFeatures();
    panelChannel?.postMessage({type:"runtime-features",features:runtimeFeatures});
    toast(summary);
  } catch (error) {
    polling = false;
    const summary = showCalibration({state:"error"});
    runtimeFeatures = Object.fromEntries(["survey","full_preview","upload_status","restore_reload"].map(name=>[name,{available:false,reason:error.message}]));
    applyRuntimeFeatures();
    panelChannel?.postMessage({type:"runtime-features",features:runtimeFeatures});
    try {
      const meta = await api("/api/meta");
      savedGamePid = Number(meta.settings.game_process_pid || 0);
      updateGameProcessNote();
    } catch {}
    applyRuntimeFeatures();
    toast(summary);
  } finally {
    polling = false;
    clearTimeout(timer);
    controller.abort();
    delete button.dataset.calibrationRunning;
    button.classList.remove("loading");
    applyRuntimeFeatures();
  }
};
$$(".refresh-mode-option").forEach(
  (node) =>
    (node.onclick = async () => {
      applyRefreshMode(node.dataset.refreshChoice);
      try {
        await api("/api/settings", {
          method: "POST",
          body: JSON.stringify({ refresh_mode: refreshMode }),
        });
        // A refresh-mode change must not rehydrate the entire settings form.
        // Keep unsaved theme/path/control edits intact and only synchronize
        // the live archive/status data, exactly like the periodic refresh.
        await refresh(true);
      } catch (error) {
        toast(error.message);
      }
    }),
);
$("#coordinateInput").addEventListener("input", (event) => {
  const input = event.currentTarget;
  input.value = input.value
    .toUpperCase()
    .replace(/[^0-9A-F]/g, "")
    .slice(0, 12);
});
$("#coordinateSearchForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (previewLoading) return;
  const portal = $("#coordinateInput").value.trim(),
    button = $("#coordinateSearchButton");
  if (!/^[0-9A-F]{12}$/.test(portal)) {
    toast("请输入 12 位十六进制坐标");
    return;
  }
  previewLoading = true;
  const detailButton = $("#generateFullDetail");
  const detailLabel = detailButton?.textContent;
  if (detailButton) {
    detailButton.disabled = true;
    detailButton.textContent = "转到坐标预览…";
  }
  button.disabled = true;
  button.classList.add("loading");
  try {
    const data = await api("/api/coordinate-preview", {
      method: "POST",
      body: JSON.stringify({ portal, galaxy: Number($("#galaxy").value) }),
    });
    selectedPortal = "";
    renderRows();
    renderDetail(data.row, true);
    $("#coordinateInput").value = data.row.portal;
    toast("已从当前游戏生成预览 · 未写入数据库");
  } catch (error) {
    toast(error.message);
  } finally {
    previewLoading = false;
    button.disabled = false;
    button.classList.remove("loading");
    if (detailButton?.isConnected) {
      detailButton.disabled = false;
      detailButton.textContent = detailLabel;
    }
    applyRuntimeFeatures();
  }
});
$("#scoringProfileSelect").addEventListener("change", async () => {
  const scoring = $("#scoringProfileSelect").value;
  if (scoring === "__import__") return importTemplate("scoring");
  const compatible = (window.frameworkMeta?.framework.filters || []).find(
    (item) => item.scoringProfile === "*" || item.scoringProfile === scoring,
  );
  if (!compatible) {
    toast("该评分版本没有可用的筛选器");
    return refresh(false, true);
  }
  $("#searchFilterSelect").value = compatible.id;
  await saveFrameworkSelection();
});
$("#searchFilterSelect").addEventListener("change", () => {
  if ($("#searchFilterSelect").value === "__import__")
    return importTemplate("filter");
  saveFrameworkSelection();
});
$("#deleteScoringProfile").onclick = () => deleteTemplate("scoring");
$("#deleteSearchFilter").onclick = () => deleteTemplate("filter");
$("#gradeSettingsButton").onclick = openGradeSettings;
$("#closeGradeSettings").onclick = () =>
  uiMotion.dialog($("#gradeSettingsOverlay"),false);
$("#gradeSettingsOverlay").onclick = (event) => {
  if (event.target === $("#gradeSettingsOverlay"))
    uiMotion.dialog($("#gradeSettingsOverlay"),false);
};
$("#gradeSettingsRows").addEventListener("click", (event) => {
  if (!event.target.matches("[data-remove-grade]")) return;
  if ($$(".grade-settings-row").length <= 2) return toast("至少保留两个等级");
  event.target.closest(".grade-settings-row").remove();
});
$("#addGradeRow").onclick = () => {
  if ($$(".grade-settings-row").length >= 10)
    return toast("最多只能设置十个等级");
  $("#gradeSettingsRows").insertAdjacentHTML(
    "beforeend",
    '<div class="grade-settings-row"><input class="grade-name" value="新等级" maxlength="8"><input class="grade-minimum" type="number" min="-1000" max="123" value="0"><input class="grade-color" aria-label="等级颜色" maxlength="7" value="#66CCFF"><button type="button" data-remove-grade>×</button></div>',
  );
};
$("#saveGradeSettings").onclick = async () => {
  const grade_scheme = $$(".grade-settings-row").map((row) => ({
    name: row.querySelector(".grade-name").value.trim(),
    minimum: Number(row.querySelector(".grade-minimum").value),
    color: row.querySelector(".grade-color").value.trim(),
  }));
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ grade_scheme }),
    });
    uiMotion.dialog($("#gradeSettingsOverlay"),false);
    toast("等级栏已更新");
    await refresh(false, true);
  } catch (error) {
    toast(error.message);
  }
};
installPanelMode();
installPanelSync();
enhanceSelectControls();
bindSmoothScrolling();
initialiseNativeWindow();
setInterval(() => {
  if (window.desktopClosing) return;
  if (refreshMode === "auto" && (!accepted || lastScanRunning || lastSecondaryRunning || lastScanFinishing)) refresh(true);
  else if (lastScanRunning || lastSecondaryRunning || lastScanFinishing) markRefreshPending(true);
}, 1000);
refresh(false, true);
window.addEventListener("stellarry-desktop-shutdown", () => {
  accepted = false;
  window.surveyorInitialised = false;
  panelChannel?.close();
});
