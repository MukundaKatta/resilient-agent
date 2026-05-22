"""Walk the breaker through its full open -> half_open -> closed cycle.

This demo isolates the breaker behavior. It runs the same agent twice with a
healing pause between phases:

    phase 1 (broken):   provider fails every call, retries off, breaker opens.
    pause for recovery_after_s.
    phase 2 (healthy):  provider stable, probe succeeds, breaker closes.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from resilient_agent import (  # noqa: E402
    Budget,
    CircuitBreaker,
    EgressGuard,
    ResilientAgent,
    RetryPolicy,
    Tracer,
)
from resilient_agent.providers import StableFakeProvider  # noqa: E402
from resilient_agent.retry import RetryableError  # noqa: E402


class AlwaysBrokenProvider:
    """Always raises a 503. Used to drive the breaker open."""

    def __init__(self) -> None:
        self.profile = type("p", (), {"usd_per_call": 0.01})()
        self.calls = 0

    def summarize(self, url, text):
        self.calls += 1
        raise RetryableError(code=503, message="upstream down")


URLS = [f"https://docs.research-corpus.dev/{i}" for i in range(4)]


def main() -> int:
    guard = EgressGuard.from_iterable(["*.research-corpus.dev"])
    breaker = CircuitBreaker(failure_threshold=2, recovery_after_s=0.3, success_threshold=1)
    tracer = Tracer(path="trace_breaker.jsonl")
    retry_off = RetryPolicy(max_attempts=1, base_delay_s=0, jitter=0.0)

    print("Phase 1: upstream broken. Breaker should open after 2 failures.")
    agent_a = ResilientAgent(
        provider=AlwaysBrokenProvider(),
        budget=Budget(cap_usd=1.0),
        guard=guard,
        breaker=breaker,
        retry_policy=retry_off,
        tracer=tracer,
        sleep=lambda _t: None,
    )
    r1 = agent_a.run(URLS, fetcher=lambda u: "")
    print(f"   provider state: {breaker.state.value}")
    print(f"   failures: {len(r1.failures)}, breaker trips: {r1.breaker_trips}")

    print(f"Pausing {breaker.recovery_after_s}s to let the breaker exit OPEN...")
    time.sleep(breaker.recovery_after_s + 0.05)

    print("Phase 2: upstream healthy. Probe should succeed and close the breaker.")
    agent_b = ResilientAgent(
        provider=StableFakeProvider(usd_per_call=0.01),
        budget=Budget(cap_usd=1.0),
        guard=guard,
        breaker=breaker,  # SAME breaker instance so we keep state across phases
        retry_policy=retry_off,
        tracer=tracer,
        sleep=lambda _t: None,
    )
    r2 = agent_b.run(URLS[:2], fetcher=lambda u: "page text")
    print(f"   provider state: {breaker.state.value}")
    print(f"   successes: {len(r2.summaries)}")

    print()
    print("Breaker transition log:")
    for ts, prev, nxt in breaker.transition_log:
        print(f"   {prev.value:>10} -> {nxt.value}")

    print()
    print(f"Trace summary: {tracer.summary()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
