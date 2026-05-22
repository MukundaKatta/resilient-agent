# Demo video script: resilient-agent

Target length 60 to 90 seconds. Three shots. Plain talking, no voice effects.

## Shot 1 (0:00-0:20) - the problem

Open with the terminal in `~/resilient-agent`. Talk over a static title card if you want to keep it cleaner.

Script:

> Most agent demos run on a clean network with a stable provider and a fake budget. Production agents do not. They get rate limited, they hit 503s, they time out, and they keep spending money while nobody is watching. This is a small Python agent that handles all four.

Show the file tree quickly so the viewer sees `retry.py`, `breaker.py`, `budget.py`, `guard.py`, `trace.py`, `agent.py`.

## Shot 2 (0:20-0:55) - warm and storm runs

Run the warm demo first. Keep the terminal full screen.

```
python3 examples/research_run.py --seed 7
```

Script while the output prints:

> Warm run. Five real URLs, two adversarial ones. The provider flakes randomly. Retries absorb four of the failures. One adversarial host gets denied at the egress check. The agent finishes inside the budget.

Pause on the "Spent: $0.2500 of $1.00" line for a second.

Then run storm mode:

```
python3 examples/research_run.py --seed 3 --failure-rate storm --retry-attempts 1
```

Script:

> Storm mode. Upstream is broken, retries are off. The breaker opens after two failures and rejects the rest. Total spend: zero dollars. That is the point of the breaker. The agent stops paying for failed calls.

## Shot 3 (0:55-1:25) - breaker lifecycle and code map

Run the lifecycle demo:

```
python3 examples/breaker_lifecycle.py
```

Script over the transition log printout:

> Same breaker, full lifecycle. Closed to open under load. Recovery window passes. Half open lets one probe through. Probe succeeds. Closed again. Every transition is in the trace file.

Show the `README.md` architecture table briefly so the viewer sees the four named primitives mapping to four small files.

Closing line:

> Four primitives, one composed agent, deterministic tests, MIT license. The point is the pattern, not the framework. Swap the fake provider for Gemini and the rest of the stack does not change.

End on the GitHub URL on screen.

## Things to avoid

- No background music with vocals.
- No "in today's fast paced AI world" framing.
- No claims about scale or production deployments.
- No mention of Claude, Anthropic, or any AI co-author.
- Hold each terminal frame long enough that a viewer can read one line per second.
