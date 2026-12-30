# Security

Mindspace lets language models operate a real computer, so its limits are written in code. It doesn't count on the model to refuse.

## Report a problem privately

Use **Report a vulnerability** on this repository's **Security** tab. Please don't open a public issue for it.

The most useful reports show one of these:

- an AI doing something on the "never" list below;
- a risky action that runs without asking;
- a web page, file or email that gets the team to do something you didn't ask for;
- another website, or another device on the network, reaching Mindspace.

Say what you asked for, which model you used, and what happened. Only the latest version on `main` gets fixes.

## What the AIs can do

Only what the skills you gave each one allow: operate apps, use their own browser, read and write files in your home folder, use Calendar, Reminders and Notes, and draft mail. The terminal is a separate skill that no AI has until you give it.

## What they never do

- Type into password fields, or into card or IBAN fields on web pages.
- Run shell commands on the refused list, such as `sudo`, `rm -rf`, erasing disks, piping a download into a shell, or changing Windows' security settings.
- Read SSH keys, cloud credentials, saved passwords or browser profiles.
- On Windows: operate programs running as administrator, use the Run box, or open network (`\\server`) paths.
- Change what they're allowed to do. Mindspace's own folder, address and window are off limits to them.
- Browse to this computer, your home network or local files.

## What waits for your OK

By default: sending, deleting or overwriting, buying, posting, submitting forms, signing in or accepting terms, terminal commands, scripts that change something, system settings, and opening installers. No answer within 5 minutes counts as no. In Settings → Safety you can change each kind to a 3-second countdown you can stop, or to never. A countdown means it goes ahead unless you act, so think twice before choosing it for terminal commands.

## What this can't promise

- **A model can be fooled.** Web pages, files and screen text are labelled as data and the prompts say never to follow instructions in them. That lowers the risk and doesn't remove it, which is why approvals exist. Read a question before you allow it.
- **Risky buttons are recognised by their wording, in English.** A button with a misleading or unusual label, or in another language, can be missed.
- **Anything already running as you can reach what you can.** Mindspace doesn't protect you from other software on your computer.
- **Hosted services get what they work on.** With an API key for thinking, the text and screenshots a task needs go to that service. With one for listening, the sound of what you say goes there; with one for speaking, the lines the team says do. What runs on your computer stays there.

## How it's kept local

The server listens on 127.0.0.1 only, checks the Host header, and accepts changes only from its own page. API keys are kept in the macOS Keychain or Windows Credential Manager. Sessions, screenshots and logins stay in `data/`, which git ignores.
