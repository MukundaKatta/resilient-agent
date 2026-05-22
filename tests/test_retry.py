"""Tests for the retry primitive."""

from __future__ import annotations

import random

import pytest

from resilient_agent.retry import GiveUp, RetryPolicy, RetryableError, retry


def test_succeeds_first_try():
    calls = {"n": 0}

    def ok():
        calls["n"] += 1
        return "ok"

    assert retry(ok) == "ok"
    assert calls["n"] == 1


def test_retries_on_retryable_then_succeeds():
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RetryableError(code=503, message="upstream")
        return "ok"

    sleeps: list[float] = []
    result = retry(
        flaky,
        policy=RetryPolicy(max_attempts=5, base_delay_s=0.001, max_delay_s=0.005, jitter=0.0),
        sleep=sleeps.append,
    )
    assert result == "ok"
    assert attempts["n"] == 3
    # Two sleeps for two retries.
    assert len(sleeps) == 2


def test_non_retryable_code_raises_immediately():
    attempts = {"n": 0}

    def fn():
        attempts["n"] += 1
        raise RetryableError(code=400, message="bad request")

    sleeps: list[float] = []
    with pytest.raises(RetryableError) as excinfo:
        retry(fn, policy=RetryPolicy(max_attempts=4, base_delay_s=0, jitter=0.0), sleep=sleeps.append)
    assert excinfo.value.code == 400
    assert attempts["n"] == 1
    assert sleeps == []


def test_give_up_breaks_loop():
    attempts = {"n": 0}

    def fn():
        attempts["n"] += 1
        raise GiveUp("not worth retrying")

    with pytest.raises(GiveUp):
        retry(fn, policy=RetryPolicy(max_attempts=4, base_delay_s=0, jitter=0.0), sleep=lambda _: None)
    assert attempts["n"] == 1


def test_exhausts_attempts():
    attempts = {"n": 0}

    def fn():
        attempts["n"] += 1
        raise RetryableError(code=503)

    with pytest.raises(RetryableError):
        retry(fn, policy=RetryPolicy(max_attempts=3, base_delay_s=0, jitter=0.0), sleep=lambda _: None)
    assert attempts["n"] == 3


def test_delay_for_grows_exponentially_then_caps():
    policy = RetryPolicy(base_delay_s=0.1, max_delay_s=0.5, multiplier=2.0, jitter=0.0)
    assert policy.delay_for(0) == pytest.approx(0.1)
    assert policy.delay_for(1) == pytest.approx(0.2)
    assert policy.delay_for(2) == pytest.approx(0.4)
    assert policy.delay_for(3) == pytest.approx(0.5)  # capped
    assert policy.delay_for(5) == pytest.approx(0.5)


def test_delay_for_jitter_in_range():
    policy = RetryPolicy(base_delay_s=0.2, max_delay_s=1.0, jitter=1.0)
    rng = random.Random(0)
    for attempt in range(8):
        val = policy.delay_for(attempt, rng=rng)
        # With full jitter, value sits in [0, capped].
        assert 0.0 <= val <= 1.0


def test_invalid_policy_rejected():
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)
    with pytest.raises(ValueError):
        RetryPolicy(jitter=2.0)
    with pytest.raises(ValueError):
        RetryPolicy(multiplier=0.5)
