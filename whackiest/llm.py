"""Tiny provider-agnostic LLM client (stdlib only). Every failure returns None: hooks must never block a commit.

Config (env):
  WHACK_LLM_PROVIDER   gemini | groq | openai | ollama   (auto-detected from *_API_KEY if unset)
  WHACK_LLM_API_KEY    key for the chosen provider (or GEMINI_API_KEY / GROQ_API_KEY / OPENAI_API_KEY)
  WHACK_LLM_MODEL      override the default model (provider model names change - check their docs)
  WHACK_LLM_BASE_URL   override the OpenAI-compatible base URL
  WHACK_DEBUG=1        print errors instead of silently falling back
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from typing import Optional

PRESETS = {
    # "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    # "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "ollama": ("http://localhost:11434/v1", "gemma3:270m"),
}
GEMINI_MODEL = "gemini-2.0-flash"

SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b"),
]
KV_SECRET = re.compile(r"(?i)\b(api[_-]?key|secret|token|passw(?:or)?d|authorization)\b(\s*[:=]\s*|\"\s*:\s*\")[^\s\"',]{6,}")


def redact(text: str) -> str:
    for pat in SECRET_PATTERNS:
        text = pat.sub("[REDACTED]", text)
    return KV_SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)


def _config() -> Optional[dict]:
    provider = os.environ.get("WHACK_LLM_PROVIDER", "").lower()
    if not provider:
        for p in ("gemini", "groq", "openai"):
            if os.environ.get(f"{p.upper()}_API_KEY"):
                provider = p
                break
    if not provider:
        return None
    key = os.environ.get("WHACK_LLM_API_KEY") or os.environ.get(f"{provider.upper()}_API_KEY", "")
    if provider != "ollama" and not key:
        return None
    if provider == "gemini":
        return {"provider": "gemini", "key": key, "model": os.environ.get("WHACK_LLM_MODEL", GEMINI_MODEL)}
    base, model = PRESETS.get(provider, (None, None))
    base = os.environ.get("WHACK_LLM_BASE_URL", base)
    model = os.environ.get("WHACK_LLM_MODEL", model)
    if not base or not model:
        return None
    return {"provider": provider, "key": key, "model": model, "base": base}


def available() -> bool:
    return _config() is not None


def _post(url: str, body: dict, headers: dict, timeout: int) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _parse_json(text: str) -> Optional[dict]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else None


def complete_json(system: str, user: str, timeout: int = 15) -> Optional[dict]:
    cfg = _config()
    if not cfg:
        return None
    try:
        if cfg["provider"] == "gemini":
            data = _post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model']}:generateContent",
                {"systemInstruction": {"parts": [{"text": system}]},
                 "contents": [{"role": "user", "parts": [{"text": user}]}],
                 "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}},
                {"x-goog-api-key": cfg["key"]}, timeout)
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        else:
            data = _post(
                f"{cfg['base']}/chat/completions",
                {"model": cfg["model"], "temperature": 0.2, "response_format": {"type": "json_object"},
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
                {"Authorization": f"Bearer {cfg['key']}"} if cfg["key"] else {}, timeout)
            text = data["choices"][0]["message"]["content"]
        return _parse_json(text)
    except Exception as exc:  # noqa: BLE001 - deliberately swallow everything
        if os.environ.get("WHACK_DEBUG"):
            print(f"whack llm error: {exc}", file=sys.stderr)
        return None
