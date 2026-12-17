/* Mindspace — voice: talk to the team, hear each AI in its own voice, talk over it to interrupt.
   (Ported from Emlin Labs' voice mode.)

   1. The microphone runs all the time. Every 20 ms the page measures how loud it is against the
      room's background noise (voice activity detection). A few loud frames mean you started
      talking; 0.8 s of quiet means you finished.
   2. What you said is resampled to 16 kHz and transcribed on the server (Ollama, by default).
   3. The text goes to the lead AI. As its reply streams in, each finished sentence is spoken in
      the lead's voice and plays while it's still being made, through a light "AI" finish.
   4. Start talking while it speaks and everything stops at once: the audio, the voice server's
      current line, and the lead's reply. That's the barge-in.
   No microphone? Voice mode still speaks the replies to what you type ("nomic"), and picks up a
   microphone (AirPods, an iPhone, USB) the moment one is connected. */
"use strict";

const VAD = {
  start: [6, 8], barge: [10, 14], endFrames: 40, prerollFrames: 25, minVoiced: 10, maxFrames: 1500,
  onDb: 12, offDb: 8, bargeDb: 18, minDb: -50, bargeMinDb: -40,
};

const TAP_WORKLET = `
class MindTap extends AudioWorkletProcessor {
  constructor() { super(); this.size = Math.round(sampleRate * 0.02); this.buf = new Float32Array(this.size); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) for (let i = 0; i < ch.length; i++) {
      this.buf[this.n++] = ch[i];
      if (this.n === this.size) { this.port.postMessage(this.buf); this.buf = new Float32Array(this.size); this.n = 0; }
    }
    return true;
  }
}
registerProcessor("mind-tap", MindTap);`;

const vsleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Markdown and symbols read badly aloud: keep the words. "" when nothing is speakable. */
function speakable(t) {
  t = t.replace(/`([^`]*)`/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "a link")
    .replace(/^\s{0,3}#{1,6}\s*/gm, "")
    .replace(/^\s*(?:[-*+•]|\d+[.)])\s+/gm, "")
    .replace(/(\*{1,3}|_{2,3}|~~)([^*_~\n]+)\1/g, "$2")
    .replace(/[*#>|]/g, " ")
    .replace(/\p{Extended_Pictographic}/gu, "")
    .replace(/\s+/g, " ").replace(/\s+([.,!?;:])/g, "$1").trim();
  return /[\p{L}\p{N}]/u.test(t) ? t : "";
}

async function wav16kBase64(frames, rate) {
  const len = frames.reduce((a, f) => a + f.length, 0);
  const pcm = new Float32Array(len);
  let o = 0; for (const f of frames) { pcm.set(f, o); o += f.length; }
  const off = new OfflineAudioContext(1, Math.ceil(len * 16000 / rate), 16000);
  const buf = off.createBuffer(1, len, rate); buf.copyToChannel(pcm, 0);
  const src = off.createBufferSource(); src.buffer = buf; src.connect(off.destination); src.start();
  const out = (await off.startRendering()).getChannelData(0);
  const bytes = new Uint8Array(44 + out.length * 2), v = new DataView(bytes.buffer);
  const str = (at, s) => [...s].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + out.length * 2, true); str(8, "WAVEfmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, out.length * 2, true);
  for (let i = 0; i < out.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, out[i])) * 32767, true);
  let bin = ""; for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function roomImpulse(ctx, rt60 = 0.55) {
  const rate = ctx.sampleRate, pre = Math.round(rate * 0.02), n = pre + Math.round(rate * rt60 * 1.2);
  const ir = ctx.createBuffer(2, n, rate);
  const lpA = 1 - Math.exp(-2 * Math.PI * 5500 / rate), hpA = 1 - Math.exp(-2 * Math.PI * 250 / rate);
  for (let ch = 0; ch < 2; ch++) {
    const d = ir.getChannelData(ch);
    let lp = 0, low = 0, energy = 0;
    for (let i = pre; i < n; i++) {
      lp += lpA * ((Math.random() * 2 - 1) - lp);
      low += hpA * (lp - low);
      d[i] = (lp - low) * Math.pow(10, -3 * ((i - pre) / rate) / rt60);
    }
    [[7, 0.5], [13, 0.35], [19, 0.28], [29, 0.2]].forEach(([ms, g]) => { d[Math.round(rate * ms / 1000)] += g * (Math.random() > 0.5 ? 1 : -1); });
    for (let i = 0; i < n; i++) energy += d[i] * d[i];
    const k = 1 / Math.sqrt(energy); for (let i = 0; i < n; i++) d[i] *= k;
  }
  return ir;
}

class VoiceMode {
  /** hooks: status(state, detail), level(0..1, agent), utterance(text), bargeIn(), toast(msg, kind) */
  constructor(hooks) {
    this.hooks = hooks;
    this.on = false; this.state = "off";
    this.floor = -60; this.inSpeech = false; this.recent = []; this.silenceRun = 0; this.voiced = 0;
    this.preroll = []; this.utter = []; this.carry = "";
    this.queue = []; this.replyOpen = false; this.replyAgent = ""; this.pending = ""; this.inFence = false; this.codeNoted = false;
    this.playing = new Set(); this.nextTime = 0; this.epoch = 0; this.ttsAbort = null; this.pumping = false;
    this.micLevel = 0; this.current = ""; this.speakingAgent = "";
  }

  setState(state, detail) { this.state = state; this.hooks.status?.(state, detail); }

  async start() {
    this.ctx = new AudioContext({ latencyHint: "interactive" });   // inside the click, so it may play sound
    this.on = true;
    this.setState("starting", "Checking the voices…");
    try {
      let st = await (await fetch("/api/voice/status")).json();
      if (st.gust_installed && st.gust !== "ready") {
        const t0 = Date.now();
        st = await postJSON("/api/voice/start", {});
        while (this.on && st.gust !== "ready" && st.gust !== "error") {
          this.setState("starting", `Starting the voice server… ${Math.round((Date.now() - t0) / 1000)} s (up to a minute)`);
          await vsleep(1000);
          st = await (await fetch("/api/voice/status")).json();
        }
        if (st.gust === "error") this.hooks.toast?.(`Gust didn't start (${st.gust_error}). Using the Mac's own voices.`, "error");
      }
      if (!this.on) return;
      this.buildOutput();
      const url = URL.createObjectURL(new Blob([TAP_WORKLET], { type: "text/javascript" }));
      await this.ctx.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      await this.ctx.resume();
      this.meter();
      navigator.mediaDevices?.addEventListener("devicechange", this.onDevices);
      this.setState("starting", "Waiting for the microphone…");
      this.opening = true;
      try { await this.openMic(); }
      catch (e) { if (e.name !== "NotFoundError" && e.name !== "TypeError") throw e; }
      finally { this.opening = false; }
      if (this.on) this.setState(this.stream ? "listening" : "nomic");
    } catch (e) {
      const msg = e.name === "NotAllowedError" ? "Microphone access is blocked. Allow it for 127.0.0.1 in the browser's site settings." : e.message;
      this.release();
      this.setState("error", msg);
    }
  }

  async openMic() {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    if (!this.on || this.stream) { stream.getTracks().forEach((t) => t.stop()); return; }
    this.stream = stream;
    this.floor = -60; this.recent = []; this.preroll = [];
    this.mic = this.ctx.createMediaStreamSource(stream);
    this.tap = new AudioWorkletNode(this.ctx, "mind-tap", { numberOfInputs: 1, numberOfOutputs: 1 });
    this.tap.port.onmessage = (e) => this.onFrame(e.data);
    this.tapMute = this.ctx.createGain(); this.tapMute.gain.value = 0;
    this.mic.connect(this.tap).connect(this.tapMute).connect(this.ctx.destination);
    stream.getAudioTracks()[0].onended = () => this.dropMic();
  }

  dropMic() {
    if (!this.stream) return;
    this.stream.getTracks().forEach((t) => { t.onended = null; t.stop(); });
    this.tap.port.onmessage = null;
    [this.mic, this.tap, this.tapMute].forEach((n) => n.disconnect());
    this.stream = this.mic = this.tap = this.tapMute = null;
    this.inSpeech = false; this.utter = []; this.recent = []; this.preroll = []; this.micLevel = 0;
    if (this.on && ["listening", "hearing"].includes(this.state)) this.setState("nomic");
  }

  onDevices = async () => {
    if (!this.on || this.stream || this.opening) return;
    this.opening = true;
    try {
      await this.openMic();
      if (this.stream) {
        this.hooks.toast?.("Microphone connected: the team is listening.");
        if (this.state === "nomic") this.setState("listening");
      }
    } catch (e) {
      if (e.name === "NotAllowedError" && this.on) this.setState("nomic", "Microphone access is blocked for 127.0.0.1.");
    } finally { this.opening = false; }
  };

  release() {
    this.on = false;
    this.interrupt();
    navigator.mediaDevices?.removeEventListener("devicechange", this.onDevices);
    this.stream?.getTracks().forEach((t) => { t.onended = null; t.stop(); });
    this.ctx?.close().catch(() => {});
    this.stream = this.ctx = this.mic = this.tap = this.tapMute = null;
  }

  stop() { this.release(); this.setState("off"); }

  // ── listening ──────────────────────────────────────────────────────────────
  onFrame(f) {
    if (!this.on) return;
    let sum = 0; for (let i = 0; i < f.length; i++) sum += f[i] * f[i];
    const db = 10 * Math.log10(sum / f.length + 1e-12);
    const talking = this.isSpeaking();
    if (!this.inSpeech && !talking) {
      this.floor = db < this.floor ? 0.8 * this.floor + 0.2 * db : 0.995 * this.floor + 0.005 * db;
      this.floor = Math.min(-30, Math.max(-80, this.floor));
    }
    this.micLevel = Math.max(0, Math.min(1, (db - this.floor) / 30));
    if (!this.inSpeech) {
      this.preroll.push(f); if (this.preroll.length > VAD.prerollFrames) this.preroll.shift();
      const loud = db > Math.max(this.floor + (talking ? VAD.bargeDb : VAD.onDb), talking ? VAD.bargeMinDb : VAD.minDb);
      this.recent.push(loud); if (this.recent.length > VAD.barge[1]) this.recent.shift();
      const [need, win] = talking ? VAD.barge : VAD.start;
      const hits = this.recent.slice(-win).filter(Boolean).length;
      if (hits >= need) {
        this.stateBefore = this.state;
        this.inSpeech = true; this.utter = this.preroll; this.preroll = [];
        this.voiced = hits; this.recent = []; this.silenceRun = 0;
        // Cut in at once only over audio that's playing. While the lead is still thinking, wait for the
        // words: background sound (a TV, people nearby) shouldn't cancel its reply, and if it really is
        // you, what you said cuts in when it arrives.
        if (talking) { this.interrupt(); this.hooks.bargeIn?.(); }
        this.setState("hearing");
      }
      return;
    }
    this.utter.push(f);
    if (db > Math.max(this.floor + VAD.offDb, VAD.minDb)) { this.voiced++; this.silenceRun = 0; } else this.silenceRun++;
    if (this.silenceRun >= VAD.endFrames || this.utter.length >= VAD.maxFrames) this.endUtterance();
  }

  async endUtterance() {
    const frames = this.utter, voiced = this.voiced, rate = this.ctx.sampleRate;
    this.inSpeech = false; this.utter = []; this.recent = []; this.silenceRun = 0;
    if (voiced < VAD.minVoiced) { this.resume(); return; }
    this.setState("transcribing");
    try {
      const r = await postJSON("/api/voice/transcribe", { audio: await wav16kBase64(frames, rate) });
      if (!this.on) return;
      if (r.ignored) {   // background speech, not you
        if (!this.inSpeech) this.resume(`Ignored background sound (${r.ignored}): "${(r.heard || "").slice(0, 40)}"`);
        return;
      }
      const text = `${this.carry} ${r.text}`.trim();
      if (this.inSpeech) { this.carry = text; return; }
      this.carry = "";
      if (!/[\p{L}\p{N}]/u.test(text)) { this.resume(); return; }
      this.setState("thinking");
      this.hooks.utterance(text);
    } catch (e) {
      if (!this.on) return;
      this.hooks.toast?.(e.message, "error");
      this.setState("listening");
    }
  }

  /** Not you after all (a blip, or background speech): go back to what we were doing. */
  resume(detail) {
    this.setState(["thinking", "speaking"].includes(this.stateBefore) ? this.stateBefore : "listening", detail);
  }

  // ── speaking ───────────────────────────────────────────────────────────────
  isSpeaking() { return this.playing.size > 0 || this.queue.length > 0 || this.pumping; }

  beginReply(agent) { this.replyOpen = true; this.replyAgent = agent; this.pending = ""; this.inFence = false; this.codeNoted = false; this.saidAny = false; }
  feed(delta) { if (this.replyOpen && delta) { this.pending += delta; this.cut(false); } }
  endReply() { if (!this.replyOpen) return; this.cut(true); this.replyOpen = false; this.maybeDone(); }

  /** A whole line from someone (e.g. a teammate's report, with "hear the team" on). */
  sayLine(text, agent) { this.say(text, agent); }

  cut(final) {
    for (;;) {
      if (this.inFence) {
        const i = this.pending.indexOf("```");
        if (i < 0) { this.pending = this.pending.slice(-2); return; }
        this.pending = this.pending.slice(i + 3); this.inFence = false; continue;
      }
      const fence = this.pending.indexOf("```");
      const text = fence < 0 ? this.pending : this.pending.slice(0, fence);
      let end = 0, m;
      const re = /[.!?…]+["'”’)\]]*(?=\s+[^\s\p{Ll}])|\n+/gu;
      while ((m = re.exec(text))) end = m.index + m[0].length;
      if (fence >= 0 || final) end = text.length;
      else if (!end && !this.saidAny) { const comma = text.lastIndexOf(", "); if (comma >= 40) end = comma + 1; }
      if (!end && text.length > 240) end = Math.max(text.lastIndexOf(", "), text.lastIndexOf(" ")) + 1;
      if (end > 0) { this.saidAny = true; this.say(text.slice(0, end), this.replyAgent); }
      if (fence < 0) { this.pending = text.slice(end); return; }
      if (!this.codeNoted) { this.say("I've put the code on screen.", this.replyAgent); this.codeNoted = true; }
      this.pending = this.pending.slice(fence + 3); this.inFence = true;
    }
  }

  say(raw, agent) {
    const text = speakable(raw);
    if (text && this.on) { this.queue.push({ text, agent }); this.pump(); }
  }

  async pump() {
    if (this.pumping) return;
    this.pumping = true;
    const epoch = this.epoch;
    try {
      while (this.queue.length && epoch === this.epoch && this.on) {
        const item = this.queue.shift();
        this.current = item.agent;
        this.ttsAbort = new AbortController();
        this.askedAt = performance.now();
        const r = await fetch("/api/voice/speak", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: item.text, agent: item.agent || "" }), signal: this.ttsAbort.signal });
        if (!r.ok) { let msg = `${r.status}`; try { msg = (await r.json()).detail || msg; } catch {} throw new Error(msg); }
        const reader = r.body.getReader();
        let odd = null, first = true;
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          if (epoch !== this.epoch) { reader.cancel().catch(() => {}); break; }
          if (first) { first = false; this.lastFirstAudio = Math.round(performance.now() - this.askedAt); }
          let bytes = value;
          if (odd) { bytes = new Uint8Array(odd.length + value.length); bytes.set(odd); bytes.set(value, odd.length); odd = null; }
          if (bytes.length % 2) { odd = bytes.slice(-1); bytes = bytes.subarray(0, bytes.length - 1); }
          if (bytes.byteOffset % 2) bytes = bytes.slice();
          this.play(new Int16Array(bytes.buffer, bytes.byteOffset, bytes.length / 2), epoch, item.agent);
        }
      }
    } catch (e) {
      if (e.name !== "AbortError" && epoch === this.epoch && this.on) this.hooks.toast?.(`Voice: ${e.message}`, "error");
    } finally {
      this.pumping = false;
      if (epoch !== this.epoch && this.queue.length) this.pump(); else this.maybeDone();
    }
  }

  play(s16, epoch, agent) {
    if (!s16.length || epoch !== this.epoch || !this.ctx) return;
    const f = new Float32Array(s16.length);
    for (let i = 0; i < s16.length; i++) f[i] = s16[i] / 32768;
    const buf = this.ctx.createBuffer(1, f.length, 24000);
    buf.copyToChannel(f, 0);
    const src = this.ctx.createBufferSource();
    src.buffer = buf; src.connect(this.chain());
    const now = this.ctx.currentTime;
    if (this.nextTime < now + 0.02) this.nextTime = now + (this.playing.size ? 0.02 : 0.15);
    const at = this.nextTime;
    src.start(at);
    this.nextTime += buf.duration;
    this.playing.add(src);
    setTimeout(() => { if (this.playing.has(src)) this.speakingAgent = agent; }, Math.max(0, (at - now) * 1000));
    src.onended = () => { this.playing.delete(src); if (!this.playing.size) this.speakingAgent = ""; this.maybeDone(); };
    if (this.state !== "speaking" && !this.inSpeech) this.setState("speaking", this.stream ? "" : "Speaking (send a message to interrupt)");
  }

  maybeDone() {
    if (this.on && !this.replyOpen && !this.isSpeaking() && !this.inSpeech && ["speaking", "thinking"].includes(this.state))
      this.setState(this.stream ? "listening" : "nomic");
  }

  interrupt() {
    this.epoch++;
    this.queue = []; this.replyOpen = false; this.pending = ""; this.speakingAgent = "";
    this.ttsAbort?.abort(); this.ttsAbort = null;
    if (this.ctx && this.fx) {
      const { out, lfos, nodes } = this.fx, t = this.ctx.currentTime;
      out.gain.cancelScheduledValues(t);
      out.gain.setTargetAtTime(0, t, 0.005);
      for (const s of this.playing) { s.onended = null; try { s.stop(t + 0.05); } catch {} }
      setTimeout(() => { lfos.forEach((o) => { try { o.stop(); } catch {} }); nodes.forEach((n) => n.disconnect()); }, 150);
    }
    this.fx = null;
    this.playing.clear();
    this.nextTime = 0;
    if (this.on && this.state === "speaking") this.setState(this.stream ? "listening" : "nomic");
  }

  // ── the "AI" finish ────────────────────────────────────────────────────────
  buildOutput() {
    const c = this.ctx;
    this.limit = c.createDynamicsCompressor();
    const l = this.limit; l.threshold.value = -6; l.knee.value = 6; l.ratio.value = 8; l.attack.value = 0.003; l.release.value = 0.15;
    this.outMeter = c.createAnalyser(); this.outMeter.fftSize = 512;
    this.limit.connect(c.destination);
    this.limit.connect(this.outMeter);
    this.roomIR = roomImpulse(c);
  }

  chain() {
    if (this.fx) return this.fx.input;
    const c = this.ctx, nodes = [], lfos = [];
    const node = (n) => { nodes.push(n); return n; };
    const gain = (v) => { const g = node(c.createGain()); g.gain.value = v; return g; };
    const biquad = (type, freq, g, q = 0.9) => { const b = node(c.createBiquadFilter()); b.type = type; b.frequency.value = freq; b.gain.value = g; b.Q.value = q; return b; };
    const input = gain(1), out = gain(1);
    const eq = biquad("highshelf", 9000, 2);
    input.connect(biquad("highpass", 70, 0, 0.707)).connect(biquad("peaking", 300, -2.5)).connect(biquad("peaking", 3500, 3)).connect(eq);
    eq.connect(out);
    for (const [base, depth, rate, pan] of [[0.011, 0.0007, 0.31, -0.8], [0.015, 0.0008, 0.23, 0.8]]) {
      const d = node(c.createDelay(0.05)); d.delayTime.value = base;
      const lfo = node(c.createOscillator()); lfo.frequency.value = rate; lfos.push(lfo);
      lfo.connect(gain(depth)).connect(d.delayTime); lfo.start();
      const p = node(c.createStereoPanner()); p.pan.value = pan;
      eq.connect(d).connect(p).connect(gain(0.1)).connect(out);
    }
    const room = node(c.createConvolver()); room.normalize = false; room.buffer = this.roomIR;
    eq.connect(room).connect(gain(0.14)).connect(out);
    out.connect(this.limit);
    this.fx = { input, out, lfos, nodes };
    return input;
  }

  meter() {
    const buf = new Float32Array(512);
    const tick = () => {
      if (!this.on || !this.ctx) return;
      this.outMeter.getFloatTimeDomainData(buf);
      let peak = 0; for (const x of buf) peak = Math.max(peak, Math.abs(x));
      const out = Math.min(1, peak * 1.6);
      this.hooks.level?.(Math.max(this.micLevel, out), out > 0.02 ? this.speakingAgent : "");
      requestAnimationFrame(tick);
    };
    tick();
  }
}

async function postJSON(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) { let msg = `${r.status}`; try { msg = (await r.json()).detail || msg; } catch {} throw new Error(msg); }
  return r.json();
}
