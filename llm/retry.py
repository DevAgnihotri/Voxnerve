"""Step 10 - Resilience tools for free-tier LLM APIs. Pure Python, no network, fully testable offline.

TokenBucket     -> never send more requests per minute than the free tier allows
backoff_delays  -> exponential back-off with jitter (wait 1s, 2s, 4s ... each a little random)
retry_call      -> run a function, retry only the errors that are worth retrying
CircuitBreaker  -> after repeated failures stop calling a broken provider for a while
TwoLevelCache   -> LRU in memory + JSON files on disk, so the same prompt never costs quota twice
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable


class TokenBucket:
    """A bucket that holds up to `burst` tokens and refills at rpm/60 tokens per second.
    Each request takes one token; if the bucket is empty, acquire() sleeps until a token exists."""

    def __init__(self, rpm: float, burst: int | None = None, clock: Callable[[], float] | None = None,
                 sleep: Callable[[float], None] | None = None):
        clock, sleep = clock or time.monotonic, sleep or time.sleep   # looked up at call time, so tests can replace them
        self.rate = rpm / 60.0
        self.capacity = float(burst if burst is not None else max(1, int(rpm // 5)))
        self.tokens = self.capacity
        self.clock, self.sleep = clock, sleep
        self.last = clock()

    def _refill(self) -> None:
        now = self.clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def acquire(self) -> float:
        """Take one token. Returns how many seconds we had to wait."""
        waited = 0.0
        while True:
            self._refill()
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return waited
            need = (1.0 - self.tokens) / self.rate
            self.sleep(need)
            waited += need


def backoff_delays(attempts: int, base: float = 1.0, factor: float = 2.0, max_delay: float = 30.0,
                   jitter: float = 0.25, rng: random.Random | None = None) -> list[float]:
    """Delays to wait between `attempts` tries (so attempts-1 delays). Jitter spreads retries out
    so many callers do not all hit the server at the same moment."""
    rng = rng or random.Random()
    return [min(max_delay, base * factor ** i) * (1 + rng.uniform(-jitter, jitter)) for i in range(max(0, attempts - 1))]


def retry_call(fn: Callable[[], object], *, attempts: int = 4, is_retryable: Callable[[Exception], bool],
               base: float = 1.0, factor: float = 2.0, max_delay: float = 30.0, jitter: float = 0.25,
               sleep: Callable[[float], None] | None = None, rng: random.Random | None = None,
               on_retry: Callable[[int, Exception, float], None] | None = None):
    """Call fn(). If it raises an error that is_retryable accepts, wait and try again (up to `attempts` times)."""
    sleep = sleep or time.sleep
    delays = backoff_delays(attempts, base, factor, max_delay, jitter, rng)
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:                              # noqa: BLE001 - we re-raise below
            if attempt == attempts or not is_retryable(exc):
                raise
            delay = delays[attempt - 1]
            if on_retry:
                on_retry(attempt, exc, delay)
            sleep(delay)


class CircuitBreaker:
    """closed   = normal, calls allowed
    open     = too many failures, calls blocked until `cooldown_s` has passed
    half-open = after the cooldown ONE trial call is allowed: success closes the breaker, failure re-opens it"""

    def __init__(self, failure_threshold: int = 3, cooldown_s: float = 60.0, clock: Callable[[], float] | None = None):
        self.threshold, self.cooldown, self.clock = failure_threshold, cooldown_s, clock or time.monotonic
        self.failures, self.opened_at, self.state = 0, 0.0, "closed"

    def allow(self) -> bool:
        if self.state == "open":
            if self.clock() - self.opened_at >= self.cooldown:
                self.state = "half-open"
                return True
            return False
        return True

    def record_success(self) -> None:
        self.failures, self.state = 0, "closed"

    def record_failure(self) -> None:
        self.failures += 1
        if self.state == "half-open" or self.failures >= self.threshold:
            self.state, self.opened_at = "open", self.clock()


class TwoLevelCache:
    """Level 1: LRU in memory (OrderedDict, newest at the end, oldest dropped first).
    Level 2: one JSON file per key on disk, so the cache survives restarts."""

    def __init__(self, directory: Path | None, max_memory: int = 256):
        self.dir = Path(directory) if directory else None
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)
        self.mem: OrderedDict[str, dict] = OrderedDict()
        self.max_memory = max_memory
        self.hits = self.misses = 0

    def get(self, key: str):
        if key in self.mem:
            self.mem.move_to_end(key)
            self.hits += 1
            return self.mem[key]
        if self.dir and (self.dir / f"{key}.json").exists():
            try:
                value = json.loads((self.dir / f"{key}.json").read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                value = None
            if value is not None:
                self._remember(key, value)
                self.hits += 1
                return value
        self.misses += 1
        return None

    def set(self, key: str, value: dict) -> None:
        self._remember(key, value)
        if self.dir:
            (self.dir / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def _remember(self, key: str, value: dict) -> None:
        self.mem[key] = value
        self.mem.move_to_end(key)
        while len(self.mem) > self.max_memory:
            self.mem.popitem(last=False)


def cache_key(model: str, messages: list, tools, response_format, temperature: float, max_tokens) -> str:
    """Same model + same prompt + same options  ->  same key."""
    blob = json.dumps([model, messages, tools, response_format, temperature, max_tokens], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]
