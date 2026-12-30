/* Mindspace — the workspace: live events from the mind → the map, the panels, the voice. */
"use strict";

const $ = (id) => document.getElementById(id);
const map = new MindMap($("mapSvg"), $("bubbles"));
const hud = new Hud($("map"), {
  colorOf: (name) => (name === "You" ? "#cfd3e6" : name === "Stop" ? "#ff7587" : colorOf(name)),
  leadName: () => lead?.name,
  voiceFirstAudio: () => voice.lastFirstAudio,
});
$("hudBtn").append(ico("gauge", 18)); $("settingsBtn").append(ico("sliders", 18));
if (WINDOWS) document.querySelectorAll(".keys kbd").forEach((k) => { k.textContent = k.textContent.replace("return", "enter"); });
$("askBtn").append(ico("send", 20)); $("talkBtn").prepend(ico("wave", 18));
$("muteBtn").append(ico("mic", 20)); $("typeBtn").append(ico("keyboard", 20)); $("viewBtn").append(ico("panel", 20));
$("hudBtn").setAttribute("aria-pressed", hud.on);
$("hudBtn").onclick = () => $("hudBtn").setAttribute("aria-pressed", hud.toggle());
let team = [], ws = null, lead = null, setupDone = true, hearTeam = false, addressAs = "", demo = false;
let live = null;                 // the lead's reply being streamed into the Conversation panel
const tasks = new Map(), approvalsOpen = new Map(), working = new Set();

const VOICE_LABEL = { off: "", starting: "Starting", listening: "Listening", hearing: "Hearing you", muted: "Muted",
  transcribing: "Got it", thinking: "Thinking", speaking: "Speaking", nomic: "No microphone", error: "Voice stopped" };
const VOICE_HINT = { listening: "Just talk. Pause when you're done.", speaking: "Talk over the reply to interrupt.", muted: "The team can't hear you.",
  nomic: "Replies are spoken. Type, or connect a mic to talk." };

// ── voice ─────────────────────────────────────────────────────────────────────
// Talk switches to voice mode: the map takes the whole window, your words and the reply show as captions,
// and the message box becomes a live waveform. "Show the workspace" brings the panels back without hanging up.
const voice = new VoiceMode({
  status(state, detail) {
    $("dock").dataset.state = state;
    $("voiceNow").hidden = state === "off";
    $("voiceLabel").textContent = VOICE_LABEL[state] || state;
    $("voiceHint").textContent = detail || VOICE_HINT[voice.muted ? "muted" : state] || "";
    if (state === "error") toast(detail, "error");
    if (state === "nomic" && !typing.by) type(true, "nomic");
    if (state === "listening" && typing.by === "nomic") type(false);
    map.hearing(state === "hearing");
    voiceView();
    if (voice.on && !caption.who) prompt(state);
  },
  level(v, agent) { wave.push(v, agent ? colorOf(agent) : "#eceef6"); map.level(agent || "", agent ? v : 0); },
  heard(text, final) { if (text) caption("You", text, !final); else if (caption.live) caption.clear(); },
  line(text, agent) { caption(agent || lead?.name, text); },
  utterance(text) { send(text, true); },
  bargeIn() { wsSend({ type: "barge" }); },
  toast,
});
const inFocus = () => document.body.hasAttribute("data-focus");
let workspaceShown = false;
function voiceView() {
  const focus = voice.on && !workspaceShown, was = inFocus();
  document.body.toggleAttribute("data-voice", voice.on);
  document.body.toggleAttribute("data-focus", focus);
  if (focus !== was) map.draw();
}
function startVoice() { workspaceShown = false; pressed("viewBtn", false); pressed("muteBtn", false); type(false); caption.reset(); voice.start(); }
function pressed(id, on) { $(id).setAttribute("aria-pressed", on); }
$("talkBtn").onclick = startVoice;
$("endBtn").onclick = () => { voice.stop(); type(false); };
$("viewBtn").onclick = () => { workspaceShown = !workspaceShown; pressed("viewBtn", workspaceShown); voiceView(); };
$("muteBtn").onclick = () => { voice.mute(!voice.muted); pressed("muteBtn", voice.muted); $("muteBtn").replaceChildren(ico(voice.muted ? "micoff" : "mic", 20)); };
$("typeBtn").onclick = () => type(!typing.by, "you");
const typing = { by: "" };         // in voice mode: who opened the message box, "you" or "nomic" (no microphone)
function type(on, by = "") {
  typing.by = on ? by : "";
  $("dock").toggleAttribute("data-typing", on); pressed("typeBtn", on);
  if (on && by === "you") $("askInput").focus();
}

/** Voice mode's captions: whoever is talking in large type, and the line before it above. */
function caption(who, text, isLive = false) {
  if (caption.who && caption.who !== who) caption.last = { who: caption.who, text: $("capNow").textContent };
  caption.who = who; caption.live = isLive;
  if (text.length > 190) text = "…" + text.slice(-180).replace(/^\S*\s/, "");      // a long one: keep up with the end
  $("capNow").textContent = text;
  $("capNow").className = `now${who === "You" ? " you" : ""}${isLive ? " live" : ""}`;
  $("capPrev").textContent = caption.last ? `${caption.last.who}: ${caption.last.text}` : "";
}
caption.reset = () => { caption.who = ""; caption.live = false; caption.last = null; $("capPrev").textContent = ""; };
caption.clear = () => { const last = caption.last; caption.reset(); if (last) caption(last.who, last.text); else prompt(voice.state); };
function prompt(state) {
  $("capNow").className = "now hint";
  $("capNow").textContent = state === "starting" ? "One moment" : state === "nomic" ? "Connect a microphone to talk, or type below" : `Go ahead, ${lead?.name || "the team"} is listening`;
}

/** The sound of the conversation, newest on the right: white is you, a colour is whoever is speaking. */
const wave = {
  bars: [], n: 0, peak: 0,
  push(v, color) {
    this.peak = Math.max(this.peak, v);
    if (++this.n % 3) return;                       // about 20 bars a second
    this.bars.push([this.peak, color]); this.peak = 0;
    if (this.bars.length > 400) this.bars.splice(0, 200);
    this.draw();
  },
  draw() {
    const c = $("wave"), w = c.clientWidth, H = c.clientHeight, d = Math.min(2, window.devicePixelRatio || 1);
    if (!w) return;
    if (c.width !== Math.round(w * d)) { c.width = Math.round(w * d); c.height = Math.round(H * d); }
    const g = c.getContext("2d");
    g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, H);
    for (let i = 0, x = w - 3; x > 0; i++, x -= 5) {
      const [v, color] = this.bars[this.bars.length - 1 - i] || [0, "#eceef6"], h = Math.max(2.5, Math.min(1, v) * (H - 8));
      g.globalAlpha = (v > 0.06 ? 0.95 : 0.28) * Math.min(1, x / (w * 0.35));      // older sound fades out
      g.fillStyle = color; g.beginPath(); g.roundRect(x - 1.25, (H - h) / 2, 2.5, h, 1.25); g.fill();
    }
  },
};
map.onPort = () => { const box = $("askForm"); box.classList.remove("got"); void box.offsetWidth; box.classList.add("got"); };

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
// The message box grows with the text. Return sends; Shift+Return starts a new line.
const input = $("askInput");
function sizeInput() {
  input.style.height = "40px";
  input.style.height = `${Math.min(168, input.scrollHeight)}px`;
  $("dock").toggleAttribute("data-text", !!input.value.trim());      // something to send: Talk gives way to Send
}
input.oninput = sizeInput;
input.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("askForm").requestSubmit(); } };
$("askForm").onsubmit = (e) => { e.preventDefault(); send(input.value); input.value = ""; sizeInput(); };
sizeInput(); voice.setState("off");
$("demoBtn").onclick = () => wsSend({ type: "say", text: "play it again" });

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
      if (!replay) { map.beam("You", lead?.name, "#cfd3e6"); if (voice.on && !ev.spoken) caption("You", ev.text); }
      return;
    case "say_delta": {
      if (!live) live = addMsg("ai", "", { who: ev.agent, streaming: true });
      live.body.textContent += ev.text;
      scrollEnd($("talkLog"));
      if (!inFocus()) map.bubble(ev.agent, live.body.textContent, { live: true });      // captions show it there
      if (voice.on) { if (!voice.replyOpen) voice.beginReply(ev.agent); voice.feed(ev.text); }
      return;
    }
    case "say":
      if (live) { live.body.textContent = ev.text; live.el.classList.remove("cursor"); live = null; }
      else addMsg("ai", ev.text, { who: ev.agent });
      if (!replay) { if (!inFocus()) map.bubble(ev.agent, ev.text); map.beam(ev.agent, "You"); if (voice.on) voice.endReply(); }
      return;
    case "say_cut":
      if (live) { live.el.classList.remove("cursor"); live.meta.textContent = "Interrupted"; live = null; }
      if (voice.on) voice.interrupt();
      map.hideBubble(ev.agent, 300);
      return;
    case "agent":
      busy(ev.agent, ev.state);
      if (approvalsWaiting(ev.agent) && ev.state !== "idle") return map.setState(ev.agent, "waiting");
      map.setState(ev.agent, ev.state, TOOL_WORDS[ev.detail] ? toolDoing(ev.detail) : ev.detail);
      if (ev.agent === lead?.name && ev.state === "idle" && live) { live.el.classList.remove("cursor"); live = null; if (voice.on) voice.endReply(); }
      return;
    case "msg": {
      teamEntry(ev.frm, ev.to, { delegate: "Task", tell: "Message" }[ev.kind] || "Report", plain(ev.text));
      if (!replay) {
        map.beam(ev.frm, ev.to);
        map.bubble(ev.frm, plain(ev.text).replace(/\s+/g, " "), { to: ev.to });
        if (voice.on && hearTeam) voice.sayLine(firstSentences(ev.text, 2), ev.frm);
        if (document.querySelector(".tabs .on")?.dataset.tab !== "team") bump("teamBadge");
      }
      return;
    }
    case "task": tasks.set(ev.id, ev); return renderTasks();
    case "thought": return addTeam(h("div", { class: "entry thought" }, h("div", { class: "body", text: plain(ev.text) })));
    case "tool": return tool(ev, replay);
    case "approval": return approval(ev, replay);
    case "countdown":
      if (!replay) toast(`${ev.agent} will do this in ${ev.seconds} s: ${ev.summary}. Press Stop to cancel.`);
      return;
    case "stopped":
      addMsg("note", `Stopped. ${ev.reason}${ev.tasks ? ` ${ev.tasks} ${ev.tasks === 1 ? "task" : "tasks"} cancelled.` : ""}`);
      if (!replay) voice.interrupt();
      return;
    case "error":
      addMsg("err", `${ev.agent ? ev.agent + ": " : ""}${ev.text}`);
      if (inFocus() && !replay) toast(`${ev.agent ? ev.agent + ": " : ""}${ev.text}`, "error");
      return;
  }
}

function hello(ev) {
  HOME = ev.home || "";
  setupDone = ev.setup_done; hearTeam = ev.hear_team; addressAs = ev.address_as || ""; demo = !!ev.demo;
  $("demoBtn").hidden = !demo;
  setTeam(ev.team);
  $("talkLog").replaceChildren(); $("teamLog").querySelectorAll(":scope > :not(.empty)").forEach((e) => e.remove()); $("actLog").replaceChildren();
  $("apprLog").querySelectorAll(".appr").forEach((e) => e.remove());
  live = null; tasks.clear(); approvalsOpen.clear(); working.clear();
  for (const t of ev.tasks) tasks.set(t.id, t);
  for (const e of ev.recent) if (!["hello", "say_delta"].includes(e.type)) handle(e, true);
  for (const [name, st] of Object.entries(ev.states)) { busy(name, st.state); map.setState(name, st.state, TOOL_WORDS[st.detail] ? toolDoing(st.detail) : st.detail); }
  for (const a of ev.approvals) approval(a, false);
  renderTasks(); renderAsk(); starter();
  refreshChips();
  if (!setupDone && $("overlay").hidden) Setup.open("wizard");
}

function setTeam(t) {
  team = t; lead = t.find((m) => m.role === "lead") || t[0];
  map.setTeam(t);
  input.placeholder = lead ? `Message ${lead.name}` : "Message the team";
  starter();
}

/** Someone's at work: the Stop button lights up. */
function busy(name, state) {
  if (state === "idle") working.delete(name); else working.add(name);
  document.body.toggleAttribute("data-busy", working.size > 0);
}

// Before the first message: what to say. A click puts it in the message box, ready to edit.
const IDEAS = [["computer", "window", `Open ${OS.editor} and write a haiku about rain`],
  ["browser", "globe", "Compare the three best-rated travel kettles"],
  ["organizer", "calendar", "What's on my calendar this week?"],
  ["files", "file", "Find the PDF I downloaded yesterday"]];
function starter() {
  const box = $("starter");
  box.hidden = $("talkLog").childElementCount > 0;
  if (box.hidden || !lead) return;
  const skills = new Set(team.flatMap((m) => m.skills || []));
  box.replaceChildren(h("h2", { text: `Talk to ${lead.name}` }),
    h("p", { text: "Say what you want done. The right teammate picks it up, and you can watch them work on the map." }),
    ...IDEAS.filter(([s]) => skills.has(s)).slice(0, 3).map(([, icon, text]) =>
      h("button", { onclick: () => { input.value = text; sizeInput(); input.focus(); } }, ico(icon, 18), text)));
}

// ── panels ────────────────────────────────────────────────────────────────────
function colorOf(name) { return team.find((m) => m.name === name)?.color || "#cfd3e6"; }

function tint(name) { return h("i", { class: "tint", style: `--c:${colorOf(name)}` }); }

function addMsg(kind, text, { who = "", spoken = false, streaming = false } = {}) {
  const log = $("talkLog");
  $("starter").hidden = true;
  const el = h("div", { class: `msg ${kind}${streaming ? " cursor" : ""}` });
  if (who) el.append(h("span", { class: "who" }, tint(who), who));
  const body = h("span", { text });
  const meta = h("span", { class: "meta", text: spoken ? "Spoken" : "" });
  el.append(body);
  if (kind === "you" || kind === "ai") el.append(meta);
  log.append(el);
  scrollEnd(log);
  return { el, body, meta };
}

function addTeam(node) {
  const log = $("teamLog");
  log.querySelector(":scope > .empty")?.remove();
  log.append(node); trim(log, 300); scrollEnd(log);
}

function teamEntry(from, to, kind, text) {
  addTeam(h("div", { class: "entry" },
    h("div", { class: "head" }, tint(from), h("b", { text: from }), "to", h("b", { text: to }), h("span", { text: kind })),
    h("div", { class: "body", text })));
}

const toolArgs = new Map();      // the arguments come with a call's start, its result with its end
function tool(ev, replay) {
  const key = `${ev.agent}/${ev.task}/${ev.tool}`;
  if (ev.phase === "start") {
    toolArgs.set(key, toolArg(ev.args));
    if (!replay) map.setState(ev.agent, "acting", toolDoing(ev.tool));
    return;
  }
  const arg = toolArgs.get(key) || ""; toolArgs.delete(key);
  const detail = ev.ok ? arg : (ev.text || "").split("\n")[0];
  const line = () => h("div", { class: `act${ev.ok ? "" : " fail"}`, style: `--c:${colorOf(ev.agent)}`, title: `${ev.agent} · ${ev.tool}${detail ? "\n" + detail : ""}` },
    ico(ev.ok ? toolIcon(ev.tool) : "alert"),
    h("span", { class: "what" }, h("b", { text: ev.ok ? toolDid(ev.tool) : toolDoing(ev.tool) }), detail ? `  ${detail}` : ""),
    h("span", { class: "ms", text: fmtMs(ev.ms) }));
  addTeam(line());
  $("actLog").append(line()); trim($("actLog"), 200); scrollEnd($("actLog"));
  if (ev.image) {
    const where = (ev.url || ev.app || "").replace(/^https?:\/\/(www\.)?/, "");
    $("shot").replaceChildren(h("figcaption", {}, tint(ev.agent), h("b", { text: ev.agent }), h("span", { text: where })),
      h("img", { src: ev.image, alt: `What ${ev.agent} saw${where ? ` at ${where}` : ""}` }));
  }
}

function renderTasks() {
  const list = [...tasks.values()].filter((t) => ["queued", "running", "wrapping"].includes(t.status) || Date.now() / 1000 - t.started < 120).slice(-6);
  $("tasks").replaceChildren(...list.map((t) => h("div", { class: `task ${t.status}`, title: `${t.status}: ${t.text}` },
    h("span", { class: "st", "aria-label": t.status }, t.status === "done" ? ico("check", 15) : ["failed", "cancelled"].includes(t.status) ? ico("close", 14) : null),
    h("b", { text: t.agent }), h("span", { class: "tx", text: t.text }))));
}

// ── approvals ─────────────────────────────────────────────────────────────────
function approvalsWaiting(agent) { return [...approvalsOpen.values()].some((a) => a.agent === agent); }

const KINDS = { send: "Send", delete: "Delete", purchase: "Buy", publish: "Post", social: "Connect", submit: "Submit", account: "Account",
  shell: "Terminal", script: "Script", settings: "System settings", open: "Open" };
const lower = (s) => s.charAt(0).toLowerCase() + s.slice(1);
const answer = (id, ok) => wsSend({ type: "approve", id, ok });
const answerButtons = (id) => h("div", { class: "row" },
  h("button", { type: "button", text: "Don't allow", onclick: () => answer(id, false) }),
  h("button", { type: "button", class: "primary", text: "Allow", onclick: () => answer(id, true) }));

function approvalCard(ev) {
  const log = $("apprLog");
  log.querySelector(":scope > .empty")?.remove();
  const card = h("div", { class: "appr", "data-id": ev.id },
    h("div", { class: "cat" }, tint(ev.agent), h("b", { text: ev.agent }), KINDS[ev.category] || ev.category),
    h("div", { class: "what", text: ev.summary }),
    ev.detail ? h("div", { class: "detail", text: tidyPath(ev.detail) }) : null,
    ev.source ? h("div", { class: "src", text: `From ${ev.source}` }) : null,
    answerButtons(ev.id));
  log.prepend(card);
  return card;
}

function approval(ev, replay) {
  if (ev.status === "blocked") { addMsg("note", `${ev.agent} tried to ${lower(ev.summary)}. Your safety settings blocked it.`); if (inFocus() && !replay) toast(`Your safety settings blocked something ${ev.agent} tried.`); return; }
  const card = $("apprLog").querySelector(`[data-id="${ev.id}"]`);
  if (ev.status === "pending") {
    if (replay) return;   // the hello message lists the ones still open
    if (!card) approvalCard(ev);
    approvalsOpen.set(ev.id, ev);
    map.setState(ev.agent, "waiting");
    if (!$("overlay").hidden) toast(`${ev.agent} needs your OK: ${ev.summary}`);
    if (voice.on) voice.sayLine(askLine(ev), lead?.name);
  } else {
    approvalsOpen.delete(ev.id);
    const [icon, cls, text] = { approved: ["check", "ok-text", "You allowed this"], denied: ["close", "bad-text", "You didn't allow this"],
      stopped: ["close", "dim", "Stopped before you answered"] }[ev.status] || ["close", "dim", "No answer, so it wasn't done"];
    const done = card || approvalCard(ev);      // answered before this page opened: still part of the record
    done.classList.add("done");
    done.querySelector(".row")?.replaceWith(h("div", { class: `out ${cls}` }, ico(icon, 15), text));
    if (!replay && ev.status !== "stopped") map.setState(ev.agent, "acting", "");
  }
  renderAsk();
}

/** The oldest open question sits right above the message box until it's answered. */
function renderAsk() {
  const n = approvalsOpen.size, ev = [...approvalsOpen.values()][0], box = $("askCard");
  $("apprBadge").hidden = !n; $("apprBadge").textContent = n;
  // Keep the title starting with "Mindspace": the AIs recognise this window by it, and leave it alone.
  document.title = n ? "Mindspace needs your OK" : "Mindspace";
  box.hidden = !n;
  if (!n) { delete box.dataset.id; return; }
  if (box.dataset.id === String(ev.id)) return;
  box.dataset.id = ev.id;
  const sign = h("span", { class: "sign" }, ico("shield", 22));
  box.replaceChildren(sign, h("div", { class: "q" }, `${ev.agent} wants to ${lower(ev.summary)}`), answerButtons(ev.id),
    ev.detail ? h("div", { class: "detail", text: tidyPath(ev.detail) }) : "", ev.source ? h("div", { class: "src", text: `From ${ev.source}` }) : "",
    h("div", { class: "src say", text: "Or say \"yes\" or \"no\"." }));
}
// The readings at the bottom of the map move up to make room for it.
new ResizeObserver(() => { const box = $("askCard"); box.closest(".stage").style.setProperty("--lift", box.offsetHeight ? `${box.offsetHeight + 10}px` : "0px"); }).observe($("askCard"));

// ── chrome ────────────────────────────────────────────────────────────────────
const chips = { perms: null, brain: null };   // shown in this order
function chip(key, content, { warn = false, title = "", page = "brain" } = {}) {
  chips[key] = content && h("button", { class: warn ? "warn" : "", title, onclick: () => Setup.open("settings", page) }, warn ? ico("alert") : null, content);
  $("chips").replaceChildren(...Object.values(chips).filter(Boolean));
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
    if (demo) return;                       // no model and no permissions needed there
    const dm = s.default_model, service = s.providers[dm.provider];
    hud.hosted = dm.model && service && !service.local ? service.label : "";
    chip("brain", dm.model ? h("b", { text: dm.model.replace(/^.*\//, "").replace(/:latest$/, "") }) : "Pick a model",
      { warn: !dm.model, title: "The model the team thinks with", page: "brain" });
    const missing = [!p.accessibility && "Accessibility", !p.screen && "Screen Recording", !p.guard && "Input Monitoring"].filter(Boolean);
    chip("perms", missing.length > 1 ? `${missing.length} permissions missing` : missing.length ? `Needs ${missing[0]}` : null,
      { warn: true, title: `macOS hasn't allowed: ${missing.join(", ")}`, page: "permissions" });
  } catch { /* the server is restarting */ }
}
window.onSettingsSaved = refreshChips;
$("settingsBtn").onclick = () => Setup.open("settings", "brain");

function selectTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => { const on = b.dataset.tab === name; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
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
  return tidyPath(t || "").replace(/```[\s\S]*?```/g, "[code]").replace(/`([^`]*)`/g, "$1").replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1").replace(/^\s{0,3}#{1,6}\s*/gm, "").replace(/^\s*[-*•]\s+/gm, "• ").replace(/\n{3,}/g, "\n\n").trim();
}

connect();
