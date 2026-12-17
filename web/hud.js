/* Mindspace — the HUD: live readings around the map.

   Top left, the machine: CPU, GPU and memory as ring gauges with two minutes of history, every CPU
   core, heat, memory pressure, swap, load and network. Top right, the brain: which models are held in
   memory (and when they'll be unloaded), how fast replies are generated, time to the first word, how
   full the context is, and the voice. Bottom left, the team: tasks, steps, approvals, Mindspace's own
   memory. Bottom right, a live feed of what the AIs are doing.

   Machine readings come from /api/system every 1.5 s while the page is visible; the rest comes from
   the same events that drive the map. The HUD button in the header hides it. */
"use strict";

const GB = 2 ** 30;
const fmtGB = (b) => (b / GB).toFixed(b >= 100 * GB ? 0 : 1);
const fmtRate = (v) => (v >= 1e6 ? `${(v / 1e6).toFixed(1)} MB/s` : v >= 1e3 ? `${Math.round(v / 1e3)} KB/s` : `${Math.round(v)} B/s`);
const fmtDur = (s) => {
  s = Math.max(0, Math.round(s));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m ${String(s % 60).padStart(2, "0")}s`;
};
const fmtK = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}K` : String(Math.round(n)));
const heat = (v) => (v >= 88 ? "hot" : v >= 70 ? "warm" : "");
const STATE_HEAT = { nominal: "", normal: "", fair: "warm", warning: "warm", serious: "hot", critical: "hot" };
const ARG_KEYS = ["url", "query", "path", "name", "app", "combo", "find", "text", "title", "start", "agent"];

const gauge = (key, label) => `
  <div class="gauge g-${key}" data-g="${key}">
    <svg viewBox="0 0 64 64" aria-hidden="true">
      <circle class="ticks" cx="32" cy="32" r="30"/><circle class="track" cx="32" cy="32" r="25"/>
      <circle class="arc" cx="32" cy="32" r="25"/>
    </svg>
    <div class="gv"><b>--</b><small>%</small></div>
    <div class="gl">${label}</div><div class="gs" data-k="${key}-sub"></div>
  </div>`;

const TEMPLATE = `
  <section class="hp tl" aria-label="This Mac">
    <header><i class="dot"></i><span class="tag">SYS</span><span class="ttl" data-k="host">—</span></header>
    <div class="sub" data-k="chip">connecting…</div>
    <div class="gauges">${gauge("cpu", "CPU")}${gauge("gpu", "GPU")}${gauge("mem", "MEM")}</div>
    <canvas class="spark" data-s="sys"></canvas>
    <div class="cores" data-k="cores" title="Every CPU core, live"></div>
    <dl class="kv">
      <dt>Thermal</dt><dd data-k="thermal">—</dd>
      <dt>Pressure</dt><dd data-k="pressure">—</dd>
      <dt>Swap</dt><dd data-k="swap">—</dd>
      <dt>Load</dt><dd data-k="load">—</dd>
      <dt>Net</dt><dd data-k="net">—</dd>
      <dt>Uptime</dt><dd data-k="uptime">—</dd>
    </dl>
  </section>
  <section class="hp tr" aria-label="The brain">
    <header><i class="dot"></i><span class="tag">NEURAL</span><span class="ttl">Brain</span></header>
    <div class="models" data-k="models"></div>
    <div class="metric"><span>Generation</span><b data-k="tps">—</b></div>
    <canvas class="spark" data-s="tps"></canvas>
    <div class="metric"><span>First word</span><b data-k="ttft">—</b></div>
    <div class="metric"><span>Context</span><b data-k="ctx">—</b></div>
    <div class="bar"><i data-k="ctxbar"></i><em title="Older results get shortened here"></em></div>
    <div class="metric"><span>Voice</span><b data-k="voice">—</b></div>
  </section>
  <section class="hp bl" aria-label="The team">
    <header><i class="dot"></i><span class="tag">TEAM</span><span class="ttl">Activity</span></header>
    <div class="stats">
      <div><b data-k="active">0</b><small>working</small></div>
      <div><b data-k="done">0</b><small>done</small></div>
      <div><b data-k="steps">0</b><small>steps</small></div>
      <div><b data-k="appr">0</b><small>need you</small></div>
    </div>
    <dl class="kv">
      <dt>Mindspace</dt><dd data-k="teammem">—</dd>
      <dt>Running</dt><dd data-k="session">—</dd>
      <dt>Disk free</dt><dd data-k="disk">—</dd>
    </dl>
  </section>
  <section class="hp br" aria-label="Live feed">
    <header><i class="dot rec"></i><span class="tag">FEED</span><span class="ttl">Live</span></header>
    <ol class="feed" data-k="feed"><li class="idle">Waiting for the team…</li></ol>
  </section>`;

class Hud {
  /** opts: colorOf(name) -> colour, leadName() -> name, voiceFirstAudio() -> ms or undefined */
  constructor(mapEl, opts = {}) {
    this.map = mapEl; this.opts = opts;
    this.el = document.createElement("div");
    this.el.className = "hud";
    this.el.innerHTML = TEMPLATE;
    mapEl.appendChild(this.el);
    this.k = (key) => this.el.querySelector(`[data-k="${key}"]`);
    this.speeds = []; this.tasks = new Map(); this.waiting = new Set(); this.steps = 0; this.feed = [];
    this.sys = null; this.polledAt = 0;
    this.on = localStorage.getItem("hud") !== "off";
    this.el.hidden = !this.on;
    new ResizeObserver(() => this.fit()).observe(mapEl);
    document.addEventListener("visibilitychange", () => this.schedule());
    this.schedule();
    this.tick = setInterval(() => this.clock(), 1000);
  }

  toggle() {
    this.on = !this.on; this.el.hidden = !this.on;
    localStorage.setItem("hud", this.on ? "on" : "off");
    this.schedule();
    return this.on;
  }

  /** Full, compact or minimal, by how much room the map has. */
  fit() {
    const { width: w, height: h } = this.map.getBoundingClientRect();
    this.el.dataset.size = w >= 980 && h >= 640 ? "full" : w >= 760 && h >= 470 ? "compact" : "mini";
    this.drawSparks();
  }

  schedule() {
    clearInterval(this.poller);
    if (!this.on || document.hidden) return;
    this.poll();
    this.poller = setInterval(() => this.poll(), 1500);
  }

  async poll() {
    try {
      const r = await fetch("/api/system", { cache: "no-store" });
      if (!r.ok) return;
      this.sys = await r.json(); this.polledAt = performance.now();
      this.render();
    } catch { /* the server is restarting; try again next time */ }
  }

  // ── events from the team (same stream as the map) ─────────────────────────────────────────
  event(ev, replay) {
    const lead = this.opts.leadName?.();
    switch (ev.type) {
      case "timing": {
        const gen = (ev.ms - (ev.first_ms || 0)) / 1000;
        if (ev.tokens_out >= 12 && gen > 0.2) { this.speeds.push(ev.tokens_out / gen); if (this.speeds.length > 40) this.speeds.shift(); }
        if (ev.agent === lead && ev.first_ms) this.firstWord = ev.first_ms;
        if (ev.tokens_in) this.ctxUse = { agent: ev.agent, tokens: ev.tokens_in };
        if (ev.task) this.steps++;
        break;
      }
      case "task": this.tasks.set(ev.id, ev.status); break;
      case "approval": if (ev.status === "pending") this.waiting.add(ev.id); else this.waiting.delete(ev.id); break;
      case "tool": if (ev.phase === "start") this.log(ev, ev.agent, `${ev.tool} ${this.argText(ev.args)}`); break;
      case "msg":
        if (ev.kind === "delegate") this.log(ev, ev.frm, `→ ${ev.to}  task #${ev.task}`);
        else if (ev.kind === "tell") this.log(ev, ev.frm, `→ ${ev.to}  message #${ev.task}`);
        else if (ev.kind === "report") this.log(ev, ev.frm, `⇢ ${ev.to}  report #${ev.task}`);
        break;
      case "user": this.log(ev, "You", `“${ev.text.slice(0, 40)}${ev.text.length > 40 ? "…" : ""}”`); break;
      case "stopped": this.log(ev, "Stop", ev.reason || "everything stopped"); break;
      default: return;
    }
    if (!replay) this.renderTeam();
    else { clearTimeout(this.replayT); this.replayT = setTimeout(() => this.renderTeam(), 50); }   // once, after the replay
  }

  argText(args) {
    if (!args || typeof args !== "object") return "";
    const key = ARG_KEYS.find((k) => typeof args[k] === "string" && args[k]) || Object.keys(args).find((k) => typeof args[k] === "string");
    let v = key ? args[key] : "";
    v = v.replace(/^https?:\/\/(www\.)?/, "");
    return v.length > 38 ? v.slice(0, 37) + "…" : v;
  }

  log(ev, who, text) {
    const t = ev.ts ? new Date(ev.ts * 1000) : new Date();
    this.feed.push({ time: t.toTimeString().slice(0, 8), who, text });
    if (this.feed.length > 7) this.feed.shift();
  }

  // ── drawing ─────────────────────────────────────────────────────────────────────────────
  render() {
    const s = this.sys;
    if (!s) return;
    const cores = (s.p_cores || 0) + (s.e_cores || 0);
    this.k("host").textContent = s.host;
    this.k("chip").textContent = [s.chip, cores && `${cores}-core CPU`, s.gpu_cores && `${s.gpu_cores}-core GPU`, `${fmtGB(s.mem_total)} GB`]
      .filter(Boolean).join(" · ");
    this.setGauge("cpu", s.cpu, `load ${s.load?.[0] ?? "—"}`);
    this.setGauge("gpu", s.gpu, s.gpu_mem != null ? `${fmtGB(s.gpu_mem)} GB` : "");
    this.setGauge("mem", s.mem_pct, `${fmtGB(s.mem_used)} / ${fmtGB(s.mem_total)} GB`);
    const bars = this.k("cores");
    if (bars.childElementCount !== s.per_core.length) bars.replaceChildren(...s.per_core.map(() => document.createElement("i")));
    s.per_core.forEach((v, i) => { const b = bars.children[i]; b.style.setProperty("--v", `${Math.max(4, v)}%`); b.className = heat(v); });
    this.kv("thermal", s.thermal, STATE_HEAT[s.thermal]);
    this.kv("pressure", s.pressure, STATE_HEAT[s.pressure]);
    this.kv("swap", `${fmtGB(s.swap_used)} GB`, s.swap_used > 2 * GB ? "warm" : "");
    this.kv("load", (s.load || []).map((x) => x.toFixed(2)).join(" · "));
    this.kv("net", `↓ ${fmtRate(s.net_in)}  ↑ ${fmtRate(s.net_out)}`);
    this.kv("teammem", `${fmtGB(s.team_mem)} GB`);
    this.kv("disk", `${fmtGB(s.disk_free)} GB`);
    this.renderModels();
    this.renderBrain();
    this.clock();
    this.drawSparks();
  }

  setGauge(key, v, sub) {
    const g = this.el.querySelector(`[data-g="${key}"]`);
    const has = typeof v === "number";
    g.querySelector("b").textContent = has ? Math.round(v) : "--";
    g.querySelector(".arc").style.strokeDashoffset = `${157.08 * (1 - (has ? Math.min(100, v) : 0) / 100)}`;
    g.className = `gauge g-${key} ${has ? heat(v) : ""}`;
    this.k(`${key}-sub`).textContent = sub || "";
  }

  kv(key, text, cls = "") { const e = this.k(key); e.textContent = text; e.className = cls; }

  renderModels() {
    const s = this.sys, box = this.k("models");
    if (!s.models?.length) { box.innerHTML = `<div class="none">No model in memory. The first reply loads one.</div>`; return; }
    box.replaceChildren(...s.models.map((m) => {
      const row = document.createElement("div"); row.className = "model";
      const name = m.name.replace(/^[^/]+\//, "").replace(/:latest$/, "");
      const pct = Math.min(100, (m.vram || m.size) / s.mem_total * 100);
      row.innerHTML = `<div class="mn"><b></b><span></span></div><div class="bar"><i style="width:${pct.toFixed(1)}%"></i></div>
        <div class="mm"><span></span><span class="exp"></span></div>`;
      row.querySelector("b").textContent = name;
      row.querySelector(".mn span").textContent = [m.params, m.quant].filter(Boolean).join(" · ");
      row.querySelector(".mm span").textContent = `${fmtGB(m.vram || m.size)} GB in memory`;
      row.querySelector(".exp").dataset.left = m.expires_in ?? "";
      return row;
    }));
  }

  renderBrain() {
    const avg = this.speeds.length ? this.speeds.slice(-5).reduce((a, b) => a + b, 0) / Math.min(5, this.speeds.length) : null;
    this.kv("tps", avg ? `${avg.toFixed(0)} tok/s` : "—");
    this.kv("ttft", this.firstWord ? `${(this.firstWord / 1000).toFixed(2)} s` : "—");
    const lim = this.sys?.ctx_limit;
    if (this.ctxUse && lim) {
      const pct = this.ctxUse.tokens / lim * 100;
      this.kv("ctx", `${fmtK(this.ctxUse.tokens)} / ${fmtK(lim)}  ${this.ctxUse.agent}`, pct > 85 ? "hot" : pct > 55 ? "warm" : "");
      const b = this.k("ctxbar"); b.style.width = `${Math.min(100, pct).toFixed(1)}%`; b.className = pct > 85 ? "hot" : pct > 55 ? "warm" : "";
    } else this.kv("ctx", this.ctxUse ? fmtK(this.ctxUse.tokens) + " tokens" : "—");
    const fa = this.opts.voiceFirstAudio?.(), st = this.sys?.voice;
    const word = { ready: "● ready", stopped: "standby", starting: "starting…", error: "error" }[st] || st;
    this.kv("voice", st ? `${word}${fa ? `  ·  first audio ${fa} ms` : ""}` : "—", st === "ready" ? "ok" : st === "error" ? "hot" : "");
  }

  renderTeam() {
    const st = [...this.tasks.values()];
    this.k("active").textContent = st.filter((x) => ["running", "queued", "wrapping"].includes(x)).length;
    this.k("done").textContent = st.filter((x) => x === "done").length;
    this.k("steps").textContent = this.steps;
    const appr = this.k("appr"); appr.textContent = this.waiting.size; appr.className = this.waiting.size ? "warm" : "";
    const list = this.k("feed");
    if (this.feed.length) list.replaceChildren(...this.feed.map((f) => {
      const li = document.createElement("li");
      li.innerHTML = `<time></time><b></b><span></span>`;
      li.querySelector("time").textContent = f.time;
      const who = li.querySelector("b"); who.textContent = f.who.toUpperCase(); who.style.color = this.opts.colorOf?.(f.who) || "";
      li.querySelector("span").textContent = f.text;
      return li;
    }));
    this.renderBrain();
    this.drawSparks();
  }

  /** Things that count down or up between readings. */
  clock() {
    const s = this.sys;
    if (!s) return;
    const since = (performance.now() - this.polledAt) / 1000;
    this.kv("uptime", fmtDur(Date.now() / 1000 - s.boot_time));
    this.kv("session", fmtDur(s.server_up_s + since));
    for (const e of this.el.querySelectorAll(".exp")) {
      const left = e.dataset.left === "" ? null : Number(e.dataset.left) - since;
      e.textContent = left == null ? "" : left > 0 ? `unloads in ${fmtDur(left)}` : "unloading";
    }
  }

  drawSparks() {
    const s = this.sys;
    if (!s || this.el.hidden) return;
    this.spark("sys", [[s.history.cpu, "#6ee7ff"], [s.history.gpu, "#b98cff"], [s.history.mem, "#ffd27a"]], 100);
    const top = Math.max(10, ...this.speeds) * 1.15;
    this.spark("tps", [[this.speeds, "#6ee7ff"]], top);
  }

  spark(key, series, top) {
    const c = this.el.querySelector(`canvas[data-s="${key}"]`);
    if (!c || !c.offsetWidth) return;
    const d = Math.min(2, devicePixelRatio || 1), W = c.offsetWidth * d, H = c.offsetHeight * d;
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext("2d");
    g.clearRect(0, 0, W, H);
    g.strokeStyle = "rgba(110,231,255,0.08)"; g.lineWidth = 1;
    for (let i = 1; i < 4; i++) { const y = Math.round(H * i / 4) + 0.5; g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }
    for (const [vals, col] of series) {
      if (!vals || vals.length < 2) continue;
      const n = 80, x0 = W - (vals.length - 1) * (W / (n - 1));
      const pt = (v, i) => [x0 + i * (W / (n - 1)), H - 2 - (Math.min(top, v) / top) * (H - 4)];
      g.beginPath(); vals.forEach((v, i) => { const [x, y] = pt(v, i); i ? g.lineTo(x, y) : g.moveTo(x, y); });
      const grad = g.createLinearGradient(0, 0, 0, H); grad.addColorStop(0, col + "55"); grad.addColorStop(1, col + "00");
      g.lineWidth = 1.4 * d; g.strokeStyle = col; g.shadowColor = col; g.shadowBlur = 6 * d; g.stroke(); g.shadowBlur = 0;
      g.lineTo(pt(0, vals.length - 1)[0], H); g.lineTo(x0, H); g.closePath(); g.fillStyle = grad; g.globalAlpha = 0.5; g.fill(); g.globalAlpha = 1;
      const [lx, ly] = pt(vals[vals.length - 1], vals.length - 1);
      g.fillStyle = col; g.beginPath(); g.arc(lx - 1, ly, 2 * d, 0, Math.PI * 2); g.fill();
    }
  }
}
