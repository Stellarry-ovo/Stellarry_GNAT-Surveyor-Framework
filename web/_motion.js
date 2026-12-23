"use strict";

// CSS and scripted animations share a time scale, not a frame timer.
window.uiMotion = (() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-reduced-motion: reduce)");
  const choices = [...document.querySelectorAll(".motion-options [data-speed]")];
  const active = new Set();
  let speed = "1", rate = 1;
  function apply(value) {
    speed = choices.some(b => b.dataset.speed === String(value)) ? String(value) : "1";
    rate = system.matches ? 0 : Number(speed);
    root.toggleAttribute("data-motion-off", !rate);
    root.style.setProperty("--motion-time", rate ? 1 / rate : 0);
    choices.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.speed === speed)));
    document.querySelector(".motion-options small").hidden = !system.matches;
    for (const a of active) {
      if (rate) a.updatePlaybackRate(rate);
      else a.finish();
    }
  }
  if(system.addEventListener) system.addEventListener("change", () => apply(speed));
  else system.addListener(() => apply(speed));
  apply(window.initialAppearance?.motion_speed ?? speed);
  function play(node, frames, duration, done) {
    if (!rate) { done?.(); return; }
    const a = node.animate(frames, {duration, easing:"cubic-bezier(.22,.8,.25,1)"});
    a.playbackRate = rate;
    active.add(a);
    a.finished.then(() => { active.delete(a); done?.(); }, () => active.delete(a));
    return a;
  }
  function bounds(button) {
    const r = button?.getBoundingClientRect();
    return r?.width ? {x:r.left+r.width/2, y:r.top+r.height/2, w:r.width, h:r.height} : null;
  }
  function folded(node, origin) {
    if (!origin) return "scale(.94)";
    const r = bounds(node);
    if (!r) return "none";
    const scale = Math.min(1, origin.w / r.w, origin.h / r.h);
    return `translate(${origin.x-r.x}px,${origin.y-r.y}px) scale(${scale})`;
  }
  const dialogs = new WeakMap();
  function dialog(overlay, open, button, remove = false) {
    const prev = dialogs.get(overlay);
    if (Boolean(prev?.open) === open) return;
    const panel = overlay.firstElementChild;
    // Fade only the scrim. Fading its parent makes the underlying text
    // visible through the moving panel and its inset cards.
    const scrim = prev?.scrim || document.createElement("span");
    if (!prev) {
      scrim.className = "motion-scrim";
      scrim.setAttribute("aria-hidden", "true");
      overlay.append(scrim);
    }
    const interrupted = prev?.move?.playState === "running" || prev?.move?.pending;
    const current = interrupted ? getComputedStyle(panel).transform : null;
    const alpha = interrupted ? getComputedStyle(scrim).opacity : Number(!open);
    prev?.move?.cancel();
    prev?.fade?.cancel();
    const origin = bounds(button) || prev?.origin;
    const record = {open, origin, scrim};
    dialogs.set(overlay, record);
    overlay.classList.toggle("open", open);
    overlay.classList.toggle("closing", !open);
    overlay.setAttribute("aria-hidden", String(!open));
    overlay.inert = !open;
    const finish = () => {
      if (dialogs.get(overlay) !== record) return;
      overlay.classList.remove("closing");
      if (!open && remove) overlay.remove();
    };
    if (!rate) return finish();
    const small = folded(panel, origin);
    const duration = open ? 380 : 245;
    record.move = play(panel, [
      {transform:current || (open ? small : "none")},
      {transform:open ? "none" : small}
    ], duration, finish);
    record.fade = play(scrim, [{opacity:alpha}, {opacity:Number(open)}], duration);
  }
  const reveals = new WeakMap();
  function reveal(node, origin, duration = 320) {
    if (!node || !rate || !origin) return;
    const previous = reveals.get(node);
    const current = previous?.playState === "running" && node.getClientRects().length
      ? {transform:getComputedStyle(node).transform, opacity:getComputedStyle(node).opacity}
      : null;
    previous?.cancel();
    const start = current || {transform:folded(node, origin),opacity:1};
    reveals.set(node, play(node, [start,{transform:"none",opacity:1}], duration));
  }
  return {apply, play, bounds, dialog, reveal, get rate(){return rate;}, get speed(){return speed;}};
})();

// Commit layout once. Move the divider and controls on compositor layers.
(() => {
  const sidebar = document.querySelector(".sidebar");
  if (!sidebar) return;
  const titles = [...sidebar.querySelectorAll(".fold-title")];
  const panels = titles.map(t => document.getElementById(t.getAttribute("aria-controls")));
  const blocks = [...sidebar.querySelectorAll(".parameter-block")];
  const top = node => node.getBoundingClientRect().top;
  let running = [];
  function toggle() {
    const before = blocks.map(top);
    const visual = panels.map(node => ({
      wasInert:node.inert,
      clip:node.classList.contains("fold-moving") ? getComputedStyle(node).clipPath : null,
      opacity:node.classList.contains("fold-moving") ? getComputedStyle(node).opacity : Number(!node.inert)
    }));
    running.forEach(a => a.cancel());
    running = [];
    panels.forEach(node => {
      node.classList.remove("fold-moving");
      node.style.removeProperty("clip-path");
      node.style.removeProperty("opacity");
    });
    panels.forEach((node, i) => {
      node.inert = !visual[i].wasInert;
      titles[i].setAttribute("aria-expanded", String(!node.inert));
    });
    if (!uiMotion.rate) return;
    const delta = blocks.map((node, i) => before[i] - top(node));
    blocks.forEach((node, i) => {
      running.push(uiMotion.play(node,[{transform:`translateY(${delta[i]}px)`}, {transform:"none"}], 380));
    });
    const heights = panels.map(node => node.offsetHeight);
    panels.forEach((node, i) => {
      node.classList.add("fold-moving");
      const closedClip = `inset(-12px -12px ${heights[i]+12}px)`;
      const openClip = "inset(-12px -12px -12px)";
      const a = uiMotion.play(node, [
        {clipPath:visual[i].clip || (visual[i].wasInert ? closedClip : openClip), opacity:visual[i].opacity},
        {clipPath:node.inert ? closedClip : openClip, opacity:Number(!node.inert)}
      ], 380, () => { if (running.includes(a)) node.classList.remove("fold-moving"); });
      running.push(a);
    });
  }
  titles.forEach(t => t.addEventListener("click", toggle));
})();

