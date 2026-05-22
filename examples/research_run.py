"""Demo run: research agent fetches 5 URLs with a flaky fake provider.

Reproducible: pass --seed for deterministic output. To swap in a real Gemini
call, replace FakeFlakyProvider with a thin adapter around
google.generativeai.GenerativeModel.generate_content (see README).

Run:
    python examples/research_run.py
    python examples/research_run.py --seed 7 --budget 0.50 --failure-rate hot
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

# Make src/ importable without installing the package.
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
from resilient_agent.providers import FailureProfile, FakeFlakyProvider  # noqa: E402


DEMO_URLS = [
    "https://docs.research-corpus.dev/intro",
    "https://docs.research-corpus.dev/agents",
    "https://docs.research-corpus.dev/eval",
    "https://blog.research-corpus.dev/latency",
    "https://blog.research-corpus.dev/budget",
    # The next two are intentionally not on the allowlist; the guard blocks them.
    "https://random-paste-bin.example.com/abc",
    "https://docs.research-corpus.dev/sandbox",
]


FAKE_PAGES = {
    "https://docs.research-corpus.dev/intro": "Resilient agents need retries.\nMore detail follows.",
    "https://docs.research-corpus.dev/agents": "Agent loops fail at the worst time.",
    "https://docs.research-corpus.dev/eval": "Eval pipelines stall under rate limits.",
    "https://blog.research-corpus.dev/latency": "P95 latency is the real signal.",
    "https://blog.research-corpus.dev/budget": "Budgets keep runs from drifting.",
    "https://docs.research-corpus.dev/sandbox": "Sandbox content for the demo.",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the resilient research demo.")
    parser.add_argument("--seed", type=int, default=7, help="rng seed for reproducibility")
    parser.add_argument("--budget", type=float, default=1.00, help="USD budget cap")
    parser.add_argument(
        "--failure-rate",
        choices=["off", "warm", "hot", "storm"],
        default="warm",
        help="failure injection level",
    )
    parser.add_argument("--trace", default="trace.jsonl", help="path for the JSONL audit log")
    parser.add_argument(
        "--retry-attempts", type=int, default=4, help="retry attempts per call"
    )
    args = parser.parse_args()

    profiles = {
        "off": FailureProfile(0.0, 0.0, 0.0, 0.0, base_latency_s=0.02, jitter_s=0.01, usd_per_call=0.05),
        "warm": FailureProfile(0.15, 0.20, 0.10, 0.05, base_latency_s=0.05, jitter_s=0.05, usd_per_call=0.05),
        "hot": FailureProfile(0.30, 0.30, 0.15, 0.10, base_latency_s=0.05, jitter_s=0.05, usd_per_call=0.05),
        # 'storm' = upstream is broken for a window; retries cannot save you;
        # the breaker is the right tool. Pair with --retry-attempts 1.
        "storm": FailureProfile(0.45, 0.40, 0.10, 0.05, base_latency_s=0.05, jitter_s=0.05, usd_per_call=0.05),
    }
    profile = profiles[args.failure_rate]

    rng = random.Random(args.seed)
    provider = FakeFlakyProvider(profile=profile, rng=rng)
    budget = Budget(cap_usd=args.budget)
    guard = EgressGuard.from_iterable(["*.research-corpus.dev"])
    breaker = CircuitBreaker(failure_threshold=2, recovery_after_s=0.1, success_threshold=1)
    retry_policy = RetryPolicy(
        max_attempts=args.retry_attempts, base_delay_s=0.02, max_delay_s=0.2, jitter=1.0
    )
    tracer = Tracer(path=args.trace)

    agent = ResilientAgent(
        provider=provider,
        budget=budget,
        guard=guard,
        breaker=breaker,
        retry_policy=retry_policy,
        tracer=tracer,
    )

    print(f"Running demo with seed={args.seed}, budget=${args.budget:.2f}, mode={args.failure_rate}")
    print(f"Allowlist: {guard.allowed_hosts}")
    print(f"Retry policy: {retry_policy.max_attempts} attempts, base {retry_policy.base_delay_s}s")
    print(f"Breaker: opens after {breaker.failure_threshold} failures, probes after {breaker.recovery_after_s}s")
    print()

    started = time.monotonic()
    result = agent.run(DEMO_URLS, fetcher=lambda u: FAKE_PAGES.get(u, ""))
    elapsed = time.monotonic() - started

    print(f"Done in {elapsed:.2f}s. Provider calls: {provider.call_count}")
    print(f"Successes: {len(result.summaries)}")
    print(f"Failures:  {len(result.failures)}")
    for url, reason in result.failures:
        print(f"   - {url} -> {reason}")
    print()
    print(f"Retries triggered: {result.retries}")
    print(f"Breaker trips:     {result.breaker_trips}")
    print(f"Denials:           {result.denials}")
    print(f"Spent:             ${result.spent_usd:.4f} of ${args.budget:.2f}")
    print(f"Halted for budget: {result.halted_for_budget}")
    print(f"P50 latency:       {result.p50_latency_s*1000:.1f} ms")
    print(f"P95 latency:       {result.p95_latency_s*1000:.1f} ms")
    print()
    print(f"Trace written to {args.trace} ({tracer.count('retry')} retries, "
          f"{tracer.count('breaker_opened')} breaker_opened, "
          f"{tracer.count('breaker_closed')} breaker_closed, "
          f"{tracer.count('egress_denied')} egress_denied)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
