"""Tests for the circuit breaker primitive."""

from __future__ import annotations

import pytest

from resilient_agent.breaker import BreakerState, CircuitBreaker


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, dt: float) -> None:
        self.now += dt


def test_starts_closed_and_allows():
    cb = CircuitBreaker()
    assert cb.state is BreakerState.CLOSED
    assert cb.allow() is True


def test_opens_after_threshold_failures():
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=2, recovery_after_s=1.0, clock=clock)
    cb.record_failure()
    assert cb.state is BreakerState.CLOSED
    cb.record_failure()
    assert cb.state is BreakerState.OPEN
    # Open means subsequent allow() is False until recovery window.
    assert cb.allow() is False


def test_transitions_to_half_open_after_window():
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=1, recovery_after_s=0.5, clock=clock)
    cb.record_failure()
    assert cb.state is BreakerState.OPEN
    clock.advance(0.6)
    assert cb.allow() is True
    assert cb.state is BreakerState.HALF_OPEN


def test_half_open_success_closes_breaker():
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=1, recovery_after_s=0.1, success_threshold=1, clock=clock)
    cb.record_failure()
    clock.advance(0.2)
    assert cb.allow()  # probe allowed
    cb.record_success()
    assert cb.state is BreakerState.CLOSED


def test_half_open_failure_reopens_breaker():
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=1, recovery_after_s=0.1, clock=clock)
    cb.record_failure()
    clock.advance(0.2)
    assert cb.allow()
    cb.record_failure()
    assert cb.state is BreakerState.OPEN


def test_half_open_caps_concurrent_probes():
    clock = FakeClock()
    cb = CircuitBreaker(
        failure_threshold=1, recovery_after_s=0.05, half_open_max_calls=1, clock=clock
    )
    cb.record_failure()
    clock.advance(0.1)
    assert cb.allow() is True  # first probe
    assert cb.allow() is False  # second probe is rejected
    cb.record_success()
    # Now back in CLOSED, next allow is fine.
    assert cb.allow() is True


def test_retry_after_s_decreases():
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=1, recovery_after_s=1.0, clock=clock)
    cb.record_failure()
    assert cb.retry_after_s() == pytest.approx(1.0)
    clock.advance(0.3)
    assert cb.retry_after_s() == pytest.approx(0.7)
    clock.advance(2.0)
    assert cb.retry_after_s() == 0.0


def test_transition_log_records_history():
    clock = FakeClock()
    cb = CircuitBreaker(failure_threshold=1, recovery_after_s=0.1, clock=clock)
    cb.record_failure()
    clock.advance(0.2)
    cb.allow()
    cb.record_success()
    states = [nxt.value for _, _, nxt in cb.transition_log]
    assert "open" in states
    assert "half_open" in states
    assert "closed" in states
