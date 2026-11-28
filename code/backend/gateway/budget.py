"""A spending limit for the whole gateway, judged from the costs recorded in the traces.

The check happens before a request does anything, and looks at requests that already finished.
Requests being served at that moment are not counted yet, so a limit can be passed by what they
cost (each bounded by MAX_OUTPUT_TOKENS). It is a brake on further spending, not an exact cap.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Lock
from typing import Any

from gateway.trace import TraceEvent, TraceStore, utc_iso


@dataclass(frozen=True, slots=True)
class PeriodSpend:
    period: str  # "day" or "month"
    limit_usd: float
    spent_usd: float
    resets_at: datetime  # when the period ends, on the server's clock

    @property
    def reached(self) -> bool:
        return self.spent_usd >= self.limit_usd

    def seconds_left(self, now: datetime) -> int:
        return max(1, math.ceil((self.resets_at - now).total_seconds()))


def local_now() -> datetime:
    return datetime.now().astimezone()


def _bounds(period: str, now: datetime) -> tuple[datetime, datetime]:
    """Start and end of the day or month `now` is in."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "day":
        return day, day + timedelta(days=1)
    first = day.replace(day=1)
    return first, (first + timedelta(days=32)).replace(day=1)


class BudgetGuard:
    """`daily_usd` / `monthly_usd` of 0 mean no limit for that period."""

    def __init__(
        self,
        store: TraceStore,
        *,
        daily_usd: float = 0.0,
        monthly_usd: float = 0.0,
        clock: Callable[[], datetime] = local_now,
    ) -> None:
        self._store = store
        self._limits = [
            (period, limit)
            for period, limit in (("day", daily_usd), ("month", monthly_usd))
            if limit > 0
        ]
        self.clock = clock
        # Costs of requests whose trace could not be written, so a failing store does not turn
        # into free spending. Kept by this process only.
        self._unrecorded: list[tuple[str, float]] = []
        self._lock = Lock()

    @property
    def enabled(self) -> bool:
        return bool(self._limits)

    def status(self) -> list[PeriodSpend]:
        """Spending against every configured limit. Blocking: call it off the event loop."""
        now = self.clock()
        result = []
        for period, limit in self._limits:
            start, end = _bounds(period, now)
            since = utc_iso(start)
            with self._lock:
                missing = sum(cost for at, cost in self._unrecorded if at >= since)
            spent = self._store.cost_since(since) + missing
            result.append(PeriodSpend(period, limit, spent, end))
        return result

    def exceeded(self) -> PeriodSpend | None:
        """The reached limit that keeps requests out the longest, or None. Blocking."""
        reached = [spend for spend in self.status() if spend.reached]
        return max(reached, key=lambda spend: spend.resets_at, default=None)

    def add_unrecorded(self, events: Sequence[TraceEvent]) -> None:
        cost = sum(event.cost_usd or 0.0 for event in events)
        if not self.enabled or cost <= 0:
            return
        oldest_needed = utc_iso(_bounds("month", self.clock())[0])
        with self._lock:
            self._unrecorded = [(at, c) for at, c in self._unrecorded if at >= oldest_needed]
            self._unrecorded.append((events[0].created_at, cost))

    def report(self) -> list[dict[str, Any]]:
        """`status()` as JSON values."""
        return [
            {
                "period": spend.period,
                "limit_usd": spend.limit_usd,
                "spent_usd": spend.spent_usd,
                "resets_at": spend.resets_at.isoformat(timespec="seconds"),
            }
            for spend in self.status()
        ]
