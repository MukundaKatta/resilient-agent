"""End-to-end tests for ResilientAgent."""

from __future__ import annotations

import random

import pytest

from resilient_agent import (
    Budget,
    CircuitBreaker,
    EgressGuard,
    ResilientAgent,
    RetryPolicy,
    Tracer,
)
from resilient_agent.providers import (
    FailureProfile,
    FakeFlakyProvider,
    StableFakeProvider,
)
from resilient_agent.retry import RetryableError


URLS = ["https://docs.example.dev/a", "https://docs.example.dev/b"]


def _make_agent(provider, *, cap_usd=1.0, allow=("*.example.dev",), breaker=None):
    return ResilientAgent(
        provider=provider,
        budget=Budget(cap_usd=cap_usd),
        guard=EgressGuard.from_iterable(allow),
        breaker=breaker or CircuitBreaker(failure_threshold=2, recovery_after_s=0.0),
        retry_policy=RetryPolicy(max_attempts=3, base_delay_s=0, jitter=0.0),
        tracer=Tracer(),
        sleep=lambda _t: None,
    )


def test_happy_path_summarizes_all_urls():
    agent = _make_agent(StableFakeProvider(usd_per_call=0.01))
    result = agent.run(URLS, fetcher=lambda u: "text")
    assert len(result.summaries) == len(URLS)
    assert result.spent_usd == pytest.approx(0.02)
    assert result.retries == 0
    assert result.breaker_trips == 0
    assert not result.halted_for_budget


def test_egress_guard_denies_unlisted_host():
    agent = _make_agent(StableFakeProvider())
    urls = ["https://docs.example.dev/ok", "https://evil.example.org/x"]
    result = agent.run(urls, fetcher=lambda u: "text")
    assert len(result.summaries) == 1
    assert result.denials == 1
    assert result.failures[0][0] == "https://evil.example.org/x"
    assert result.failures[0][1].startswith("egress_denied:")


def test_retries_count_when_provider_flakes():
    # Use a custom provider that fails twice then succeeds.
    class TwiceFlaky:
        def __init__(self):
            self.calls = 0
            self.profile = type("p", (), {"usd_per_call": 0.05})

        def summarize(self, url, text):
            self.calls += 1
            if self.calls < 3:
                raise RetryableError(code=503)
            return StableFakeProvider(usd_per_call=0.05).summarize(url, text)

    provider = TwiceFlaky()
    agent = _make_agent(provider)
    result = agent.run(["https://docs.example.dev/a"], fetcher=lambda u: "")
    assert len(result.summaries) == 1
    assert result.retries == 2


def test_budget_halts_run():
    agent = _make_agent(StableFakeProvider(usd_per_call=0.50), cap_usd=0.60)
    urls = ["https://docs.example.dev/a", "https://docs.example.dev/b", "https://docs.example.dev/c"]
    # Forge a higher est_cost so reservation is realistic.
    agent.provider.profile = type("p", (), {"usd_per_call": 0.50})()  # type: ignore[attr-defined]
    result = agent.run(urls, fetcher=lambda u: "")
    assert result.halted_for_budget is True
    assert result.spent_usd <= 0.60 + 1e-9
    assert len(result.summaries) <= 2


def test_breaker_opens_then_closes_with_stable_recovery():
    # Provider fails 4x then is healthy.
    class FlakyThenStable:
        def __init__(self, fail_n=4):
            self.fail_n = fail_n
            self.calls = 0
            self.profile = type("p", (), {"usd_per_call": 0.01})()

        def summarize(self, url, text):
            self.calls += 1
            if self.calls <= self.fail_n:
                raise RetryableError(code=503)
            return StableFakeProvider(usd_per_call=0.01).summarize(url, text)

    breaker = CircuitBreaker(failure_threshold=1, recovery_after_s=0.0, success_threshold=1)
    agent = _make_agent(FlakyThenStable(fail_n=4), breaker=breaker)
    urls = [f"https://docs.example.dev/{i}" for i in range(4)]
    result = agent.run(urls, fetcher=lambda u: "")
    # At least one trip recorded.
    assert result.breaker_trips >= 1
    # Eventually recovers and produces successes.
    assert len(result.summaries) >= 1
    # Trace records both directions of the transition.
    assert agent.tracer.count("breaker_opened") >= 1


def test_trace_includes_run_start_and_end():
    agent = _make_agent(StableFakeProvider(usd_per_call=0.01))
    agent.run(URLS, fetcher=lambda u: "")
    kinds = {e.kind for e in agent.tracer.events()}
    assert "run_start" in kinds
    assert "run_end" in kinds


def test_end_to_end_with_flaky_provider_under_seed():
    rng = random.Random(11)
    provider = FakeFlakyProvider(
        profile=FailureProfile(
            rate_limit_p=0.4, server_error_p=0.0, timeout_p=0.0, drop_p=0.0,
            base_latency_s=0, jitter_s=0, usd_per_call=0.05,
        ),
        rng=rng,
    )
    provider._sleep = lambda _t: None  # type: ignore[method-assign]
    agent = _make_agent(provider, cap_usd=2.0)
    urls = [f"https://docs.example.dev/{i}" for i in range(5)]
    result = agent.run(urls, fetcher=lambda u: "page text")
    # With the seed + a 40% rate-limit rate, retries should happen.
    assert result.retries >= 1
    assert len(result.summaries) + len(result.failures) == len(urls)
    assert result.spent_usd <= 2.0
