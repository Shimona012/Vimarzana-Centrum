"""
vimarzana_centrum / groq_client.py
==================================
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

import os, re, json, threading, requests
from dotenv import load_dotenv

load_dotenv()

GROQ_API_BASE = "https://api.groq.com/openai/v1"

# ── model names ───────────────────────────────────────────────────────────────
# Default to active Groq models; can be overridden via environment variables.
MODEL_TEXT     = os.getenv("GROQ_MODEL_TEXT", "openai/gpt-oss-120b")
MODEL_FALLBACK = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
MODEL_SAFETY   = "qwen/qwen3.8-27b"
MODEL_VISION   = os.getenv("GROQ_MODEL_VISION", "qwen/qwen3.8-27b")
MODEL_AUDIO    = os.getenv("GROQ_MODEL_AUDIO", "whisper-large-v3")

_thread_local = threading.local()

_SECRET_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9_\-]{8,}"),
    re.compile(r"tvly-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"AIza[A-Za-z0-9_\-]{10,}"),
    re.compile(r"org_[A-Za-z0-9]{10,}"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]

_SENSITIVE_ENV_VARS = (
    "GROQ_API_KEY",
    "TAVILY_API_KEY",
    "GOOGLE_CLOUD_VISION_KEY",
    "FIREBASE_CREDENTIALS_JSON_CONTENT",
)


def scrub_secrets(text: str) -> str:
    """Redact API keys, bearer tokens, and private keys from error or log strings."""
    if not text:
        return ""
    out = str(text)
    for var in _SENSITIVE_ENV_VARS:
        val = os.getenv(var, "")
        if val and len(val) >= 8 and val in out:
            out = out.replace(val, "[REDACTED]")
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def _get_session() -> requests.Session:
    sess = getattr(_thread_local, "session", None)
    if sess is None:
        sess = requests.Session()
        _thread_local.session = sess
    return sess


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
    Automatically retries with fallback models on 429/502/503/504 or deprecated model errors.
    """
    active_model = model or os.getenv("GROQ_MODEL_TEXT", MODEL_TEXT)
    fallback_env = os.getenv("GROQ_FALLBACK_MODEL", MODEL_FALLBACK)
    models_to_try = []
    for candidate in (active_model, fallback_env, MODEL_SAFETY):
        if candidate and candidate not in models_to_try:
            models_to_try.append(candidate)

    session = _get_session()
    last_error = ""
    api_key = _key()

    for idx, try_model in enumerate(models_to_try):
        payload = {
            "model":       try_model,
            "messages":    messages,
            "temperature": temperature,
            "max_tokens":  max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        try:
            resp = session.post(
                f"{GROQ_API_BASE}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type":  "application/json",
                },
                json=payload,
                timeout=60,
            )
            if (
                not resp.ok
                and resp.status_code == 400
                and "response_format" in payload
                and any(k in resp.text.lower() for k in ("response_format", "json_object", "json"))
            ):
                retry_payload = {k: v for k, v in payload.items() if k != "response_format"}
                resp = session.post(
                    f"{GROQ_API_BASE}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type":  "application/json",
                    },
                    json=retry_payload,
                    timeout=60,
                )
        except requests.RequestException as exc:
            last_error = scrub_secrets(f"Groq network error (model={try_model}): {exc}")
            if idx < len(models_to_try) - 1:
                continue
            raise RuntimeError(last_error)

        if resp.ok:
            data = resp.json()
            choices = data.get("choices") or []
            if not choices or "message" not in choices[0]:
                raise ValueError("Groq returned an empty choices payload.")
            return choices[0]["message"].get("content", "")

        try:
            detail = resp.json().get("error", {}).get("message", resp.text)
        except Exception:
            detail = resp.text

        detail = scrub_secrets(str(detail))[:400]
        last_error = f"Groq API error {resp.status_code} (model={try_model}): {detail}"
        should_fallback = (
            resp.status_code in (413, 429, 502, 503, 504)
            or (resp.status_code in (400, 404) and any(
                k in detail.lower() for k in ("model", "decommission", "not found", "access")
            ))
        )
        if should_fallback and idx < len(models_to_try) - 1:
            continue
        if resp.status_code == 413:
            raise RateLimitError(
                "Input exceeds the current AI token-per-minute limit. Please try a shorter excerpt or wait 30 seconds."
            )
        if resp.status_code == 429:
            raise RateLimitError(
                "AI analysis rate limit reached. Please wait about 30 seconds and try again."
            )

        raise RuntimeError(last_error)

    raise RuntimeError(last_error)


def _extract_json_text(raw: str) -> str:
    """Strip <think> blocks, markdown fences, and outer prose around JSON."""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw or "", flags=re.IGNORECASE).strip()
    fence = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", cleaned, flags=re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    return cleaned


def chat_json(messages: list[dict], **kwargs) -> dict | list:
    """
    Same as chat() but guarantees JSON output.
    Parses and returns the parsed object.
    Raises ValueError if the model returns invalid JSON.
    """
    raw = chat(messages, response_format={"type": "json_object"}, **kwargs)
    cleaned = _extract_json_text(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        start_obj = cleaned.find("{")
        end_obj = cleaned.rfind("}")
        if start_obj != -1 and end_obj > start_obj:
            try:
                return json.loads(cleaned[start_obj:end_obj + 1])
            except json.JSONDecodeError:
                pass
        start_arr = cleaned.find("[")
        end_arr = cleaned.rfind("]")
        if start_arr != -1 and end_arr > start_arr:
            try:
                return json.loads(cleaned[start_arr:end_arr + 1])
            except json.JSONDecodeError:
                pass
        raise ValueError(f"Groq returned invalid JSON: {e}\nRaw: {scrub_secrets(cleaned)[:300]}")
