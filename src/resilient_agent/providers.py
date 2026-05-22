"""Provider abstractions and a flaky fake provider for the demo.

The contract is intentionally narrow:

    summarize(url, text) -> SummarizeResult

so wiring up a real Gemini call later is a one-file change. The fake provider
injects realistic production failures: rate limits, 5xx, timeouts, network
drops. Failure rate is configurable per call.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Protocol

from .retry import RetryableError


@dataclass(frozen=True)
class SummarizeResult:
    url: str
    summary: str
    usd_cost: float
    latency_s: float


class Provider(Protocol):
    """Minimal LLM provider contract."""

    def summarize(self, url: str, text: str) -> SummarizeResult: ...


class NetworkTimeoutError(Exception):
    """Raised when a request would have timed out at the socket layer."""


class NetworkDropError(Exception):
    """Raised when a connection was dropped mid-request."""


@dataclass
class FailureProfile:
    """Configurable failure injection.

    All probabilities are independent draws per call. Default is intentionally
    spicy so the demo shows the retry/breaker actually working.
    """

    rate_limit_p: float = 0.15      # 429
    server_error_p: float = 0.20    # 503
    timeout_p: float = 0.10
    drop_p: float = 0.05
    base_latency_s: float = 0.05
    jitter_s: float = 0.05
    usd_per_call: float = 0.05      # fake billing


@dataclass
class FakeFlakyProvider:
    """In-memory provider that simulates Gemini-shaped failures.

    Deterministic when seeded. Use rng=random.Random(0) in tests.
    """

    profile: FailureProfile = None
    rng: random.Random = None
    _call_count: int = 0
    _sleep: callable = time.sleep

    def __post_init__(self) -> None:
        if self.profile is None:
            self.profile = FailureProfile()
        if self.rng is None:
            self.rng = random.Random()

    @property
    def call_count(self) -> int:
        return self._call_count

    def summarize(self, url: str, text: str) -> SummarizeResult:
        self._call_count += 1
        # Always burn some "latency" so traces look realistic.
        latency = self.profile.base_latency_s + self.rng.random() * self.profile.jitter_s
        self._sleep(latency)

        draw = self.rng.random
        if draw() < self.profile.rate_limit_p:
            raise RetryableError(code=429, message="rate limited")
        if draw() < self.profile.server_error_p:
            raise RetryableError(code=503, message="upstream 503")
        if draw() < self.profile.timeout_p:
            raise NetworkTimeoutError(f"socket read timeout on {url}")
        if draw() < self.profile.drop_p:
            raise NetworkDropError(f"connection reset on {url}")

        # Happy path: a trivial summary so the demo prints something readable.
        snippet = text.strip().splitlines()[0][:80] if text.strip() else url
        return SummarizeResult(
            url=url,
            summary=f"Summary of {url}: {snippet}",
            usd_cost=self.profile.usd_per_call,
            latency_s=latency,
        )


@dataclass
class StableFakeProvider:
    """Never fails. Used to demonstrate breaker closing after recovery."""

    usd_per_call: float = 0.01
    base_latency_s: float = 0.01

    def summarize(self, url: str, text: str) -> SummarizeResult:
        snippet = text.strip().splitlines()[0][:80] if text.strip() else url
        return SummarizeResult(
            url=url,
            summary=f"Summary of {url}: {snippet}",
            usd_cost=self.usd_per_call,
            latency_s=self.base_latency_s,
        )
