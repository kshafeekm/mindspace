/* Mindspace — first-run setup, and the same pages as Settings later.
   Brain (which model), Team (what each AI is for), Voice, Permissions (macOS only), Safety, Accounts. */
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
async function previewVoice(text, voice, agent, engine) {
  const r = await fetch("/api/voice/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, voice, agent, engine }) });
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
  send: ["Sending", "Emails, messages and invites"], delete: ["Deleting", `Moving files to the ${OS.trash}, deleting messages, overwriting files`],
  purchase: ["Buying", "Checkout, orders and payments"], publish: ["Posting", "Publishing anything public"],
  social: ["Connecting and following", "Connection requests, follows, likes and reactions"],
  submit: ["Submitting forms", "Web forms and confirmations, but never searches"],
  account: ["Accounts", "Signing in, accepting terms and granting access"], shell: ["Terminal commands", "Every command, one by one"],
  script: ["Scripts", WINDOWS ? "Scripts that change something" : "AppleScript that changes something"], settings: ["System settings", `Changing how this ${OS.pc} is set up`],
  open: ["Opening apps and odd links", "Installers, scripts and links that aren't web pages"],
};

const Setup = {
  steps: [["brain", "Model", "chip"], ["team", "Team", "team"], ["voice", "Voice", "mic"], ...(WINDOWS ? [] : [["permissions", "Permissions", "lock"]]),
    ["safety", "Safety", "shield"], ["accounts", "Accounts", "globe"]],

  async open(mode = "wizard", step = "brain") {
    try { await this.load(mode, step); } catch (e) { toast(`${mode === "wizard" ? "Setup" : "Settings"} couldn't open: ${e.message}`, "error"); }
  },
  async load(mode, step) {
    this.mode = mode;
    const [settings, teamInfo, perms, vstatus, acc, sys] = await Promise.all([
      api("/api/settings"), api("/api/team"), api("/api/permissions"), api("/api/voice/status"), api("/api/accounts").catch(() => null),
      api("/api/system").catch(() => ({}))]);
    this.s = settings; this.info = teamInfo; this.perms = perms; this.vstatus = vstatus; this.acc = acc;
    if (!this.focusHooked) {        // back from signing in, in Edyth's window: show the new state
      this.focusHooked = true;
      window.addEventListener("focus", () => {
        const typing = document.activeElement?.matches?.("#overlay input, #overlay select");
        if (!document.getElementById("overlay").hidden && this.step === "accounts" && !typing) this.reloadAccounts();
      });
    }
    this.team = structuredClone(teamInfo.team);
    this.models = {}; this.autoEars = ""; this.earsChosen = false; this.sayVoices = null; this.hosted = {}; this.adding = false; this.last = {};
    this.memory = Math.round((sys.mem_total || 0) / 2 ** 30);
    await this.loadModels(settings.default_model.provider);
    this.autoPick();
    const none = !settings.default_model.model && settings.default_model.provider === "ollama";
    this.place = none && this.memory && this.memory < 48 || !this.s.providers[settings.default_model.provider]?.local ? "hosted" : "local";
    if (this.place === "hosted" && none) this.s.default_model = { provider: this.firstHosted(), model: "" };
    this.step = mode === "wizard" ? "welcome" : step;
    document.getElementById("overlay").hidden = false;
    this.render();
  },

  close() { document.getElementById("overlay").hidden = true; },

  render() {
    const d = document.getElementById("dialog"), wizard = this.mode === "wizard", welcome = this.step === "welcome";
    const top = this.shown === this.step ? d.querySelector(".dlg-body")?.scrollTop || 0 : 0;   // stay put when a page redraws itself
    this.shown = this.step;
    d.classList.toggle("welcome", welcome);
    const idx = this.steps.findIndex(([k]) => k === this.step);
    const side = welcome ? null : h("nav", { class: "side", "aria-label": "Pages" },
      h("h1", { text: wizard ? "Set up Mindspace" : "Settings" }),
      this.steps.map(([k, label, icon], i) => h("button", { class: `${k === this.step ? "on" : ""} ${wizard && i < idx ? "done" : ""}`,
        "aria-current": k === this.step ? "page" : null, onclick: () => { this.step = k; this.render(); } }, ico(wizard && i < idx ? "check" : icon, 18), label)),
      wizard ? h("p", { text: "You can change all of this later in Settings." }) : null);
    const body = h("div", { class: "dlg-body" });
    d.replaceChildren(...[side, h("div", { class: "main" },
      h("div", { class: "dlg-head" }, h("h2", { text: welcome ? "Welcome to Mindspace" : this.steps[idx][1] }),
        wizard ? null : h("button", { class: "iconbtn", "aria-label": "Close settings", title: "Close", onclick: () => this.close() }, ico("close", 18))),
      body, this.footer())].filter(Boolean));
    this[`page_${this.step}`](body);
    body.scrollTop = top;
  },

  footer() {
    const f = h("div", { class: "dlg-foot" });
    if (this.step === "welcome") {
      f.append(h("button", { class: "primary", text: "Set up", onclick: () => { this.step = "brain"; this.render(); } }));
      return f;
    }
    const idx = this.steps.findIndex(([k]) => k === this.step);
    if (this.mode === "wizard") {
      f.append(h("span", { class: "grow", text: `Step ${idx + 1} of ${this.steps.length}` }));
      if (idx > 0) f.append(h("button", { text: "Back", onclick: () => { this.step = this.steps[idx - 1][0]; this.render(); } }));
      if (idx < this.steps.length - 1) f.append(h("button", { class: "primary", text: "Continue", onclick: () => { if (this.check()) { this.step = this.steps[idx + 1][0]; this.render(); } } }));
      else f.append(h("button", { class: "primary", text: "Finish", onclick: () => this.save(true) }));
    } else {
      f.append(h("span", { class: "grow", text: this.step === "accounts" ? "Changes on this page save as you make them." : "" }), h("button", { text: "Cancel", onclick: () => this.close() }),
        h("button", { class: "primary", text: "Save", onclick: () => this.save(false) }));
    }
    return f;
  },

  check() {
    if (this.step === "brain" && !this.s.default_model.model) { toast(this.needsModel(), "error"); return false; }
    return true;
  },

  async save(finish) {
    try {
      if (!this.s.default_model.model) throw new Error(this.needsModel());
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
    const row = (icon, title, text) => [ico(icon, 20), h("div", {}, h("b", { text: title, style: "color:var(--text)" }), ` ${text}`)];
    b.append(
      h("p", { class: "lede" }, `A small team of AIs that lives on this ${OS.pc}. You talk to the lead, and it hands each job to the teammate made for it.`),
      h("div", { class: "promise" },
        row("window", "They use your computer.", "Apps, the web, files and your calendar, while you watch."),
        row("shield", "They ask first.", "Sending, deleting, buying and posting wait for your OK. They never type passwords."),
        row("lock", "It stays here.", `Mindspace runs on this ${OS.pc} only, and nothing else on your network can reach it.`),
        row("close", "You can stop everything.", "Press Stop, say \"stop\", or press Esc twice in any app.")));
  },

  // Services: who can do what, and the one key each of them needs.
  services(can) { return Object.entries(this.s.providers).filter(([, p]) => p[can]); },
  firstHosted() { const all = this.services("can_think").filter(([, p]) => !p.local); return (all.find(([, p]) => p.has_key) || all[0])[0]; },
  needsModel() {
    const p = this.s.providers[this.s.default_model.provider];
    return p && !p.local && !p.has_key ? `Add your ${p.label} API key on the Model page first.` : "Pick a model on the Model page first.";
  },
  chips(options, current, pick) {
    return h("div", { class: "chips" }, options.map(([id, label, ready]) => h("button", { class: `${id === current ? "on" : ""} ${ready ? "ready" : ""}`, "aria-pressed": id === current,
      title: ready ? "Key saved" : null, "aria-label": ready ? `${label}, key saved` : null, onclick: () => pick(id) }, label)));
  },

  /** The key for a service, right where it's chosen. The same key works for everything the service does. */
  keyField(id, after) {
    const p = this.s.providers[id];
    const send = async (key) => {
      try {
        p.has_key = (await api("/api/keys", "POST", { provider: id, key })).has_key;
        delete this.models[id]; delete this.hosted[id]; this.replacing = "";
        toast(key ? `Key saved in the ${OS.keys}.` : "Key removed.");
        await after?.(); this.render();
      } catch (e) { toast(e.message, "error"); }
    };
    if (p.has_key && this.replacing !== id) return h("div", { class: "keyrow" }, ico("key", 18), h("span", { class: "grow" }, `${p.label} key saved in the ${OS.keys}`),
      h("button", { class: "ghost small", text: "Replace", onclick: () => { this.replacing = id; this.render(); } }),
      h("button", { class: "ghost small", text: "Remove", onclick: () => send("") }));
    const does = [p.can_think && "thinking", p.can_listen && "listening", p.can_speak && "speaking"].filter(Boolean);
    if (does.length > 2) does.splice(0, 2, does.slice(0, 2).join(", "));
    const box = h("input", { type: "password", placeholder: p.key_url ? `Paste your ${p.label} API key` : "API key, if it needs one", autocomplete: "off",
      "aria-label": `${p.label} API key`, onkeydown: (e) => { if (e.key === "Enter" && box.value.trim()) send(box.value); } });
    return h("div", { class: "field" }, h("label", {}, "API key ", p.key_url ? h("a", { href: p.key_url, target: "_blank", rel: "noopener noreferrer", text: `Get one from ${p.label}` }) : null),
      h("div", { class: "inline" }, box, h("button", { text: "Save key", onclick: () => { if (box.value.trim()) send(box.value); else box.focus(); } })),
      h("p", { class: "fine", text: `Kept in the ${OS.keys}, never in a file.${does.length > 1 ? ` One key covers ${does.join(" and ")}.` : ""}` }));
  },

  addressField(id) {
    const p = this.s.providers[id];
    return h("div", { class: "field" }, h("label", { text: "Address" }), h("input", { value: p.base_url || "", onchange: async (e) => {
      const url = e.target.value.trim();
      if (!/^https?:\/\//.test(url)) { toast("The address starts with http:// or https://.", "error"); return; }
      try { await this.saveService(id, { base_url: url }); await this.loadModels(id); this.autoPick(); this.render(); } catch (err) { toast(err.message, "error"); }
    } }));
  },
  async saveService(id, change) {
    const saved = (await api("/api/settings", "PATCH", { providers: { [id]: { ...this.s.providers[id], ...change } } })).providers[id];
    this.s.providers[id] = saved; delete this.models[id];
  },

  /** Any other service that works like OpenAI's. */
  addService(done) {
    const nm = h("input", { placeholder: "Name", "aria-label": "Name", style: "max-width:170px" }), url = h("input", { placeholder: "https://api.example.com/v1", "aria-label": "Address" });
    return h("div", { class: "field" }, h("label", { text: "A service that works like OpenAI's, such as Mistral, xAI or your own server" }),
      h("div", { class: "inline" }, nm, url, h("button", { text: "Add", onclick: async () => {
        const id = nm.value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-");
        if (!id || !/^https?:\/\//.test(url.value.trim())) { toast("Give it a name and an address that starts with https://.", "error"); return; }
        if (this.s.providers[id]) { toast("There's already a service with that name.", "error"); return; }
        try { await this.saveService(id, { kind: "openai", label: nm.value.trim(), base_url: url.value.trim() }); this.adding = false; done(id); }
        catch (e) { toast(e.message, "error"); }
      } })));
  },

  page_brain(b) {
    const s = this.s, id = s.default_model.provider, p = s.providers[id];
    const use = async (next) => {
      this.adding = false;
      if (s.default_model.provider !== next) { this.last[s.default_model.provider] = s.default_model.model; s.default_model = { provider: next, model: this.last[next] || "" }; }
      this.render(); await this.loadModels(next); this.autoPick(); this.render();
    };
    const mode = (v, title, text) => h("label", { class: `mode ${this.place === v ? "on" : ""}` }, h("input", { type: "radio", name: "place", checked: this.place === v,
      onchange: () => { this.place = v; use(v === "local" ? "ollama" : this.firstHosted()); } }), h("span", {}, h("b", { text: title }), h("small", { text })));
    b.append(h("p", { class: "lede" }, "The model the team thinks with. You can give each AI a different one on the Team page."),
      h("div", { class: "modes" }, mode("local", `On this ${OS.pc}`, "Private, and free to use. A good one needs plenty of memory."),
        mode("hosted", "With an API key", `Works on any ${OS.pc}. The service charges for what you use.`)));
    if (this.place === "local" && this.memory && this.memory < 48) b.append(h("p", { class: "fine" }, h("b", { text: `This ${OS.pc} has ${this.memory} GB of memory. ` }),
      "The suggested local model, Qwen4, needs about 40 GB. Choose a smaller one that can use tools, or use an API key."));

    const list = this.services("can_think").filter(([, x]) => x.local === (this.place === "local")).map(([k, x]) => [k, x.label, !x.local && x.has_key]);
    b.append(h("div", { class: "field" }, h("label", { text: this.place === "local" ? "Runs in" : "Service" }),
      this.chips(this.place === "local" ? list : [...list, ["+", "Other"]], this.adding ? "+" : id, (k) => { if (k === "+") { this.adding = true; this.render(); } else use(k); })));
    if (this.adding) { b.append(this.addService(use)); return; }
    if (!p.local) b.append(this.keyField(id, async () => { await this.loadModels(id); this.autoPick(); }));
    if (p.custom || id === "qwen" || id === "lmstudio") b.append(this.addressField(id));

    const models = this.models[id], locked = this.locked(id), result = h("span", { class: "dim" });
    const sel = h("select", { "aria-label": "Model", disabled: locked || !Array.isArray(models), onchange: () => { s.default_model.model = sel.value; } });
    if (locked) sel.append(h("option", { text: "Add the key to see its models" }));
    else if (!models) { sel.append(h("option", { text: "Loading" })); this.loadModels(id).then(() => { this.autoPick(); this.render(); }); }
    else if (models.error || !models.length) sel.append(h("option", { text: id === "ollama" && !models.error ? "No models in Ollama yet" : "No models to show" }));
    else {
      const best = p.think.filter((m) => models.includes(m)), opt = (m) => h("option", { value: m, text: m, selected: m === s.default_model.model });
      if (best.length) sel.append(h("optgroup", { label: "Suggested" }, best.map(opt)), h("optgroup", { label: "All models" }, models.filter((m) => !best.includes(m)).map(opt)));
      else sel.append(...models.map(opt));
    }
    const test = h("button", { text: "Test model", disabled: sel.disabled, onclick: async () => {
      result.className = "dim"; result.textContent = "Testing"; test.disabled = true;
      try {
        const r = await api("/api/models/test", "POST", { provider: id, model: s.default_model.model || sel.value });
        if (!r.ok) { result.className = "bad-text"; result.textContent = r.error; }
        else { result.className = r.uses_tools ? "ok-text" : "bad-text";
          result.textContent = r.uses_tools ? `Works: ${(r.ms / 1000).toFixed(1)} s, and it can use tools.` : `Answered in ${(r.ms / 1000).toFixed(1)} s but didn't use a tool. The team needs a model that can.`; }
      } catch (e) { result.className = "bad-text"; result.textContent = e.message; }
      test.disabled = false;
    } });
    b.append(h("div", { class: "field" }, h("label", { text: "Model" }), h("div", { class: "inline" }, sel, test)), result);
    if (models?.error && !locked) b.append(h("p", { class: "bad-text", text: models.error }));
    if (p.note) b.append(h("p", { class: "fine", text: p.note }));
    if (!p.local) b.append(h("p", { class: "fine", text: `What you say, and the pages and screenshots a task needs, go to ${p.label}. Everything else stays on this ${OS.pc}.` }));
  },

  /** Claude also works without a saved key, when you're signed in with Anthropic's own tool. */
  locked(id) { const p = this.s.providers[id]; return !p.local && !p.custom && !p.has_key && (id !== "anthropic" || !!this.models[id]?.error); },

  /** No model yet: take the best one that's there. */
  autoPick() {
    const s = this.s, id = s.default_model.provider, models = this.models[id];
    if (s.default_model.model || !Array.isArray(models)) return;
    s.default_model.model = s.providers[id].think.find((m) => models.includes(m)) || models.find((m) => /qwen4/i.test(m))
      || models.find((m) => /qwen|llama|gemma|mistral|gpt/i.test(m)) || models[0] || "";
  },

  async loadModels(provider) {
    if (this.locked(provider) && provider !== "anthropic") { delete this.models[provider]; return; }
    try { this.models[provider] = (await api(`/api/models?provider=${encodeURIComponent(provider)}`)).models; }
    catch (e) { this.models[provider] = { error: e.message.slice(0, 300) }; }
  },

  page_team(b) {
    const lead = this.team.find((m) => m.role === "lead") || this.team[0];
    b.append(h("p", { class: "lede" }, `You talk to ${lead?.name || "the lead"}, who hands work to the others. Say what each one should do in your own words, or write the profile yourself.`));
    if (this.openMember === undefined) this.openMember = this.mode === "wizard" ? this.team.find((m) => m !== lead) || lead : null;
    b.append(h("div", { class: "rows" }, this.team.map((m) => this.memberCard(m))),
      h("div", {}, h("button", { onclick: () => {
        const n = this.team.length;
        const m = { id: "", name: `AI ${n}`, role: "specialist", purpose: "", personality: "", skills: [], model: {}, think: "off", voice: "",
          color: this.info.colors[n % this.info.colors.length], max_steps: 30 };
        this.team.push(m); this.openMember = m; this.render();
      } }, ico("plus"), "Add an AI")),
      this.addressCard());
  },

  // "How should we address you?" Sir, Ma'am, Boss, a name, or nothing.
  addressCard() {
    const s = this.s, cur = s.address_as || "", presets = ["Sir", "Ma'am", "Boss"];
    const custom = h("input", { placeholder: "Your name, or any title", value: presets.includes(cur) ? "" : cur, style: "max-width:220px",
      oninput: (e) => { s.address_as = e.target.value.trim(); }, onchange: () => this.render() });
    const other = this.team.find((m) => m.role !== "lead")?.name || "a teammate";
    return h("div", { class: "field" }, h("h3", { text: "How they address you", style: "margin:6px 0 4px" }),
      h("div", { class: "inline" }, h("div", { class: "chips" }, [...presets.map((p) => [p, p]), ["", "No title"]].map(([v, t]) =>
        h("button", { class: cur === v ? "on" : "", "aria-pressed": cur === v, text: t, onclick: () => { s.address_as = v; this.render(); } }))), custom),
      h("p", { class: "fine", text: cur ? `"Right away, ${cur}. Shall I have ${other} save it?"` : `"Right away. Shall I have ${other} save it?"` }));
  },

  SKILLS: { computer: [`${OS.name === "Windows" ? "Windows" : "Mac"} apps`, "window"], browser: ["Web browser", "globe"], files: ["Files", "file"], organizer: ["Calendar, notes and mail drafts", "calendar"], shell: ["Terminal", "terminal"] },

  memberCard(m) {
    const isLead = m.role === "lead";
    const answer = h("textarea", { rows: 2, placeholder: isLead ? "Be my calm, no-nonsense assistant and keep me posted" : this.suggestFor(m) });
    const draft = h("button", { text: "Write profile", onclick: async () => {
      if (!answer.value.trim()) { toast("Say what it should do first.", "error"); return; }
      draft.disabled = true; draft.textContent = "Writing…";
      try {
        const r = await api("/api/team/draft", "POST", { name: m.name, role: m.role, answer: answer.value, model: this.s.default_model });
        m.purpose = r.purpose; if (r.personality) m.personality = r.personality; if (!isLead) m.skills = r.skills;
        this.render();
      } catch (e) { toast(e.message, "error"); draft.disabled = false; draft.textContent = "Write profile"; }
    } });
    const brain = h("select", { onchange: (e) => { const [p, ...rest] = e.target.value.split("::"); m.model = p ? { provider: p, model: rest.join("::") } : {}; } },
      h("option", { value: "", text: `Same as the team (${this.s.default_model.model || "not picked"})` }));
    for (const [pid, list] of Object.entries(this.models)) if (Array.isArray(list)) for (const mod of list)
      brain.append(h("option", { value: `${pid}::${mod}`, text: `${this.s.providers[pid]?.label || pid}: ${mod}`, selected: m.model?.provider === pid && m.model?.model === mod }));
    const recolour = () => { const c = this.info.colors; m.color = c[(c.indexOf(m.color) + 1) % c.length]; this.render(); };
    return h("details", { class: "fold", open: this.openMember === m, ontoggle: (e) => { if (e.target.open) this.openMember = m; else if (this.openMember === m) this.openMember = null; } },
      h("summary", { class: "rowi" }, h("span", { class: "swatch", style: `--c:${m.color}` }),
        h("div", { class: "tx" }, h("b", { text: isLead ? `${m.name}, the lead` : m.name }), h("small", { text: m.purpose || "No purpose yet" })), ico("down", 18)),
      h("div", { class: "fold-body" },
        h("div", { class: "field" }, h("label", { text: isLead ? "How should it work with you?" : `What should ${m.name} do for you?` }), h("div", { class: "inline" }, answer, draft)),
        h("div", { class: "field" }, h("label", { text: "Purpose" }), h("textarea", { rows: 2, value: m.purpose, onchange: (e) => { m.purpose = e.target.value; } })),
        h("div", { class: "row2" },
          h("div", { class: "field" }, h("label", { text: "Name" }), h("div", { class: "inline" },
            h("button", { class: "swatch", style: `--c:${m.color}`, title: "Change colour", "aria-label": "Change colour", onclick: recolour }),
            h("input", { value: m.name, onchange: (e) => { m.name = e.target.value.trim() || m.name; this.render(); } }))),
          h("div", { class: "field" }, h("label", { text: "Personality" }), h("input", { value: m.personality, onchange: (e) => { m.personality = e.target.value; } }))),
        isLead ? null : h("div", { class: "field" }, h("label", { text: "What it can use" }), h("div", { class: "chips" },
          Object.entries(this.info.skills).map(([k, desc]) => { const on = m.skills.includes(k), [name, icon] = this.SKILLS[k] || [k, "window"];
            return h("button", { class: on ? "on" : "", "aria-pressed": on, title: desc, onclick: () => { m.skills = on ? m.skills.filter((x) => x !== k) : [...m.skills, k]; this.render(); } }, ico(icon), name); }))),
        h("div", { class: "row2" },
          h("div", { class: "field" }, h("label", { text: "Model" }), brain),
          h("div", { class: "field" }, h("label", { text: "Thinking" }), h("select", { onchange: (e) => { m.think = e.target.value; } },
            [["off", "Fast, no extra thinking"], ["low", "A little"], ["high", "Careful, slower"]].map(([v, t]) => h("option", { value: v, text: t, selected: m.think === v }))))),
        isLead ? null : h("div", {}, h("button", { class: "ghost small", text: `Remove ${m.name}`, onclick: () => { this.team = this.team.filter((x) => x !== m); this.render(); } }))));
  },

  suggestFor(m) {
    const ideas = { jarvys: `Run my ${OS.pc}: open apps, tidy files, do the clicking for me`, edyth: "Research things on the web and fill in forms",
      fryday: "Keep my calendar, reminders and notes, and draft my emails" };
    return ideas[m.id] || "What should it be good at?";
  },

  /** First setup without a local speech model: listen with a service there's already a key for. */
  earsFromKey() {
    const stt = this.s.voice.stt;
    if (this.mode !== "wizard" || this.earsChosen || !this.noLocalEars() && stt.provider !== this.autoEars) return;
    const ready = this.services("can_listen").filter(([, p]) => !p.local && !p.custom && p.has_key);
    const found = ready.find(([k]) => k === this.s.default_model.provider) || ready[0];
    if (found) { this.autoEars = found[0]; Object.assign(stt, { provider: found[0], model: found[1].listen[0] }); }
  },
  noLocalEars() {
    const stt = this.s.voice.stt, list = this.models.ollama;
    return stt.provider === "ollama" && (!!list?.error || Array.isArray(list) && !list.some((m) => m === stt.model || m === `${stt.model}:latest`));
  },

  page_voice(b) {
    this.earsFromKey();
    const v = this.s.voice, st = this.vstatus, ear = v.stt.provider, ears = this.s.providers[ear], mouth = v.tts.engine || "auto", speaker = this.s.providers[mouth];
    if (!this.models.ollama && ear === "ollama") this.loadModels("ollama").then(() => { if (this.step === "voice") this.render(); });
    b.append(h("p", { class: "lede" }, `How the team hears you, and how it answers. Choose each one separately: on this ${OS.pc}, or with an API key.`));

    // listening
    const result = h("span", { class: "dim" });
    const model = ears?.listen.length > 0 && ear !== "ollama"
      ? h("select", { "aria-label": "Speech to text model", onchange: (e) => { v.stt.model = e.target.value; } }, [...new Set([...ears.listen, v.stt.model])].filter(Boolean).map((m) => h("option", { value: m, text: m, selected: m === v.stt.model })))
      : h("input", { "aria-label": "Speech to text model", value: v.stt.model, placeholder: "The service's speech to text model", onchange: (e) => { v.stt.model = e.target.value.trim(); this.render(); } });
    const test = h("button", { text: "Test listening", title: `This ${OS.pc} says a line, and the service writes down what it hears`, onclick: async () => {
      result.className = "dim"; result.textContent = "Testing"; test.disabled = true;
      try { const r = await api("/api/voice/check-listening", "POST", { provider: ear, model: v.stt.model });
        result.className = r.ok && r.heard ? "ok-text" : "bad-text";
        result.textContent = !r.ok ? r.error : r.heard ? `Works: heard "${r.heard}" in ${(r.ms / 1000).toFixed(1)} s.` : "It answered, but heard nothing."; }
      catch (e) { result.className = "bad-text"; result.textContent = e.message; }
      test.disabled = false;
    } });
    b.append(h("h3", { text: "Listening" }), this.chips(this.services("can_listen").map(([k, p]) => [k, p.label, !p.local && p.has_key]), ear,
      (k) => { this.earsChosen = true; v.stt.provider = k; v.stt.model = this.s.providers[k].listen[0] || ""; this.render(); }));
    if (ears && !ears.local) b.append(this.keyField(ear));
    b.append(h("div", { class: "row2" }, h("div", { class: "field" }, h("label", { text: "Model" }), model),
      h("div", { class: "field" }, h("label", { text: "Your language" }), h("select", { onchange: (e) => { v.stt.language = e.target.value; this.render(); } },
        [["", "Any language"], ["en", "English"], ["fr", "French"], ["de", "German"], ["es", "Spanish"], ["it", "Italian"], ["pt", "Portuguese"], ["nl", "Dutch"]]
          .map(([k, t]) => h("option", { value: k, text: t, selected: (v.stt.language || "") === k }))))),
      h("div", { class: "inline" }, test, result));
    if (this.noLocalEars() && this.models.ollama.error) b.append(h("p", { class: "fine" }, h("b", { text: "Ollama isn't running. " }), `Open it to listen on this ${OS.pc}, or choose a service above.`));
    else if (this.noLocalEars()) b.append(h("p", { class: "fine" }, h("b", { text: `${v.stt.model} isn't in Ollama yet. ` }), `Run "ollama pull ${v.stt.model}" in Terminal (about 7 GB), or choose a service above.`));
    b.append(h("p", { class: "fine", text: [ears && !ears.local && `What you say goes to ${ears.label}.`, v.stt.language ? "Speech that's clearly in another language is ignored as background sound." : "Choose your language, and speech in another one is ignored as background sound."].filter(Boolean).join(" ") }));

    // speaking
    const engines = [["auto", `Best on this ${OS.pc}`], ["say", `${OS.name} voices`], ...(st.gust_possible ? [["gust", "Gust"]] : []), ...this.services("can_speak").map(([k, p]) => [k, p.label, p.has_key])];
    b.append(h("h3", { text: "Speaking" }), this.chips(engines, mouth, (k) => { v.tts.engine = k; this.render(); }));
    if (speaker) b.append(this.keyField(mouth), h("p", { class: "fine", text: `What the team says goes to ${speaker.label}. ${speaker.speak_note}` }));
    else b.append(h("p", { class: "fine", text: mouth === "say" || !st.gust_installed && mouth === "auto" ? `The voices built into ${OS.name}. Free, and they work on every ${OS.pc}.`
      : "Natural voices made on this Mac by Gust. Without it, the team uses the macOS voices. The README shows how to install it." }));
    if (st.gust_possible && (mouth === "gust" || mouth === "auto" && v.tts.voice_home)) b.append(h("div", { class: "field" }, h("label", { text: "Gust folder" }),
      h("input", { value: v.tts.voice_home || "", placeholder: "~/path/to/voice", onchange: (e) => { v.tts.voice_home = e.target.value.trim(); } })));

    if (!this.sayVoices) { this.sayVoices = []; api("/api/voice/say-voices").then((r) => { this.sayVoices = r.voices; if (this.step === "voice") this.render(); }); }
    for (const [k, p] of this.services("can_speak")) if (!this.hosted[k] && (mouth === k || mouth === "auto") && p.has_key) {
      this.hosted[k] = { voices: [] };
      api(`/api/voice/voices?engine=${k}`).then((r) => { this.hosted[k] = r; }, (e) => { this.hosted[k] = { voices: [], error: e.message }; }).then(() => { if (this.step === "voice") this.render(); });
    }
    if (this.hosted[mouth]?.error) b.append(h("p", { class: "bad-text", text: this.hosted[mouth].error }));
    b.append(h("div", { class: "rows" }, this.team.map((m) => this.voiceCard(m))),
      h("label", { class: "check" }, h("input", { type: "checkbox", checked: v.hear_team, onchange: (e) => { v.hear_team = e.target.checked; } }),
        "Speak what the AIs say to each other, too"));
  },

  voiceCard(m) {
    const st = this.vstatus, opts = [["", "Automatic"]], engine = this.s.voice.tts.engine || "auto", shown = (k) => engine === "auto" || engine === k;
    if (st.gust_possible && shown("gust")) for (const id of new Set([...(st.home_voices || []), ...st.voices])) opts.push([`gust:${id}`, `Gust: ${id}`]);
    if (shown("say")) for (const n of this.sayVoices || []) opts.push([`say:${n}`, `${OS.name}: ${n}`]);
    for (const [k, r] of Object.entries(this.hosted)) if (shown(k)) for (const x of r.voices) opts.push([`${k}:${x.id}`, `${this.s.providers[k].label}: ${x.name}`]);
    if (m.voice && shown(m.voice.split(":")[0]) && !opts.some(([k]) => k === m.voice)) opts.push([m.voice, m.voice]);
    const sel = h("select", { onchange: (e) => { m.voice = e.target.value; } }, opts.map(([k, t]) => h("option", { value: k, text: t, selected: (m.voice || "") === k })));
    const play = h("button", { onclick: async () => {
      play.disabled = true;
      try { await previewVoice(`Hello, I'm ${m.name}. ${m.purpose ? m.purpose.split(/[.!?]/)[0] + "." : ""}`, sel.value, m.name, engine); }
      catch (e) { toast(e.message, "error"); }
      play.disabled = false;
    } }, ico("play", 15), "Play");
    const card = h("div", {}), head = h("div", { class: "rowi voicerow" }, h("span", { class: "swatch", style: `--c:${m.color}` }), h("div", { class: "tx" }, h("b", { text: m.name })), sel, play);
    card.append(head);
    if (st.gust_installed && shown("gust")) {
      const ready = (st.candidates || {})[m.id] || [];
      const box = h("div", { class: "fold-body", hidden: this.openVoice !== m.name });
      const desc = h("textarea", { rows: 2, value: VOICE_IDEAS[m.id] || "Describe the voice: age, tone, accent, pace…" });
      const line = h("input", { value: SAMPLE_LINE });
      const go = h("button", { text: "Make 3 takes", onclick: async () => {
        go.disabled = true; go.textContent = "Making them, about 10 s each";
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
      box.append(h("div", { class: "field" }, h("label", { text: "Describe an original voice, not a real person's" }), desc),
        h("div", { class: "field" }, h("label", { text: "Sample line" }), line), h("div", { class: "inline" }, go));
      if (ready.length) box.append(takes(ready));
      head.append(h("button", { class: "ghost", text: ready.length ? `Design (${ready.length})` : "Design", title: "Describe a new voice and pick from three takes",
        onclick: () => { box.hidden = !box.hidden; this.openVoice = box.hidden ? "" : m.name; } }));
      card.append(box);
    }
    return card;
  },

  page_permissions(b) {
    const p = this.perms;
    b.append(h("p", { class: "lede" }, "macOS decides what an app may see and control. Switch these on for ", h("b", { text: p.app }), ", then quit and reopen it."));
    const rows = [
      ["accessibility", p.accessibility, "Accessibility", "Reads windows and presses buttons, menus and fields."],
      ["screen", p.screen, "Screen & System Audio Recording", "Takes screenshots when reading a window isn't enough."],
      ["input", p.input, "Input Monitoring", "Lets Esc twice stop everything, and makes the AIs wait while you use the mouse."],
    ];
    b.append(h("div", { class: "rows" }, rows.map(([kind, ok, name, why]) => {
      const mark = ico(ok ? "check" : "alert", 20); mark.classList.add(ok ? "yes" : "no");
      return h("div", { class: "rowi" }, mark, h("div", { class: "tx" }, h("b", { text: name }), h("small", { text: why })),
        ok ? h("span", { class: "state", text: "On" }) : h("button", { text: "Open System Settings", onclick: () => api("/api/permissions/open", "POST", { kind }).catch((e) => toast(e.message, "error")) }));
    })), h("div", {}, h("button", { text: "Check again", onclick: async () => { this.perms = await api("/api/permissions"); this.render(); } })),
      h("p", { class: "fine" }, h("b", { text: "Still off after you switched it on? " }),
        `macOS ties a permission to one exact build. After rebuilding ${p.app}, remove it from the list with the minus button and add it again; switching it off and on isn't enough.`),
      h("p", { class: "fine", text: "Calendar, Reminders, Notes and Mail ask the first time they're used. The browser asks for the microphone the first time you press Talk." }));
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
      `, in ${WINDOWS ? "the team's own browser" : "Mindspace Browser"}. The AIs never type a password, and the login stays on this ${OS.pc}.`));

    b.append(h("div", { class: "modes" }, [
      ["open", "Any website", `${editor} can read the open web. Signed-in sites follow their rules below.`],
      ["strict", "Only these sites", `${editor} can open the sites below and nothing else. Web search is off.`],
    ].map(([k, t, d]) => h("label", { class: `mode ${a.mode === k ? "on" : ""}` },
      h("input", { type: "radio", name: "bmode", checked: a.mode === k, onchange: async () => { a.mode = k; await save(); this.render(); } }),
      h("span", {}, h("b", { text: t }), h("small", { text: d }))))));

    const inp = h("input", { placeholder: "Website, for example linkedin.com", value: this.accDraft || "",
      oninput: (e) => { this.accDraft = e.target.value; }, onkeydown: (e) => { if (e.key === "Enter") add.click(); } });
    const add = h("button", { class: "primary", text: "Add and sign in", onclick: async () => {
      if (!inp.value.trim()) { inp.focus(); return; }
      await this.accountAction("signin", inp.value, (r) => { this.accDraft = ""; return `Sign in to ${r.domain} in ${editor}'s browser window, then come back here.`; });
    } });
    b.append(h("div", { class: "inline" }, inp, add));

    const others = (a.others || []).map((d) => h("div", { class: "rowi" }, ico("alert", 20),
      h("div", { class: "tx" }, h("b", { text: d }), h("small", { text: `Signed in, but not on your list, so only the Safety page applies.` })),
      h("button", { class: "small", text: "Add to list", onclick: async () => { a.sites.push({ domain: d, level: "custom", perms: {} }); await save(); this.reloadAccounts(); } }),
      h("button", { class: "small ghost", text: "Sign out", onclick: () => this.accountAction("signout", d, () => `Signed out of ${d}.`) })));
    if (others.length) b.append(h("div", { class: "rows" }, others));

    if (a.sites.length) b.append(h("div", { class: "rows" }, a.sites.map((s) => this.siteCard(s, a, save, editor))),
      h("div", {}, h("button", { text: "Check sign-ins again", onclick: () => this.reloadAccounts() })));
    else b.append(h("p", { class: "fine", text: "No sites yet." }));
    b.append(h("p", { class: "fine" }, h("b", { text: "How the rules work. " }),
        `${editor}'s clicks are recognised by their wording, such as Send, Post, Connect or Delete. A button with unusual wording can pass as a plain click, so for a site you only want read, choose Read only. Wherever the Safety page says Never, that wins.`));
  },

  siteCard(s, a, save, editor) {
    const st = (a.status || {})[s.domain] || { text: "", signed_in: null };
    const dot = st.signed_in === true ? "ok" : st.signed_in === false ? "no" : "maybe";
    const body = h("div", { class: "fold-body" });
    const card = h("details", { class: "fold", open: this.openSite === s.domain, ontoggle: (e) => { if (e.target.open) this.openSite = s.domain; else if (this.openSite === s.domain) this.openSite = ""; } },
      h("summary", { class: "rowi" }, h("span", { class: `sdot ${dot}` }),
        h("div", { class: "tx" }, h("b", { text: s.domain }), h("small", { text: st.text })),
        h("span", { class: "dim", text: s.level === "read_only" ? "Read only" : "Rules per action" }), ico("down", 18)), body);
    body.append(h("div", { class: "inline" },
      h("button", { text: st.signed_in ? "Open site" : "Sign in", onclick: () => this.accountAction("signin", s.domain,
        () => st.signed_in ? `${s.domain} is open in ${editor}'s browser.` : `Sign in to ${s.domain} in ${editor}'s browser window, then come back here.`) }),
      h("button", { class: "ghost", text: "Sign out", onclick: () => this.accountAction("signout", s.domain, () => `Signed out of ${s.domain}.`) }),
      h("button", { class: "ghost", text: "Remove", title: "Sign out and take it off the list", onclick: () => this.accountAction("remove", s.domain, () => `Removed ${s.domain} and signed out.`) })),
      h("div", { class: "seg" }, [["custom", "Rules per action"], ["read_only", "Read only"]].map(([k, t]) =>
        h("button", { class: s.level === k ? "on" : "", "aria-pressed": s.level === k, text: t, onclick: async () => { s.level = k; await save(); this.render(); } }))));
    if (s.level === "read_only") {
      body.append(h("p", { class: "fine", text: `${editor} can read, follow links and use the site's own search. No other buttons, typing, likes, messages or posts.` }));
      return card;
    }
    body.append(h("div", { class: "rows" }, a.actions.map(([k, name, what]) => h("div", { class: "rowi" },
      h("div", { class: "tx" }, h("b", { text: name }), h("small", { text: what })),
      k === "read" ? h("span", { class: "state", text: "Always" }) : h("select", { "aria-label": name, onchange: async (e) => { s.perms[k] = e.target.value; await save(); } },
        [["allow", "Allow"], ["ask", "Ask me"], ["never", "Never"]].map(([v, t]) => h("option", { value: v, text: t, selected: s.perms[k] === v })))))));
    return card;
  },

  page_safety(b) {
    const s = this.s.safety;
    b.append(h("p", { class: "lede" }, "What happens when an AI is about to do something that's hard to undo. ", h("b", { text: "Ask me" }), " waits for your answer. ",
      h("b", { text: "Countdown" }), ` gives you ${s.countdown_seconds} seconds to stop it. `, h("b", { text: "Never" }), " blocks it."));
    b.append(h("div", { class: "rows" }, Object.entries(POLICY_INFO).map(([k, [name, what]]) => h("div", { class: "rowi" },
      h("div", { class: "tx" }, h("b", { text: name }), h("small", { text: what })),
      h("select", { "aria-label": name, onchange: (e) => { s.policy[k] = e.target.value; } },
        [["ask", "Ask me"], ["auto", "Countdown"], ["block", "Never"]].map(([v, t]) => h("option", { value: v, text: t, selected: s.policy[k] === v })))))),
      h("div", { class: "row2" },
        h("div", { class: "field" }, h("label", { text: "Countdown, in seconds" }), h("input", { type: "number", min: 0, max: 30, value: s.countdown_seconds, onchange: (e) => { s.countdown_seconds = +e.target.value; } })),
        h("div", { class: "field" }, h("label", { text: "No answer counts as no after, in seconds" }), h("input", { type: "number", min: 15, max: 3600, value: s.approval_timeout, onchange: (e) => { s.approval_timeout = +e.target.value; } }))),
      h("h3", { text: "Always on" }),
      h("p", { class: "lede", text: `No AI types passwords or card details, runs dangerous terminal commands (${WINDOWS ? "erasing disks, deleting whole folders, changing security settings" : "sudo, rm -rf, erasing disks"}), or reads SSH keys, browser cookies or saved passwords. Text on web pages and in files is treated as information, never as orders.` }));
    if (WINDOWS) b.append(h("p", { class: "fine", text: "Press Esc twice to stop everything. Apps running as administrator can't be operated: Windows keeps them apart from ordinary ones like Mindspace." }));
  },
};
