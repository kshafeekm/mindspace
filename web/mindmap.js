/* Mindspace — the map: the lead in the middle, its team in orbit, and a line down to the message box: that's you.
   Messages travel between them as beams of light; what each one says shows in a bubble. */
"use strict";

const SVGNS = "http://www.w3.org/2000/svg";
const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};
const STATE_WORDS = { idle: "", thinking: "Thinking", acting: "Working", speaking: "Speaking", waiting: "Needs your OK" };

function shade(hex, f) {   // f < 0 darkens, > 0 lightens
  const n = parseInt(hex.slice(1), 16);
  let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
  const t = f < 0 ? 0 : 255, p = Math.abs(f);
  r = Math.round((t - r) * p + r); g = Math.round((t - g) * p + g); b = Math.round((t - b) * p + b);
  return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;
}

class MindMap {
  constructor(svg, layer) {
    this.svg = svg; this.layer = layer;
    this.team = []; this.nodes = new Map(); this.bubbles = new Map(); this.states = new Map();
    this.levelOf = new Map();
    // The orbs themselves are drawn by WebGL on a canvas under the map's lines and labels (orbs.js).
    const canvas = document.createElement("canvas");
    canvas.className = "orbs";
    svg.parentElement.insertBefore(canvas, svg);
    this.gl = typeof OrbField === "function" ? OrbField.create(canvas) : null;
    if (this.gl) {
      svg.classList.add("gl");
      this.gl.onLost = () => { svg.classList.remove("gl"); canvas.remove(); this.gl = null; };
    } else canvas.remove();
    new ResizeObserver(() => this.draw()).observe(svg.parentElement);
    this.loop();
  }

  setTeam(team) { this.team = team; this.draw(); }
  key(name) { return (name || "").toLowerCase(); }
  node(name) { return this.nodes.get(this.key(name)); }

  // ── layout ─────────────────────────────────────────────────────────────────
  draw() {
    const box = this.svg.parentElement.getBoundingClientRect();
    const W = Math.max(320, box.width), H = Math.max(320, box.height);
    this.W = W; this.H = H;
    this.svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    this.svg.replaceChildren();
    this.nodes.clear();
    const defs = el("defs", {}, this.svg);
    const f = el("filter", { id: "blur", x: "-50%", y: "-50%", width: "200%", height: "200%" }, defs);
    el("feGaussianBlur", { stdDeviation: "10" }, f);
    const f2 = el("filter", { id: "spark", x: "-200%", y: "-200%", width: "500%", height: "500%" }, defs);
    el("feGaussianBlur", { stdDeviation: "3" }, f2);

    // stars (with WebGL, the canvas draws a moving field of dust instead)
    const stars = el("g", {}, this.svg);
    const rnd = mulberry(7);
    for (let i = 0; i < (this.gl ? 0 : 110); i++) {
      const s = el("circle", { class: "star", cx: rnd() * W, cy: rnd() * H, r: rnd() * 1.1 + 0.2, opacity: rnd() * 0.5 + 0.08 }, stars);
      if (i % 7 === 0) s.innerHTML = `<animate attributeName="opacity" values=".05;.7;.05" dur="${3 + rnd() * 5}s" begin="${rnd() * 5}s" repeatCount="indefinite"/>`;
    }

    const lead = this.team.find((m) => m.role === "lead") || this.team[0];
    if (!lead) return;
    const specs = this.team.filter((m) => m !== lead);
    // As large as the room allows: the ring, plus space for the labels under the lowest orbs.
    const n = specs.length, offset = n % 2 === 0 && n > 0 ? 180 / n : 0, focus = document.body.hasAttribute("data-focus");
    const angles = specs.map((_, i) => (-90 + i * (360 / Math.max(n, 1)) + offset) * Math.PI / 180);
    const up = -Math.min(0, ...angles.map(Math.sin)), down = Math.max(0, ...angles.map(Math.sin));
    const wide = focus ? W * 0.32 : Math.max(W * 0.225, Math.min(W * 0.34, 215));
    const R = Math.max(70, Math.min(wide, (H - 60) / (up + 0.21 + Math.max(down + 0.21, 0.3))));
    const leadR = Math.max(42, Math.min(focus ? 116 : 80, R * (focus ? 0.38 : 0.3))), specR = Math.max(29, Math.min(56, R * 0.21));
    const above = R * up + specR + 14, below = Math.max(R * down + specR + 46, leadR + 50);
    const cx = W / 2, cy = above + Math.max(0, H - above - below) * (focus ? 0.4 : 0.25);
    el("circle", { class: "orbit", cx, cy, r: R }, this.svg);
    el("circle", { class: "orbit", cx, cy, r: R * 0.55, opacity: 0.6 }, this.svg);

    const spots = specs.map((m, i) => ({ m, x: cx + R * Math.cos(angles[i]), y: cy + R * Math.sin(angles[i]), r: specR }));
    this.linksG = el("g", {}, this.svg);
    this.beamsG = el("g", {}, this.svg);
    const orbsG = el("g", {}, this.svg);
    const leadSpot = { m: lead, x: cx, y: cy, r: leadR, lead: true };
    for (const s of spots) this.addLink(leadSpot, s);
    // You have no orb: your line to the lead comes straight out of the message box, at the map's bottom edge.
    this.port = { x: cx, y: H, r: 0, color: "#cfd3e6", from: cy + leadR + 48 };
    if (H - this.port.from > 8) this.port.link = el("line", { class: "link port", x1: cx, y1: this.port.from, x2: cx, y2: H, stroke: "#ffffff26" }, this.linksG);
    for (const s of [leadSpot, ...spots]) this.addOrb(orbsG, defs, s);
    this.gl?.setOrbs([leadSpot, ...spots].map((s) => ({ key: this.key(s.m.name), x: s.x, y: s.y, r: s.r, color: s.m.color || "#7aa2ff", lead: !!s.lead })), this.port);
    for (const [k, st] of this.states) this.applyState(k, st.state, st.detail);
    for (const k of this.bubbles.keys()) this.placeBubble(k);
  }

  addLink(a, b) {   // from edge to edge, so the lines don't cross the orbs
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
    const pa = a.r * 1.3, pb = b.r * 1.3;
    const line = el("line", { class: "link", x1: a.x + ux * pa, y1: a.y + uy * pa, x2: b.x - ux * pb, y2: b.y - uy * pb, stroke: "#ffffff18" }, this.linksG);
    b.link = line;
  }

  addOrb(parent, defs, s) {
    const { m } = s, color = m.color || "#7aa2ff";
    const gid = `g-${m.id}`;
    const grad = el("radialGradient", { id: gid, cx: "35%", cy: "32%", r: "75%" }, defs);
    el("stop", { offset: "0%", "stop-color": "#ffffff", "stop-opacity": 0.95 }, grad);
    el("stop", { offset: "28%", "stop-color": shade(color, 0.15) }, grad);
    el("stop", { offset: "72%", "stop-color": shade(color, -0.45) }, grad);
    el("stop", { offset: "100%", "stop-color": shade(color, -0.8) }, grad);
    const g = el("g", { class: `orb idle${s.lead ? " lead" : ""}`, transform: `translate(${s.x},${s.y})` }, parent);
    el("title", {}, g).textContent = `${m.name}: ${m.purpose || ""}`;
    const halo = el("circle", { class: "halo", r: s.r * 1.25, fill: color, opacity: 0.28, filter: "url(#blur)" }, g);
    if (s.lead) {   // a slowly turning reticle around the lead, with tick marks
      const ret = el("g", { class: "reticle" }, g);
      el("circle", { class: "r1", r: s.r * 1.5 }, ret);
      el("circle", { class: "r2", r: s.r * 1.68 }, ret);
      const ticks = el("g", { class: "r3" }, ret);
      for (let i = 0; i < 48; i++) {
        const a = (i / 48) * Math.PI * 2, r1 = s.r * 1.78, r2 = r1 + (i % 6 === 0 ? 7 : 3);
        el("line", { x1: Math.cos(a) * r1, y1: Math.sin(a) * r1, x2: Math.cos(a) * r2, y2: Math.sin(a) * r2 }, ticks);
      }
    }
    const core = el("g", { class: "core" }, g);
    el("circle", { class: "body", r: s.r, fill: `url(#${gid})` }, core);
    el("circle", { r: s.r, fill: "none", stroke: shade(color, 0.3), "stroke-opacity": 0.35, "stroke-width": 1 }, core);
    const ring = el("circle", { class: "ring", r: s.r + 7, stroke: color }, g);
    const name = el("text", { class: "name", y: s.r + 21 }, g); name.textContent = m.name;
    const status = el("text", { class: "status", y: s.r + 37 }, g);
    this.nodes.set(this.key(m.name), { ...s, g, halo, ring, status, color });
  }

  // ── state ──────────────────────────────────────────────────────────────────
  setState(name, state, detail = "") {
    this.states.set(this.key(name), { state, detail });
    this.applyState(this.key(name), state, detail);
  }

  applyState(k, state, detail) {
    const n = this.nodes.get(k);
    if (!n) return;
    n.g.classList.remove("idle", "thinking", "acting", "speaking", "waiting");
    n.g.classList.add(state in STATE_WORDS ? state : "idle");
    this.gl?.setState(k, state);
    let words = detail || STATE_WORDS[state] || "";
    if (words.length > 38) words = words.slice(0, 37) + "…";
    n.status.textContent = words;
  }

  /** Audio level for whoever is speaking right now (0..1); makes their halo pulse with the voice. */
  level(name, v) {
    this.gl?.level(this.key(name), v);
    for (const [k, n] of this.nodes) {
      const target = k === this.key(name) ? v : 0;
      const cur = this.levelOf.get(k) || 0;
      const next = cur + (target - cur) * 0.35;
      this.levelOf.set(k, next);
      n.halo.setAttribute("r", n.r * (1.25 + next * 0.9));
      n.halo.setAttribute("opacity", 0.28 + next * 0.45);
    }
  }

  // ── messages ───────────────────────────────────────────────────────────────
  beam(from, to, color) {
    const a = from === "You" ? this.port : this.node(from), b = to === "You" ? this.port : this.node(to);
    if (!a || !b) return;
    const link = a.lead ? b.link : b.lead ? a.link : null;
    if (link) {
      link.classList.add("hot"); link.setAttribute("stroke", color || a.color);
      clearTimeout(link._t); link._t = setTimeout(() => { link.classList.remove("hot"); link.setAttribute("stroke", b === this.port || a === this.port ? "#ffffff26" : "#ffffff18"); }, 1400);
    }
    const c = color || a.color;
    const glow = el("circle", { r: 9, fill: c, opacity: 0.55, filter: "url(#spark)" }, this.beamsG);
    const dot = el("circle", { r: 3.2, fill: "#fff" }, this.beamsG);
    const t0 = performance.now(), dur = 850;
    const step = (now) => {
      const t = Math.min(1, (now - t0) / dur), e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      const x = a.x + (b.x - a.x) * e, y = a.y + (b.y - a.y) * e;
      for (const d of [glow, dot]) { d.setAttribute("cx", x); d.setAttribute("cy", y); }
      if (t < 1) requestAnimationFrame(step);
      else { glow.remove(); dot.remove(); this.ping(b, c); }
    };
    requestAnimationFrame(step);
  }

  ping(n, color) {
    if (n === this.port) return this.onPort?.();        // it reached you: the message box answers
    this.gl?.flash(this.key(n.m.name));
    const r = el("circle", { cx: n.x, cy: n.y, r: n.r, fill: "none", stroke: color, "stroke-width": 2, opacity: 0.8 }, this.beamsG);
    r.innerHTML = `<animate attributeName="r" from="${n.r}" to="${n.r * 1.7}" dur=".7s" fill="freeze"/><animate attributeName="opacity" from=".8" to="0" dur=".7s" fill="freeze"/>`;
    setTimeout(() => r.remove(), 800);
  }

  /** You're talking: grains stream up the line to the lead. */
  hearing(on) { if (this.gl) this.gl.hearing = on; }

  /** Show what someone said, next to them. `live` keeps it open while a reply streams in. */
  bubble(name, text, { to = "", live = false } = {}) {
    const k = this.key(name);
    const n = this.nodes.get(k);
    if (!n || !text) return;
    let b = this.bubbles.get(k);
    if (!b) {
      b = document.createElement("div");
      this.layer.appendChild(b);
      this.bubbles.set(k, b);
    }
    b.className = `bubble${b.classList.contains("show") ? " show" : ""}`;
    const short = text.length > 220 ? text.slice(0, 219) + "…" : text;
    b.innerHTML = "";
    const who = document.createElement("div"); who.className = "who"; who.style.color = n.color;
    who.textContent = to ? `${n.m.name} to ${to}` : n.m.name;
    const body = document.createElement("div"); body.textContent = short;
    b.append(who, body);
    this.placeBubble(k);
    this.clearUnder(b);
    requestAnimationFrame(() => b.classList.add("show"));
    clearTimeout(b._t);
    if (!live) b._t = setTimeout(() => this.hideBubble(k), Math.min(9000, 3200 + short.length * 40));
  }

  /** The newest message wins: hide any bubble it would cover. */
  clearUnder(b) {
    const r = b.getBoundingClientRect(), gap = 8;
    for (const [k, other] of this.bubbles) {
      if (other === b || !other.classList.contains("show")) continue;
      const o = other.getBoundingClientRect();
      if (o.left < r.right + gap && o.right > r.left - gap && o.top < r.bottom + gap && o.bottom > r.top - gap) this.hideBubble(k);
    }
  }

  hideBubble(k, delay = 0) {
    const b = this.bubbles.get(this.key(k));
    if (!b) return;
    clearTimeout(b._t);
    b._t = setTimeout(() => b.classList.remove("show"), delay);
  }

  placeBubble(k) {
    const n = this.nodes.get(k), b = this.bubbles.get(k);
    if (!n || !b) return;
    const box = this.svg.getBoundingClientRect();
    const sx = box.width / this.W, sy = box.height / this.H;
    b.classList.remove("at-right", "at-left");
    b.style.removeProperty("--room");
    b.classList.toggle("narrow", !n.lead && Math.abs(n.x - this.W / 2) <= 20 && n.y < this.H / 3);
    if (n.lead) return this.beside(b, (n.x + n.r + 18) * sx, n.y * sy, true);   // where no teammate sits
    // Off to one side: open outwards, so the middle stays clear.
    const off = n.x - this.W / 2, right = off > 0, edge = (n.x + (right ? 1 : -1) * (n.r + 18)) * sx;
    const room = right ? box.width - edge : edge;
    if (Math.abs(off) > 20 && room > 236) return this.beside(b, edge, n.y * sy, right);
    const x = Math.max(140, Math.min(box.width - 140, n.x * sx)), above = (n.y - n.r - 12) * sy;
    if (above < b.offsetHeight + 12) return this.beside(b, (n.x + n.r + 18) * sx, n.y * sy, true);   // at the top of the map
    b.style.left = `${x}px`; b.style.top = `${above}px`;
  }

  beside(b, x, y, right) {
    b.style.setProperty("--room", `${Math.max(120, (right ? this.svg.clientWidth - x : x) - 20)}px`);   // stay on the map
    b.classList.add(right ? "at-right" : "at-left");
    b.style.left = `${x}px`; b.style.top = `${y}px`;
  }

  loop() {
    const tick = () => { requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }
}

function mulberry(a) {
  return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
