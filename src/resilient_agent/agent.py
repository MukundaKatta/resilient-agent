"""ResilientAgent: composes retry, breaker, budget, guard, and tracing.

Drives a list of URLs through a Provider, recording every retry, breaker
transition, denial, and budget event. Stops when the budget is exhausted.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from typing import Callable

from .breaker import BreakerOpenError, CircuitBreaker
from .budget import Budget, BudgetExceededError
from .guard import EgressGuard, EgressDeniedError
from .providers import (
    NetworkDropError,
    NetworkTimeoutError,
    Provider,
    SummarizeResult,
)
from .retry import GiveUp, RetryPolicy, RetryableError, retry
from .trace import Tracer


@dataclass
class AgentResult:
    """Outcome of a multi-URL run."""

    summaries: list[SummarizeResult] = field(default_factory=list)
    failures: list[tuple[str, str]] = field(default_factory=list)  # (url, reason)
    retries: int = 0
    breaker_trips: int = 0
    denials: int = 0
    spent_usd: float = 0.0
    halted_for_budget: bool = False
    latencies_s: list[float] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.summaries) + len(self.failures)

    @property
    def p50_latency_s(self) -> float:
        return statistics.median(self.latencies_s) if self.latencies_s else 0.0

    @property
    def p95_latency_s(self) -> float:
        if not self.latencies_s:
            return 0.0
        ordered = sorted(self.latencies_s)
        idx = max(0, int(round(0.95 * (len(ordered) - 1))))
        return ordered[idx]


@dataclass
class ResilientAgent:
    """Composes the four resilience primitives around a Provider.

    Wire it up once with a budget cap, allowlist, and (optional) breaker tuning.
    Then call run(urls, fetcher) to execute. The fetcher is any callable
    str -> str, defaulting to a passthrough so the demo doesn't hit the network.
    """

    provider: Provider
    budget: Budget
    guard: EgressGuard
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    tracer: Tracer = field(default_factory=Tracer)
    sleep: Callable[[float], None] = time.sleep

    def run(
        self,
        urls: list[str],
        fetcher: Callable[[str], str] | None = None,
    ) -> AgentResult:
        result = AgentResult()
        fetcher = fetcher or (lambda u: u)
        prior_trips = self.tracer.count("breaker_opened")

        self.tracer.emit("run_start", url_count=len(urls), budget_cap_usd=self.budget.cap_usd)

        for url in urls:
            if self.budget.remaining_usd <= 0:
                # Hard stop: cap reached during an earlier call.
                self.tracer.emit("budget_halt", url=url, spent_usd=self.budget.spent_usd)
                result.halted_for_budget = True
                break

            # Egress check first: cheaper than retries on a bad host.
            try:
                self.guard.check(url)
            except EgressDeniedError as exc:
                result.denials += 1
                result.failures.append((url, f"egress_denied:{exc.host}"))
                self.tracer.emit("egress_denied", url=url, host=exc.host)
                continue

            # Breaker check: short-circuit if upstream is known-bad.
            if not self.breaker.allow():
                retry_after = self.breaker.retry_after_s()
                result.failures.append((url, "breaker_open"))
                self.tracer.emit("breaker_rejected", url=url, retry_after_s=retry_after)
                continue

            # Budget reservation guards against runaway over-spend.
            est_cost = getattr(self.provider, "profile", None)
            est_cost_usd = est_cost.usd_per_call if est_cost else 0.05
            try:
                self.budget.reserve(est_cost_usd)
            except BudgetExceededError as exc:
                result.halted_for_budget = True
                result.failures.append((url, "budget_exceeded"))
                self.tracer.emit(
                    "budget_exceeded",
                    url=url,
                    attempted_usd=exc.attempted_usd,
                    remaining_usd=exc.remaining_usd,
                )
                break

            outcome = self._call_with_retries(url, fetcher, est_cost_usd, result)
            if outcome is None:
                self.budget.release(est_cost_usd)
            else:
                # Commit the *actual* cost. The fake provider returns it directly.
                try:
                    self.budget.commit(est_cost_usd, outcome.usd_cost)
                except BudgetExceededError:
                    result.halted_for_budget = True
                    break

        result.spent_usd = self.budget.spent_usd
        result.breaker_trips = self.tracer.count("breaker_opened") - prior_trips
        self.tracer.emit(
            "run_end",
            total=result.total,
            successes=len(result.summaries),
            failures=len(result.failures),
            retries=result.retries,
            breaker_trips=result.breaker_trips,
            denials=result.denials,
            spent_usd=result.spent_usd,
        )
        return result

    # internal --------------------------------------------------------------

    def _call_with_retries(
        self,
        url: str,
        fetcher: Callable[[str], str],
        est_cost_usd: float,
        result: AgentResult,
    ) -> SummarizeResult | None:
        attempts_observed = 0

        def _do_call() -> SummarizeResult:
            nonlocal attempts_observed
            attempts_observed += 1
            text = fetcher(url)
            try:
                return self.provider.summarize(url, text)
            except RetryableError as exc:
                # Treat as upstream failure for breaker accounting; the retry
                # loop will decide whether to keep going based on the code.
                self.tracer.emit("retry", url=url, code=exc.code, message=exc.message)
                raise
            except (NetworkTimeoutError, NetworkDropError) as exc:
                self.tracer.emit("retry", url=url, error=type(exc).__name__, message=str(exc))
                raise

        prior_state = self.breaker.state
        try:
            outcome = retry(
                _do_call,
                policy=self.retry_policy,
                sleep=self.sleep,
                on_attempt=lambda i, exc: None,
            )
        except GiveUp as exc:
            self.breaker.record_failure()
            self._note_breaker_transition(prior_state)
            result.failures.append((url, f"give_up:{exc}"))
            return None
        except Exception as exc:  # noqa: BLE001
            # All retries exhausted. Record failure on the breaker.
            self.breaker.record_failure()
            self._note_breaker_transition(prior_state)
            reason = (
                f"retryable:{exc.code}" if isinstance(exc, RetryableError) else type(exc).__name__
            )
            result.failures.append((url, reason))
            result.retries += max(0, attempts_observed - 1)
            return None

        result.retries += max(0, attempts_observed - 1)
        result.summaries.append(outcome)
        result.latencies_s.append(outcome.latency_s)
        self.breaker.record_success()
        self._note_breaker_transition(prior_state)
        return outcome

    def _note_breaker_transition(self, prior_state) -> None:
        # Emit one event per transition since the last call.
        for ts, prev, nxt in self.breaker.transition_log[-4:]:
            kind = {
                "open": "breaker_opened",
                "closed": "breaker_closed",
                "half_open": "breaker_half_opened",
            }.get(nxt.value, "breaker_transition")
            # Only emit once per transition: filter by index seen.
            existing = self.tracer.count(kind)
            # Simple heuristic: avoid duplicate events for the same transition
            # by counting; the breaker history is monotonic.
            if existing < self._count_transitions(nxt.value):
                self.tracer.emit(kind, prev=prev.value, next=nxt.value, breaker_ts=ts)

    def _count_transitions(self, state_value: str) -> int:
        return sum(1 for _, _, nxt in self.breaker.transition_log if nxt.value == state_value)
