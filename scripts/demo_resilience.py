"""Step 10 - Offline proof that llm/retry.py and llm/provider.py behave correctly.
No internet and no API keys are used: a fake clock and a fake "LLM" stand in for the real ones.

Run:  python scripts/demo_resilience.py
"""
from __future__ import annotations

import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rich.console import Console   # noqa: E402
from rich.table import Table       # noqa: E402

import llm.provider as provider                                                   # noqa: E402
from llm.retry import CircuitBreaker, TokenBucket, TwoLevelCache, backoff_delays, retry_call   # noqa: E402
from settings import Settings                                                    # noqa: E402

console = Console()
results: list[tuple[str, str, bool]] = []


def check(name: str, detail: str, ok: bool) -> None:
    results.append((name, detail, ok))


class RateLimitError(Exception):          # same class NAME as litellm's, so is_retryable() treats it as retryable
    pass


class AuthenticationError(Exception):     # not retryable
    pass


# 1) token bucket: 12 requests per minute, bucket holds 2 -> the 3rd request must wait ~5 seconds
now = [0.0]
slept: list[float] = []
bucket = TokenBucket(rpm=12, burst=2, clock=lambda: now[0], sleep=lambda d: (slept.append(d), now.__setitem__(0, now[0] + d)))
waits = [bucket.acquire() for _ in range(4)]
check("Token bucket", f"waits for 4 requests at 12/min, burst 2: {[round(w, 1) for w in waits]}",
      waits[0] == 0 and waits[1] == 0 and abs(waits[2] - 5.0) < 0.01 and abs(waits[3] - 5.0) < 0.01)

# 2) backoff: delays grow 1, 2, 4 (+-25 percent) and never pass max_delay
d = backoff_delays(5, base=1, factor=2, max_delay=6, jitter=0.25, rng=random.Random(1))
check("Backoff with jitter", f"delays: {[round(x, 2) for x in d]}",
      all(0.75 <= d[0] <= 1.25 and 1.5 <= d[1] <= 2.5 and 3 <= d[2] <= 5 and d[3] <= 7.5 for _ in [0]))

# 3) retry_call: fails twice with a retryable error, then succeeds; a non-retryable error is raised at once
calls = {"n": 0}


def flaky():
    calls["n"] += 1
    if calls["n"] < 3:
        raise RateLimitError("429")
    return "ok"


sleeps: list[float] = []
out = retry_call(flaky, attempts=4, is_retryable=provider.is_retryable, sleep=sleeps.append, rng=random.Random(2))
check("Retry on rate limit", f"result={out!r} after {calls['n']} calls, waited {len(sleeps)} times", out == "ok" and calls["n"] == 3)
calls2 = {"n": 0}


def bad_key():
    calls2["n"] += 1
    raise AuthenticationError("bad key")


try:
    retry_call(bad_key, attempts=4, is_retryable=provider.is_retryable, sleep=sleeps.append)
except AuthenticationError:
    pass
check("No retry on bad key", f"tried {calls2['n']} time (not 4)", calls2["n"] == 1)

# 4) circuit breaker: 3 failures open it, cooldown passes, one trial call is allowed
t = [0.0]
br = CircuitBreaker(failure_threshold=3, cooldown_s=60, clock=lambda: t[0])
for _ in range(3):
    br.record_failure()
blocked = not br.allow()
t[0] = 61
half = br.allow() and br.state == "half-open"
br.record_success()
check("Circuit breaker", f"open after 3 failures -> blocked={blocked}, after 60s half-open={half}, after success={br.state}",
      blocked and half and br.state == "closed")

# 5) cache: LRU in memory (max 2 entries) + disk
with tempfile.TemporaryDirectory() as tmp:
    c = TwoLevelCache(Path(tmp), max_memory=2)
    c.set("a", {"v": 1}); c.set("b", {"v": 2}); c.set("c", {"v": 3})
    evicted = "a" not in c.mem
    from_disk = c.get("a") == {"v": 1}
    check("Two-level cache", f"'a' dropped from memory={evicted}, still found on disk={from_disk}", evicted and from_disk)

# 6) provider: main model keeps rate-limiting -> falls back to the backup model; second identical call comes from cache
with tempfile.TemporaryDirectory() as tmp:
    s = Settings(_env_file=None, gemini_api_key="fake_gemini_key_for_tests", groq_api_key="fake_groq_key_for_tests",
                 llm_cache_dir=tmp)
    log: list[str] = []

    def fake_call(model, messages, tools, response_format, temperature, max_tokens, timeout, api_key):
        log.append(model)
        if model.startswith("gemini/"):
            raise RateLimitError("429 quota")
        return {"text": "hello from " + model, "tool_calls": [], "prompt_tokens": 10, "completion_tokens": 5}

    real_call, real_sleep = provider._call_model, __import__("time").sleep
    provider._call_model = fake_call
    import llm.retry as retry_mod
    retry_mod.time.sleep = lambda d: None                 # do not really wait during the test
    # the bucket sleeps through its own reference; give every bucket a huge burst so it never waits
    provider._buckets.update({p: TokenBucket(rpm=6000, burst=1000) for p in ("gemini", "groq", "xai")})
    try:
        r1 = provider.complete("supervisor", [{"role": "user", "content": "hi"}], settings=s)
        r2 = provider.complete("supervisor", [{"role": "user", "content": "hi"}], settings=s)
    finally:
        provider._call_model = real_call
        retry_mod.time.sleep = real_sleep
    check("Fallback model", f"gemini failed 4x -> answered by {r1.model} (fallback={r1.used_fallback})",
          r1.model.startswith("groq/") and r1.used_fallback and log.count(s.llm_supervisor) == 4)
    check("Response cache", f"2nd identical call cached={r2.cached}, model calls made: {len(log)}", r2.cached and len(log) == 5)
    check("Call log (ring buffer)", f"{len(provider.CALL_LOG)} entries recorded", len(provider.CALL_LOG) >= 2)

# 7) no keys at all -> clear error
s_empty = Settings(_env_file=None, gemini_api_key="", groq_api_key="")
try:
    provider.complete("evaluator", [{"role": "user", "content": "x"}], settings=s_empty)
    check("Missing keys", "should have raised", False)
except provider.LLMUnavailable as e:
    check("Missing keys", "raises LLMUnavailable with a readable reason", "GROQ_API_KEY is empty" in str(e))

table = Table(title="Resilience layer: offline checks")
for col in ("Check", "What happened", "Result"):
    table.add_column(col, overflow="fold")
for name, detail, ok in results:
    table.add_row(name, detail, "[green]PASS[/green]" if ok else "[red]FAIL[/red]")
console.print(table)
failed = [n for n, _, ok in results if not ok]
console.print("[bold green]All resilience checks passed.[/bold green]" if not failed else f"[bold red]Failed: {failed}[/bold red]")
sys.exit(1 if failed else 0)
