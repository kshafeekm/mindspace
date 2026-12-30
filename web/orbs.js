/* Mindspace — the orbs. Each AI is drawn live as a cloud of fine grains with a web of neurons firing
   inside it, in its own colour.

   Tens of thousands of soft grains per orb are added up as light in a floating-point buffer, so where
   they crowd together the cloud glows. Two blurred copies of that light make the bloom, and a tone
   curve takes it from the AI's colour up to white-hot in the brightest places, which gives the orbs
   their depth. The neuron web is small, so it's built on the CPU each frame and drawn as lines.

   What each AI is doing changes how its orb moves:
     idle      slow kneading, a few synapses firing
     thinking  the cloud folds and twists, the web fires hard, the core heats up
     acting    part of the cloud locks into two counter-rotating rings (a tool is running)
     speaking  ripples run through it with the voice
     waiting   a warm amber glow: it needs your OK
   A message landing makes the orb flash. Everything eases between states, so nothing snaps.

   Behind them: deep-space dust drifting in parallax, a slow network of nodes that link up as they
   pass, and streams of particles running from the lead to whoever is working. The background
   quickens and brightens a little while the team is busy.

   Needs WebGL2. Without it, create() returns null and the map keeps its plain orbs. */
"use strict";

//                 knead morph ring  flow  fire  heat  bright amber spin
const ORB_LOOK = {
  idle:     [0.45, 0.00, 0.00, 0.15, 0.14, 0.32, 0.95, 0.00, 0.25],
  thinking: [0.85, 0.70, 0.00, 0.60, 0.60, 0.65, 1.15, 0.00, 0.90],
  acting:   [0.60, 0.25, 0.90, 0.45, 0.45, 0.45, 1.15, 0.00, 1.10],
  speaking: [0.70, 0.35, 0.00, 0.40, 0.55, 0.55, 1.20, 0.00, 0.55],
  waiting:  [0.40, 0.10, 0.00, 0.20, 0.20, 0.30, 1.05, 1.00, 0.30],
};
const P = { knead: 0, morph: 1, ring: 2, flow: 3, fire: 4, heat: 5, bright: 6, amber: 7, spin: 8 };
const MAX_GRAINS = 80000;
const AMBER = [1.0, 0.62, 0.22];
const PITCH = 0.38;          // the orbs lean back a little, so you see them from slightly above

// ── shaders ──────────────────────────────────────────────────────────────────────────────────
const GRAIN_VS = `#version 300 es
precision highp float;
layout(location=0) in vec4 aSeed;       // four random numbers per grain
uniform vec2 uRes, uCenter;              // device pixels
uniform float uR, uT, uYaw, uPitch, uRingAng, uGain, uPS, uRipple, uFlash;
uniform float uKnead, uMorph, uRing, uFlow, uHeat, uBright, uAmber;
uniform vec3 uDeep, uHot, uAmberC;
out vec3 vCol;
const float TAU = 6.28318530718;

vec3 rot(vec3 p, float yaw, float pitch) {
  float x1 = p.x * cos(yaw) + p.z * sin(yaw);
  float z1 = -p.x * sin(yaw) + p.z * cos(yaw);
  return vec3(x1, p.y * cos(pitch) - z1 * sin(pitch), p.y * sin(pitch) + z1 * cos(pitch));
}
// A smooth, slowly changing flow: a few crossed sine waves, cheap and organic enough at this scale.
vec3 flow(vec3 p, float t) {
  return vec3(sin(p.y * 2.3 + t * 0.9) + sin(p.z * 3.7 - t * 0.7) + 0.5 * sin(p.x * 5.1 + t * 1.3),
              sin(p.z * 2.6 + t * 0.8) + sin(p.x * 3.3 + t * 0.6) + 0.5 * sin(p.y * 4.7 - t * 1.1),
              sin(p.x * 2.4 - t * 0.75) + sin(p.y * 3.1 + t * 0.95) + 0.5 * sin(p.z * 5.3 + t * 1.2)) * 0.2;
}

void main() {
  float u = aSeed.x, v = aSeed.y, w = aSeed.z, s = aSeed.w;
  float th = TAU * u, ph = acos(2.0 * v - 1.0);
  vec3 dir = vec3(sin(ph) * cos(th), cos(ph), sin(ph) * sin(th));
  // three kinds of grain: a hot core (12%), fine dust drifting past the edge (7%), and the body
  float core = step(s, 0.12), dust = step(0.12, s) * step(s, 0.19), body = 1.0 - core - dust;
  // an organic edge: the surface swells and dips, slowly
  float bump = sin(dir.x * 3.1 + uT * 0.21) + sin(dir.y * 2.7 - uT * 0.17) + sin(dir.z * 3.5 + uT * 0.13);
  float edge = 1.0 + (0.05 + 0.06 * uKnead) * bump;
  float r0 = core * 0.64 * pow(w, 1.25)
           + dust * mix(1.02, 1.42, pow(w, 1.8))
           + body * mix(0.3, 1.0, pow(w, 0.5)) * edge;
  vec3 p = dir * r0;

  // knead: the whole cloud drifts through a slow flow
  p += flow(p * 1.6 + vec3(0.0, uT * 0.04, 0.0), uT * (0.3 + uFlow)) * (0.08 + 0.16 * uKnead) * mix(1.0, 0.5, core);
  // think: twist around the vertical axis and fold into ribbed sheets
  float tw = uMorph * (1.7 * p.y + 0.6 * sin(uT * 0.7 + p.x * 2.0));
  p.xz = mat2(cos(tw), -sin(tw), sin(tw), cos(tw)) * p.xz;
  p.y += uMorph * 0.16 * sin(5.0 * atan(p.z, p.x) + uT * 1.4) * length(p.xz);
  // speak: ripples run outwards with the voice
  float rr = length(p);
  p *= 1.0 + uRipple * 0.11 * sin(15.0 * rr - uT * 10.0);
  // a tool is running: part of the body locks into two tilted rings turning opposite ways
  float which = step(fract(s * 7.31), 0.5);
  float a = TAU * u + (which * 2.0 - 1.0) * uRingAng;
  vec3 rp = vec3(cos(a), 0.025 * (v - 0.5), sin(a)) * (1.08 + 0.05 * (w - 0.5));
  float tilt = mix(-0.55, 0.95, which);
  rp.yz = mat2(cos(tilt), -sin(tilt), sin(tilt), cos(tilt)) * rp.yz;
  p = mix(p, rp, body * step(0.45, s) * step(s, 0.9) * uRing);

  vec3 q = rot(p, uYaw, uPitch);
  float persp = 1.0 / (1.0 - q.z * 0.18);
  vec2 sp = uCenter + vec2(q.x, -q.y) * uR * persp;
  gl_Position = vec4(sp.x / uRes.x * 2.0 - 1.0, 1.0 - sp.y / uRes.y * 2.0, 0.0, 1.0);

  // density: bright veins and clouds where a slow field runs high, dim gaps between
  vec3 dp = dir * 2.2 + vec3(uT * 0.06, -uT * 0.05, uT * 0.04);
  float n = (sin(dp.x * 1.9 + sin(dp.y * 2.3)) + sin(dp.y * 2.1 + sin(dp.z * 1.7)) + sin(dp.z * 2.5 + sin(dp.x * 2.9))) / 3.0;
  float veins = 0.18 + 2.6 * pow(clamp(0.5 + 0.5 * n, 0.0, 1.0), 3.0);
  float front = 0.5 + 0.5 * q.z / max(length(q), 1e-3);
  // colour runs from the AI's deep colour at the edge to its hot colour inside, hotter with work
  float inner = clamp(1.0 - r0, 0.0, 1.0);
  vec3 col = mix(uDeep, uHot, clamp(0.08 + inner * (0.55 + 0.6 * uHeat), 0.0, 1.0));
  col = mix(col, uHot, core * 0.85);
  col = mix(col, uAmberC, uAmber * 0.92);
  float b = core * (0.9 + 2.2 * uHeat) * (0.6 + 0.4 * front)
          + dust * 0.35
          + body * veins * (0.35 + 0.65 * front);
  vCol = col * b * uGain * uBright * (1.0 + uFlash);
  gl_PointSize = uPS * mix(0.7 + 1.5 * fract(s * 13.7), 0.8, dust) * persp;
}`;

const DUST_VS = `#version 300 es
precision highp float;
layout(location=0) in vec4 aSeed;
uniform float uT, uAct, uDpr, uAspect;
out vec3 vCol;
void main() {
  float z = 0.12 + 0.88 * aSeed.z;                           // depth: near dust is bigger, brighter, faster
  vec2 drift = vec2(-0.0052, -0.0034) * uT * (0.35 + z) * (1.0 + 1.2 * uAct);
  vec2 sway = 0.012 * vec2(sin(uT * 0.11 + aSeed.w * 31.0), cos(uT * 0.09 + aSeed.w * 23.0));
  vec2 p = fract(aSeed.xy + drift * vec2(1.0, uAspect) + sway);
  gl_Position = vec4(p.x * 2.0 - 1.0, 1.0 - p.y * 2.0, 0.0, 1.0);
  float twinkle = 0.5 + 0.5 * sin(uT * (0.5 + aSeed.w * 2.3) + aSeed.w * 47.0);
  vec3 cool = mix(vec3(0.32, 0.5, 1.0), vec3(0.72, 0.5, 1.0), fract(aSeed.w * 3.7));
  vCol = cool * (0.035 + 0.13 * z * z) * (0.35 + 0.65 * twinkle) * (1.0 + 0.7 * uAct);
  gl_PointSize = (0.9 + 2.4 * z * z) * uDpr;
}`;

const GRAIN_FS = `#version 300 es
precision highp float;
in vec3 vCol; out vec4 o;
void main() {
  vec2 d = gl_PointCoord * 2.0 - 1.0;
  float f = max(0.0, 1.0 - dot(d, d));
  o = vec4(vCol * f * f, 0.0);
}`;

const WEB_VS = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;          // device pixels x, y, and brightness
uniform vec2 uRes; uniform float uPS; uniform vec3 uCol;
out vec3 vCol;
void main() {
  gl_Position = vec4(aPos.x / uRes.x * 2.0 - 1.0, 1.0 - aPos.y / uRes.y * 2.0, 0.0, 1.0);
  gl_PointSize = uPS; vCol = uCol * aPos.z;
}`;

const WEB_FS = `#version 300 es
precision highp float;
uniform int uPoint; in vec3 vCol; out vec4 o;
void main() {
  float f = 1.0;
  if (uPoint == 1) { vec2 d = gl_PointCoord * 2.0 - 1.0; f = max(0.0, 1.0 - dot(d, d)); f *= f; }
  o = vec4(vCol * f, 0.0);
}`;

const QUAD_VS = `#version 300 es
const vec2 C[3] = vec2[3](vec2(-1.0, -1.0), vec2(3.0, -1.0), vec2(-1.0, 3.0));
out vec2 vUv;
void main() { vec2 p = C[gl_VertexID]; vUv = p * 0.5 + 0.5; gl_Position = vec4(p, 0.0, 1.0); }`;

const COPY_FS = `#version 300 es
precision highp float;
uniform sampler2D uTex; in vec2 vUv; out vec4 o;
void main() { o = texture(uTex, vUv); }`;

const BLUR_FS = `#version 300 es
precision highp float;
uniform sampler2D uTex; uniform vec2 uDir; in vec2 vUv; out vec4 o;
void main() {                     // 9-tap Gaussian in 5 linear samples
  vec4 c = texture(uTex, vUv) * 0.2270270270;
  c += (texture(uTex, vUv + uDir * 1.3846153846) + texture(uTex, vUv - uDir * 1.3846153846)) * 0.3162162162;
  c += (texture(uTex, vUv + uDir * 3.2307692308) + texture(uTex, vUv - uDir * 3.2307692308)) * 0.0702702703;
  o = c;
}`;

const FINAL_FS = `#version 300 es
precision highp float;
uniform sampler2D uA, uB1, uB2; uniform float uExp; in vec2 vUv; out vec4 o;
void main() {
  vec3 c = texture(uA, vUv).rgb + texture(uB1, vUv).rgb * 0.75 + texture(uB2, vUv).rgb * 0.55;
  vec3 m = 1.0 - exp(-c * uExp);        // bright light runs to white, so cores go white-hot
  m = pow(m, vec3(0.92));
  o = vec4(m, clamp(max(m.r, max(m.g, m.b)), 0.0, 1.0));   // premultiplied, over the page
}`;

// ── helpers ──────────────────────────────────────────────────────────────────────────────────
function program(gl, vs, fs) {
  const make = (type, src) => {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src); gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
    return sh;
  };
  const p = gl.createProgram();
  gl.attachShader(p, make(gl.VERTEX_SHADER, vs)); gl.attachShader(p, make(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  const locs = {};
  return { p, u: (name) => (name in locs ? locs[name] : (locs[name] = gl.getUniformLocation(p, name))) };
}

function rgbOfHex(hex) {
  const n = parseInt((hex || "#7aa2ff").slice(1), 16);
  return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}
function toHsl([r, g, b]) {
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
  if (!d) return [0, 0, l];
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}
function fromHsl(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return [r + m, g + m, b + m];
}
/** A rich body colour and a hot core colour from an AI's colour (pale colours get their hue deepened). */
function orbColours(hex) {
  const [h, s] = toHsl(rgbOfHex(hex));
  return { deep: fromHsl(h, Math.min(0.85, Math.max(s, 0.62)), 0.5), hot: fromHsl(h, Math.max(s, 0.5) * 0.7, 0.8) };
}
function rng(seed) {
  let a = seed | 0;
  return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}
function hashStr(s) { let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return h >>> 0; }
function hash1(x) { const s = Math.sin(x * 127.1 + 311.7) * 43758.5453; return s - Math.floor(s); }

/** A neuron web inside a unit sphere: points, and links to each one's nearest neighbours. */
function buildWeb(seed, count) {
  const r = rng(seed), pts = [];
  while (pts.length < count) {
    const p = [r() * 2 - 1, r() * 2 - 1, r() * 2 - 1], d = Math.hypot(...p);
    if (d < 0.9 && d > 0.1) pts.push(p);
  }
  const edges = [], seen = new Set();
  pts.forEach((p, i) => {
    const near = pts.map((q, j) => [Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]), j])
      .filter(([, j]) => j !== i).sort((a, b) => a[0] - b[0]).slice(0, 3);
    for (const [d, j] of near) {
      const k = i < j ? `${i}-${j}` : `${j}-${i}`;
      if (d < 0.7 && !seen.has(k)) { seen.add(k); edges.push({ a: i, b: j, speed: 0.5 + r() * 0.9, phase: r() }); }
    }
  });
  return { pts, edges };
}

// ── the field ────────────────────────────────────────────────────────────────────────────────
class OrbField {
  static create(canvas) {
    const gl = canvas.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false });
    if (!gl) return null;
    try { return new OrbField(canvas, gl); } catch (e) { console.warn("Orbs: falling back to plain orbs:", e); return null; }
  }

  constructor(canvas, gl) {
    this.canvas = canvas; this.gl = gl;
    this.orbs = new Map(); this.dpr = 1; this.w = 0; this.h = 0;
    this.hdr = !!gl.getExtension("EXT_color_buffer_float");
    this.slow = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0.35 : 1;
    this.grain = program(gl, GRAIN_VS, GRAIN_FS);
    this.web = program(gl, WEB_VS, WEB_FS);
    this.copy = program(gl, QUAD_VS, COPY_FS);
    this.blur = program(gl, QUAD_VS, BLUR_FS);
    this.final = program(gl, QUAD_VS, FINAL_FS);
    this.dust = program(gl, DUST_VS, GRAIN_FS);
    this.act = 0; this.nodes = [];

    const seeds = new Float32Array(MAX_GRAINS * 4), r = rng(20261216);
    for (let i = 0; i < seeds.length; i++) seeds[i] = r();
    this.grainVao = gl.createVertexArray(); gl.bindVertexArray(this.grainVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, seeds, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);

    this.webData = new Float32Array(24000 * 3);
    this.webVao = gl.createVertexArray(); gl.bindVertexArray(this.webVao);
    this.webBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.webBuf);
    gl.bufferData(gl.ARRAY_BUFFER, this.webData.byteLength, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    this.quadVao = gl.createVertexArray();
    gl.bindVertexArray(null);

    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.lost = true; this.onLost?.(); });
    this.t = 0; this.last = performance.now(); this.odd = false;
    this.frame = this.frame.bind(this);
    requestAnimationFrame(this.frame);
  }

  /** Where the orbs are: [{key, x, y, r, color, lead}] in CSS pixels of the canvas, and the port your line runs to. */
  setOrbs(list, port) {
    this.port = port;
    const keep = new Set();
    for (const s of list) {
      keep.add(s.key);
      let o = this.orbs.get(s.key);
      if (!o) {
        const seed = hashStr(s.key);
        o = { state: "idle", look: Float32Array.from(ORB_LOOK.idle), level: 0, target: 0, flash: 0,
              yaw: rng(seed)() * 6.28, ringAng: 0, tOff: (seed % 1000) / 37,
              web: buildWeb(seed, s.lead ? 84 : 58) };
        this.orbs.set(s.key, o);
      }
      Object.assign(o, { x: s.x, y: s.y, r: s.r, lead: !!s.lead }, orbColours(s.color));
    }
    for (const k of [...this.orbs.keys()]) if (!keep.has(k)) this.orbs.delete(k);
    this.resize();
  }

  setState(key, state) { const o = this.orbs.get(key); if (o) o.state = state in ORB_LOOK ? state : "idle"; }
  /** The voice level (0..1) of whoever is speaking; everyone else's ripples die away. */
  level(key, v) { for (const [k, o] of this.orbs) o.target = k === key ? v : 0; }
  flash(key) { const o = this.orbs.get(key); if (o) o.flash = 1; }

  resize() {
    const gl = this.gl, box = this.canvas.getBoundingClientRect();
    // Sharp on Retina, but at most ~2.2 million pixels: the glow hides the difference, the GPU doesn't.
    this.dpr = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(2.2e6 / Math.max(1, box.width * box.height)));
    const w = Math.max(2, Math.round(box.width * this.dpr)), h = Math.max(2, Math.round(box.height * this.dpr));
    if (w === this.w && h === this.h) return;
    this.w = w; this.h = h; this.canvas.width = w; this.canvas.height = h;
    const cw = w / this.dpr, ch = h / this.dpr, r = rng(911);
    this.nodes = Array.from({ length: Math.max(28, Math.min(90, Math.round(cw * ch / 13000))) }, () =>
      ({ x: r() * cw, y: r() * ch, vx: (r() - 0.5) * 9, vy: (r() - 0.5) * 9, ph: r() * 6.28 }));
    for (const t of this.targets || []) { gl.deleteTexture(t.tex); gl.deleteFramebuffer(t.fb); }
    const make = (tw, th) => {
      const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, this.hdr ? gl.RGBA16F : gl.RGBA8, tw, th, 0, gl.RGBA, this.hdr ? gl.HALF_FLOAT : gl.UNSIGNED_BYTE, null);
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      const fb = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      return { tex, fb, w: tw, h: th };
    };
    const hw = Math.max(1, w >> 1), hh = Math.max(1, h >> 1), qw = Math.max(1, w >> 2), qh = Math.max(1, h >> 2);
    this.targets = [this.accum, this.h1, this.h2, this.q1, this.q2] = [make(w, h), make(hw, hh), make(hw, hh), make(qw, qh), make(qw, qh)];
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  frame(now) {
    if (this.lost) return;
    requestAnimationFrame(this.frame);
    const dt = Math.min(0.1, (now - this.last) / 1000); this.last = now;
    // Calm and nothing to show: half the frame rate is plenty, and kinder to a laptop battery.
    const busy = this.hearing || [...this.orbs.values()].some((o) => o.state !== "idle" || o.level > 0.01 || o.target > 0.01 || o.flash > 0.01);
    this.odd = !this.odd;
    if (!busy && this.odd) return;
    const step = busy ? dt : dt * 2;
    this.t += step * this.slow;
    for (const o of this.orbs.values()) this.ease(o, step);
    const working = [...this.orbs.values()].filter((o) => o.state !== "idle").length;
    this.act += (Math.min(1, working / 2) - this.act) * (1 - Math.exp(-step / 1.2));
    this.moveNodes(step);
    this.render();
  }

  ease(o, dt) {
    const target = ORB_LOOK[o.state] || ORB_LOOK.idle, k = 1 - Math.exp(-dt / 0.4);
    for (let i = 0; i < o.look.length; i++) o.look[i] += (target[i] - o.look[i]) * k;
    o.level += (o.target - o.level) * (1 - Math.exp(-dt / 0.06));
    o.flash *= Math.exp(-dt / 0.45);
    o.yaw += dt * this.slow * (0.12 + o.look[P.spin] * 0.32);
    o.ringAng += dt * this.slow * (0.7 + o.look[P.spin] * 0.9);
  }

  render() {
    if (!this.targets || !this.orbs.size) return;   // not placed yet
    const gl = this.gl, d = this.dpr;
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.accum.fb);
    gl.viewport(0, 0, this.w, this.h);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
    this.drawBackground();

    for (const o of this.orbs.values()) {
      const L = o.look, t = this.t + o.tOff, rPx = o.r * d;
      const amber = L[P.amber] * (0.82 + 0.18 * Math.sin(t * 3.4));
      // grains: about one per 2.6 CSS px² of orb, so every orb has the same fine texture
      const count = Math.min(MAX_GRAINS, Math.max(4000, Math.round(o.r * o.r * 11)));
      gl.useProgram(this.grain.p); gl.bindVertexArray(this.grainVao);
      const u = this.grain.u;
      gl.uniform2f(u("uRes"), this.w, this.h); gl.uniform2f(u("uCenter"), o.x * d, o.y * d);
      gl.uniform1f(u("uR"), rPx); gl.uniform1f(u("uT"), t);
      gl.uniform1f(u("uYaw"), o.yaw); gl.uniform1f(u("uPitch"), PITCH); gl.uniform1f(u("uRingAng"), o.ringAng);
      gl.uniform1f(u("uGain"), 0.26);   // grain cover per pixel is the same at any screen density
      gl.uniform1f(u("uPS"), 1.05 * d);
      gl.uniform1f(u("uRipple"), Math.min(1, o.level * 1.6) * (o.state === "speaking" ? 1 : 0.6));
      gl.uniform1f(u("uFlash"), o.flash * 0.9 + L[P.amber] * 0.3 * (0.5 + 0.5 * Math.sin(t * 3.4)));   // waiting: a slow, warm pulse
      for (const [name, i] of [["uKnead", P.knead], ["uMorph", P.morph], ["uRing", P.ring], ["uFlow", P.flow], ["uHeat", P.heat], ["uBright", P.bright]])
        gl.uniform1f(u(name), L[i]);
      gl.uniform1f(u("uAmber"), amber);
      gl.uniform3fv(u("uDeep"), o.deep); gl.uniform3fv(u("uHot"), o.hot); gl.uniform3fv(u("uAmberC"), AMBER);
      gl.drawArrays(gl.POINTS, 0, count);
      this.drawWeb(o, t, amber);
    }

    // bloom: half and quarter size, each blurred both ways
    gl.disable(gl.BLEND);
    gl.bindVertexArray(this.quadVao);
    this.pass(this.copy, this.accum, this.h1);
    this.pass(this.blur, this.h1, this.h2, [1.4 / this.h1.w, 0]); this.pass(this.blur, this.h2, this.h1, [0, 1.4 / this.h1.h]);
    this.pass(this.copy, this.h1, this.q1);
    this.pass(this.blur, this.q1, this.q2, [2.2 / this.q1.w, 0]); this.pass(this.blur, this.q2, this.q1, [0, 2.2 / this.q1.h]);

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, this.w, this.h);
    gl.useProgram(this.final.p);
    [[this.accum, "uA"], [this.h1, "uB1"], [this.q1, "uB2"]].forEach(([tgt, name], i) => {
      gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, tgt.tex); gl.uniform1i(this.final.u(name), i);
    });
    gl.uniform1f(this.final.u("uExp"), 1.25);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.activeTexture(gl.TEXTURE0);
  }

  pass(prog, from, to, dir) {
    const gl = this.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, to.fb); gl.viewport(0, 0, to.w, to.h);
    gl.useProgram(prog.p);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, from.tex); gl.uniform1i(prog.u("uTex"), 0);
    if (dir) gl.uniform2f(prog.u("uDir"), dir[0], dir[1]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  moveNodes(dt) {
    const cw = this.w / this.dpr, ch = this.h / this.dpr, k = dt * this.slow * (1 + this.act);
    for (const n of this.nodes) {
      n.x += n.vx * k; n.y += n.vy * k;
      if (n.x < -20) n.x += cw + 40; else if (n.x > cw + 20) n.x -= cw + 40;
      if (n.y < -20) n.y += ch + 40; else if (n.y > ch + 20) n.y -= ch + 40;
    }
  }

  /** Dust, the drifting network, and the streams to whoever is working. */
  drawBackground() {
    const gl = this.gl, d = this.dpr, t = this.t;
    gl.useProgram(this.dust.p); gl.bindVertexArray(this.grainVao);
    gl.uniform1f(this.dust.u("uT"), t); gl.uniform1f(this.dust.u("uAct"), this.act);
    gl.uniform1f(this.dust.u("uDpr"), d); gl.uniform1f(this.dust.u("uAspect"), this.w / this.h);
    gl.drawArrays(gl.POINTS, 0, Math.min(MAX_GRAINS, Math.round(this.w * this.h / d / d / 380)));

    // the network: nodes link up when they drift within reach of each other
    const buf = this.webData, reach = 150;
    let n = 0;
    for (let i = 0; i < this.nodes.length; i++) for (let j = i + 1; j < this.nodes.length; j++) {
      const a = this.nodes[i], b = this.nodes[j], dist = Math.hypot(a.x - b.x, a.y - b.y);
      if (dist > reach || n + 6 > buf.length) continue;
      const v = (1 - dist / reach) ** 2 * 0.5;
      buf[n++] = a.x * d; buf[n++] = a.y * d; buf[n++] = v; buf[n++] = b.x * d; buf[n++] = b.y * d; buf[n++] = v;
    }
    const lines = n / 3;
    for (const a of this.nodes) { buf[n++] = a.x * d; buf[n++] = a.y * d; buf[n++] = 0.5 + 0.5 * Math.sin(t * 0.8 + a.ph); }
    const glow = 0.16 * (1 + 0.8 * this.act);
    this.strokes(n, lines, [0.42 * glow, 0.62 * glow, 1.0 * glow], 2.6 * d);

    // streams: particles flowing from the lead to each teammate at work, down to the message box
    // while it speaks, and up from there while you do
    const lead = [...this.orbs.values()].find((o) => o.lead), port = this.port;
    if (!lead) return;
    const flows = [...this.orbs.values()].filter((o) => !o.lead && o.state !== "idle").map((o) => [lead, o, o.hot]);
    if (port && port.y > port.from) {
      const foot = { x: lead.x, y: port.from, r: 0 };
      if (this.hearing) flows.push([port, foot, [0.85, 0.9, 1]]);
      else if (lead.state === "speaking") flows.push([foot, port, lead.hot]);
    }
    for (const [a, b, col] of flows) {
      n = 0;
      const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, nx = -dy / len, ny = dx / len;
      const start = a.r * 1.05 / len, end = 1 - b.r * 1.05 / len;
      for (let i = 0; i < 22; i++) {
        const f = (t * 0.32 + i / 22) % 1, along = start + (end - start) * f;
        const wob = Math.sin(f * 12 + i * 1.7 + t * 2) * 3.2;
        buf[n++] = (a.x + dx * along + nx * wob) * d; buf[n++] = (a.y + dy * along + ny * wob) * d;
        buf[n++] = Math.sin(Math.PI * f) * 1.3;
      }
      this.strokes(n, 0, col.map((c) => c * 0.6 + 0.4), 3.4 * d);
    }
  }

  /** Draw the first `lineVerts` vertices of webData as lines and the rest (up to n) as glowing points. */
  strokes(nFloats, lineVerts, rgb, pointSize) {
    const gl = this.gl;
    gl.useProgram(this.web.p); gl.bindVertexArray(this.webVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.webBuf); gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.webData, 0, nFloats);
    gl.uniform2f(this.web.u("uRes"), this.w, this.h);
    gl.uniform3f(this.web.u("uCol"), rgb[0], rgb[1], rgb[2]);
    if (lineVerts) { gl.uniform1i(this.web.u("uPoint"), 0); gl.drawArrays(gl.LINES, 0, lineVerts); }
    const points = nFloats / 3 - lineVerts;
    if (points > 0) { gl.uniform1i(this.web.u("uPoint"), 1); gl.uniform1f(this.web.u("uPS"), pointSize); gl.drawArrays(gl.POINTS, lineVerts, points); }
  }

  /** The neuron web: faint links, with pulses running along the ones that fire. */
  drawWeb(o, t, amber) {
    const gl = this.gl, d = this.dpr, L = o.look, { pts, edges } = o.web;
    const cy = Math.cos(o.yaw), sy = Math.sin(o.yaw), cp = Math.cos(PITCH), sp = Math.sin(PITCH);
    const proj = pts.map(([x, y, z]) => {
      const x1 = x * cy + z * sy, z1 = -x * sy + z * cy, y2 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
      const persp = 1 / (1 - z2 * 0.18);
      return [(o.x + x1 * o.r * 0.95 * persp) * d, (o.y - y2 * o.r * 0.95 * persp) * d, 0.5 + 0.5 * z2];
    });
    const fire = L[P.fire], speedUp = 0.6 + L[P.flow] * 1.4, buf = this.webData, SEG = 6;
    let n = 0;
    const glow = new Float32Array(pts.length);
    edges.forEach((e, i) => {
      const c = t * e.speed * speedUp + e.phase, cycle = Math.floor(c), pos = c - cycle;
      const on = hash1(i * 7.13 + cycle * 13.37) < fire;
      if (on) { if (pos > 0.9) glow[e.b] = 1; if (pos < 0.1) glow[e.a] = Math.max(glow[e.a], 0.7); }
      const A = proj[e.a], B = proj[e.b];
      for (let k = 0; k < SEG && n + 6 <= buf.length; k++) {
        for (const f of [k / SEG, (k + 1) / SEG]) {
          const pulse = on ? Math.exp(-(((f - pos) / 0.12) ** 2)) * 4.0 : 0;
          buf[n++] = A[0] + (B[0] - A[0]) * f; buf[n++] = A[1] + (B[1] - A[1]) * f;
          buf[n++] = (0.13 + pulse) * (A[2] + (B[2] - A[2]) * f);
        }
      }
    });
    const lines = n / 3;
    proj.forEach(([x, y, z], i) => { if (n + 3 <= buf.length) { buf[n++] = x; buf[n++] = y; buf[n++] = (0.38 + glow[i] * 3.2) * z; } });
    const points = n / 3 - lines;
    const col = [0, 1, 2].map((i) => (o.hot[i] * 0.6 + 0.4) * (1 - amber * 0.8) + AMBER[i] * amber * 0.8);
    gl.useProgram(this.web.p); gl.bindVertexArray(this.webVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.webBuf); gl.bufferSubData(gl.ARRAY_BUFFER, 0, buf, 0, n);
    gl.uniform2f(this.web.u("uRes"), this.w, this.h);
    const bright = L[P.bright] * (1 + o.flash);
    gl.uniform3f(this.web.u("uCol"), col[0] * bright, col[1] * bright, col[2] * bright);
    gl.uniform1i(this.web.u("uPoint"), 0); gl.drawArrays(gl.LINES, 0, lines);
    gl.uniform1i(this.web.u("uPoint"), 1); gl.uniform1f(this.web.u("uPS"), 3.2 * d);
    gl.drawArrays(gl.POINTS, lines, points);
  }
}
