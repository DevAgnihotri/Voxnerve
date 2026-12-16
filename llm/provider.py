"""Step 10 - The ONE place where the project talks to an LLM.

    from llm.provider import complete, complete_json
    result = complete("resolution", [{"role": "user", "content": "..."}])
    print(result.text, result.model, result.used_fallback)

Agents only say WHICH ROLE they are ("supervisor", "evaluator" ...). This file decides the model, waits for the
rate limiter, checks the cache, retries, trips the circuit breaker and falls back to the backup model.
LiteLLM is imported lazily, so this file can be imported (and tested) even before LiteLLM is installed.
"""
from __future__ import annotations

import json
import re
import time
from collections import deque
from dataclasses import dataclass, field

from llm.retry import CircuitBreaker, TokenBucket, TwoLevelCache, cache_key, retry_call
from settings import Settings, get_settings

RETRYABLE_NAMES = {"RateLimitError", "Timeout", "APITimeoutError", "APIConnectionError", "ServiceUnavailableError",
                   "InternalServerError", "BadGatewayError"}
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}

CALL_LOG: deque = deque(maxlen=500)     # ring buffer of recent calls (the cost tracker in Step 23 reads it)
_buckets: dict[str, TokenBucket] = {}
_breakers: dict[str, CircuitBreaker] = {}
_cache: TwoLevelCache | None = None


class LLMUnavailable(RuntimeError):
    """Every model in the chain failed."""


@dataclass
class LLMResult:
    text: str
    tool_calls: list = field(default_factory=list)
    model: str = ""
    provider: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    cached: bool = False
    used_fallback: bool = False


def is_retryable(exc: Exception) -> bool:
    return type(exc).__name__ in RETRYABLE_NAMES or getattr(exc, "status_code", None) in RETRYABLE_STATUS


def _bucket(provider: str, s: Settings) -> TokenBucket:
    if provider not in _buckets:
        _buckets[provider] = TokenBucket(s.rpm_for(provider))
    return _buckets[provider]


def _breaker(provider: str) -> CircuitBreaker:
    return _breakers.setdefault(provider, CircuitBreaker(failure_threshold=3, cooldown_s=60))


def _get_cache(s: Settings) -> TwoLevelCache:
    global _cache
    if _cache is None:
        _cache = TwoLevelCache(s.abs_path(s.llm_cache_dir))
    return _cache


def _call_model(model: str, messages: list, tools, response_format, temperature: float, max_tokens, timeout: int,
                api_key: str) -> dict:
    """The only function that touches the network. Tests replace this with a fake."""
    import litellm                                    # lazy import: heavy library
    litellm.drop_params = True       # some models (e.g. newer Gemini) refuse options like temperature: drop them quietly
    kwargs = dict(model=model, messages=messages, temperature=temperature, timeout=timeout, api_key=api_key)
    for name, value in (("tools", tools), ("response_format", response_format), ("max_tokens", max_tokens)):
        if value is not None:                         # only send options that were really asked for
            kwargs[name] = value
    resp = litellm.completion(**kwargs)
    msg = resp.choices[0].message
    calls = []
    for tc in (getattr(msg, "tool_calls", None) or []):
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {"_raw": tc.function.arguments}
        calls.append({"id": tc.id, "name": tc.function.name, "arguments": args})
    usage = getattr(resp, "usage", None)
    return {"text": msg.content or "", "tool_calls": calls,
            "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(usage, "completion_tokens", 0) or 0}


def complete(role: str, messages: list, *, tools=None, response_format=None, temperature: float = 0.0,
             max_tokens: int | None = None, use_cache: bool = True, settings: Settings | None = None) -> LLMResult:
    s = settings or get_settings()
    chain = [s.model_for(role)]
    fb = s.fallback_for(role)
    if fb not in chain:
        chain.append(fb)
    errors = []
    # The cache key uses the role's MAIN model, whichever model actually answered. So after one fallback answer,
    # the same prompt is served from cache and the broken main model is not retried again and again.
    key = cache_key(chain[0], messages, tools, response_format, temperature, max_tokens)
    if use_cache and temperature == 0.0:
        hit = _get_cache(s).get(key)
        if hit:
            CALL_LOG.append({"role": role, "model": hit["model"], "cached": True, "latency_s": 0.0,
                             "prompt_tokens": 0, "completion_tokens": 0, "ts": time.time()})
            return LLMResult(**{**hit, "cached": True, "used_fallback": hit["model"] != chain[0]})
    for position, model in enumerate(chain):
        provider = s.provider_of(model)
        if s.key_problem(provider):
            errors.append(f"{model}: {provider.upper()}_API_KEY {s.key_problem(provider)}")
            continue
        breaker = _breaker(provider)
        if not breaker.allow():
            errors.append(f"{model}: circuit open (provider failing, waiting before trying again)")
            continue
        # rate limit, call, retry
        start = time.perf_counter()
        try:
            def attempt():
                _bucket(provider, s).acquire()
                return _call_model(model, messages, tools, response_format, temperature, max_tokens,
                                   s.llm_timeout_seconds, s.key_for(provider))
            raw = retry_call(attempt, attempts=4, is_retryable=is_retryable)
        except Exception as exc:                          # noqa: BLE001
            if is_retryable(exc):
                breaker.record_failure()                  # a sick provider counts against the breaker
            errors.append(f"{model}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        breaker.record_success()
        result = LLMResult(text=raw["text"], tool_calls=raw["tool_calls"], model=model, provider=provider,
                           prompt_tokens=raw["prompt_tokens"], completion_tokens=raw["completion_tokens"],
                           latency_s=round(time.perf_counter() - start, 3), used_fallback=position > 0)
        CALL_LOG.append({"role": role, "model": model, "cached": False, "latency_s": result.latency_s,
                         "prompt_tokens": result.prompt_tokens, "completion_tokens": result.completion_tokens,
                         "ts": time.time()})
        if use_cache and temperature == 0.0:
            _get_cache(s).set(key, {k: getattr(result, k) for k in
                                    ("text", "tool_calls", "model", "provider", "prompt_tokens", "completion_tokens",
                                     "latency_s")})
        return result
    raise LLMUnavailable(f"role {role!r}: every model failed -> " + " | ".join(errors))


def complete_json(role: str, messages: list, **kwargs) -> dict:
    """Ask for a JSON object and parse it. Tolerates models that wrap the JSON in extra text."""
    res = complete(role, messages, response_format={"type": "json_object"}, **kwargs)
    try:
        return json.loads(res.text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", res.text, re.S)
        if m:
            return json.loads(m.group(0))
        raise ValueError(f"model did not return JSON: {res.text[:200]!r}")
