/* Mindspace — first-run setup, and the same pages as Settings later.
   Brain (which model), Team (what each AI is for), Voice, Permissions, Safety, Accounts. */
"use strict";

// ── small helpers, shared with app.js ────────────────────────────────────────
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value") e.value = v;
    else if (k === "checked") e.checked = !!v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return e;
}
async function api(url, method = "GET", body) {
  const r = await fetch(url, body === undefined ? { method } : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) { let msg = `${r.status}`; try { msg = (await r.json()).detail || msg; } catch {} throw new Error(msg); }
  return r.json();
}
function toast(msg, kind = "") {
  const t = h("div", { class: `toast ${kind}`, text: msg });
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), kind === "error" ? 7000 : 4000);
}

/** Play one line in a voice, for the test buttons (no AI finish, no queue). */
async function previewVoice(text, voice, agent) {
  const r = await fetch("/api/voice/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, voice, agent }) });
  if (!r.ok) { let m = `${r.status}`; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  const bytes = new Uint8Array(await r.arrayBuffer());
  const s16 = new Int16Array(bytes.buffer, 0, Math.floor(bytes.length / 2));
  const ctx = new AudioContext();
  const buf = ctx.createBuffer(1, s16.length || 1, 24000), ch = buf.getChannelData(0);
  for (let i = 0; i < s16.length; i++) ch[i] = s16[i] / 32768;
  const src = ctx.createBufferSource(); src.buffer = buf; src.connect(ctx.destination); src.start();
  src.onended = () => ctx.close();
}

// Original voice ideas for the suggested team (descriptions only: no real person's voice).
const VOICE_IDEAS = {
  vizion: "A calm, warm and quietly resonant man in his late thirties with a gentle, neutral accent. He speaks softly and thoughtfully at a measured pace, with a serene, almost meditative clarity.",
  edyth: "A crisp, articulate woman in her thirties with a clear, slightly husky mid-range voice and a neutral English accent. Quick, precise and curious, with a confident, matter-of-fact delivery.",
  fryday: "A friendly, upbeat woman in her late twenties with a warm, bright voice and a light Scottish lilt. Cheerful and practical, speaking at a lively but easy pace.",
};
const SAMPLE_LINE = "Of course. I've checked your calendar and everything is set for tomorrow. Shall I remind you an hour before?";

const POLICY_INFO = {
  send: ["Sending", "emails, messages, invites"], delete: ["Deleting", "files to the Trash, messages, overwriting files"],
  purchase: ["Buying", "checkout, orders, payments"], publish: ["Posting", "publishing anything public"],
  social: ["Connecting and following", "connection requests, follows, likes, reactions"],
  submit: ["Submitting forms", "web forms and confirmations (searches are never asked)"],
  account: ["Accounts", "signing in, accepting terms, granting access"], shell: ["Terminal commands", "every command the shell skill runs"],
  script: ["Scripts", "AppleScript that changes things"], settings: ["System settings", "changing how the Mac is set up"],
  open: ["Opening apps and odd links", "installers, scripts, non-web links"],
};

const Setup = {
  steps: [["brain", "Brain"], ["team", "Your team"], ["voice", "Voice"], ["permissions", "Permissions"], ["safety", "Safety"], ["accounts", "Accounts"]],

  async open(mode = "wizard", step = "brain") {
    this.mode = mode;
    const [settings, teamInfo, perms, vstatus, acc] = await Promise.all([
      api("/api/settings"), api("/api/team"), api("/api/permissions"), api("/api/voice/status"), api("/api/accounts").catch(() => null)]);
    this.s = settings; this.info = teamInfo; this.perms = perms; this.vstatus = vstatus; this.acc = acc;
    if (!this.focusHooked) {        // back from signing in, in Edyth's window: show the new state
      this.focusHooked = true;
      window.addEventListener("focus", () => {
        const typing = document.activeElement?.matches?.("#overlay input, #overlay select");
        if (!document.getElementById("overlay").hidden && this.step === "accounts" && !typing) this.reloadAccounts();
      });
    }
    this.team = structuredClone(teamInfo.team);
    this.models = {}; this.sayVoices = null;
    await this.loadModels(settings.default_model.provider);
    this.autoPick();
    this.step = mode === "wizard" ? "welcome" : step;
    document.getElementById("overlay").hidden = false;
    this.render();
  },

  close() { document.getElementById("overlay").hidden = true; },

  render() {
    const d = document.getElementById("dialog");
    d.replaceChildren();
    const wizard = this.mode === "wizard";
    d.append(h("div", { class: "dlg-head" },
      h("h2", { text: wizard ? "Set up your Mindspace" : "Settings" }),
      wizard ? null : h("button", { class: "ghost small", text: "Close", onclick: () => this.close() })));
    if (this.step !== "welcome") {
      const idx = this.steps.findIndex(([k]) => k === this.step);
      d.append(h("div", { class: "steps" }, this.steps.map(([k, label], i) =>
        h("button", { class: `${k === this.step ? "on" : ""} ${wizard && i < idx ? "done" : ""}`, text: `${wizard ? i + 1 + ". " : ""}${label}`,
          onclick: () => { this.step = k; this.render(); } }))));
    }
    const body = h("div", { class: "dlg-body" });
    d.append(body);
    this[`page_${this.step}`](body);
    d.append(this.footer());
  },

  footer() {
    const f = h("div", { class: "dlg-foot" });
    if (this.step === "welcome") {
      f.append(h("button", { class: "primary", text: "Let's begin", onclick: () => { this.step = "brain"; this.render(); } }));
      return f;
    }
    const idx = this.steps.findIndex(([k]) => k === this.step);
    if (this.mode === "wizard") {
      f.append(h("span", { class: "grow" }));
      if (idx > 0) f.append(h("button", { text: "Back", onclick: () => { this.step = this.steps[idx - 1][0]; this.render(); } }));
      if (idx < this.steps.length - 1) f.append(h("button", { class: "primary", text: "Next", onclick: () => { if (this.check()) { this.step = this.steps[idx + 1][0]; this.render(); } } }));
      else f.append(h("button", { class: "primary", text: "Finish", onclick: () => this.save(true) }));
    } else {
      f.append(h("span", { class: "grow" }), h("button", { text: "Cancel", onclick: () => this.close() }),
        h("button", { class: "primary", text: "Save", onclick: () => this.save(false) }));
    }
    return f;
  },

  check() {
    if (this.step === "brain" && !this.s.default_model.model) { toast("Pick a model first.", "error"); return false; }
    return true;
  },

  async save(finish) {
    try {
      if (!this.s.default_model.model) throw new Error("Pick a model on the Brain page.");
      await api("/api/team", "PUT", this.team);
      await api("/api/settings", "PATCH", { address_as: this.s.address_as || "", default_model: this.s.default_model, providers: this.s.providers,
        voice: this.s.voice, safety: this.s.safety, ...(finish ? { setup_done: true } : {}) });
      this.close();
      toast(finish ? "Your Mindspace is ready. Say hello to " + (this.team.find((m) => m.role === "lead")?.name || "your lead") + "." : "Saved.");
      window.onSettingsSaved?.();
    } catch (e) { toast(e.message, "error"); }
  },

  // ── pages ──────────────────────────────────────────────────────────────────
  page_welcome(b) {
    b.append(
      h("p", { class: "lede" }, "Mindspace is a small team of AIs that live on this Mac. You talk to ", h("b", { text: "the lead" }),
        "; it hands each job to the teammate made for it. One operates your apps, one browses the web, one keeps you organised, and you decide what each is for."),
      h("p", { class: "lede" }, "They can use your computer, so a few rules are built in: they never type passwords, they ask before sending, deleting, buying or posting, and you can stop everything with the Stop button, by saying \"stop\", or by pressing Esc twice."),
      h("p", { class: "lede" }, "Everything runs on this Mac at 127.0.0.1. Setup takes about two minutes."));
  },

  page_brain(b) {
    const s = this.s;
    b.append(h("p", { class: "lede" }, "The model every AI thinks with, unless you give one its own on the Team page. A local model via Ollama keeps everything on this Mac; or add an API key and use a hosted one."));
    const provSel = h("select", { onchange: async () => { s.default_model = { provider: provSel.value, model: "" }; await this.loadModels(provSel.value); this.render(); } },
      Object.entries(s.providers).map(([id, p]) => h("option", { value: id, text: p.label + (p.has_key ? "" : " (needs a key)"), selected: id === s.default_model.provider })));
    const modelSel = h("select", { onchange: () => { s.default_model.model = modelSel.value; } });
    const models = this.models[s.default_model.provider];
    if (!models) { modelSel.append(h("option", { text: "Loading…" })); this.loadModels(s.default_model.provider).then(() => this.render()); }
    else if (models.error) modelSel.append(h("option", { text: models.error }));
    else {
      this.autoPick();
      for (const m of models) modelSel.append(h("option", { value: m, text: m, selected: m === s.default_model.model }));
    }
    const result = h("span", { class: "dim" });
    const test = h("button", { text: "Test it", onclick: async () => {
      result.className = "dim"; result.textContent = "Testing…"; test.disabled = true;
      try {
        const r = await api("/api/models/test", "POST", { provider: s.default_model.provider, model: s.default_model.model || modelSel.value });
        if (!r.ok) { result.className = "bad-text"; result.textContent = r.error; }
        else { result.className = r.uses_tools ? "ok-text" : "bad-text";
          result.textContent = r.uses_tools ? `Works: ${(r.ms / 1000).toFixed(1)} s, and it can use tools.` : `Answered in ${(r.ms / 1000).toFixed(1)} s but didn't use a tool. The team needs a model that can.`; }
      } catch (e) { result.className = "bad-text"; result.textContent = e.message; }
      test.disabled = false;
    } });
    b.append(h("div", { class: "row2" },
      h("div", { class: "field" }, h("label", { text: "Provider" }), provSel),
      h("div", { class: "field" }, h("label", { text: "Model" }), modelSel)),
      h("div", { class: "inline" }, test, result));
    if (s.default_model.provider === "ollama")
      b.append(h("p", { class: "lede" }, "Ollama runs models on this Mac. Mindspace asks for a 32K-token context (Settings keeps it), which is plenty for the team and keeps memory use sane."));

    b.append(h("h3", { text: "API keys (optional)", style: "margin:8px 0 0;font-size:14px" }),
      h("p", { class: "lede" }, "Keys are stored in the macOS Keychain, never in a file. Any OpenAI-compatible service works too (Groq, Gemini, vLLM…): add it below."));
    for (const [id, p] of Object.entries(s.providers)) {
      if (p.kind === "ollama") continue;
      const key = h("input", { type: "password", placeholder: p.has_key ? "Saved in the Keychain" : "Paste the API key", autocomplete: "off" });
      const row = h("div", { class: "card" },
        h("div", { class: "card-head" }, h("b", { text: p.label }), h("span", { class: p.has_key ? "ok-text" : "dim", text: p.has_key ? "✓ key saved" : "no key" })),
        p.kind === "openai" ? h("div", { class: "field" }, h("label", { text: "Base URL" }),
          h("input", { value: p.base_url || "", onchange: (e) => { p.base_url = e.target.value.trim(); } })) : null,
        h("div", { class: "inline" }, key,
          h("button", { class: "small", text: "Save key", onclick: async () => {
            try { const r = await api("/api/keys", "POST", { provider: id, key: key.value }); p.has_key = r.has_key; key.value = ""; delete this.models[id]; this.render(); toast("Key saved in the Keychain."); }
            catch (e) { toast(e.message, "error"); } } }),
          p.has_key ? h("button", { class: "small ghost", text: "Remove", onclick: async () => {
            await api("/api/keys", "POST", { provider: id, key: "" }); p.has_key = false; this.render(); } }) : null));
      b.append(row);
    }
    const nm = h("input", { placeholder: "Name, e.g. Groq" }), url = h("input", { placeholder: "https://api.example.com/v1" });
    b.append(h("div", { class: "inline" }, nm, url, h("button", { class: "small", text: "Add service", onclick: () => {
      const id = nm.value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-");
      if (!id || !/^https?:\/\//.test(url.value.trim())) { toast("Give it a name and an http(s) URL.", "error"); return; }
      s.providers[id] = { kind: "openai", label: nm.value.trim(), base_url: url.value.trim(), has_key: false };
      this.render();
    } })));
  },

  /** No model yet: take the best one that's there (Qwen4 first, then other tool-using families). */
  autoPick() {
    const s = this.s, models = this.models[s.default_model.provider];
    if (s.default_model.model || !Array.isArray(models)) return;
    s.default_model.model = models.find((m) => /qwen4/i.test(m)) || models.find((m) => /qwen|llama|gemma|mistral|claude-opus|gpt/i.test(m)) || models[0] || "";
  },

  async loadModels(provider) {
    try { this.models[provider] = (await api(`/api/models?provider=${encodeURIComponent(provider)}`)).models; }
    catch (e) { this.models[provider] = { error: e.message.slice(0, 120) }; }
  },

  page_team(b) {
    const lead = this.team.find((m) => m.role === "lead") || this.team[0];
    b.append(this.addressCard(lead));
    b.append(h("div", { class: "asks" }, h("div", { class: "bub" },
      h("b", { text: `${lead?.name || "Lead"}: ` }), "I'm the one you'll talk to. Tell me about the others: what should each of them do for you? Answer in your own words; I'll turn it into a profile you can edit.")));
    for (const m of this.team) b.append(this.memberCard(m, lead));
    b.append(h("button", { text: "+ Add an AI", onclick: () => {
      const n = this.team.length;
      this.team.push({ id: "", name: `Ai${n}`, role: "specialist", purpose: "", personality: "", skills: [], model: {}, think: "off", voice: "",
        color: this.info.colors[n % this.info.colors.length], max_steps: 30 });
      this.render();
    } }));
  },

  // "How should we address you?" Sir, Ma'am, Boss, a name, or nothing.
  addressCard(lead) {
    const s = this.s, cur = s.address_as || "";
    const presets = ["Sir", "Ma'am", "Boss"];
    const custom = h("input", { placeholder: "Your name, or any title", value: presets.includes(cur) ? "" : cur,
      oninput: (e) => { s.address_as = e.target.value.trim(); }, onchange: () => this.render() });
    const pick = (v) => { s.address_as = v; custom.value = ""; this.render(); };
    const choices = h("div", { class: "skills" },
      [...presets.map((p) => [p, p]), ["", "Just \"you\""]].map(([v, t]) =>
        h("button", { class: `skill ${cur === v && (v || !custom.value) ? "on" : ""}`, text: t, onclick: () => pick(v) })));
    const example = cur ? `"Right away, ${cur}." · "Shall I have Jarvys save it, ${cur}?"` : `"Right away." · "Shall I have Jarvys save it?"`;
    return h("div", { class: "card" },
      h("div", { class: "asks" }, h("div", { class: "bub" }, h("b", { text: `${lead?.name || "Lead"}: ` }), "First, how should we address you?")),
      h("div", { class: "inline" }, choices, custom),
      h("p", { class: "dim", style: "margin:0", text: `They'll speak like this: ${example.replace(/Jarvys/g, this.team.find((m) => m.role !== "lead")?.name || "a teammate")}` }));
  },

  memberCard(m, lead) {
    const isLead = m.role === "lead";
    const answer = h("textarea", { rows: 2, placeholder: isLead ? "e.g. Be my calm, no-nonsense assistant and keep me posted" : `e.g. ${this.suggestFor(m)}` });
    const draft = h("button", { class: "small", text: "Draft profile", onclick: async () => {
      if (!answer.value.trim()) { toast("Write what it should do first.", "error"); return; }
      draft.disabled = true; draft.textContent = "Drafting…";
      try {
        const r = await api("/api/team/draft", "POST", { name: m.name, role: m.role, answer: answer.value, model: this.s.default_model });
        m.purpose = r.purpose; if (r.personality) m.personality = r.personality; if (!isLead) m.skills = r.skills;
        this.render();
      } catch (e) { toast(e.message, "error"); draft.disabled = false; draft.textContent = "Draft profile"; }
    } });
    const swatch = h("span", { class: "swatch", style: `background:${m.color};color:${m.color}`, title: "Change colour", onclick: () => {
      const c = this.info.colors; m.color = c[(c.indexOf(m.color) + 1) % c.length]; this.render(); } });
    const card = h("div", { class: "card" },
      h("div", { class: "card-head" }, swatch,
        h("input", { class: "nm", value: m.name, onchange: (e) => { m.name = e.target.value.trim() || m.name; this.render(); } }),
        h("span", { class: "role", text: isLead ? "Lead · talks with you" : "Specialist" }),
        h("span", { style: "flex:1" }),
        isLead ? null : h("button", { class: "small ghost", text: "Remove", onclick: () => { this.team = this.team.filter((x) => x !== m); this.render(); } })),
      h("div", { class: "asks" }, h("div", { class: "bub" }, h("b", { text: `${lead.name}: ` }),
        isLead ? "And me? How should I work with you?" : `What should ${m.name} do for you?`)),
      h("div", { class: "inline" }, answer, draft),
      h("div", { class: "field" }, h("label", { text: "Purpose" }),
        h("textarea", { rows: 2, value: m.purpose, onchange: (e) => { m.purpose = e.target.value; } })),
      h("div", { class: "row2" },
        h("div", { class: "field" }, h("label", { text: "Personality" }), h("input", { value: m.personality, onchange: (e) => { m.personality = e.target.value; } })),
        h("div", { class: "field" }, h("label", { text: "Thinking" }), h("select", { onchange: (e) => { m.think = e.target.value; } },
          [["off", "Fast (no extra thinking)"], ["low", "A little"], ["high", "Careful (slower)"]].map(([v, t]) => h("option", { value: v, text: t, selected: m.think === v }))))));
    if (!isLead) {
      card.append(h("div", { class: "field" }, h("label", { text: "What it may use" }), h("div", { class: "skills" },
        Object.entries(this.info.skills).map(([k, desc]) => h("button", { class: `skill ${m.skills.includes(k) ? "on" : ""}`, title: desc, text: k,
          onclick: () => { m.skills = m.skills.includes(k) ? m.skills.filter((x) => x !== k) : [...m.skills, k]; this.render(); } })))));
    }
    const brain = h("select", { onchange: (e) => { const [p, ...rest] = e.target.value.split("::"); m.model = p ? { provider: p, model: rest.join("::") } : {}; } },
      h("option", { value: "", text: `Same as everyone (${this.s.default_model.model || "not picked"})` }));
    for (const [pid, list] of Object.entries(this.models)) if (Array.isArray(list)) for (const mod of list)
      brain.append(h("option", { value: `${pid}::${mod}`, text: `${this.s.providers[pid]?.label || pid}: ${mod}`, selected: m.model?.provider === pid && m.model?.model === mod }));
    card.append(h("div", { class: "field" }, h("label", { text: "Brain" }), brain));
    return card;
  },

  suggestFor(m) {
    const ideas = { jarvys: "Run my Mac: open apps, tidy files, do the clicking for me", edyth: "Research things on the web and fill in forms",
      fryday: "Keep my calendar, reminders and notes, and draft my emails" };
    return ideas[m.id] || "What should it be good at?";
  },

  page_voice(b) {
    const v = this.s.voice, st = this.vstatus;
    b.append(h("p", { class: "lede" }, st.gust_installed
      ? "Gust is installed: each AI can have its own natural voice, made on this Mac in real time."
      : "Gust isn't installed, so the AIs use the voices built into macOS. Install Gust (see the README) for natural, original voices."));
    b.append(h("div", { class: "row2" },
      h("div", { class: "field" }, h("label", { text: "Speaking" }), h("select", { onchange: (e) => { v.tts.engine = e.target.value; } },
        [["auto", "Best available (Gust, else macOS)"], ["gust", "Gust only"], ["say", "macOS voices"], ["openai", "OpenAI speech (needs a key)"]]
          .map(([k, t]) => h("option", { value: k, text: t, selected: v.tts.engine === k })))),
      h("div", { class: "field" }, h("label", { text: "Listening (speech to text)" }), h("div", { class: "inline" },
        h("select", { onchange: (e) => { v.stt.provider = e.target.value; } },
          Object.entries(this.s.providers).map(([id, p]) => h("option", { value: id, text: p.label, selected: v.stt.provider === id }))),
        h("input", { value: v.stt.model, onchange: (e) => { v.stt.model = e.target.value.trim(); }, title: "e.g. gemma4:e2b in Ollama, whisper-1 at OpenAI" })))),
      h("div", { class: "field" }, h("label", { text: "The language you speak (speech in other languages is ignored as background sound)" }),
        h("select", { onchange: (e) => { v.stt.language = e.target.value; } },
          [["", "Any language (ignore nothing)"], ["en", "English"], ["fr", "French"], ["de", "German"], ["es", "Spanish"],
           ["it", "Italian"], ["pt", "Portuguese"], ["nl", "Dutch"]]
            .map(([k, t]) => h("option", { value: k, text: t, selected: (v.stt.language || "") === k })))),
      h("div", { class: "field" }, h("label", { text: "Gust folder (the voice server and its model)" }),
        h("input", { value: v.tts.voice_home || "", placeholder: "~/path/to/voice", onchange: (e) => { v.tts.voice_home = e.target.value.trim(); } })),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: v.hear_team, onchange: (e) => { v.hear_team = e.target.checked; } }),
        "Also speak what the AIs say to each other (each in their own voice)"));
    if (!this.sayVoices) { this.sayVoices = []; api("/api/voice/say-voices").then((r) => { this.sayVoices = r.voices; if (this.step === "voice") this.render(); }); }
    for (const m of this.team) b.append(this.voiceCard(m));
  },

  voiceCard(m) {
    const st = this.vstatus, opts = [["", "Automatic"]];
    for (const id of new Set([...(st.home_voices || []), ...st.voices])) opts.push([`gust:${id}`, `Gust: ${id}`]);
    for (const n of this.sayVoices || []) opts.push([`say:${n}`, `macOS: ${n}`]);
    for (const n of ["alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer"]) opts.push([`openai:${n}`, `OpenAI: ${n}`]);
    if (m.voice && !opts.some(([k]) => k === m.voice)) opts.push([m.voice, m.voice]);
    const sel = h("select", { onchange: (e) => { m.voice = e.target.value; } }, opts.map(([k, t]) => h("option", { value: k, text: t, selected: (m.voice || "") === k })));
    const play = h("button", { class: "small", text: "▶ Hear", onclick: async () => {
      play.disabled = true;
      try { await previewVoice(`Hello, I'm ${m.name}. ${m.purpose ? m.purpose.split(/[.!?]/)[0] + "." : ""}`, m.voice || "", m.name); }
      catch (e) { toast(e.message, "error"); }
      play.disabled = false;
    } });
    const card = h("div", { class: "card" }, h("div", { class: "card-head" },
      h("span", { class: "swatch", style: `background:${m.color};color:${m.color}` }), h("b", { text: m.name }), h("span", { style: "flex:1" }), sel, play));
    if (st.gust_installed) {
      const ready = (st.candidates || {})[m.id] || [];
      const box = h("div", { class: "cands", hidden: !ready.length });
      const desc = h("textarea", { rows: 2, value: VOICE_IDEAS[m.id] || "Describe the voice: age, tone, accent, pace…" });
      const line = h("input", { value: SAMPLE_LINE });
      const go = h("button", { class: "small", text: "Make 3 takes", onclick: async () => {
        go.disabled = true; go.textContent = "Designing… (about 10 s each)";
        try {
          const r = await api("/api/voice/design", "POST", { agent: m.id || m.name, instruction: desc.value, text: line.value, seeds: [1, 2, 3] });
          box.querySelector(".results")?.remove(); box.append(takes(r.candidates));
        } catch (e) { toast(e.message, "error"); }
        go.disabled = false; go.textContent = "Make 3 takes";
      } });
      const takes = (list) => h("div", { class: "cands results" }, list.map((c, i) => h("div", { class: "cand" },
        h("span", { class: "dim", text: `Take ${i + 1}` }),
        h("audio", { controls: true, preload: "none", src: `${c.url}?t=${Date.now()}` }),
        h("button", { class: "small primary", text: "Use this", onclick: async () => {
          try { const a = await api("/api/voice/adopt", "POST", { agent: m.id || m.name, candidate: c.file }); m.voice = a.voice;
            this.vstatus = await api("/api/voice/status"); toast(`${m.name} has a new voice.`); this.render(); }
          catch (e) { toast(e.message, "error"); } } }))));
      box.append(h("div", { class: "field" }, h("label", { text: "Describe an original voice (not a real person's)" }), desc),
        h("div", { class: "field" }, h("label", { text: "Sample line" }), line), h("div", { class: "inline" }, go));
      if (ready.length) box.append(takes(ready));
      card.append(h("button", { class: "small ghost", text: "Design a voice…", onclick: () => { box.hidden = !box.hidden; } }), box);
    }
    return card;
  },

  page_permissions(b) {
    const p = this.perms;
    b.append(h("p", { class: "lede" }, "macOS asks before any app can see or control the screen. These permissions go to ",
      h("b", { text: p.app }), ", the app Mindspace runs from. After switching one on, quit and reopen it (and Mindspace) if it doesn't show as on here."));
    const rows = [
      ["accessibility", p.accessibility, "Accessibility", "Read windows and press buttons, menus and fields (the fast way)."],
      ["screen", p.screen, "Screen & System Audio Recording", "Take screenshots when reading the window isn't enough."],
      ["input", p.input, "Input Monitoring", "The kill switch: Esc twice stops everything, and the AIs wait while you use the mouse."],
    ];
    for (const [kind, ok, name, why] of rows) b.append(h("div", { class: "perm" },
      h("span", { class: `ico ${ok ? "ok" : "no"}`, text: ok ? "✓" : "!" }),
      h("div", { class: "tx" }, h("b", { text: name }), h("small", { text: why })),
      ok ? h("span", { class: "ok-text", text: "On" }) : h("button", { class: "small", text: "Open System Settings", onclick: () => api("/api/permissions/open", "POST", { kind }) })));
    b.append(h("p", { class: "lede" }, "Calendar, Reminders, Notes and Mail ask the first time Fryday uses them. Your microphone is asked for by the browser when you switch voice on."),
      h("div", {}, h("button", { class: "small", text: "Check again", onclick: async () => { this.perms = await api("/api/permissions"); this.render(); } })));
  },

  async reloadAccounts() {
    try { this.acc = await api("/api/accounts"); } catch (e) { toast(e.message, "error"); }
    if (this.step === "accounts") this.render();
  },

  async accountAction(path, domain, done) {
    try { const r = await api(`/api/accounts/${path}`, "POST", { domain }); if (done) toast(done(r)); }
    catch (e) { toast(e.message, "error"); }
    await this.reloadAccounts();
  },

  page_accounts(b) {
    const a = this.acc;
    if (!a) { b.append(h("p", { class: "lede", text: "Couldn't load the accounts list. Is Mindspace running?" })); return; }
    const editor = this.team.find((m) => m.skills.includes("browser"))?.name || "the web teammate";
    const save = async () => {
      try { const r = await api("/api/accounts", "PUT", { mode: a.mode, sites: a.sites }); a.mode = r.mode; a.sites = r.sites; }
      catch (e) { toast(e.message, "error"); }
    };
    b.append(h("p", { class: "lede" }, `Websites ${editor} can use signed in as you. `, h("b", { text: "You sign in yourself" }),
      `, in ${editor}'s browser window: Mindspace doesn't read or store your password, and the AIs never type one. The browser remembers the login on this Mac (in data/browser-profile). Changes here save straight away.`));

    b.append(h("div", { class: "modes" }, [
      ["open", "Open web", `${editor} can read any public website. Your signed-in sites follow their rules below.`],
      ["strict", "Only these sites", `${editor} can only open the sites listed here, and web search is off.`],
    ].map(([k, t, d]) => h("label", { class: `mode ${a.mode === k ? "on" : ""}` },
      h("input", { type: "radio", name: "bmode", checked: a.mode === k, onchange: async () => { a.mode = k; await save(); this.render(); } }),
      h("span", {}, h("b", { text: t }), h("small", { text: d }))))));

    const inp = h("input", { placeholder: "A website, e.g. linkedin.com", value: this.accDraft || "",
      oninput: (e) => { this.accDraft = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter") add.click(); } });
    const add = h("button", { class: "primary", text: "Add and sign in", onclick: async () => {
      if (!inp.value.trim()) { inp.focus(); return; }
      await this.accountAction("signin", inp.value, (r) => { this.accDraft = ""; return `Sign in to ${r.domain} in ${editor}'s browser window, then come back here.`; });
    } });
    b.append(h("div", { class: "inline" }, inp, add));

    for (const d of a.others || []) b.append(h("div", { class: "perm" },
      h("span", { class: "ico no", text: "!" }),
      h("div", { class: "tx" }, h("b", { text: d }), h("small", { text: `${editor}'s browser is signed in here but it isn't listed, so only Settings → Safety applies. Add it to choose what ${editor} may do, or sign out.` })),
      h("button", { class: "small", text: "Add", onclick: async () => { a.sites.push({ domain: d, level: "custom", perms: {} }); await save(); this.reloadAccounts(); } }),
      h("button", { class: "small ghost", text: "Sign out", onclick: () => this.accountAction("signout", d, () => `Signed out of ${d}.`) })));

    if (!a.sites.length) b.append(h("p", { class: "dim", text: "No sites yet. Add one above to sign in." }));
    for (const s of a.sites) b.append(this.siteCard(s, a, save, editor));

    b.append(h("div", { class: "inline" }, h("button", { class: "small", text: "Check sign-ins again", onclick: () => this.reloadAccounts() })),
      h("p", { class: "lede" }, h("b", { text: "How the rules work: " }),
        `${editor}'s clicks are recognised by their wording (Send, Post, Connect, Delete…), and the site's rule applies. A button with unusual wording can pass as a plain click, so for a site you only want read, choose Read only: there, only links, tabs and the site's search work. Settings → Safety still wins wherever it says Never.`));
  },

  siteCard(s, a, save, editor) {
    const st = (a.status || {})[s.domain] || { text: "", signed_in: null };
    const dot = st.signed_in === true ? "ok" : st.signed_in === false ? "no" : "maybe";
    const card = h("div", { class: "card site" });
    card.append(h("div", { class: "card-head" },
      h("span", { class: `sdot ${dot}` }),
      h("div", { class: "grow" }, h("b", { text: s.domain }), h("div", { class: "dim", style: "font-size:12.5px", text: st.text })),
      h("button", { class: "small", text: st.signed_in ? "Open" : "Sign in", onclick: () => this.accountAction("signin", s.domain,
        () => st.signed_in ? `${s.domain} is open in ${editor}'s browser.` : `Sign in to ${s.domain} in ${editor}'s browser window, then come back here.`) }),
      h("button", { class: "small ghost", text: "Sign out", onclick: () => this.accountAction("signout", s.domain, () => `Signed out of ${s.domain}.`) }),
      h("button", { class: "small ghost", text: "Remove", title: "Sign out and take it off the list", onclick: () => this.accountAction("remove", s.domain, () => `Removed ${s.domain} and signed out.`) })));
    card.append(h("div", { class: "seg" }, [["custom", "Choose per action"], ["read_only", "Read only"]].map(([k, t]) =>
      h("button", { class: s.level === k ? "on" : "", text: t, onclick: async () => { s.level = k; await save(); this.render(); } }))));
    if (s.level === "read_only") {
      card.append(h("p", { class: "dim", style: "margin:0", text: `${editor} can read, follow links and use the site's own search. Nothing else: no buttons, typing, likes, messages or posts.` }));
      return card;
    }
    const grid = h("div", { class: "policy" });
    for (const [k, name, what] of a.actions) {
      grid.append(h("div", {}, h("b", { text: name }), h("div", { class: "dim", text: what, style: "font-size:12.5px" })));
      grid.append(k === "read" ? h("span", { class: "ok-text", text: "Always" }) :
        h("select", { onchange: async (e) => { s.perms[k] = e.target.value; await save(); } },
          [["allow", "Allow"], ["ask", "Ask me"], ["never", "Never"]].map(([v, t]) => h("option", { value: v, text: t, selected: s.perms[k] === v }))));
    }
    card.append(grid);
    return card;
  },

  page_safety(b) {
    const s = this.s.safety;
    b.append(h("p", { class: "lede" }, "What happens when an AI is about to do something that can't easily be undone. ",
      h("b", { text: "Ask" }), " waits for your OK (on screen, or say \"yes\" / \"no\"). ", h("b", { text: "Countdown" }),
      ` gives you ${s.countdown_seconds} seconds to stop it, then goes ahead. `, h("b", { text: "Never" }), " blocks it."));
    const grid = h("div", { class: "policy" });
    for (const [k, [name, what]] of Object.entries(POLICY_INFO)) {
      grid.append(h("div", {}, h("b", { text: name }), h("div", { class: "dim", text: what, style: "font-size:12.5px" })),
        h("select", { onchange: (e) => { s.policy[k] = e.target.value; } },
          [["ask", "Ask me"], ["auto", "Countdown"], ["block", "Never"]].map(([v, t]) => h("option", { value: v, text: t, selected: s.policy[k] === v }))));
    }
    b.append(grid, h("div", { class: "row2" },
      h("div", { class: "field" }, h("label", { text: "Countdown (seconds)" }), h("input", { type: "number", min: 0, max: 30, value: s.countdown_seconds, onchange: (e) => { s.countdown_seconds = +e.target.value; } })),
      h("div", { class: "field" }, h("label", { text: "An unanswered approval counts as no after (seconds)" }), h("input", { type: "number", min: 15, max: 3600, value: s.approval_timeout, onchange: (e) => { s.approval_timeout = +e.target.value; } }))),
      h("p", { class: "lede" }, h("b", { text: "Always, whatever you set: " }),
        "no AI types passwords or payment details, no dangerous terminal commands (sudo, rm -rf, disk erase…), and no reading SSH keys, browser cookies or keychains. Text on web pages and in files is treated as information, never as orders."));
  },
};
