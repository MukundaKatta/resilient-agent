"""Exponential backoff with full jitter.

Mirrors the contract of llm-retry (Rust crate, MukundaKatta/llm-retry):
provider-aware retryable code lists, runtime-agnostic sleep, capped attempts,
optional GiveUp escape hatch for non-retryable errors.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")


class GiveUp(Exception):
    """Raise inside a wrapped call to stop retrying immediately."""


# Default retryable code sets per provider. Borrowed from llm-retry's
# crate-level constants. Treat 408/429 and 5xx as transient.
RETRYABLE_HTTP_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


@dataclass
class RetryPolicy:
    """Configuration for the retry loop.

    Attributes:
        max_attempts: total tries (>= 1).
        base_delay_s: initial backoff before jitter.
        max_delay_s: ceiling on any single sleep.
        multiplier: exponential growth factor.
        jitter: fraction of full jitter applied (0.0 disables).
        retryable_codes: HTTP codes the wrapped fn may signal as retryable.
    """

    max_attempts: int = 4
    base_delay_s: float = 0.05
    max_delay_s: float = 1.0
    multiplier: float = 2.0
    jitter: float = 1.0
    retryable_codes: frozenset[int] = field(default_factory=lambda: RETRYABLE_HTTP_CODES)

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.base_delay_s < 0 or self.max_delay_s < 0:
            raise ValueError("delays must be non-negative")
        if self.multiplier < 1.0:
            raise ValueError("multiplier must be >= 1.0")
        if not 0.0 <= self.jitter <= 1.0:
            raise ValueError("jitter must be in [0, 1]")

    def delay_for(self, attempt: int, rng: random.Random | None = None) -> float:
        """Compute the sleep for a given attempt index (0-based)."""
        rng = rng or random
        raw = self.base_delay_s * (self.multiplier ** attempt)
        capped = min(raw, self.max_delay_s)
        if self.jitter <= 0:
            return capped
        # Full jitter: uniform in [0, capped * jitter] + (1 - jitter) * capped.
        floor = capped * (1.0 - self.jitter)
        spread = capped - floor
        return floor + rng.random() * spread


@dataclass
class RetryableError(Exception):
    """Wrap a transient failure with the originating status code."""

    code: int
    message: str = ""

    def __str__(self) -> str:
        return f"RetryableError(code={self.code}, message={self.message!r})"


def retry(
    fn: Callable[[], T],
    *,
    policy: RetryPolicy | None = None,
    on_attempt: Callable[[int, BaseException | None], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
) -> T:
    """Run fn under the retry policy.

    fn is a no-arg callable; bind args at the call site. Use GiveUp from inside
    fn to break out non-retryably, or raise RetryableError(code=...) to drive
    the policy's retry decision explicitly.
    """
    policy = policy or RetryPolicy()
    last_exc: BaseException | None = None

    for attempt in range(policy.max_attempts):
        try:
            result = fn()
            if on_attempt:
                on_attempt(attempt, None)
            return result
        except GiveUp as exc:
            # Caller asked for an early stop. Re-raise without retrying.
            if on_attempt:
                on_attempt(attempt, exc)
            raise
        except RetryableError as exc:
            last_exc = exc
            if on_attempt:
                on_attempt(attempt, exc)
            if exc.code not in policy.retryable_codes:
                # Non-retryable status from the provider, surface it.
                raise
        except Exception as exc:  # noqa: BLE001
            # Bare exceptions are treated as retryable transient failures.
            last_exc = exc
            if on_attempt:
                on_attempt(attempt, exc)

        if attempt < policy.max_attempts - 1:
            sleep(policy.delay_for(attempt, rng))

    # Out of attempts. Surface the last error.
    assert last_exc is not None
    raise last_exc


def codes_for(provider: str) -> frozenset[int]:
    """Return the retryable code set for a known provider name."""
    p = provider.lower()
    if p in {"anthropic", "openai", "gemini", "bedrock"}:
        return RETRYABLE_HTTP_CODES
    return RETRYABLE_HTTP_CODES


_KNOWN_RETRYABLE_PROVIDERS: tuple[str, ...] = ("anthropic", "openai", "gemini", "bedrock")
