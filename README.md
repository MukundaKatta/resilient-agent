# resilient-agent

A small Python reference agent that survives the production failure modes most demos hide. Composes four resilience primitives around an LLM provider: exponential-backoff retry, circuit breaker, USD budget cap, and egress allowlist, with an append-only audit trail of everything that happened.

Built for the DevNetwork [AI + ML] Hackathon 2026 "Resilient Agents" track.

## Why

Most agent demos run on a clean network with a fast provider and an unlimited budget. Production agents do not. They hit rate limits, get 503s, time out on slow networks, and quietly drift over budget. This project shows a working agent that handles all four of those failures, prints what it did, and stops before it bills you for something you did not ask for.

## Quickstart

```bash
git clone https://github.com/MukundaKatta/resilient-agent
cd resilient-agent
python3 -m pip install -e .

# Warm mode: realistic flake rate, retries absorb most of it.
python3 examples/research_run.py --seed 7

# Storm mode: upstream broken, breaker takes over.
python3 examples/research_run.py --seed 3 --failure-rate storm --retry-attempts 1

# Full breaker lifecycle: closed -> open -> half_open -> closed.
python3 examples/breaker_lifecycle.py
```

## Demo output (warm mode, seed 7)

```
Running demo with seed=7, budget=$1.00, mode=warm
Allowlist: ('*.research-corpus.dev',)
Retry policy: 4 attempts, base 0.02s
Breaker: opens after 2 failures, probes after 0.1s

Done in 0.78s. Provider calls: 10
Successes: 5
Failures:  2
   - https://docs.research-corpus.dev/intro -> retryable:429
   - https://random-paste-bin.example.com/abc -> egress_denied:random-paste-bin.example.com

Retries triggered: 4
Breaker trips:     0
Denials:           1
Spent:             $0.2500 of $1.00
Halted for budget: False
P50 latency:       54.5 ms
P95 latency:       81.4 ms

Trace written to trace.jsonl
```

Demo output (storm mode, seed 3):

```
Done in 0.15s. Provider calls: 2
Successes: 0
Failures:  7
   - https://docs.research-corpus.dev/intro -> retryable:503
   - https://docs.research-corpus.dev/agents -> retryable:503
   - https://docs.research-corpus.dev/eval -> breaker_open
   ...
Breaker trips:     1
Denials:           1
Spent:             $0.0000 of $1.00
```

Storm mode is the headline behavior: the upstream provider is broken, retries cannot save the run, and the breaker stops paying for failed calls.

## Architecture

| Resilience feature              | Module                                | Inspired by published library |
| ------------------------------- | ------------------------------------- | ------------------------------ |
| Exponential backoff with jitter | `src/resilient_agent/retry.py`        | `llm-retry` (crates.io)        |
| Circuit breaker                 | `src/resilient_agent/breaker.py`      | `llm-circuit-breaker` (crates.io) |
| USD budget cap                  | `src/resilient_agent/budget.py`       | `token-budget-py` (PyPI), `agentleash` |
| Egress allowlist                | `src/resilient_agent/guard.py`        | `agentguard` (PyPI)            |
| Append-only audit log           | `src/resilient_agent/trace.py`        | `agenttrace`                   |
| Provider abstraction + fake     | `src/resilient_agent/providers.py`    | swap in for Gemini             |
| Composed agent                  | `src/resilient_agent/agent.py`        |                                |

The published libraries are listed as references. This repo vendors small inline shims of each one so the demo runs with zero install steps.

## Swapping in real Gemini

The provider contract is one method:

```python
class Provider(Protocol):
    def summarize(self, url: str, text: str) -> SummarizeResult: ...
```

A real Gemini adapter is about 20 lines:

```python
import google.generativeai as genai
from resilient_agent.providers import SummarizeResult
from resilient_agent.retry import RetryableError

class GeminiProvider:
    profile = type("p", (), {"usd_per_call": 0.015})()

    def __init__(self, model="gemini-1.5-flash"):
        self.model = genai.GenerativeModel(model)

    def summarize(self, url, text):
        try:
            resp = self.model.generate_content(
                f"Summarize the following page in one sentence:\n{text}"
            )
        except Exception as exc:
            code = getattr(exc, "status_code", 503)
            raise RetryableError(code=code, message=str(exc))
        return SummarizeResult(url=url, summary=resp.text, usd_cost=0.015, latency_s=0.0)
```

Wire `GeminiProvider()` into the agent in place of `FakeFlakyProvider` and the rest of the pipeline (retries, breaker, budget, guard, trace) does not change.

## Run the tests

```bash
python3 -m pytest -q
```

Forty-three tests across the four primitives, the provider, the trace, and the composed agent. No real LLM provider is contacted in tests.

## What this repo is and is not

It is a small reference implementation that anyone can read in one sitting. It is not a framework. The point is the composition pattern, which scales to any LLM provider you bolt on.

## License

MIT. See `LICENSE`.
