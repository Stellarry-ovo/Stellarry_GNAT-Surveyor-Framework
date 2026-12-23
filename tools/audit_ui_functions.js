"use strict";
const http = require("http");
const port = Number(process.argv[2] || 9223);

function json(path) {
  return new Promise((resolve, reject) => {
    http.get(`http://127.0.0.1:${port}${path}`, response => {
      let body = "";
      response.on("data", chunk => { body += chunk; });
      response.on("end", () => {
        try { resolve(JSON.parse(body)); } catch (error) { reject(error); }
      });
    }).on("error", reject);
  });
}

(async () => {
  const pages = await json("/json");
  const page = pages.find(item => item.type === "page" && /127\.0\.0\.1/.test(item.url)
    && !/[?&]panel=/.test(item.url));
  if (!page) throw new Error("勘测器主页面不存在");
  const socket = new WebSocket(page.webSocketDebuggerUrl);
  const expression = `(async()=>{
    const checks = {};
    const visible = selector => { const e=document.querySelector(selector); if(!e)return false; const r=e.getBoundingClientRect(),s=getComputedStyle(e); return r.width>0&&r.height>0&&s.display!=="none"&&s.visibility!=="hidden"; };
    const click = selector => { const e=document.querySelector(selector); if(!e)throw Error("缺少控件 "+selector); e.click(); };
    checks.mainControls = ["#coordinateSearchForm","#settingsButton","#start","#pause","#stop","#gradeRail","#popoutDetail","#popoutResults"].every(visible);
    checks.scoringOptions = [...document.querySelector("#scoringProfileSelect").options].map(e=>e.textContent.trim());
    checks.filterOptions = [...document.querySelector("#searchFilterSelect").options].map(e=>e.textContent.trim());
    click("#settingsButton"); checks.settingsOpen = document.querySelector("#settingsOverlay").classList.contains("open");
    const gamePath = document.querySelector("#gamePath");
    const savedGamePathDraft = gamePath.value;
    gamePath.value = "UI_AUTO_REFRESH_DRAFT_GUARD";
    await refresh(true);
    checks.autoRefreshPreservesSettingsDraft = gamePath.value === "UI_AUTO_REFRESH_DRAFT_GUARD";
    click("#refreshButton"); await new Promise(resolve=>setTimeout(resolve,500));
    checks.manualRefreshPreservesSettingsDraft = gamePath.value === "UI_AUTO_REFRESH_DRAFT_GUARD";
    gamePath.value = savedGamePathDraft;
    const initialThreading=document.querySelector("#multithreadingToggle").getAttribute("aria-checked");
    click("#multithreadingToggle"); await new Promise(resolve=>setTimeout(resolve,200));
    checks.threadingToggleChanged=document.querySelector("#multithreadingToggle").getAttribute("aria-checked")!==initialThreading;
    click("#multithreadingToggle"); await new Promise(resolve=>setTimeout(resolve,200));
    checks.threadingToggleRestored=document.querySelector("#multithreadingToggle").getAttribute("aria-checked")===initialThreading;
    click('[data-theme-choice="dark"]'); checks.darkTheme = document.documentElement.dataset.theme === "dark";
    click('[data-theme-choice="light"]'); checks.lightTheme = document.documentElement.dataset.theme === "light";
    click("#closeSettings"); checks.settingsClosed = !document.querySelector("#settingsOverlay").classList.contains("open");
    click("#gradeSettingsButton"); checks.gradeSettingsOpen = document.querySelector("#gradeSettingsOverlay").classList.contains("open");
    checks.gradeRows = document.querySelectorAll(".grade-settings-row").length;
    click("#closeGradeSettings"); checks.gradeSettingsClosed = !document.querySelector("#gradeSettingsOverlay").classList.contains("open");
    const mock={id:987654,galaxy:8,portal:"100000000001",slot:0,planet_size:2,position:{x:1,y:2,z:3},seen:false,generation:{score:120,grade:"SSS",category:"浮花",planet_name:"UI 同步测试星球"}};
    results=[mock]; activeGrade="SSS"; renderGradeRail(window.currentGrades||[]); renderRows();
    await selectResult(mock.portal);
    checks.resultColumns = document.querySelectorAll("#resultRows tr:first-child td").length;
    checks.resultSelected = document.querySelector("#resultRows tr")?.classList.contains("selected")===true;
    checks.unreadCleared = !document.querySelector("#resultRows .unread-dot");
    checks.detailName = document.querySelector("#detailContent")?.innerText.includes("UI 同步测试星球")===true;
    checks.detailJump = !document.querySelector("#detailNativeJump").disabled;
    checks.broadcastState = await new Promise(resolve=>{
      const channel=new BroadcastChannel("stellarry-gnat-surveyor-ui");
      const timer=setTimeout(()=>{channel.close();resolve(false)},1000);
      channel.onmessage=e=>{if(e.data?.type==="state"){clearTimeout(timer);const ok=e.data.portal===mock.portal&&e.data.row?.portal===mock.portal;channel.close();resolve(ok)}};
      channel.postMessage({type:"request-state"});
    });
    const beforePreviewRows = results.length;
    click("#generateFullDetail");
    checks.fullDetailUsesTopSearch = document.querySelector("#coordinateInput").value === mock.portal;
    checks.fullDetailPreviewFinished = await (async()=>{
      const start=Date.now();
      while(Date.now()-start<30000){
        if(!previewLoading && currentDetailPreview)return true;
        await new Promise(resolve=>setTimeout(resolve,100));
      }
      return false;
    })();
    checks.fullDetailDoesNotMutateArchive = results.length === beforePreviewRows;
    click("#popoutDetail"); click("#popoutResults");
    await new Promise(resolve=>setTimeout(resolve,700));
    return checks;
  })()`;
  socket.onopen = () => socket.send(JSON.stringify({id:1,method:"Runtime.evaluate",params:{expression,awaitPromise:true,returnByValue:true}}));
  socket.onmessage = async event => {
    const message=JSON.parse(event.data); if(message.id!==1)return;
    if(message.result?.exceptionDetails) throw new Error(message.result.exceptionDetails.text);
    const checks=message.result.result.value;
    const currentPages=await json("/json");
    checks.panelPages=currentPages.filter(item=>item.type==="page"&&/panel=(detail|results)/.test(item.url)).map(item=>item.url);
    checks.panelsOpened=checks.panelPages.length===2;
    console.log(JSON.stringify(checks,null,2));
    socket.close();
    const failed=Object.entries(checks).filter(([key,value])=>typeof value==="boolean"&&!value);
    process.exitCode=failed.length?1:0;
  };
})().catch(error => { console.error(error.stack||error); process.exitCode=1; });
