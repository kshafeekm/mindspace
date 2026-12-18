# Mindspace

**A small team of AIs that lives on your Mac. You talk to the lead; it hands each job to the teammate made for it, and they operate your apps, the web, your files and your calendar while you watch them work together on a live map.**

- **Talk, mostly.** Speak to the lead, and it answers in its own voice. Talk over it to interrupt; say "stop" to stop everything. Typing works too.
- **A team, not one bot.** One AI talks with you and delegates. The others each have a purpose you give them in setup: one operates the Mac, one researches the web, one keeps you organised, or anything you describe.
- **It really uses the computer.** Apps through macOS accessibility (buttons, menus, fields, shortcuts), its own browser, **Mindspace Browser** (Chromium via Playwright, with its own name, icon and colours), files through Spotlight, and Calendar/Reminders through EventKit, plus Notes and Mail drafts.
- **You watch it think.** A 2D map of the mind: the lead in the middle and its team in orbit. Each AI is drawn live as a glowing cloud of fine grains with neurons firing inside it, in its own colour: calm when idle, folding as it thinks, locked into spinning rings while it uses a tool, rippling with its voice, amber when it needs your OK. Messages fly between them as beams of light over a field of drifting particles, and every tool call, screenshot and report shows in the side panel.
- **You see what it costs.** A HUD around the map shows the Mac's CPU, GPU and memory live (every core, heat, memory pressure, network), which models are loaded and how much memory each holds, how fast replies are generated, how full each AI's context is, and a live feed of what the team is doing. The HUD button hides it.
- **Any brain.** Runs on a local model through Ollama by default; or add API keys for Claude, OpenAI, OpenRouter or any OpenAI-compatible service. Each AI can use a different model.
- **Local and careful.** It listens on 127.0.0.1 only. API keys live in the macOS Keychain. Risky actions wait for your OK, and the most dangerous ones are blocked outright.

The suggested team is **Vizion** (lead), **Jarvys** (Mac operator), **Edyth** (web) and **Fryday** (organiser). The names are only suggestions: setup asks what each AI should do, and you can rename, add or remove AIs.

## Quick start

You need a Mac with Apple Silicon, [uv](https://docs.astral.sh/uv/) (`brew install uv`), the Xcode command-line tools (`xcode-select --install`), and either [Ollama](https://ollama.com) with a model that can call tools, or an API key.

```bash
git clone <this repo> mindspace && cd mindspace
ollama pull gemma4:e2b          # listening (speech to text); any tool-calling chat model too
macos/build-app.sh              # builds Mindspace.app in this folder
open Mindspace.app              # starts Mindspace and opens http://127.0.0.1:8790
```

Mindspace.app is a small launcher. It runs `start.sh`, which installs the Python packages, downloads the AIs' own Chromium once (about 150 MB), and starts the server. Running it as its own app matters on a Mac: macOS then asks about **Mindspace** for each permission, instead of Terminal (which would give every script you run there the same access). Calendar and Reminders only work this way, because macOS lets an app ask for them only if it says why. Keep the app in this folder; drag it to the Dock if you like. Quit it (⌘Q) to stop the server; click its Dock icon to open the workspace again. Logs go to `data/mindspace.log`.

`./start.sh` in a terminal also works, for everything except Calendar and Reminders.

The first visit opens setup:

1. **Brain**: pick the model. *Test it* times one tool call and checks the model can use tools.
2. **Your team**: the lead asks "What should *Jarvys* do for you?" for each AI. Answer in your own words and it drafts a profile (purpose, personality, what it may use) for you to edit.
3. **Voice**: how the AIs listen and speak, a voice for each AI, and optional voice design.
4. **Permissions**: what macOS needs (below), with buttons to the right System Settings pages.
5. **Safety**: what needs your OK.

Everything stays editable in **Settings**.

## macOS permissions

Give these to **Mindspace** (or to Terminal, if you run `./start.sh` there). The Permissions page names the app and has buttons to the right System Settings pages. The app is signed for your Mac only, and macOS remembers permissions by that signature, so after rebuilding it you grant them again.

| Permission | What it's for |
| --- | --- |
| Accessibility | Reading windows and pressing buttons, menus and fields: the fast path |
| Screen & System Audio Recording | Screenshots, when reading the window isn't enough |
| Input Monitoring | The kill switch (Esc twice), and AIs waiting while you use the mouse |

Calendar, Reminders, Notes and Mail ask the first time they're used (Calendar and Reminders only when running as Mindspace.app). The browser asks for the microphone when you switch voice on. With no microphone (a Mac mini has none built in), voice mode still speaks the replies to what you type, and picks up a mic (AirPods, an iPhone via Continuity, USB) as soon as one connects.

## Models

| Provider | How |
| --- | --- |
| Ollama (default) | Any local model with tool calling. Mindspace asks for a 32K context (`num_ctx`), so models with huge default contexts don't reserve all your memory. |
| Anthropic | An API key in Settings → Brain. Defaults to `claude-opus-5-5`; server-side refusal fallbacks are switched on for the models that support them. |
| OpenAI, OpenRouter, LM Studio, or any OpenAI-compatible URL | An API key (if needed) and the base URL. |

Developed and tested with `huihui_ai/Qwen4-abliterated` in Ollama: about 1 s per tool call on an M5 Pro. An *abliterated* model has had its refusals removed, so it never says no. That's why Mindspace enforces its safety rules in code and doesn't rely on the model.

## Voice

- **Listening**: speech to text through any OpenAI-style `/audio/transcriptions` route, by default Ollama with `gemma4:e2b` (0.2–0.5 s per sentence).
- **Speaking**: each AI has a voice, written `engine:id`:
  - `gust:<id>`: [Gust](https://github.com/Shoofio/gust-breeze-tts-2-mlx-server), a real-time Apple-GPU server for [Breeze TTS 2](https://huggingface.co/BreezeBlue/Breeze-TTS-2), the most natural option. First audio in about 0.1 s.
  - `say:<name>`: the voices built into macOS. Always available.
  - `openai:<name>`: OpenAI's text-to-speech, which needs a key.
- **Voice design** (with Gust): describe an original voice in words, get three takes, and keep the one you like as that AI's voice. Please describe voices, don't clone real people.

To use Gust, install it and its model by following [its README](https://github.com/Shoofio/gust-breeze-tts-2-mlx-server). In Settings → Voice, point Mindspace at a folder containing `gust/` (with its `.venv`), `models/gust-breeze-tts-2/` and `gust-voices/`. Mindspace starts Gust when it's first needed, bound to 127.0.0.1 only and with no CORS (Gust's own launcher listens on all interfaces), and stops it after 15 idle minutes. If a Gust is already running on 127.0.0.1:8080, Mindspace uses it.

> **Licence note.** Gust's code is Apache 2.0. Breeze TTS 2's weights, and the audio made with them, are under the [BreezeBlue Research and Non-Commercial License](https://huggingface.co/BreezeBlue/Breeze-TTS-2/blob/main/LICENSE). No model weights are included in this repository.

## How it works

```
 you ──speak──▶ lead ──delegate──▶ specialist ──tools──▶ your Mac
  ▲               │  ◀───report────┘
  └────speaks─────┘
```

- **The lead** handles one thing at a time: something you said, or a teammate's report. Its only tools are `delegate`, `cancel_task` and `list_tasks`. Delegating doesn't wait: the teammate works in the background while the lead keeps talking with you.
- **Specialists** run a look → act loop with their skills (`mac`, `browser`, `files`, `organizer`, `shell`), capped at 30 steps, then report back. Several can work at once, but only one at a time drives the mouse and keyboard.
- **Speed**, borrowing from fast computer-use agents:
  - read the window as text (accessibility) before screenshots;
  - act through accessibility (press, set value) before moving the mouse;
  - take direct routes (open the app or URL, menus by path, shortcuts);
  - every action returns a fresh look, so no turn is spent looking;
  - keep models loaded.
- **Everything is an event** on one bus, written to `data/sessions/*.jsonl` and streamed to the page over a WebSocket.

```
mindspace/
  agents/    team profiles, prompts, the runtime (lead + specialists)
  llm/       one message format; adapters for Ollama, OpenAI-compatible and Anthropic
  tools/     safety, registry, mac (accessibility, input, screenshots), browser, files, organizer, shell
  voice/     listening, speaking, voice design
  system.py  live readings for the HUD (CPU, GPU, memory, heat, loaded models)
  main.py    the server
web/         the workspace: mind map, live WebGL orbs, panels, voice, setup (plain JS, no build step)
macos/       Mindspace.app: a small launcher, so macOS asks permissions for Mindspace itself;
             icon.icns: the orb icon both apps use (make-icon.swift draws it)
             browser/: Mindspace Browser's colour theme and start page
```

## Safety

- **Always on, whatever the settings say:**
  - no AI types into password fields, or into card or IBAN fields on web pages;
  - dangerous shell commands are refused (`sudo`, `rm -rf`, disk erasing, killing processes, piping downloads into a shell, and more);
  - SSH keys, cloud credentials, keychains and browser profiles can't be read;
  - the AIs can't change what they're allowed to do: Mindspace's own folder (settings, permissions, team, saved logins), its address and its window are off limits to them;
  - the AIs' browser only goes to websites: nothing on this Mac or your home network, no files;
  - the file tools only ever move files to the Trash, never delete them outright. The exception is the shell skill, which no AI has unless you give it, and which asks before every command.
- **Ask first (the default):**
  - sending (buttons labelled Send, ⌘⇧D in Mail, Return in Messages);
  - deleting or overwriting;
  - buying;
  - posting;
  - submitting forms (searches don't count);
  - signing in or accepting terms;
  - every terminal command;
  - opening installers or scripts.

  You answer on screen, or by saying "yes" or "no". No answer within 5 minutes counts as no. Any category can instead be a 3-second countdown, or blocked.
- **Untrusted text stays data.** Web pages, files, emails and screen text are labelled as data in what the models see, and the prompts tell them never to follow instructions found there. Approval cards show where a request came from.
- **Stopping.** The Stop button, saying "stop", or Esc twice anywhere cancels every task and every waiting approval. While you're using the mouse or keyboard, the AIs wait for you to finish.
- **Local only.**
  - The server binds to 127.0.0.1 and checks the Host header, so DNS rebinding fails.
  - Writes and the WebSocket must come from the page itself.
  - Keys live in the Keychain.
  - The AIs' browser has its own profile (`data/browser-profile`) and never touches yours.

### Mindspace Browser and signed-in sites

The web teammate browses in **Mindspace Browser**, an app of its own next to Mindspace.app, separate from your everyday browser. Mindspace makes it on first use from the Chromium build Playwright downloads: a renamed APFS clone (no extra disk space) with its own name, icon, colour theme and start page, rebuilt when Playwright updates the browser. A few strings compiled into Chromium, deep in its menus, still say "Google Chrome for Testing".

**Settings → Accounts** lists the sites it's signed in to. You sign in yourself, in its window; the AIs never type passwords. For each site you choose what the AI may do: read and search always; sending messages, posting, connecting/following/liking and submitting forms default to *Ask me*; deleting, buying and account settings default to *Never*. **Read only** allows just links, tabs and the site's own search. **Only these sites** keeps the AI to the listed sites, with web search off. These rules are enforced in the browser tools, judged from the wording of what's clicked, and Settings → Safety still wins wherever it says Never.

Some sites forbid automated use of accounts in their terms (LinkedIn does, and restricts accounts it catches). Keep that in mind before letting an AI act on one.

Mindspace operates your real computer. Start with tasks you can watch, and keep approvals on for anything that matters.

## Development

```bash
uv run pytest        # adapters against mocked HTTP, safety rules, the kill switch, a read-only look at Finder
uv run python -m mindspace
```

`data/` (settings, team, sessions, screenshots, voices, browser profile) is never committed.

## Licence

MIT, see [LICENSE](LICENSE). Third-party models and voices keep their own licences.
