"""Provider-agnostic chat client with fallback across OpenAI-compatible providers.

Configure with LLM_PROVIDERS (comma-separated, tried in order), e.g. "gemini,groq,grok".
Each provider needs its API key env var; model names change often, so set <NAME>_MODEL
(grok and gemini have defaults). Providers marked vision can read photos, but photos are
only sent when LLM_SEND_PHOTOS=1 because free tiers may train on prompts and photos can
show faces and number plates.

"local" is a model you run yourself (Ollama, llama.cpp, vLLM: anything with an OpenAI-style
/v1 endpoint). Set LOCAL_MODEL, optionally LOCAL_LLM_URL (default Ollama's) and LOCAL_VISION=1.
Nothing leaves your machine, so photos go to a local vision model without the opt-in. For a
no-data-leaves guarantee use LLM_PROVIDERS=local alone: any hosted provider listed after it
is a fallback that WILL receive the data when the local server is down.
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
    "local": {"url": None, "key": None, "model": None, "vision": None},  # resolved from env below
}


def _resolve(name: str) -> dict | None:
    """Return a ready-to-use provider dict, or None if it is not configured."""
    p = PRESETS.get(name)
    if not p:
        return None
    model = os.environ.get(f"{name.upper()}_MODEL") or p["model"]
    if name == "local":
        return {"name": name, "local": True, "key": "", "model": model,
                "url": os.environ.get("LOCAL_LLM_URL", "http://localhost:11434/v1"),
                "vision": os.environ.get("LOCAL_VISION") == "1"} if model else None
    if not os.environ.get(p["key"]) or not model:
        return None
    return {"name": name, "local": False, "key": os.environ[p["key"]], "model": model,
            "url": p["url"], "vision": p["vision"]}


def _names() -> list[str]:
    return [n.strip() for n in os.environ.get("LLM_PROVIDERS", "grok").split(",") if n.strip()]


def active(vision: bool = False) -> list[dict]:
    providers = [_resolve(n) for n in _names()]
    return [p for p in providers if p and (p["vision"] or not vision)]


def misconfigured() -> list[str]:
    """Providers that are listed but cannot be used (e.g. key present but no model set)."""
    usable = {p["name"] for p in active()}
    out = []
    for n in _names():
        p = PRESETS.get(n)
        if not p or n in usable:
            continue
        if n == "local" or os.environ.get(p["key"]):
            out.append(n)
    return out


def available() -> bool:
    return bool(active())


def photos_allowed() -> bool:
    """Photos go to a local vision model freely; to hosted ones only with LLM_SEND_PHOTOS=1."""
    vision = active(vision=True)
    if os.environ.get("LLM_SEND_PHOTOS") == "1":
        return bool(vision)
    return bool(vision) and all(p["local"] for p in vision)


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
                headers={"Authorization": f"Bearer {p['key']}"} if p["key"] else {},
                json={"model": p["model"], "messages": messages, "temperature": 0.2},
                timeout=60,
            )
            resp.raise_for_status()
            return _parse_json(resp.json()["choices"][0]["message"]["content"])
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
            last = e  # rate limit, outage, bad JSON: fall through to the next provider
    raise last
