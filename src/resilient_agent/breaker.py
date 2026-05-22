"""Circuit breaker with closed / open / half-open states.

Mirrors llm-circuit-breaker (Rust crate). Thread-safe via a lock so callers
can share an instance across worker threads.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable


class BreakerState(Enum):
    CLOSED = "closed"      # all calls flow through
    OPEN = "open"          # calls fast-fail
    HALF_OPEN = "half_open"  # probe call allowed to test recovery


class BreakerOpenError(Exception):
    """Raised when the breaker is open and a call is rejected."""

    def __init__(self, message: str, retry_after_s: float):
        super().__init__(message)
        self.retry_after_s = retry_after_s


@dataclass
class CircuitBreaker:
    """Tiny circuit breaker.

    Args:
        failure_threshold: consecutive failures before opening.
        recovery_after_s: seconds to wait in OPEN before allowing a probe.
        half_open_max_calls: in-flight probe limit while HALF_OPEN.
        success_threshold: probe successes required to close again.
        clock: monotonic time source, override in tests.
    """

    failure_threshold: int = 3
    recovery_after_s: float = 0.5
    half_open_max_calls: int = 1
    success_threshold: int = 1
    clock: Callable[[], float] = field(default=time.monotonic)

    _state: BreakerState = field(default=BreakerState.CLOSED, init=False)
    _failure_count: int = field(default=0, init=False)
    _success_count: int = field(default=0, init=False)
    _opened_at: float = field(default=0.0, init=False)
    _in_flight_probes: int = field(default=0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _transitions: list[tuple[float, BreakerState, BreakerState]] = field(
        default_factory=list, init=False
    )

    @property
    def state(self) -> BreakerState:
        with self._lock:
            return self._state

    @property
    def transition_log(self) -> list[tuple[float, BreakerState, BreakerState]]:
        with self._lock:
            return list(self._transitions)

    def allow(self) -> bool:
        """Check whether a call may proceed. Mutates state if a probe is opened."""
        with self._lock:
            if self._state is BreakerState.CLOSED:
                return True
            if self._state is BreakerState.OPEN:
                if self.clock() - self._opened_at >= self.recovery_after_s:
                    self._transition(BreakerState.HALF_OPEN)
                    self._in_flight_probes = 1
                    return True
                return False
            # HALF_OPEN: allow up to half_open_max_calls concurrent probes.
            if self._in_flight_probes < self.half_open_max_calls:
                self._in_flight_probes += 1
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            if self._state is BreakerState.HALF_OPEN:
                self._in_flight_probes = max(0, self._in_flight_probes - 1)
                self._success_count += 1
                if self._success_count >= self.success_threshold:
                    self._transition(BreakerState.CLOSED)
                    self._failure_count = 0
                    self._success_count = 0
            else:
                self._failure_count = 0

    def record_failure(self) -> None:
        with self._lock:
            if self._state is BreakerState.HALF_OPEN:
                self._in_flight_probes = max(0, self._in_flight_probes - 1)
                self._success_count = 0
                self._open_now()
                return
            self._failure_count += 1
            if (
                self._state is BreakerState.CLOSED
                and self._failure_count >= self.failure_threshold
            ):
                self._open_now()

    def retry_after_s(self) -> float:
        """Seconds left in OPEN before a probe is permitted. 0 if not open."""
        with self._lock:
            if self._state is not BreakerState.OPEN:
                return 0.0
            elapsed = self.clock() - self._opened_at
            return max(0.0, self.recovery_after_s - elapsed)

    # internal --------------------------------------------------------------

    def _transition(self, next_state: BreakerState) -> None:
        prev = self._state
        if prev is next_state:
            return
        self._state = next_state
        self._transitions.append((self.clock(), prev, next_state))

    def _open_now(self) -> None:
        self._opened_at = self.clock()
        self._transition(BreakerState.OPEN)
