"""Tests for the fake provider."""

from __future__ import annotations

import random

import pytest

from resilient_agent.providers import (
    FailureProfile,
    FakeFlakyProvider,
    NetworkDropError,
    NetworkTimeoutError,
    StableFakeProvider,
)
from resilient_agent.retry import RetryableError


def test_stable_provider_always_succeeds():
    p = StableFakeProvider(usd_per_call=0.02)
    out = p.summarize("https://example.com", "hello")
    assert out.url == "https://example.com"
    assert out.usd_cost == 0.02


def test_flaky_provider_eventually_succeeds_with_seed():
    rng = random.Random(0)
    p = FakeFlakyProvider(
        profile=FailureProfile(
            rate_limit_p=0.0,
            server_error_p=0.0,
            timeout_p=0.0,
            drop_p=0.0,
            base_latency_s=0.0,
            jitter_s=0.0,
            usd_per_call=0.05,
        ),
        rng=rng,
    )
    p._sleep = lambda _t: None  # type: ignore[method-assign]
    out = p.summarize("https://docs.example/x", "first line\nrest")
    assert out.summary.startswith("Summary of https://docs.example/x")
    assert out.usd_cost == 0.05


def test_flaky_provider_can_raise_each_failure_kind():
    # Force each error kind via tailored profiles + seeded rng.
    rng = random.Random(42)
    p = FakeFlakyProvider(
        profile=FailureProfile(
            rate_limit_p=1.0, server_error_p=0.0, timeout_p=0.0, drop_p=0.0,
            base_latency_s=0, jitter_s=0,
        ),
        rng=rng,
    )
    p._sleep = lambda _t: None  # type: ignore[method-assign]
    with pytest.raises(RetryableError) as exc:
        p.summarize("https://x", "")
    assert exc.value.code == 429

    p2 = FakeFlakyProvider(
        profile=FailureProfile(
            rate_limit_p=0.0, server_error_p=1.0, timeout_p=0.0, drop_p=0.0,
            base_latency_s=0, jitter_s=0,
        ),
        rng=random.Random(42),
    )
    p2._sleep = lambda _t: None  # type: ignore[method-assign]
    with pytest.raises(RetryableError) as exc:
        p2.summarize("https://x", "")
    assert exc.value.code == 503

    p3 = FakeFlakyProvider(
        profile=FailureProfile(
            rate_limit_p=0.0, server_error_p=0.0, timeout_p=1.0, drop_p=0.0,
            base_latency_s=0, jitter_s=0,
        ),
        rng=random.Random(42),
    )
    p3._sleep = lambda _t: None  # type: ignore[method-assign]
    with pytest.raises(NetworkTimeoutError):
        p3.summarize("https://x", "")

    p4 = FakeFlakyProvider(
        profile=FailureProfile(
            rate_limit_p=0.0, server_error_p=0.0, timeout_p=0.0, drop_p=1.0,
            base_latency_s=0, jitter_s=0,
        ),
        rng=random.Random(42),
    )
    p4._sleep = lambda _t: None  # type: ignore[method-assign]
    with pytest.raises(NetworkDropError):
        p4.summarize("https://x", "")


def test_call_count_tracks_attempts():
    p = FakeFlakyProvider(
        profile=FailureProfile(0, 0, 0, 0, 0, 0, usd_per_call=0.01),
        rng=random.Random(0),
    )
    p._sleep = lambda _t: None  # type: ignore[method-assign]
    p.summarize("https://x", "y")
    p.summarize("https://x", "y")
    assert p.call_count == 2
