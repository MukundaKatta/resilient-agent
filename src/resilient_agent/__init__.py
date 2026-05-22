"""Resilient agent reference implementation.

Four resilience primitives composed into one agent:
    - retry        exponential backoff with jitter
    - breaker      circuit breaker (closed -> open -> half-open -> closed)
    - budget       USD/call cap with reserve/commit accounting
    - guard        egress allowlist for tool calls
    - trace        append-only audit log

Inspired by the user's published libraries: llm-retry, llm-circuit-breaker,
agentleash, agentguard, agenttrace, token-budget-py.
"""

from .agent import ResilientAgent, AgentResult
from .breaker import CircuitBreaker, BreakerState, BreakerOpenError
from .budget import Budget, BudgetExceededError
from .guard import EgressGuard, EgressDeniedError
from .retry import RetryPolicy, retry, GiveUp
from .trace import Tracer, TraceEvent

__all__ = [
    "ResilientAgent",
    "AgentResult",
    "CircuitBreaker",
    "BreakerState",
    "BreakerOpenError",
    "Budget",
    "BudgetExceededError",
    "EgressGuard",
    "EgressDeniedError",
    "RetryPolicy",
    "retry",
    "GiveUp",
    "Tracer",
    "TraceEvent",
]

__version__ = "0.1.0"
