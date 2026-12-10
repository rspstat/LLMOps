"""Remembers which upstream servers have been failing, so requests stop waiting on them first.

Without it, a model server that has stopped answering costs every request the whole timeout
before the other model is tried. A breaker counts consecutive failures; after enough of them it
is open for a while, and then lets a single request through to see whether the server is back.

What being open means is up to the caller. The pipeline moves such a model behind the others and
still asks it if they all fail. The routing judge is not asked at all and the rules decide,
which is what happens anyway when it fails.

The state lives in one process: several workers each learn it on their own.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from providers.base import ProviderError
from providers.decision import ChoiceDecision, ChoiceQuestion, DecisionProvider

logger = logging.getLogger("llmops.breaker")

# The server answered and said this request was at fault. Another request may well succeed, and a
# client must not be able to push a model out of service by sending requests it will refuse.
_REQUEST_FAULTS = frozenset({400, 413, 415, 422})


@dataclass(frozen=True, slots=True)
class BreakerConfig:
    failures: int = 5  # consecutive failures that open it; 0 never opens
    cooldown_s: float = 30.0  # how long it stays open before one request is let through


class CircuitBreaker:
    """One upstream's recent record. Ask `is_open` first; report every attempt as `begin`
    followed by exactly one of `succeeded`, `failed` or `abandoned`."""

    def __init__(
        self, name: str, config: BreakerConfig, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.name = name
        self._config = config
        self._clock = clock
        self._failures = 0  # in a row
        self._opened_at: float | None = None
        self._probing = False

    def is_open(self) -> bool:
        """Whether a request should leave this upstream alone for now."""
        if self._opened_at is None:
            return False
        return self._probing or self._clock() - self._opened_at < self._config.cooldown_s

    def begin(self) -> None:
        """An attempt is starting. After the cooldown, the first one is the only probe."""
        if self._opened_at is not None:
            self._probing = True

    def succeeded(self) -> None:
        if self._opened_at is not None:
            logger.info("%s answered again", self.name)
        self._failures, self._opened_at, self._probing = 0, None, False

    def failed(self, error: BaseException | None = None) -> None:
        if isinstance(error, ProviderError) and error.status in _REQUEST_FAULTS:
            self.succeeded()  # the server is up; it is this request it would not take
            return
        self._failures += 1
        self._probing = False
        if self._config.failures and self._failures >= self._config.failures:
            if self._opened_at is None:
                logger.warning(
                    "%s failed %d times in a row; leaving it alone for %.0f s",
                    self.name,
                    self._failures,
                    self._config.cooldown_s,
                )
            self._opened_at = self._clock()

    def abandoned(self) -> None:
        """The attempt ended without saying anything about the upstream (the client left)."""
        self._probing = False


class Breakers:
    """One breaker for each upstream object, made when first asked for."""

    def __init__(self, config: BreakerConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._clock = clock
        self._by_upstream: dict[int, CircuitBreaker] = {}

    def of(self, upstream) -> CircuitBreaker:
        breaker = self._by_upstream.get(id(upstream))
        if breaker is None:
            breaker = CircuitBreaker(upstream.name, self._config, self._clock)
            self._by_upstream[id(upstream)] = breaker
        return breaker


class GuardedJudge:
    """A judge that is not asked while it keeps failing; the caller's fallback decides instead."""

    def __init__(self, judge: DecisionProvider, breaker: CircuitBreaker) -> None:
        self.name = judge.name
        self.judge = judge
        self._breaker = breaker

    async def decide(self, state: str, question: ChoiceQuestion) -> ChoiceDecision:
        if self._breaker.is_open():
            raise ProviderError(f"{self.name}: not asked, it kept failing (circuit open)")
        self._breaker.begin()
        try:
            decision = await self.judge.decide(state, question)
        except Exception as exc:
            self._breaker.failed(exc)
            raise
        except BaseException:
            self._breaker.abandoned()
            raise
        self._breaker.succeeded()
        return decision
