/* Mindspace — the workspace: live events from the mind → the map, the panels, the voice. */
"use strict";

const $ = (id) => document.getElementById(id);
const map = new MindMap($("mapSvg"), $("bubbles"));
const hud = new Hud($("map"), {
  colorOf: (name) => (name === "You" ? "#cfd3e6" : name === "Stop" ? "#ff6b81" : colorOf(name)),
  leadName: () => lead?.name,
  voiceFirstAudio: () => voice.lastFirstAudio,
});
$("hudBtn").classList.toggle("on", hud.on);
$("hudBtn").onclick = () => $("hudBtn").classList.toggle("on", hud.toggle());
let team = [], ws = null, lead = null, setupDone = true, hearTeam = false, addressAs = "";
let live = null;                 // the lead's reply being streamed into the Conversation panel
const tasks = new Map(), approvalsOpen = new Map();

const VOICE_LABEL = { off: "Voice off", starting: "Starting…", listening: "Listening", hearing: "Hearing you",
  transcribing: "Got it…", thinking: "Thinking…", speaking: "Speaking", nomic: "Voice on (no microphone)", error: "Voice problem" };
const VOICE_HINT = "Just talk. Talk over a reply to interrupt; say \"stop\" to stop everything.";
const NOMIC_HINT = "Type below and the replies are spoken. A mic (AirPods, iPhone) is picked up when connected.";

// ── voice ─────────────────────────────────────────────────────────────────────
const voice = new VoiceMode({
  status(state, detail) {
    $("voicebar").dataset.state = state;
    $("voiceLabel").textContent = VOICE_LABEL[state] || state;
    $("voiceHint").textContent = detail || (state === "nomic" ? NOMIC_HINT : state === "off" ? "Click the orb to talk, or type below." : VOICE_HINT);
  },
  level(v, agent) {
    $("voiceBtn").style.setProperty("--lvl", v.toFixed(3));
    map.level(agent || "", agent ? v : 0);
  },
  utterance(text) { send(text, true); },
  bargeIn() { wsSend({ type: "barge" }); },
  toast,
});
$("voiceBtn").onclick = () => (voice.on ? voice.stop() : voice.start());

// ── the connection ────────────────────────────────────────────────────────────
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (e) => handle(JSON.parse(e.data), false);
  ws.onclose = () => { banner("Reconnecting to Mindspace…"); setTimeout(connect, 1500); };
  ws.onopen = () => banner("");
}
function wsSend(m) { if (ws?.readyState === 1) ws.send(JSON.stringify(m)); }

function send(text, spoken = false) {
  text = text.trim();
  if (!text) return;
  if (voice.on) voice.interrupt();
  wsSend({ type: "say", text, spoken });
}
$("askForm").onsubmit = (e) => { e.preventDefault(); send($("askInput").value); $("askInput").value = ""; };

function stopAll() { voice.interrupt(); wsSend({ type: "stop" }); }
$("stopBtn").onclick = stopAll;
let lastEsc = 0;
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("overlay").hidden) { if (Setup.mode !== "wizard") Setup.close(); return; }
  const now = performance.now();
  if (now - lastEsc < 700) { stopAll(); lastEsc = 0; } else { lastEsc = now; voice.interrupt(); }
});

// ── events ────────────────────────────────────────────────────────────────────
function handle(ev, replay) {
  hud.event(ev, replay);
  switch (ev.type) {
    case "hello": return hello(ev);
    case "team": return setTeam(ev.team);
    case "user":
      addMsg("you", ev.text, { spoken: ev.spoken });
      if (!replay) { map.bubble("You", ev.text); map.beam("You", lead?.name, "#cfd3e6"); }
      return;
    case "say_delta": {
      if (!live) live = addMsg("ai", "", { who: ev.agent, streaming: true });
      live.body.textContent += ev.text;
      scrollEnd($("talkLog"));
      map.bubble(ev.agent, live.body.textContent, { live: true });
      if (voice.on) { if (!voice.replyOpen) voice.beginReply(ev.agent); voice.feed(ev.text); }
      return;
    }
    case "say":
      if (live) { live.body.textContent = ev.text; live.el.classList.remove("cursor"); live = null; }
      else addMsg("ai", ev.text, { who: ev.agent });
      if (!replay) { map.bubble(ev.agent, ev.text); map.beam(ev.agent, "You"); if (voice.on) voice.endReply(); }
      return;
    case "say_cut":
      if (live) { live.el.classList.remove("cursor"); live.meta.textContent = "(cut off)"; live = null; }
      if (voice.on) voice.interrupt();
      map.hideBubble(ev.agent, 300);
      return;
    case "agent":
      if (approvalsWaiting(ev.agent) && ev.state !== "idle") return map.setState(ev.agent, "waiting", "waiting for you");
      map.setState(ev.agent, ev.state, ev.detail);
      if (ev.agent === lead?.name && ev.state === "idle" && live) { live.el.classList.remove("cursor"); live = null; if (voice.on) voice.endReply(); }
      return;
    case "msg": {
      const kind = { delegate: `→ ${ev.to}`, tell: `→ ${ev.to} (message)` }[ev.kind] || `→ ${ev.to} (report)`;
      teamEntry(ev.frm, kind, plain(ev.text), `#${ev.task}`);
      if (!replay) {
        map.beam(ev.frm, ev.to);
        map.bubble(ev.frm, plain(ev.text).replace(/\s+/g, " "), { to: ev.to });
        if (voice.on && hearTeam) voice.sayLine(firstSentences(ev.text, 2), ev.frm);
        if (document.querySelector(".tabs .on")?.dataset.tab !== "team") bump("teamBadge");
      }
      return;
    }
    case "task": tasks.set(ev.id, ev); return renderTasks();
    case "thought": return teamEntry(ev.agent, "thinking", ev.text, "", "thought");
    case "tool": return tool(ev, replay);
    case "approval": return approval(ev, replay);
    case "countdown":
      if (!replay) toast(`${ev.agent}: ${ev.summary} in ${ev.seconds} s. Press Stop to cancel.`);
      return;
    case "stopped":
      addMsg("note", `Stopped. ${ev.reason}${ev.tasks ? ` ${ev.tasks} task(s) cancelled.` : ""}`);
      if (!replay) voice.interrupt();
      return;
    case "error":
      addMsg("err", `${ev.agent ? ev.agent + ": " : ""}${ev.text}`);
      return;
    case "timing":
      if (ev.agent === lead?.name) chip("speed", `Last reply <b>${(ev.first_ms / 1000).toFixed(1)} s</b> to first word`);
      return;
  }
}

function hello(ev) {
  setupDone = ev.setup_done; hearTeam = ev.hear_team; addressAs = ev.address_as || "";
  setTeam(ev.team);
  $("talkLog").replaceChildren(); $("teamLog").replaceChildren(); $("actLog").replaceChildren();
  live = null; tasks.clear();
  for (const t of ev.tasks) tasks.set(t.id, t);
  for (const e of ev.recent) if (!["hello", "say_delta"].includes(e.type)) handle(e, true);
  for (const [name, st] of Object.entries(ev.states)) map.setState(name, st.state, st.detail);
  for (const a of ev.approvals) approval(a, false);
  renderTasks();
  refreshChips();
  if (!setupDone && $("overlay").hidden) Setup.open("wizard");
}

function setTeam(t) {
  team = t; lead = t.find((m) => m.role === "lead") || t[0];
  map.setTeam(t);
  $("askInput").placeholder = lead ? `Tell ${lead.name} what you need…` : "Tell the team what to do…";
}

// ── panels ────────────────────────────────────────────────────────────────────
function colorOf(name) { return team.find((m) => m.name === name)?.color || "#cfd3e6"; }

function addMsg(kind, text, { who = "", spoken = false, streaming = false } = {}) {
  const log = $("talkLog");
  const el = h("div", { class: `msg ${kind}${streaming ? " cursor" : ""}` });
  if (who) el.append(h("span", { class: "who", text: who, style: `color:${colorOf(who)}` }));
  const body = h("span", { text });
  const meta = h("span", { class: "meta", text: spoken ? "🎙 spoken" : "" });
  el.append(body);
  if (kind === "you" || kind === "ai") el.append(meta);
  log.append(el);
  scrollEnd(log);
  return { el, body, meta };
}

function teamEntry(who, what, text, tag = "", cls = "") {
  const log = $("teamLog");
  log.append(h("div", { class: `entry ${cls}` },
    cls === "thought" ? null : h("div", { class: "head" }, h("b", { text: who, style: `color:${colorOf(who)}` }), h("span", { text: what }), h("span", { style: "margin-left:auto", text: tag })),
    h("div", { class: "body", text: cls === "thought" ? `${who}: ${text}` : text })));
  trim(log, 300);
  scrollEnd(log);
}

function tool(ev, replay) {
  const args = Object.values(ev.args || {}).join(", ");
  if (ev.phase === "start") {
    map.setState(ev.agent, "acting", `${ev.tool}${args ? " · " + args : ""}`);
    return;
  }
  const line = h("div", { class: `act${ev.ok ? "" : " fail"}` }, h("span", { text: ev.agent, style: `color:${colorOf(ev.agent)}` }),
    h("b", { text: ev.tool }), h("span", { text: (ev.text || "").split("\n")[0].slice(0, 70) }), h("span", { class: "ms", text: `${ev.ms} ms` }));
  $("actLog").append(line); trim($("actLog"), 200); scrollEnd($("actLog"));
  $("teamLog").append(h("div", { class: `entry tool${ev.ok ? "" : " fail"}`, text: `${ev.agent} · ${ev.tool} (${ev.ms} ms)${ev.ok ? "" : " ✗ " + (ev.text || "").split("\n")[0]}` }));
  trim($("teamLog"), 300); scrollEnd($("teamLog"));
  if (ev.image) {
    const caption = [ev.agent, ev.tool, ev.url || ev.app].filter(Boolean).join(" · ");
    $("shot").replaceChildren(h("img", { src: ev.image, alt: caption }), h("figcaption", { text: caption }));
  }
}

function renderTasks() {
  const box = $("tasks");
  const list = [...tasks.values()].filter((t) => ["queued", "running", "wrapping"].includes(t.status) || Date.now() / 1000 - t.started < 120).slice(-6);
  box.replaceChildren(...list.map((t) => h("div", { class: `task ${t.status}` },
    h("span", { class: "st", text: t.status }), h("b", { text: t.agent, style: `color:${colorOf(t.agent)}` }), h("span", { class: "tx", text: t.text, title: t.text }))));
}

// ── approvals ─────────────────────────────────────────────────────────────────
function approvalsWaiting(agent) { return [...approvalsOpen.values()].some((a) => a.agent === agent); }

function approval(ev, replay) {
  const log = $("apprLog");
  log.querySelector(".empty")?.remove();
  if (ev.status === "blocked") { addMsg("note", `${ev.agent} tried to ${ev.summary.toLowerCase()}: blocked by your safety settings.`); return; }
  let card = log.querySelector(`[data-id="${ev.id}"]`);
  if (ev.status === "pending") {
    if (replay) return;   // the hello message lists the ones still open
    approvalsOpen.set(ev.id, ev);
    card = h("div", { class: "appr", "data-id": ev.id },
      h("div", { class: "cat", text: `${ev.category} · ${ev.agent} asks` }),
      h("div", { class: "what", text: ev.summary }),
      ev.detail ? h("div", { class: "detail", text: ev.detail }) : null,
      ev.source ? h("div", { class: "src", text: `Where: ${ev.source}` }) : null,
      h("div", { class: "row" },
        h("button", { class: "yes", text: "Yes, do it", onclick: () => wsSend({ type: "approve", id: ev.id, ok: true }) }),
        h("button", { class: "no", text: "No", onclick: () => wsSend({ type: "approve", id: ev.id, ok: false }) })));
    log.prepend(card);
    map.setState(ev.agent, "waiting", "waiting for you");
    selectTab("approvals");
    toast(`${ev.agent} needs your OK: ${ev.summary}`);
    if (voice.on) voice.sayLine(askLine(ev), lead?.name);
  } else {
    approvalsOpen.delete(ev.id);
    if (card) {
      card.classList.add("done");
      card.querySelector(".row")?.replaceWith(h("div", { class: ev.status === "approved" ? "ok-text" : "bad-text", text: { approved: "Approved", denied: "Denied", expired: "No answer: not done" }[ev.status] }));
    }
    if (!replay) map.setState(ev.agent, "acting", "");
  }
  const n = approvalsOpen.size;
  $("apprBadge").hidden = !n; $("apprBadge").textContent = n;
}

// ── chrome ────────────────────────────────────────────────────────────────────
const chipText = { brain: {}, guard: {}, perms: {}, speed: {} };   // shown in this order
function chip(key, html, cls = "", onclick = null) {
  chipText[key] = { html, cls, onclick };
  const box = $("chips");
  box.replaceChildren(...Object.values(chipText).filter((c) => c.html).map((c) => {
    const e = h("span", { class: `chip ${c.cls}` }, h("span", { class: "dot" }));
    e.insertAdjacentHTML("beforeend", c.html);
    if (c.onclick) e.onclick = c.onclick;
    return e;
  }));
}

// How the lead asks for your OK out loud: "Sir, Jarvys would like to move notes.txt to the Trash. Shall I allow it?"
function askLine(ev) {
  const what = ev.summary.charAt(0).toLowerCase() + ev.summary.slice(1);
  return `${addressAs ? addressAs + ", " : ""}${ev.agent} would like to ${what}. Shall I allow it?`;
}

async function refreshChips() {
  try {
    const [s, p] = await Promise.all([api("/api/settings"), api("/api/permissions")]);
    hearTeam = s.voice.hear_team; addressAs = s.address_as || "";
    const dm = s.default_model;
    chip("brain", dm.model ? `Brain <b>${escapeHtml(dm.model.replace(/^.*\//, ""))}</b>` : "No model picked", dm.model ? "" : "warn", () => Setup.open("settings", "brain"));
    chip("guard", p.guard ? "Kill switch <b>Esc Esc</b>" : "Kill switch needs Input Monitoring", p.guard ? "" : "warn", () => Setup.open("settings", "permissions"));
    const missing = [!p.accessibility && "Accessibility", !p.screen && "Screen Recording"].filter(Boolean);
    chip("perms", missing.length ? `Needs ${missing.join(" & ")}` : "", "warn", () => Setup.open("settings", "permissions"));
  } catch { /* the server is restarting */ }
}
window.onSettingsSaved = refreshChips;
$("settingsBtn").onclick = () => Setup.open("settings", "brain");

function selectTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.id === `tab-${name}`));
  if (name === "team") { $("teamBadge").hidden = true; $("teamBadge").textContent = ""; }
}
$("tabs").onclick = (e) => { const b = e.target.closest("button"); if (b) selectTab(b.dataset.tab); };
function bump(id) { const b = $(id); b.hidden = false; b.textContent = (+b.textContent || 0) + 1; }
function banner(text) { $("banner").hidden = !text; $("banner").textContent = text; }
function scrollEnd(el) { el.scrollTop = el.scrollHeight; }
function trim(el, max) { while (el.children.length > max) el.firstElementChild.remove(); }
function firstSentences(t, n) { return (t.match(/[^.!?]+[.!?]+/g) || [t]).slice(0, n).join(" ").slice(0, 300); }
/** Reports often come with markdown; on screen it reads better as plain text. */
function plain(t) {
  return (t || "").replace(/```[\s\S]*?```/g, "[code]").replace(/`([^`]*)`/g, "$1").replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1").replace(/^\s{0,3}#{1,6}\s*/gm, "").replace(/^\s*[-*•]\s+/gm, "• ").replace(/\n{3,}/g, "\n\n").trim();
}
function escapeHtml(s) { return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]); }

connect();
