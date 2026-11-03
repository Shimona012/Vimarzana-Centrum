"""
veritas_eprov / app / groq_client.py
=====================================
Thin wrapper around the Groq API.
Used by ingestion (audio + vision) AND claim extraction (text reasoning).

Groq is free — no credit card needed.
Get your key: console.groq.com → sign up → API Keys

Models used
-----------
llama-3.3-70b-versatile                    text reasoning  (claim extraction, synthesis)
whisper-large-v3                           audio           (voice, video transcription)
meta-llama/llama-4-scout-17b-16e-instruct  vision          (image OCR, screenshot reading)

NOTE: llama-3.2-11b-vision-preview was deprecated by Groq and removed.
The vision model above is the current replacement (as of June 2026).

Rate limits (free tier, as of 2024)
------------------------------------
llama-3.3-70b   30 req/min  14,400 req/day  6000 tokens/min
whisper         20 req/min  2000 req/day    7200 seconds audio/day
vision          30 req/min  14,400 req/day
"""

import os, json, requests
from dotenv import load_dotenv

load_dotenv()

GROQ_API_BASE = "https://api.groq.com/openai/v1"

# ── model names ───────────────────────────────────────────────────────────────
# Default to active Groq models; can be overridden via environment variables.
MODEL_TEXT   = os.getenv("GROQ_MODEL_TEXT", "openai/gpt-oss-120b")
MODEL_FALLBACK = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
MODEL_VISION = os.getenv("GROQ_MODEL_VISION", "meta-llama/llama-4-scout-17b-16e-instruct")
MODEL_AUDIO  = os.getenv("GROQ_MODEL_AUDIO", "whisper-large-v3")


class MissingAPIKeyError(RuntimeError):
    """
    Raised when a required API key is not configured.
    Distinct from generic errors so the API layer can return
    a 503 (not configured) instead of a 500 (server crashed).
    """
    pass


class RateLimitError(RuntimeError):
    """Raised when upstream API rate limits are encountered."""
    pass


def _key() -> str:
    k = os.getenv("GROQ_API_KEY", "")
    if not k:
        raise MissingAPIKeyError(
            "GROQ_API_KEY not set.\n"
            "Get a free key at console.groq.com → sign up → API Keys\n"
            "Then set it as an environment variable: GROQ_API_KEY=gsk_..."
        )
    return k


def chat(
    messages: list[dict],
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 2048,
    response_format: dict | None = None,
) -> str:
    """
    Send a chat completion request to Groq.
    Returns the text content of the first choice.
    Automatically retries with MODEL_FALLBACK if the primary model is rate-limited (429).
    """
    active_model = model or os.getenv("GROQ_MODEL_TEXT", MODEL_TEXT)
    models_to_try = [active_model]
    if MODEL_FALLBACK and MODEL_FALLBACK != active_model:
        models_to_try.append(MODEL_FALLBACK)

    last_error = ""
    for idx, try_model in enumerate(models_to_try):
        payload = {
            "model":       try_model,
            "messages":    messages,
            "temperature": temperature,
            "max_tokens":  max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        resp = requests.post(
            f"{GROQ_API_BASE}/chat/completions",
            headers={
                "Authorization": f"Bearer {_key()}",
                "Content-Type":  "application/json",
            },
            json=payload,
            timeout=60,
        )
        if resp.ok:
            return resp.json()["choices"][0]["message"]["content"]

        try:
            detail = resp.json().get("error", {}).get("message", resp.text)
        except Exception:
            detail = resp.text

        last_error = f"Groq API error {resp.status_code} (model={try_model}): {detail}"
        if resp.status_code == 429:
            # If rate limited and we have a fallback model, try next model
            if idx < len(models_to_try) - 1:
                continue
            raise RateLimitError(last_error)

        raise RuntimeError(last_error)

    raise RuntimeError(last_error)


def chat_json(messages: list[dict], **kwargs) -> dict | list:
    """
    Same as chat() but guarantees JSON output.
    Parses and returns the parsed object.
    Raises ValueError if the model returns invalid JSON.
    """
    raw = chat(messages, response_format={"type": "json_object"}, **kwargs)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"Groq returned invalid JSON: {e}\nRaw: {raw[:300]}")
