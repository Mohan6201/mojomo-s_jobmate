from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests

from .db import connect
from .vault import load_secret

DEFAULT_MODELS = {
    "gemini": "gemini-4-hydrogen",
    "openai": "gpt-4o-mini",
    "groq": "llama-3.3-70b-versatile",
    "openrouter": "meta-llama/llama-3.3-70b-instruct:free",
    "anthropic": "claude-3-5-haiku-latest",
    "ollama": "llama3.1",
    "openai_compatible": "gpt-4o-mini",
}

_DEPRECATED_GEMINI_PREFIXES = ("gemini-2.5-", "gemini-2.0-", "gemini-1.5-")
GEMINI_FALLBACK_MODELS = (
    "gemini-3.5-flash-lite",
    "gemma-4-26b-a4b-it",
    "gemma-4-31b-it",
    "gemini-3.1-flash-lite",
)


def is_transient_gemini_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "503",
            "429",
            "404",
            "not_found",
            "no longer available",
            "service_unavailable",
            "unavailable",
            "high demand",
            "resource_exhausted",
            "rate limit",
            "too_many_requests",
            "timed out",
        )
    )


def _gemini_client(api_key: str, timeout_seconds: int = 12):
    from google import genai
    from google.genai import types

    clean_key = (api_key or "").strip().strip('"').strip("'")
    return genai.Client(
        api_key=clean_key,
        http_options=types.HttpOptions(
            timeout=max(1000, int(timeout_seconds * 1000)),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def verify_gemini_api_key(api_key: str) -> None:
    """Validate that Google accepts this Gemini API key quickly without hanging on Retry-After."""
    client = _gemini_client(api_key, timeout_seconds=8)
    try:
        next(iter(client.models.list(config={"page_size": 1})), None)
    except Exception as exc:
        raise ValueError(f"Gemini API key check failed: {exc}") from None


def normalize_gemini_model(model: str | None) -> str:
    """Substitute legacy/deprecated Gemini model IDs with gemini-4-hydrogen."""
    clean = (model or "").strip()
    if not clean or clean.lower().startswith(_DEPRECATED_GEMINI_PREFIXES):
        return DEFAULT_MODELS["gemini"]
    return clean

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://host.docker.internal:11434/v1",
    "openai_compatible": "https://api.openai.com/v1",
}


def resolve_llm_config(db=None, owner_id: int = 1) -> dict[str, Any] | None:
    if db is not None:
        secret, _ = load_secret(db, owner_id, "llm")
        if secret and (secret.get("api_key") or secret.get("provider") == "ollama"):
            provider = secret.get("provider", "gemini")
            raw_model = secret.get("model") or DEFAULT_MODELS.get(provider, DEFAULT_MODELS["gemini"])
            model = normalize_gemini_model(raw_model) if provider == "gemini" else raw_model
            return {
                "provider": provider,
                "api_key": secret.get("api_key", ""),
                "model": model,
                "base_url": (secret.get("base_url") or DEFAULT_BASE_URLS.get(provider, "")).rstrip("/"),
            }
    env_provider = os.getenv("JOBMATE_LLM_PROVIDER", "").strip().lower()
    env_key = os.getenv("JOBMATE_LLM_API_KEY", "").strip()
    if env_provider and (env_key or env_provider == "ollama"):
        raw_model = os.getenv("JOBMATE_LLM_MODEL", "").strip() or DEFAULT_MODELS.get(env_provider, DEFAULT_MODELS["gemini"])
        model = normalize_gemini_model(raw_model) if env_provider == "gemini" else raw_model
        return {
            "provider": env_provider,
            "api_key": env_key,
            "model": model,
            "base_url": (os.getenv("JOBMATE_LLM_BASE_URL", "").strip() or DEFAULT_BASE_URLS.get(env_provider, "")).rstrip("/"),
        }
    gemini_env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_env_key:
        raw_model = os.getenv("JOBMATE_LLM_MODEL", "").strip() or DEFAULT_MODELS["gemini"]
        return {
            "provider": "gemini",
            "api_key": gemini_env_key,
            "model": normalize_gemini_model(raw_model),
            "base_url": "",
        }
    return None


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fenced:
        cleaned = fenced.group(1)
    else:
        brace = cleaned.find("{")
        end = cleaned.rfind("}")
        if brace != -1 and end > brace:
            cleaned = cleaned[brace : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response was not a JSON object")
    return parsed


def _extract_interaction_text(interaction: Any) -> str:
    """Extract assistant text across May 2026 Interactions API fields (`output_text`, `steps`, `outputs`)."""
    direct = getattr(interaction, "output_text", None)
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    parts: list[str] = []
    for item in (getattr(interaction, "steps", None) or getattr(interaction, "outputs", None) or []):
        if isinstance(item, dict):
            txt = item.get("text") or item.get("output_text")
            if isinstance(txt, str) and txt.strip():
                parts.append(txt.strip())
            for blk in item.get("content") or []:
                if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                    parts.append(blk["text"].strip())
        else:
            txt = getattr(item, "text", None) or getattr(item, "output_text", None)
            if isinstance(txt, str) and txt.strip():
                parts.append(txt.strip())
    return "\n".join(p for p in parts if p).strip()


def complete_text(
    prompt: str,
    *,
    system: str = "You are a factual, concise career assistant. Never invent unverified skills or employers.",
    config: dict[str, Any] | None = None,
    owner_id: int = 1,
    timeout: int = 20,
    json_mode: bool = False,
    allow_fallback: bool = True,
) -> tuple[str, str]:
    """Return (text, model_used). Raises ValueError if unconfigured or request fails."""
    cfg = config
    if cfg is None:
        with connect() as db:
            cfg = resolve_llm_config(db, owner_id)
    if not cfg:
        raise ValueError("No LLM provider configured")

    provider = cfg["provider"]
    model = cfg["model"]
    api_key = cfg.get("api_key", "")

    if provider == "gemini":
        gemini_model = normalize_gemini_model(model)
        per_attempt = min(timeout, 10) if allow_fallback else timeout
        client = _gemini_client(api_key, timeout_seconds=per_attempt)
        candidates = [gemini_model]
        if allow_fallback:
            candidates += [m for m in GEMINI_FALLBACK_MODELS if m != gemini_model]
        primary_exc: Exception | None = None
        for idx, candidate in enumerate(candidates):
            kwargs: dict[str, Any] = {
                "model": candidate,
                "input": prompt,
                "system_instruction": system,
                "store": False,
            }
            if json_mode:
                kwargs["response_format"] = {"type": "text", "mime_type": "application/json"}
            try:
                interaction = client.interactions.create(**kwargs, timeout=per_attempt)
                text = _extract_interaction_text(interaction)
                if not text:
                    raise ValueError("Gemini returned empty text")
                return text, f"gemini/{candidate}"
            except Exception as exc:
                if primary_exc is None:
                    primary_exc = exc
                if not is_transient_gemini_error(exc):
                    raise ValueError(f"Gemini Interactions API error: {exc}") from None
                if allow_fallback and idx == 0 and "503" in str(exc):
                    time.sleep(0.25)
        raise ValueError(f"Gemini Interactions API error: {primary_exc}") from None

    if provider == "anthropic":
        res = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 1200,
                "temperature": 0.2,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=timeout,
        )
        if res.status_code != 200:
            raise ValueError(f"Anthropic API error ({res.status_code})")
        data = res.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
        if not text:
            raise ValueError("Anthropic returned empty text")
        return text, f"anthropic/{model}"

    base_url = cfg.get("base_url") or DEFAULT_BASE_URLS.get(provider, "https://api.openai.com/v1")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }
    if json_mode and provider in {"openai", "groq"}:
        payload["response_format"] = {"type": "json_object"}
    res = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=timeout)
    if res.status_code != 200:
        raise ValueError(f"{provider} API error ({res.status_code})")
    data = res.json()
    text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    if not text:
        raise ValueError(f"{provider} returned empty response")
    return text, f"{provider}/{model}"


def complete_json(
    prompt: str,
    *,
    system: str,
    config: dict[str, Any] | None = None,
    owner_id: int = 1,
    timeout: int = 20,
) -> tuple[dict[str, Any], str]:
    text, model_used = complete_text(
        prompt, system=system, config=config, owner_id=owner_id, timeout=timeout, json_mode=True
    )
    return _extract_json_block(text), model_used
