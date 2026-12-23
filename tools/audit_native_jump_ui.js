"use strict";

const http = require("http");
const port = Number(process.argv[2] || 9223);
const portal = String(process.argv[3] || "2108FE3B35A2").toUpperCase();
const galaxy = Number(process.argv[4] || 1);

function json(path) {
  return new Promise((resolve, reject) => {
    http.get(`http://127.0.0.1:${port}${path}`, (response) => {
      let body = "";
      response.on("data", (chunk) => { body += chunk; });
      response.on("end", () => {
        try { resolve(JSON.parse(body)); } catch (error) { reject(error); }
      });
    }).on("error", reject);
  });
}

(async () => {
  const pages = await json("/json");
  const page = pages.find((item) => item.type === "page" && /127\.0\.0\.1/.test(item.url)
    && !/[?&]panel=/.test(item.url));
  if (!page) throw new Error("勘测器主页面不存在");
  const socket = new WebSocket(page.webSocketDebuggerUrl);
  const expression = `(async()=>{
    const waitFor = async (predicate, timeout, label) => {
      const deadline = performance.now() + timeout;
      while (performance.now() < deadline) {
        const value = predicate();
        if (value) return value;
        await new Promise(resolve => setTimeout(resolve, 200));
      }
      throw new Error(label + "超时");
    };
    const agreement = document.querySelector("#agreementText");
    if (document.querySelector("#agreement")?.classList.contains("open")) {
      agreement.value = "我已确认并同意协议";
      agreement.dispatchEvent(new Event("input", {bubbles:true}));
      document.querySelector("#accept").click();
      await waitFor(() => !document.querySelector("#agreement")?.classList.contains("open"), 10000, "协议确认");
    }
    const galaxyInput = document.querySelector("#galaxy");
    galaxyInput.value = ${JSON.stringify(String(galaxy))};
    galaxyInput.dispatchEvent(new Event("input", {bubbles:true}));
    const coordinate = document.querySelector("#coordinateInput");
    coordinate.value = ${JSON.stringify(portal)};
    coordinate.dispatchEvent(new Event("input", {bubbles:true}));
    document.querySelector("#coordinateSearchForm").requestSubmit();
    const jump = await waitFor(() => {
      const node = document.querySelector("#jumpSelected");
      return node && !node.disabled ? node : null;
    }, 45000, "坐标预览");
    const preview = {
      portal: window.currentDetailRow?.portal,
      galaxy: window.currentDetailRow?.galaxy,
      button: jump.textContent.trim(),
    };
    jump.click();
    await waitFor(() => !jump.disabled, 240000, "原生地表跳转");
    const outcome = {
      button: jump.textContent.trim(), state: jump.dataset.state || "",
      toast: document.querySelector("#toast")?.textContent?.trim() || "",
    };
    if (outcome.state !== "ok") throw new Error(outcome.toast || outcome.button);
    return {preview, outcome};
  })()`;
  socket.onopen = () => socket.send(JSON.stringify({
    id: 1, method: "Runtime.evaluate",
    params: {expression, awaitPromise: true, returnByValue: true},
  }));
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.id !== 1) return;
    if (message.result?.exceptionDetails) {
      console.error(JSON.stringify(message.result.exceptionDetails, null, 2));
      process.exitCode = 1;
    } else {
      console.log(JSON.stringify(message.result?.result?.value, null, 2));
    }
    socket.close();
  };
})().catch((error) => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
