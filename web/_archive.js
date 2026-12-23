"use strict";
const favoriteStar = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 2.8 5.7 6.3.9-4.55 4.4 1.08 6.25L12 17.3l-5.63 2.95 1.08-6.25L2.9 9.6l6.3-.9Z"/></svg>';
  async function saveBlob(blob, name) {
    if (window.stellarryDesktop?.saveExport) {
      const path = await window.stellarryDesktop.saveExport(name, new Uint8Array(await blob.arrayBuffer()));
      if (path) toast("导出已保存");
      return !!path;
    }
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = name;
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    toast("导出文件已下载");
    return true;
  }
  async function detailPngBlob() {
    if (!currentDetailRow) throw new Error("请先选择一颗星球");
    await document.fonts.ready;
    const source = document.querySelector(".detail-card");
    const clone = source.cloneNode(true);
    if (!clone.querySelector(".detail-heading-actions")) {
      const badges = document.querySelector(".detail-heading-actions")?.cloneNode(true);
      if (badges) {
        badges.classList.remove("panel-nav-tools");
        clone.querySelector(".detail-heading").appendChild(badges);
      }
    }
    const host = document.createElement("div");
    host.className = "archive-capture-host";
    host.appendChild(clone);
    document.body.appendChild(host);
    try {
      clone.classList.add("archive-capture");
      clone.querySelectorAll("#exportDetailPng,.panel-popout-button,.detail-title-actions,.generation-summary,#detailActionRow,.detail-favorite").forEach(node => node.remove());
      const content = clone.querySelector(".detail-content");
      content.style.cssText = "overflow:visible;height:auto;max-height:none;flex:none;";
      // Expand all collapsible sections in the capture, without changing the live page.
      clone.querySelectorAll("details").forEach(node => { node.open = true; });
      const backgroundColor = getComputedStyle(document.documentElement).getPropertyValue("--surface").trim();
      clone.style.background = backgroundColor;
      await new Promise(resolve => requestAnimationFrame(resolve));
      const height = Math.ceil(clone.getBoundingClientRect().height);
      const pixelRatio = Math.min(1.5, 30000 / height);
      const blob = await htmlToImage.toBlob(clone, {
        width: 760, height, pixelRatio, backgroundColor,
        skipAutoScale: true,
      });
      if (!blob) throw new Error("图片导出失败");
      return blob;
    } finally { host.remove(); }
  }
  async function exportPng() {
    const button = $("#exportDetailPng");
    const portal = currentDetailRow?.portal || "星球";
    button.disabled = true;
    try { await saveBlob(await detailPngBlob(), `${portal}_星球详情.png`); }
    catch (error) { toast(error.message || String(error)); }
    finally { button.disabled = false; }
  }

async function archiveRequest(action, fields = {}) {
  const response = await fetch(`/api/archive/${action}`, {
    method:"POST", headers:{"Content-Type":"application/json","X-Survey-Archive":"1"},
    body:JSON.stringify({...fields, database_path:activeDatabasePath}),
  });
  if (!response.ok) throw Error((await response.json()).error);
  return action === "export" ? response.blob() : response.json();
}
const archiveChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("survey-archives") : null;
const emptyResultsText = $("#noResults").textContent;
function resetArchiveView() {
  $("#favoritesButton").setAttribute("aria-pressed", String(favoritesView));
  $("#gradeRail").classList.toggle("favorites-active", favoritesView);
  $("#resultsHeadingTitle").textContent = favoritesView ? "收藏的星球" : "已收录星球";
  $("#noResults").textContent = favoritesView ? "收藏夹为空，点击星球名称旁的星星即可收藏" : emptyResultsText;
  $(".results-heading-actions .legend")?.classList.toggle("hidden", favoritesView);
}
async function setFavorites(on, notify = false) {
  favoritesView = on;
  resetArchiveView();
  if (notify) archiveChannel?.postMessage({view:on});
  if (on) {
    const branch = activeDatabasePath;
    try {
      const rows = await archiveRequest("favorites");
      if (branch !== activeDatabasePath || !favoritesView) return;
      favoriteRows = rows;
    } catch (e) { toast(e.message); }
  }
  renderRows();
}
function chooseFavorite(row) {
  if (!row) return;
  selectedPortal = row.portal;
  renderDetail(row, !!row.preview);
  renderRows();
  archiveChannel?.postMessage({selected:row});
}
function applyArchiveScore(changed) {
  const existing=resultsById.get(String(changed.id));
  if (!existing || existing.portal!==changed.portal || existing.galaxy!==changed.galaxy) return;
  Object.assign(existing,changed);
  rebuildResultGroups();
  activeGrade=changed.generation.grade;
  activeGradeExplicit=true;
  const minimum=$("#minimumInput");
  if (!searchParametersDirty && Number(minimum.value)>changed.generation.score)
    minimum.value=changed.generation.score;
  renderGradeRail(window.currentGrades);
  renderRows(favoritesView ? -1 : resultsByGrade.get(activeGrade)?.indexOf(existing) ?? -1);
}
if (archiveChannel) archiveChannel.onmessage = async ({data}) => {
  if (data.scoreRow && data.branch===activeDatabasePath) applyArchiveScore(data.scoreRow);
  if ("view" in data) await setFavorites(data.view);
  if (data.selected) renderDetail(data.selected, !!data.selected.preview, false);
  if (data.changed) {
    if (favoritesView) await setFavorites(true);
    if (currentDetailRow) installArchiveDetail(currentDetailRow, currentDetailPreview, false);
  }
  if (data.reload) { resultsSyncNs = 0; await refresh(false,true); }
};
function installArchiveDetail(row, preview, update=true) {
  $("#exportDetailPng").disabled = false;
  const title = $("#detailContent .detail-title-row");
  title.querySelectorAll(".detail-favorite,.score-switch").forEach(node=>node.remove());
  const star = document.createElement("button");
  star.type="button"; star.className="favorite-star detail-favorite"; star.innerHTML=favoriteStar;
  title.querySelector("h3").after(star);
  function mark(value) {
    star.setAttribute("aria-pressed",String(value));
    star.title=value?"取消收藏":"收藏此坐标";
    star.setAttribute("aria-label",star.title);
  }
  star.disabled=true;
  archiveRequest("favorites",{action:update && !row.favorite?"update":"status",row})
    .then(r=>{mark(r.favorite);star.disabled=false;}).catch(e=>toast(e.message));
  star.onclick=async()=>{
    star.disabled=true;
    try {
      const action=star.getAttribute("aria-pressed")==="true"?"remove":"add";
      const result=await archiveRequest("favorites",{action,row});
      mark(result.favorite);
      if (favoritesView) await setFavorites(true);
      archiveChannel?.postMessage({changed:true});
    } catch(e){toast(e.message);} finally {star.disabled=false;}
  };
  const actions=$("#detailActionRow");
  actions.hidden=false;
  const controls=title.querySelector(".detail-title-actions");
  if(controls) {
    actions.querySelector(".detail-title-actions")?.remove();
    actions.append(controls);
  }
  title.querySelector("h3 span")?.remove();
  const toggle=$("#detailBadge"), tag=$("#detailGradeTag"), g=row.generation;
  const defaultColor=defaultGradeColor(g.grade,g.scoring_profile || $("#scoringProfileSelect").value);
  const gradeColor=window.currentGrades?.find(b=>b.name===g.grade)?.color || defaultColor;
  if (gradeColor.toUpperCase() === defaultColor.toUpperCase()) toggle.dataset.defaultGrade = defaultColor;
  else delete toggle.dataset.defaultGrade;
  toggle.style.setProperty("--grade-color",gradeColor);
  $("#detailContent").style.setProperty("--grade-color",gradeColor);
  toggle.dataset.grade=g.grade||"";
  toggle.classList.toggle("preview",preview && !row.detail_available);
  tag.hidden=!/^[A-Z]$/.test(g.scoring_tag||"") || !/^#[\da-f]{6}$/i.test(g.scoring_tag_color||"");
  tag.textContent=tag.hidden?"":g.scoring_tag;
  tag.style.setProperty("--grade-tag-color",g.scoring_tag_color||"#84A740");
  tag.setAttribute("aria-label",tag.textContent);
  const systems=g.available_scoring_systems||[];
  const enabled=systems.length>1;
  toggle.classList.toggle("score-switchable",enabled);
  toggle.setAttribute("role",enabled?"button":"status");
  toggle.tabIndex=enabled?0:-1;
  toggle.title="";
  toggle.onclick=toggle.onkeydown=null;
  if (!enabled) return;
  const next=systems[(systems.findIndex(s=>s.id===g.scoring_system)+1)%systems.length];
  toggle.title=`${preview&&!row.favorite?"临时切换至":"停止勘测后切换并保存至"}${next.label}`;
  toggle.onkeydown=e=>{if(["Enter"," "].includes(e.key)){e.preventDefault();toggle.click();}};
  toggle.onclick=async()=>{
    if(lastScanRunning||lastSecondaryRunning) return toast("请先停止勘测和二次筛选");
    if(toggle.dataset.busy==="true") return;
    toggle.dataset.busy="true";
    const branch=activeDatabasePath;
    try {
      const changed=await archiveRequest("score",{row:{...row,preview},system:next.id});
      if(branch!==activeDatabasePath) return;
      if(row.favorite) {
        if(favoritesView) await setFavorites(true);
        archiveChannel?.postMessage({changed:true});
      }
      else if(!preview) {
        applyArchiveScore(changed);
        archiveChannel?.postMessage({scoreRow:changed,branch});
      }
      if(currentDetailRow===row) renderDetail(changed,preview);
    } catch(e){toast(e.message);} finally {delete toggle.dataset.busy;}
  };
}
$("#favoritesButton").innerHTML=favoriteStar;
$("#favoritesButton").onclick=()=>setFavorites(!favoritesView,true);
$("#exportDetailPng").onclick=exportPng;
$("#exportResultsExcel").onclick=async function(){
  this.disabled=true;
  try {
    const blob=await archiveRequest("export",{favorites:favoritesView,grade:activeGrade,galaxy:Number($("#galaxy").value)});
    const label=(favoritesView?"收藏夹":activeGrade).replace(/[\\/:*?"<>|]/g,"_");
    await saveBlob(blob,`星球档案_${label}_${Date.now()}.xlsx`);
  } catch(e){toast(e.message || String(e));} finally {this.disabled=false;}
};
let legacyRequest=0, importing=false;
function updateImportControls(){
  const busy=importing||lastScanRunning||lastSecondaryRunning||lastScanFinishing;
  $("#importLegacyDatabase").disabled=busy||!$("#legacyDatabaseSelect").value;
  $("#legacyDatabaseSelect").disabled=importing;
  $("#refreshLegacyDatabases").disabled=busy||!$("#legacyDirectory").value;
  $("#importDatabaseFile").disabled=$("#browseLegacyDirectory").disabled=busy;
}
async function refreshLegacyDatabases(){
  const request=++legacyRequest, directory=$("#legacyDirectory").value;
  const branch=activeDatabasePath, select=$("#legacyDatabaseSelect"), status=$("#legacyDatabaseStatus");
  const busy=lastScanRunning || lastSecondaryRunning || lastScanFinishing;
  select.replaceChildren(new Option(!directory?"先选择旧勘测器文件夹":busy?"请先停止勘测和二次筛选":"正在查找…",""));
  select.dispatchEvent(new Event("styled-select-sync"));
  status.textContent="";
  updateImportControls();
  if(!directory || busy) return;
  try {
    const matches=await archiveRequest("candidates",{directory});
    if(request!==legacyRequest||branch!==activeDatabasePath)return;
    select.replaceChildren(...matches.map(x=>new Option(x.label,x.path)));
    if(!matches.length)select.add(new Option("未找到匹配数据库",""));
  } catch(e){
    if(request!==legacyRequest)return;
    select.replaceChildren(new Option("未找到匹配数据库",""));
    status.textContent=e.message;
  }
  select.dispatchEvent(new Event("styled-select-sync"));
  updateImportControls();
}
$("#browseLegacyDirectory").onclick=async()=>{
  try {
    const directory=await nativeWindow.chooseLegacyDirectory($("#legacyDirectory").value);
    if(!directory)return;
    await api("/api/settings",{method:"POST",body:JSON.stringify({legacy_directory:directory})});
    $("#legacyDirectory").value=directory;
    await refreshLegacyDatabases();
  }catch(e){$("#legacyDatabaseStatus").textContent=e.message;}
};
$("#refreshLegacyDatabases").onclick=refreshLegacyDatabases;
$("#legacyDatabaseSelect").onchange=updateImportControls;
$("#importLegacyDatabase").onclick=$("#importDatabaseFile").onclick=async function(){
  importing=true;
  updateImportControls();
  try {
    if (!window.stellarryDesktop?.chooseDatabase) throw Error("请从桌面应用导入数据库");
    const branch=activeDatabasePath;
    const source=this.id==="importDatabaseFile"?await window.stellarryDesktop.chooseDatabase():$("#legacyDatabaseSelect").value;
    if(!source || branch!==activeDatabasePath) return;
    const job=String(Date.now()), status=$("#legacyDatabaseStatus");
    let polling=false, done=false;
    status.textContent="正在导入数据库 0%";
    const timer=setInterval(async()=>{
      if(polling)return;
      polling=true;
      try{
        const progress=await api("/api/archive/import-progress");
        if(!done&&progress.job===job)status.textContent=`正在导入数据库 ${progress.percent}%`;
      }catch{}finally{polling=false;}
    },400);
    let result;
    try{result=await archiveRequest("import",{source,job});}
    finally{done=true;clearInterval(timer);}
    const {added,skipped,favorites,destination}=result;
    status.textContent=`新增 ${added} 条，跳过 ${skipped} 条，新增收藏 ${favorites} 条\n当前数据库：${destination}`;
    resultsSyncNs=0; await refresh(false);
    if(favoritesView)await setFavorites(true);
    archiveChannel?.postMessage({reload:true});
  } catch(e){$("#legacyDatabaseStatus").textContent=e.message;} finally {importing=false;updateImportControls();}
};
const pinButton=$("#pinWindowButton");
if(window.stellarryDesktop?.toggleAlwaysOnTop){
  pinButton.disabled=false;
  pinButton.onclick=async()=>{
    try {
      const pinned=await window.stellarryDesktop.toggleAlwaysOnTop();
      pinButton.setAttribute("aria-pressed",pinned);
      pinButton.title=String(pinned)==="true"?"取消置顶":"置顶窗口";
      pinButton.setAttribute("aria-label",pinButton.title);
    } catch(e){toast(String(e));}
  };
}
if(panelMode==="detail") $("#detailActionRow").prepend($("#exportDetailPng"));
if(panelMode==="results") $(".table-shell").before($("#exportResultsExcel"));

function defaultGradeColor(name, profile = "") {
  const v20 = /^v2(?:\.|$)/i.test(String(profile));
  const palette = {
    EX:"#FFD966", SSS: v20 ? "#FFAFAF" : "#FFD966",
    "SS+":"#FFAFAF", SS:"#FFAFAF",
    S:"#F4B084", A:"#E6BDFF", B:"#D9E1F2", C:"#E2EFDA",
    D:"#F2F2F2", E:"#A6A6A6",
  };
  return palette[String(name)] || "#66CCFF";
}

