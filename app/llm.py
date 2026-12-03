"""Provider-agnostic chat client with fallback across OpenAI-compatible providers.

Configure with LLM_PROVIDERS (comma-separated, tried in order), e.g. "gemini,groq,grok".
Each provider needs its API key env var; model names change often, so set <NAME>_MODEL
(grok and gemini have defaults). Providers marked vision can read photos, but photos are
only sent when LLM_SEND_PHOTOS=1 because free tiers may train on prompts and photos can
show faces and number plates.
"""
import json
import os
import re

import httpx

PRESETS = {
    "grok": {"url": "https://api.x.ai/v1", "key": "XAI_API_KEY", "model": "grok-4", "vision": True},
    "gemini": {"url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "GEMINI_API_KEY",
               "model": "gemini-2.5-flash", "vision": True},
    "groq": {"url": "https://api.groq.com/openai/v1", "key": "GROQ_API_KEY", "model": None, "vision": False},
    "openrouter": {"url": "https://openrouter.ai/api/v1", "key": "OPENROUTER_API_KEY", "model": None, "vision": False},
    "cerebras": {"url": "https://api.cerebras.ai/v1", "key": "CEREBRAS_API_KEY", "model": None, "vision": False},
}


def active(vision: bool = False) -> list[dict]:
    names = [n.strip() for n in os.environ.get("LLM_PROVIDERS", "grok").split(",") if n.strip()]
    out = []
    for name in names:
        p = PRESETS.get(name)
        if not p or not os.environ.get(p["key"]):
            continue
        model = os.environ.get(f"{name.upper()}_MODEL") or p["model"]
        if not model or (vision and not p["vision"]):
            continue
        out.append({"name": name, "url": p["url"], "key": os.environ[p["key"]], "model": model})
    return out


def misconfigured() -> list[str]:
    """Providers that are listed and have a key but cannot be used (e.g. no model set)."""
    names = [n.strip() for n in os.environ.get("LLM_PROVIDERS", "grok").split(",") if n.strip()]
    usable = {p["name"] for p in active()}
    return [n for n in names if n in PRESETS and os.environ.get(PRESETS[n]["key"]) and n not in usable]


def available() -> bool:
    return bool(active())


def photos_allowed() -> bool:
    return os.environ.get("LLM_SEND_PHOTOS") == "1" and bool(active(vision=True))


def _parse_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.DOTALL)  # tolerate prose or code fences around the JSON
    return json.loads(match.group(0) if match else text)


def chat_json(messages: list[dict], vision: bool = False) -> dict:
    """Try each provider in order; raise the last error if all fail."""
    last: Exception = RuntimeError("no LLM provider configured")
    for p in active(vision):
        try:
            resp = httpx.post(
                f"{p['url']}/chat/completions",
                headers={"Authorization": f"Bearer {p['key']}"},
                json={"model": p["model"], "messages": messages, "temperature": 0.2},
                timeout=60,
            )
            resp.raise_for_status()
            return _parse_json(resp.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
            last = e  # rate limit, outage, bad JSON: fall through to the next provider
    raise last
