"""A tiny wrapper so the rest of the app can say `complete_json(system, user)` without caring
which provider is configured.

The provider is picked from whichever standard key is set (or LLM_PROVIDER if you set it):
OpenAI, Gemini and Groq all speak the OpenAI chat API, so they share one client; Anthropic has
its own SDK. Every setting comes from environment variables, and nothing here runs at import
time, so the app starts fine with no key at all.
"""
import json
import os
import re
import time

PROVIDERS = {
    # provider: (key variable, default base URL, default model)
    "openai": ("OPENAI_API_KEY", None, "gpt-4.1-mini"),
    "gemini": ("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-flash-latest"),
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "anthropic": ("ANTHROPIC_API_KEY", None, "claude-sonnet-5-5"),
}


# How hard we may push each provider. Groq's free tier allows only ~8k tokens per minute, so
# it gets a smaller discovery sample and fewer parallel calls. Override with env variables.
DEFAULT_LIMITS = {"discovery_chars": 60_000, "parallel_calls": 4, "batch_size": 20}
PROVIDER_LIMITS = {"groq": {"discovery_chars": 14_000, "parallel_calls": 1, "batch_size": 30}}


def limits():
    provider = active_provider()
    merged = {**DEFAULT_LIMITS, **PROVIDER_LIMITS.get(provider, {})}
    for key in merged:
        value = os.environ.get("LLM_" + key.upper())
        if value and value.isdigit():
            merged[key] = int(value)
    return merged


class LLMNotConfigured(Exception):
    pass


class LLMError(Exception):
    pass


def active_provider():
    """The provider to use, or None when no key is set."""
    wanted = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if wanted in PROVIDERS and os.environ.get(PROVIDERS[wanted][0]):
        return wanted
    for name, (key_var, _, _) in PROVIDERS.items():
        if os.environ.get(key_var):
            return name
    return None


def describe():
    """Shown in /api/status so the UI can say which model is in use."""
    provider = active_provider()
    if not provider:
        return {"configured": False, "provider": None, "model": None}
    return {"configured": True, "provider": provider, "model": _model(provider)}


def _model(provider):
    return os.environ.get("LLM_MODEL") or PROVIDERS[provider][2]


def parse_json(text):
    """Pull the first JSON object out of a model reply (handles ```json fences and chatter)."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMError(f"no JSON object in reply: {text[:200]}")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        raise LLMError(f"bad JSON in reply: {e}") from e


def complete_json(system, user, max_tokens=8000, retries=6):
    """Send one prompt and return the parsed JSON object. Retries with backoff on any error,
    which covers rate limits on free tiers as well as the odd malformed reply."""
    provider = active_provider()
    if not provider:
        raise LLMNotConfigured("No LLM key configured. Set one of " + ", ".join(v[0] for v in PROVIDERS.values()))
    last_error = None
    for attempt in range(retries):
        try:
            if provider == "anthropic":
                text = _anthropic(system, user, max_tokens)
            else:
                text = _openai_compatible(provider, system, user, max_tokens)
            return parse_json(text)
        except Exception as e:  # noqa: BLE001 - any failure is worth a retry
            last_error = e
            time.sleep(min(2 ** attempt * 3, 30))
    raise LLMError(f"{provider} failed after {retries} attempts: {last_error}")


def _openai_compatible(provider, system, user, max_tokens):
    from openai import BadRequestError, OpenAI

    key_var, base_url, _ = PROVIDERS[provider]
    client = OpenAI(
        api_key=os.environ[key_var],
        base_url=os.environ.get("LLM_BASE_URL") or base_url,
        timeout=180,
        max_retries=5,  # the SDK waits as long as a 429's Retry-After asks
    )
    extra = {}
    if "gpt-oss" in _model(provider):  # reasoning models: keep thinking short, it costs tokens/minute
        extra["reasoning_effort"] = os.environ.get("LLM_REASONING_EFFORT") or "low"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        resp = client.chat.completions.create(
            model=_model(provider),
            messages=messages,
            response_format={"type": "json_object"},
            max_completion_tokens=max_tokens,
            **extra,
        )
    except BadRequestError:  # some models/endpoints reject JSON mode or the token field: try plainly
        resp = client.chat.completions.create(model=_model(provider), messages=messages, max_tokens=max_tokens)
    return resp.choices[0].message.content or ""


def _anthropic(system, user, max_tokens):
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"], timeout=180, max_retries=2)
    resp = client.messages.create(
        model=_model("anthropic"),
        max_tokens=max_tokens,
        system=system + "\nReply with a single JSON object and nothing else.",
        messages=[{"role": "user", "content": user}],
    )
    return "".join(block.text for block in resp.content if block.type == "text")
