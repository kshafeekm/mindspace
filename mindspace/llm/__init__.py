"""Pick the right provider for a model choice like {"provider": "ollama", "model": "qwen..."}."""

from __future__ import annotations

from .. import secrets
from ..config import settings
from ..services import SERVICES, host_of
from .anthropic_api import AnthropicAPI
from .base import Message, Provider, ProviderError, Reply, ToolCall, ToolSpec
from .ollama import Ollama
from .openai_compat import OpenAICompat
from .openai_responses import OpenAIResponses

__all__ = ["Message", "Provider", "ProviderError", "Reply", "ToolCall", "ToolSpec", "get", "resolve", "forget"]

_cache: dict[str, tuple[tuple, Provider]] = {}


def get(provider_id: str) -> Provider:
    conf = settings["providers"].get(provider_id)
    if conf is None:
        raise ProviderError(f"No provider called {provider_id!r}. Add it in Settings.")
    key = secrets.get_key(provider_id) if conf["kind"] != "ollama" else None
    fingerprint = (tuple(sorted((k, str(v)) for k, v in conf.items())), key)
    cached = _cache.get(provider_id)
    if cached and cached[0] == fingerprint:
        return cached[1]
    kind = conf["kind"]
    if kind == "ollama":
        p: Provider = Ollama(conf.get("base_url", "http://127.0.0.1:11434"), num_ctx=int(conf.get("num_ctx", 32768)))
    elif kind == "openai":
        url, label = conf.get("base_url", "https://api.openai.com/v1"), conf.get("label") or provider_id
        if host_of({"base_url": url}) == "api.openai.com":
            p = OpenAIResponses(key, url, label)
        else:
            p = OpenAICompat(url, key, label, needs_key=provider_id in SERVICES, suggested=SERVICES.get(provider_id, {}).get("think"))
    elif kind == "anthropic":
        p = AnthropicAPI(api_key=key)
    elif kind == "speech":
        raise ProviderError(f"{conf.get('label') or provider_id} can listen and speak, but can't think for the team.")
    else:
        raise ProviderError(f"Unknown provider kind {kind!r}.")
    _cache[provider_id] = (fingerprint, p)
    return p


def forget(provider_id: str) -> None:
    _cache.pop(provider_id, None)


def resolve(choice: dict | None) -> tuple[Provider, str, str]:
    """(provider, model, provider id) for an AI's model choice, falling back to the default."""
    default = settings["default_model"]
    pid = (choice or {}).get("provider") or default.get("provider")
    model = (choice or {}).get("model") or (default.get("model") if pid == default.get("provider") else "")
    if not pid or not model:
        raise ProviderError("No model is picked yet. Choose one in Settings → Model.")
    return get(pid), model, pid
