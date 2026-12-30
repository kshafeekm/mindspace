# Contributing

Thanks for helping. Small, focused pull requests are the easiest to review. For anything large, open an issue first so we can agree on the approach.

## Set up

```bash
./start.sh --demo      # the interface with a scripted task: no model, no permissions
./start.sh             # the real thing, at http://127.0.0.1:8790
uv run pytest          # the tests; none of them needs a model
```

On Windows it's `start.cmd` instead of `./start.sh`. There, `uv run pytest` also opens Notepad and types in it for a few seconds.

The page is plain JavaScript and CSS in `web/`, with no build step: edit and reload. Python changes need a restart. The demo is the quickest way to see an interface change, because it plays the same events every time.

## Add a tool

A tool is one async function. This one goes in `mindspace/tools/files.py`:

```python
@tool("count_words", "files", "Count the words in a text file.", {"path": {"type": "string"}}, ["path"])
async def count_words(args: dict, ctx: Ctx) -> Result:
    p = _path(args["path"])
    return Result(f"{len(p.read_text(encoding='utf-8', errors='replace').split()):,} words")
```

The arguments are its name, the skill it belongs to, what the model reads to decide when to use it, its arguments, and which of those are required. Every AI with that skill can now use it.

Then:

1. **Give it plain words** in `TOOL_WORDS` in `web/icons.js`, so the page can say "Counting words". A test fails until you do.
2. **If it's hard to undo, ask first.** Call `await ctx.approve("delete", "Move notes.txt to the Trash", detail=path)` before acting. The categories are in `mindspace/config.py`, under `policy`.
3. **Check paths and commands** with `_path` (or `check_path`) and `check_shell`, so the "never" rules hold.
4. **If it moves the mouse or types**, pass `gui=True`. Only one AI drives the screen at a time.
5. **Return what the model needs next**, in a few lines. Label text that came from outside (a page, a file, an email) as data.
6. **Add a test**, including one that shows the risky case asks.
7. **Make it work on both systems**, or say in its result what's missing. Always pass `encoding="utf-8"` when you read or write text.

A new skill needs an entry in `SKILLS` in `mindspace/tools/registry.py`, and its module in `_load_all` just below it.

## Mac and Windows

The tools don't know which system they're on. They call four modules that `mindspace/tools/desktop.py` picks: `ui` (reading and operating windows), `hands` (mouse, keyboard, Esc twice), `screen` and `system` (apps, files, clipboard). `tools/mac_*.py` and `windows/*.py` have the same functions, so if you add one, add it to both. Words like "Trash" and "Recycle Bin" come from `mindspace/host.py`, and in the page from `OS` in `web/icons.js`.

`tests/test_windows.py` runs the Windows code on any computer with stand-ins for the calls into Windows. `tests/test_windows_live.py` runs only on real Windows. GitHub runs the tests on both.

## Add a service

If it works like OpenAI's API, one entry in `mindspace/services.py` is enough to think or listen with it: its address, where to get a key, and the models to suggest. Setup and the key field follow from that.

- **If it asks for less thinking its own way**, add that to `thinking_args` in `mindspace/llm/openai_compat.py`. A server that refuses an option is asked again without it.
- **If it wants its own notes back** in a tool conversation, keep them in `Message.raw`, tagged with the service, so no other service ever sees them.
- **To speak with it**, add it to `mindspace/voice/hosted.py`. The page expects 24 kHz, 16-bit mono sound, sent as it arrives.
- **Test it with a stand-in**, like the ones in `tests/test_services.py` and `tests/test_hosted.py`. Tests never use a real key.

## Add a teammate

You don't need code: Settings → Team, then say what it should do. To change the team new users start with, edit `SUGGESTED` in `mindspace/agents/team.py`. Pick a colour that's easy to tell from the others, since it's how people follow who did what.

## Licence

Mindspace is under the [MIT Licence](LICENSE). By sending a pull request you agree that your contribution is too, and that it's yours to give. If part of it comes from another project, say which one and under what licence.

## Ground rules

- **Safety is enforced in code**, never only in a prompt. A change that loosens a rule needs a clear reason in the pull request.
- **It stays on this computer.** The server binds to 127.0.0.1, and the page loads nothing from the internet.
- **No real people's voices, and no names or lines from films.**
- **Colour means something.** The orbs carry it. Elsewhere the page is neutral, with one blue accent, amber for "needs you" and red for Stop.
- **Never commit `data/`**, and check screenshots for your own files, calendar and email.
