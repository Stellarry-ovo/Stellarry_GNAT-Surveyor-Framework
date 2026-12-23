"use strict";
const http=require("http");
const port=Number(process.argv[2]||9223);
const getJson=path=>new Promise((resolve,reject)=>http.get(`http://127.0.0.1:${port}${path}`,r=>{let b="";r.on("data",c=>b+=c);r.on("end",()=>{try{resolve(JSON.parse(b))}catch(e){reject(e)}})}).on("error",reject));
(async()=>{
  const page=(await getJson("/json")).find(x=>x.type==="page"&&/127\.0\.0\.1/.test(x.url)&&!x.url.includes("panel="));
  if(!page)throw Error("勘测器主页面不存在");
  const socket=new WebSocket(page.webSocketDebuggerUrl);
  const expression=`(async()=>{
    const wait=ms=>new Promise(r=>setTimeout(r,ms));
    const until=async(fn,timeout=30000)=>{const start=Date.now();while(Date.now()-start<timeout){if(fn())return true;await wait(100)}return false};
    const out={};
    if(document.querySelector("#agreement")?.classList.contains("open")){
      document.querySelector("#agreementText").value="我已确认并同意协议";
      document.querySelector("#accept").click();
      out.agreementAccepted=await until(()=>!document.querySelector("#agreement").classList.contains("open"),5000);
    }else out.agreementAccepted=true;
    document.querySelector("#calibrateRuntime").click();
    out.calibrationFinished=await until(()=>!document.querySelector("#calibrateRuntime").classList.contains("loading"),45000);
    out.calibrationStatus=document.querySelector("#calibrationStatus").textContent.trim();
    const input=document.querySelector("#coordinateInput"); input.value="1092FC199985"; input.dispatchEvent(new Event("input",{bubbles:true}));
    document.querySelector("#coordinateSearchForm").dispatchEvent(new Event("submit",{bubbles:true,cancelable:true}));
    out.previewFinished=await until(()=>!document.querySelector("#coordinateSearchButton").classList.contains("loading"),30000);
    out.previewDetail=document.querySelector("#detailContent").innerText.trim();
    out.previewToast=document.querySelector("#toast").textContent.trim();
    document.querySelector("#start").click();
    await wait(3500);
    out.scanState=document.querySelector("#runLabel").textContent.trim();
    out.scanStatus=document.querySelector("#statusText").textContent.trim();
    out.scanRate=document.querySelector("#rate").textContent.trim();
    if(!document.querySelector("#stop").disabled)document.querySelector("#stop").click();
    await wait(300);
    return out;
  })()`;
  socket.onopen=()=>socket.send(JSON.stringify({id:1,method:"Runtime.evaluate",params:{expression,awaitPromise:true,returnByValue:true}}));
  socket.onmessage=e=>{const m=JSON.parse(e.data);if(m.id!==1)return;if(m.result?.exceptionDetails)throw Error(m.result.exceptionDetails.text);console.log(JSON.stringify(m.result.result.value,null,2));socket.close()};
})().catch(e=>{console.error(e.stack||e);process.exitCode=1});
