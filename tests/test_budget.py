"""Tests for the USD budget primitive."""

from __future__ import annotations

import pytest

from resilient_agent.budget import Budget, BudgetExceededError


def test_starts_with_full_remaining():
    b = Budget(cap_usd=1.0)
    assert b.remaining_usd == pytest.approx(1.0)
    assert b.spent_usd == 0.0


def test_reserve_then_commit_lowers_remaining():
    b = Budget(cap_usd=1.0)
    b.reserve(0.10)
    assert b.remaining_usd == pytest.approx(0.90)
    b.commit(0.10, 0.07)
    assert b.spent_usd == pytest.approx(0.07)
    assert b.reserved_usd == 0.0
    assert b.remaining_usd == pytest.approx(0.93)


def test_release_returns_reservation():
    b = Budget(cap_usd=1.0)
    b.reserve(0.20)
    b.release(0.20)
    assert b.remaining_usd == pytest.approx(1.0)
    assert b.spent_usd == 0.0


def test_reserve_past_cap_raises():
    b = Budget(cap_usd=0.10)
    b.reserve(0.08)
    with pytest.raises(BudgetExceededError):
        b.reserve(0.05)
    assert b.remaining_usd == pytest.approx(0.02)


def test_commit_over_cap_clamps_and_raises():
    b = Budget(cap_usd=0.10)
    b.reserve(0.05)
    with pytest.raises(BudgetExceededError):
        b.commit(0.05, 0.20)  # actual far exceeds remaining
    assert b.spent_usd == pytest.approx(0.10)
    assert b.remaining_usd == 0.0


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        Budget(cap_usd=-0.1)
    b = Budget(cap_usd=1.0)
    with pytest.raises(ValueError):
        b.reserve(-0.01)
    with pytest.raises(ValueError):
        b.release(-0.01)
    with pytest.raises(ValueError):
        b.commit(-0.01, 0.01)
