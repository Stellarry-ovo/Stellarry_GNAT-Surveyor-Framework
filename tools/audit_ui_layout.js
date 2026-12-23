"use strict";
const http = require("http");
const port = Number(process.argv[2] || 9223);
const pageNeedle = process.argv[3] || "127.0.0.1";

http.get(`http://127.0.0.1:${port}/json`, response => {
  let body = "";
  response.on("data", chunk => { body += chunk; });
  response.on("end", () => {
    const page = JSON.parse(body).find(item => item.url.includes(pageNeedle));
    if (!page) throw new Error("Target page not found");
    const socket = new WebSocket(page.webSocketDebuggerUrl);
    const evaluate = () => socket.send(JSON.stringify({
      id: 2,
      method: "Runtime.evaluate",
      params: {
        returnByValue: true,
        expression: `JSON.stringify((()=>{
          const box=s=>{const e=document.querySelector(s),r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,clientW:e.clientWidth,scrollW:e.scrollWidth,clientH:e.clientHeight,scrollH:e.scrollHeight}};
          const visible=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=="none"&&s.visibility!=="hidden"&&r.width>0&&r.height>0};
          const named=[...document.querySelectorAll(".header-card > *, .brand-title-row > *")].filter(visible).map((e,i)=>{const r=e.getBoundingClientRect();return{name:e.id||e.className||e.tagName,index:i,x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}});
          const overlaps=[];for(let i=0;i<named.length;i++)for(let j=i+1;j<named.length;j++){const a=named[i],b=named[j];if(Math.min(a.right,b.right)-Math.max(a.x,b.x)>.5&&Math.min(a.bottom,b.bottom)-Math.max(a.y,b.y)>.5)overlaps.push([a.name,b.name]);}
          return {viewport:{w:innerWidth,h:innerHeight},body:box("body"),shell:box(".app-shell"),header:box(".header-card"),workspace:box(".workspace"),sidebar:box(".sidebar"),main:box(".main-content"),detail:box(".detail-card"),results:box(".results-card"),headerItems:named,headerOverlaps:overlaps,visibleText:document.body.innerText};
        })())`,
      },
    }));
    socket.onopen = () => {
      if (process.argv.includes("--reload")) {
        socket.send(JSON.stringify({id: 1, method: "Page.reload", params: {ignoreCache: true}}));
        setTimeout(evaluate, 700);
      } else {
        evaluate();
      }
    };
    socket.onmessage = event => {
      const message = JSON.parse(event.data);
      if (message.id !== 2) return;
      console.log(message.result.result.value);
      socket.close();
    };
  });
});
