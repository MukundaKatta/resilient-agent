"""USD budget with reserve/commit accounting.

Mirrors token-budget-py + agentleash USD-cap pieces. Two-phase API so callers
can reserve before a provider call and commit (or release) after the real cost
is known. Thread-safe.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field


class BudgetExceededError(Exception):
    """Raised when a reserve or commit would push past the cap."""

    def __init__(self, attempted_usd: float, remaining_usd: float, cap_usd: float):
        super().__init__(
            f"Budget exceeded: attempted ${attempted_usd:.4f}, "
            f"remaining ${remaining_usd:.4f} of cap ${cap_usd:.4f}"
        )
        self.attempted_usd = attempted_usd
        self.remaining_usd = remaining_usd
        self.cap_usd = cap_usd


@dataclass
class Budget:
    """USD budget with concurrent reserve/commit support.

    Caps are per-budget-instance. Pair one Budget with one logical workflow
    (e.g. one user request) so over-spend stops the workflow cleanly.
    """

    cap_usd: float
    _spent_usd: float = field(default=0.0, init=False)
    _reserved_usd: float = field(default=0.0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def __post_init__(self) -> None:
        if self.cap_usd < 0:
            raise ValueError("cap_usd must be non-negative")

    @property
    def spent_usd(self) -> float:
        with self._lock:
            return self._spent_usd

    @property
    def reserved_usd(self) -> float:
        with self._lock:
            return self._reserved_usd

    @property
    def remaining_usd(self) -> float:
        with self._lock:
            return max(0.0, self.cap_usd - self._spent_usd - self._reserved_usd)

    def reserve(self, amount_usd: float) -> None:
        """Reserve amount_usd against the cap. Raises BudgetExceededError if no room."""
        if amount_usd < 0:
            raise ValueError("amount_usd must be non-negative")
        with self._lock:
            projected = self._spent_usd + self._reserved_usd + amount_usd
            if projected > self.cap_usd:
                remaining = max(0.0, self.cap_usd - self._spent_usd - self._reserved_usd)
                raise BudgetExceededError(amount_usd, remaining, self.cap_usd)
            self._reserved_usd += amount_usd

    def commit(self, reserved_usd: float, actual_usd: float) -> None:
        """Commit a previously-reserved cost. actual_usd may differ from reserved_usd.

        If actual_usd is higher than reserved + remaining, raises BudgetExceededError
        and leaves the budget at the cap (over-spend was real, this is post-hoc).
        """
        if reserved_usd < 0 or actual_usd < 0:
            raise ValueError("amounts must be non-negative")
        with self._lock:
            self._reserved_usd = max(0.0, self._reserved_usd - reserved_usd)
            projected = self._spent_usd + actual_usd
            if projected > self.cap_usd:
                # Record what we can and signal failure so callers stop the loop.
                self._spent_usd = self.cap_usd
                raise BudgetExceededError(actual_usd, 0.0, self.cap_usd)
            self._spent_usd += actual_usd

    def release(self, reserved_usd: float) -> None:
        """Return a reservation without spending (call failed before billing)."""
        if reserved_usd < 0:
            raise ValueError("reserved_usd must be non-negative")
        with self._lock:
            self._reserved_usd = max(0.0, self._reserved_usd - reserved_usd)
