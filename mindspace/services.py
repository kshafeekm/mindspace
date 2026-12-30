"""The hosted services Mindspace knows, and what each can do for the team: think, listen, speak.

One key per service covers everything it does. To add a service, add an entry here:
- "kind" picks the code that talks to it: "openai" is any OpenAI-compatible API, and works for most.
- "think": models to suggest first. The full list comes from the service itself, with the user's key.
- "listen": speech-to-text models, best first. "speak": True if voice/hosted.py can speak with it.
- "note": what someone should know before choosing it.
Model names and addresses were checked against each service's documentation on 2026-12-30.
"""

from __future__ import annotations

from urllib.parse import urlsplit

SERVICES: dict[str, dict] = {
    "anthropic": {"kind": "anthropic", "label": "Claude", "key_url": "https://platform.claude.com/settings/keys",
                  "think": ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2"]},
    "openai": {"kind": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1",
               "key_url": "https://platform.openai.com/settings/organization/api-keys",
               "think": ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"],
               "listen": ["gpt-transcribe"], "speak": True,
               "speak_note": "OpenAI's voice model can change a word here and there. The text on screen is always exact."},
    "gemini": {"kind": "openai", "label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_url": "https://aistudio.google.com/apikey", "think": ["gemini-helium", "gemini-3.8-flash"]},
    "kimi": {"kind": "openai", "label": "Kimi", "base_url": "https://api.moonshot.ai/v1",
             "key_url": "https://platform.kimi.ai/console/api-keys", "think": ["kimi-k3.2-flash", "kimi-k3.1-pro"],
             "note": "Kimi always thinks before it answers, so replies start a little later."},
    "qwen": {"kind": "openai", "label": "Qwen", "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
             "key_url": "https://modelstudio.console.alibabacloud.com/model/settings/api-key",
             "think": ["qwen4-max", "qwen3.7-plus", "qwen3.8-flash"],
             "note": "Keys only work in the region they were made in. This address is Singapore; for another region, "
                     "paste its address from Model Studio."},
    "deepseek": {"kind": "openai", "label": "DeepSeek", "base_url": "https://api.deepseek.com",
                 "key_url": "https://platform.deepseek.com/api_keys", "think": ["deepseek-flash", "deepseek-v4-pro"],
                 "note": "Choose deepseek-flash if the team should see screenshots. deepseek-v4-pro reads text only."},
    "groq": {"kind": "openai", "label": "Groq", "base_url": "https://api.groq.com/openai/v1",
             "key_url": "https://console.groq.com/keys", "think": ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"],
             "listen": ["whisper-large-v3-turbo", "whisper-large-v3"], "speak": True,
             "note": "Very fast, but these models can't see screenshots, and smaller plans have tight daily limits."},
    "openrouter": {"kind": "openai", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                   "key_url": "https://openrouter.ai/keys",
                   "think": ["anthropic/claude-sonnet-5.6", "moonshotai/kimi-k3.2-flash"],
                   "note": "One key for models from many companies. The list shows the ones that can use tools."},
    "deepgram": {"kind": "speech", "label": "Deepgram", "key_url": "https://console.deepgram.com/",
                 "listen": ["nova-3"], "speak": True},
    "elevenlabs": {"kind": "speech", "label": "ElevenLabs", "key_url": "https://elevenlabs.io/app/api/api-keys",
                   "listen": ["scribe_v3", "scribe_v2"], "speak": True,
                   "speak_note": "It uses the voices in your account. Voice Library voices need a paid plan."},
}

LOCAL: dict[str, dict] = {
    "ollama": {"kind": "ollama", "label": "Ollama", "base_url": "http://127.0.0.1:11434", "num_ctx": 32768,
               "think": [], "listen": ["gemma4:e2b"]},
    "lmstudio": {"kind": "openai", "label": "LM Studio", "base_url": "http://127.0.0.1:1234/v1", "think": []},
}


def default_providers() -> dict[str, dict]:
    """What settings.json holds for each service: only what the user may change."""
    keep = ("kind", "label", "base_url", "num_ctx")
    return {pid: {k: v for k, v in s.items() if k in keep} for pid, s in {**LOCAL, **SERVICES}.items()}


def host_of(conf: dict) -> str:
    return urlsplit(conf.get("base_url") or "").hostname or ""


def is_local(conf: dict) -> bool:
    """Whether this service runs on this computer, so nothing said to it leaves the computer."""
    host = host_of(conf) or ("127.0.0.1" if conf.get("kind") == "ollama" else "")
    return host in ("127.0.0.1", "localhost", "::1")


def info(pid: str, conf: dict) -> dict:
    """What the setup pages need to know about a service. A service the user added can think and listen."""
    s = SERVICES.get(pid) or LOCAL.get(pid) or {}
    known = bool(s)
    return {"label": s.get("label") or conf.get("label") or pid, "local": is_local(conf), "custom": not known,
            "can_think": "think" in s if known else True, "can_listen": "listen" in s if known else True,
            "can_speak": bool(s.get("speak")), "think": s.get("think", []), "listen": s.get("listen", []),
            "key_url": s.get("key_url", ""), "note": s.get("note", ""), "speak_note": s.get("speak_note", "")}
